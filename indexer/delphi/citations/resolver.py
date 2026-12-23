"""In-memory citation resolution index (`Resolver`) and per-source Postgres loader (`load_resolver`)."""

from __future__ import annotations

import math
import re
import urllib.parse
from collections import Counter, defaultdict
from typing import Any, Iterable

import delphi.db.store as store
import delphi.sources as S
from delphi.core import (
    ARXIV_RE,
    BARE_YYMM_RE,
    COMMUNITY_GH_ORGS,
    DOI_RE,
    GENERIC_REPO_NAMES,
    GH_SUBPATH_RE,
    HEX_RE,
    IACR_RE,
    OAI_FAMILY_RE,
    OWNER_REPO_RE,
    PALOMAR_RE,
    PROBLEM_LIST_SOURCES,
    STOP,
    YEAR_RE,
    canonical_target,
    clean_url,
    extract_urls,
    fold_latex_text,
    full_names,
    github_repo,
    norm_title,
    strip_ver,
    surnames,
    title_words,
)

_BARE_URL_SKIP_HOSTS = frozenset({
    "github.com", "arxiv.org", "eprint.iacr.org", "doi.org", "dx.doi.org", "x.com", "twitter.com",
    "zenodo.org", "hexagonmath.org", "aixiv.online", "youtube.com", "youtu.be",
    "data.palomar-registry.org", "agenticpapers.app",
})

# Deterministic 1-to-1 OpenAI Math Lean module / ComparatorChallenge path segments -> canonical openai-math record IDs.
_OAI_LEAN_MODULE_MAP: dict[str, str] = {
    "extendedriemannhypothesis": "openai-math/The-extended-Riemann-hypothesis-for-Dedekind-zeta-functions",
    "beal": "openai-math/Beals-conjecture-and-primes-of-order-three",
    "vojta": "openai-math/Vojtas-conjecture-and-strong-Bombieri-Lang",
    "effectivevojta": "openai-math/Vojtas-conjecture-and-strong-Bombieri-Lang",
    "abc": "openai-math/The-abc-conjecture",
    "sharphigherabc": "openai-math/The-abc-conjecture",
    "schanuel": "openai-math/Schanuels-conjecture",
    "vpvnp": "openai-math/VP-and-VNP-are-different",
    "sunflower": "openai-math/An-exponential-bound-for-sunflowers",
    "matrixexponent": "openai-math/The-matrix-multiplication-exponent-is-nine-fourths",
    "euclideanramsey": "openai-math/A-classification-of-finite-Euclidean-Ramsey-configurations",
    "progressions": "openai-math/Quasipolynomial-Bounds-for-Arithmetic-Progressions",
}
_OAI_LEAN_PATH_RE = re.compile(
    r"(?:github\.com/openai/math/(?:blob|tree)/[^/\s]+/lean/(?:OAI|ComparatorChallenges)/([A-Za-z0-9_./-]+)"
    r"|\bOAI\.([A-Za-z0-9_.]+))",
    re.I,
)

_CORE_TITLE_SOURCES = frozenset({
    "openai-math", "hexagon", "aixiv-online", "palomar", "cogentic", "app",
    "yang-mills-group", "anthropic-science", "anthropic-crypto-notes", "lean", "github", "web",
})


def _split_camel(text: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)


def _url_lookup_keys(url: str | None) -> list[str]:
    """Canonical identity keys for URL lookup, cleaning LaTeX tails and tolerating www. prefixes."""
    cleaned = clean_url(url)
    if not cleaned:
        return []
    try:
        ident = S.identity(cleaned)
    except ValueError:
        return []
    keys = [ident]
    if ident.startswith("https://www."):
        keys.append("https://" + ident[len("https://www.") :])
    return keys


def _bare_host_path(url: str | None) -> str | None:
    """Lowercased 'host/path' for direct non-aggregator web/PDF URLs, for scheme-less text matching."""
    cleaned = clean_url(url)
    if not cleaned:
        return None
    try:
        parts = urllib.parse.urlsplit(cleaned)
    except ValueError:
        return None
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if not host or host in _BARE_URL_SKIP_HOSTS or not path or path == "/":
        return None
    return f"{host}{path}"


class Resolver:
    """Resolves extracted references against all live open_index.records."""

    def __init__(
        self,
        rows: list[tuple[Any, ...]],
        people_surnames: dict[str, set[str]] | None = None,
        aliases: dict[str, str] | None = None,
    ):
        self.by_id: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, str] = {}
        self.by_url: dict[str, str] = {}
        self.by_bare_url: dict[str, str] = {}
        self.by_gh_subpath: dict[tuple[str, str, str], str] = {}
        self.by_doi: dict[str, str] = {}
        self.by_package: dict[str, str] = {}
        self.by_norm_title: dict[str, list[str]] = defaultdict(list)
        self.oai_by_family: dict[str, list[str]] = defaultdict(list)
        self.people_surnames: dict[str, set[str]] = {k.lower(): set(v) for k, v in (people_surnames or {}).items()}
        self.shared_gh_repos: set[str] = set()
        self.canonical_gh_repo: dict[str, str] = {}
        self.by_gh_repo: dict[str, str] = {}
        self._bare_url_re: re.Pattern[str] | None = None

        url_counts, repo_counts, pdf_counts, gh_repo_members = self._prescan_rows(rows)
        non_arxiv = self._index_records(rows, url_counts, repo_counts, pdf_counts)
        self._finalize_gh_repos(gh_repo_members)
        self._resolve_aliases(dict(aliases or {}))
        self._build_title_indexes(non_arxiv)

    def _prescan_rows(
        self, rows: list[tuple[Any, ...]]
    ) -> tuple[Counter[str], Counter[str], Counter[str], dict[str, list[tuple[str, str, Any]]]]:
        url_counts: Counter[str] = Counter()
        repo_counts: Counter[str] = Counter()
        pdf_counts: Counter[str] = Counter()
        bare_candidates: dict[str, set[str]] = defaultdict(set)
        gh_repo_members: dict[str, list[tuple[str, str, Any]]] = defaultdict(list)
        pkg_candidates: dict[str, list[str]] = defaultdict(list)

        for row in rows:
            rid, source, url = row[0], row[1], row[2]
            published, repo = row[6], row[8]
            pdf = (row[11] if len(row) > 11 else "") or ""
            for k in _url_lookup_keys(url):
                url_counts[k] += 1
            for k in _url_lookup_keys(repo):
                repo_counts[k] += 1
            for k in _url_lookup_keys(pdf):
                pdf_counts[k] += 1
            if source == "web":
                for u in (url, pdf):
                    if bp := _bare_host_path(u):
                        bare_candidates[bp].add(rid)
            for g in {g for g in (github_repo(url), github_repo(repo)) if g}:
                gh_repo_members[g].append((rid, source, published))
            if source == "github" and (gh := github_repo(url) or github_repo(repo)):
                rname = gh.split("/", 1)[1].lower().replace("_", "-")
                if len(rname) >= 4 and rname not in GENERIC_REPO_NAMES:
                    pkg_candidates[rname].append(rid)

        for bp, rids in bare_candidates.items():
            if len(rids) == 1:
                self.by_bare_url[bp] = next(iter(rids))
        if self.by_bare_url:
            ordered_bare = sorted(self.by_bare_url, key=len, reverse=True)
            self._bare_url_re = re.compile(
                r"(?<![A-Za-z0-9_.-])(?:" + "|".join(re.escape(k) for k in ordered_bare) + r")(?![A-Za-z0-9_./-])",
                re.I,
            )

        # Single-project repos with in-place APP releases are NOT shared monorepos: pick one canonical target.
        for g, members in gh_repo_members.items():
            if len(members) <= 1:
                continue
            sources_here = {src for _, src, _ in members}
            if sources_here <= {"github", "app"}:
                gh_rec = next((rid for rid, src, _ in members if src == "github"), None)
                self.canonical_gh_repo[g] = (
                    gh_rec if gh_rec else sorted(members, key=lambda x: (str(x[2] or ""), x[0]), reverse=True)[0][0]
                )
            else:
                self.shared_gh_repos.add(g)

        for pkg, rids in pkg_candidates.items():
            if len(rids) == 1:
                self.by_package[pkg] = rids[0]

        return url_counts, repo_counts, pdf_counts, gh_repo_members

    def _index_records(
        self,
        rows: list[tuple[Any, ...]],
        url_counts: Counter[str],
        repo_counts: Counter[str],
        pdf_counts: Counter[str],
    ) -> list[tuple[str, str, set[str]]]:
        non_arxiv: list[tuple[str, str, set[str]]] = []
        for row in rows:
            rid, source, url, title, authors, family, published, doi, repo = row[:9]
            abstract = row[9] if len(row) > 9 else ""
            explicit_owner = (row[10] if len(row) > 10 else "") or ""
            pdf = (row[11] if len(row) > 11 else "") or ""
            gh = github_repo(repo) or github_repo(url)
            repo_owner = explicit_owner.strip().lower() or (gh.split("/", 1)[0] if gh else "")
            title_stripped = (title or "").strip()
            generic_repo_title = bool(OWNER_REPO_RE.match(title_stripped) and title_stripped.lower() in self.shared_gh_repos)
            rec_surnames = surnames(authors or "")
            if repo_owner and repo_owner in self.people_surnames:
                rec_surnames |= self.people_surnames[repo_owner]
            self.by_id[rid] = {
                "id": rid,
                "source": source,
                "url": url,
                "title": title,
                "authors": authors or "",
                "surnames": rec_surnames,
                "full_names": full_names(authors or ""),
                "family": family or "",
                "published": published,
                "abstract": abstract or "",
                "generic_repo_title": generic_repo_title,
                "gh_repo": gh or "",
                "repo_owner": repo_owner,
            }
            for k in _url_lookup_keys(url):
                if url_counts[k] == 1 and repo_counts[k] <= 1:
                    self.by_url[k] = rid
            for k in _url_lookup_keys(repo):
                if repo_counts[k] == 1 and url_counts[k] <= 1:
                    self.by_url.setdefault(k, rid)
            for k in _url_lookup_keys(pdf):
                if pdf_counts[k] == 1 and url_counts[k] <= 1 and repo_counts[k] <= 1:
                    self.by_url.setdefault(k, rid)
            if url and (sm := GH_SUBPATH_RE.search(url)) and source in ("lean", "github"):
                self.by_gh_subpath.setdefault((sm[1].lower(), sm[2].lower(), sm[3].lower()), rid)
            if doi:
                self.by_doi[doi.lower().strip()] = rid
            nt = norm_title(title)
            if len(nt) >= 18 and source not in PROBLEM_LIST_SOURCES and not generic_repo_title:
                self.by_norm_title[nt].append(rid)
            if source == "openai-math" and family:
                self.oai_by_family[family].append(rid)
            if source in _CORE_TITLE_SOURCES and not generic_repo_title:
                ws = set(title_words(title))
                if len(ws) >= 3:
                    non_arxiv.append((rid, source, ws))
        return non_arxiv

    def _finalize_gh_repos(self, gh_repo_members: dict[str, list[tuple[str, str, Any]]]) -> None:
        for g, canon_rid in self.canonical_gh_repo.items():
            self.by_url.setdefault(S.identity(f"https://github.com/{g}"), canon_rid)
        self.by_gh_repo = dict(self.canonical_gh_repo)
        for g, members in gh_repo_members.items():
            if len(members) == 1 and g not in self.shared_gh_repos:
                self.by_gh_repo.setdefault(g, members[0][0])

    def _resolve_aliases(self, raw_aliases: dict[str, str]) -> None:
        for old_id, target_id in raw_aliases.items():
            cur = target_id
            visited = {old_id}
            while cur in raw_aliases and cur not in visited:
                visited.add(cur)
                cur = raw_aliases[cur]
            if cur in self.by_id and old_id != cur:
                self.aliases[old_id] = cur

    def _build_title_indexes(self, non_arxiv: list[tuple[str, str, set[str]]]) -> None:
        df = Counter(w for _, _, ws in non_arxiv for w in ws)
        n_docs = len(non_arxiv) + 1
        self.idf = {w: math.log(n_docs / (1 + c)) + 1.0 for w, c in df.items()}
        self.non_arxiv_index = [(rid, src, ws, sum(self.idf[w] for w in ws)) for rid, src, ws in non_arxiv]
        self.word_postings: dict[str, list[int]] = defaultdict(list)
        for i, (_, _, ws, _) in enumerate(self.non_arxiv_index):
            for w in ws:
                self.word_postings[w].append(i)

        # Single-rarest-token posting index for verbatim distinctive title matches inside plain-text bibliographies.
        title_tok_sets: list[tuple[str, list[str], set[str]]] = []
        title_df: Counter[str] = Counter()
        for nt, rids in self.by_norm_title.items():
            if len(nt) < 28:
                continue
            ws = {
                (w[:-1] if w.endswith("s") and not w.endswith("ss") else w)
                for w in nt.split()
                if len(w) > 2 and w[0].isalpha() and w not in STOP
            }
            if len(ws) < 4:
                continue
            title_tok_sets.append((nt, rids, ws))
            for w in ws:
                title_df[w] += 1
        self.title_phrase_postings: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
        for nt, rids, ws in title_tok_sets:
            anchor = min(ws, key=lambda w: (title_df[w], -len(w), w))
            self.title_phrase_postings[anchor].append((nt, rids))

    def canonical_id(self, rid: str | None) -> str | None:
        if not rid:
            return None
        if rid in self.by_id:
            return rid
        return self.aliases.get(rid)

    def _resolve_url(self, url: str | None, citing: str) -> str | None:
        cleaned = clean_url(url)
        if not cleaned:
            return None
        for k in _url_lookup_keys(cleaned):
            hit = self.by_url.get(k)
            if hit and hit != citing:
                return hit
        if sm := GH_SUBPATH_RE.search(cleaned):
            hit = self.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower()))
            if hit and hit != citing:
                return hit
        if not GH_SUBPATH_RE.search(cleaned) and (gh := github_repo(cleaned)):
            hit = self.by_gh_repo.get(gh)
            if hit and hit != citing:
                return hit
        try:
            src, key = S.detect(cleaned)
            if src.name != "web":
                hit = self.canonical_id(f"{src.name}/{key}")
                if hit and hit != citing:
                    return hit
        except ValueError:
            pass
        return None

    def _match_raw_title_phrase(self, raw_folded_low: str, raw_nt: str, latest_raw_year: int | None, citing: str) -> str | None:
        raw_ws = set(title_words(raw_folded_low))
        if len(raw_ws) < 4:
            return None
        padded = f" {raw_nt} "
        hits: set[str] = set()
        for w in raw_ws:
            for nt, rids in self.title_phrase_postings.get(w, ()):
                if f" {nt} " not in padded:
                    continue
                for h in rids:
                    if h == citing or not self._year_compatible(latest_raw_year, h):
                        continue
                    info = self.by_id[h]
                    if info["source"] in ("palomar", "lean") and "palomar" not in raw_folded_low and "lean" not in raw_folded_low:
                        continue
                    if not info["surnames"] or not any(re.search(rf"\b{re.escape(s)}\b", raw_folded_low) for s in info["surnames"]):
                        continue
                    hits.add(h)
        return next(iter(hits)) if len(hits) == 1 else None

    @staticmethod
    def _clean_raw_for_match(raw: str) -> str:
        if raw.lstrip().startswith("@") and "%" in raw:
            return re.sub(r"(?m)^\s*%.*$", "", raw)
        return raw

    def _resolve_openai_math_lean(self, raw: str, urls: list[str], citing: str) -> str | None:
        blob = " ".join([*urls, raw])
        blob_low = blob.lower()
        found_ids: set[str] = set()
        for m in _OAI_LEAN_PATH_RE.finditer(blob):
            path_part = (m[1] or m[2] or "").strip()
            for seg in re.split(r"[/.]+", path_part):
                tok = seg.removesuffix(".lean").lower()
                if tok == "schanuel" and ("p-adic" in blob_low or "padic" in blob_low):
                    cand = self.canonical_id("openai-math/The-p-adic-Schanuel-conjecture")
                else:
                    cand = self.canonical_id(_OAI_LEAN_MODULE_MAP.get(tok))
                if cand and cand != citing:
                    found_ids.add(cand)
        return next(iter(found_ids)) if len(found_ids) == 1 else None

    def _resolve_openai_math_hint(
        self, raw: str, cand_title: str, all_urls: list[str], citing: str
    ) -> tuple[str, str, float] | None:
        for tok in re.findall(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b", raw):
            cand_id = f"openai-math/{tok}"
            if cand_id in self.by_id and cand_id != citing:
                return cand_id, "slug", 0.98
        if lean_hit := self._resolve_openai_math_lean(raw, all_urls, citing):
            return lean_hit, "url", 0.96
        if fm := OAI_FAMILY_RE.search(raw):
            fam = fm[1] or fm[2]
            fam_hits = [h for h in self.oai_by_family.get(fam, []) if h != citing]
            if len(fam_hits) == 1:
                return fam_hits[0], "family", 0.95
            if len(fam_hits) > 1:
                expanded = _split_camel(f"{cand_title} {raw} {' '.join(all_urls)}")
                have = set(title_words(expanded))
                scored = []
                for h in fam_hits:
                    ws = set(title_words(self.by_id[h]["title"]))
                    if not ws:
                        continue
                    tot_idf = sum(self.idf.get(w, 1.0) for w in ws)
                    cov = sum(self.idf.get(w, 1.0) for w in (ws & have)) / tot_idf if tot_idf else 0.0
                    scored.append((cov, len(ws & have), h))
                scored.sort(reverse=True)
                if scored and scored[0][0] >= 0.65 and scored[0][1] >= 2 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.20):
                    return scored[0][2], "family", 0.92
        return None

    def resolve_one(self, ref: dict[str, Any]) -> tuple[str | None, str | None, float]:
        citing = ref["citing_id"]
        tid = ref.get("target_id")
        turl = ref.get("target_url")
        parsed = ref.get("parsed") or {}
        raw = self._clean_raw_for_match(ref.get("raw_text") or "")

        # 1. Exact record ID (or merged_into / same_as alias) match
        if (hit := self.canonical_id(tid)) and hit != citing:
            return hit, "id", 1.0
        if raw:
            redetected, _, redetected_doi = canonical_target(raw_text=raw)
            if (hit := self.canonical_id(redetected)) and hit != citing:
                return hit, "id", 1.0
            if redetected_doi and (hit := self.by_doi.get(redetected_doi.lower())) and hit != citing:
                return hit, "doi", 1.0

        # 2. Canonical URL, branch/commit-agnostic GitHub subpath, and bare web host/path match
        all_urls: list[str] = []
        if cu := clean_url(turl):
            all_urls.append(cu)
        for u in extract_urls(raw):
            if u not in all_urls:
                all_urls.append(u)
        for u in all_urls:
            if hit := self._resolve_url(u, citing):
                return hit, "url", 1.0
        for text_chunk in (turl or "", raw):
            if text_chunk and (sm := GH_SUBPATH_RE.search(text_chunk)):
                hit = self.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower()))
                if hit and hit != citing:
                    return hit, "url", 1.0
        if raw and self._bare_url_re:
            if bm := self._bare_url_re.search(raw):
                hit = self.by_bare_url.get(bm[0].lower())
                if hit and hit != citing:
                    return hit, "url", 0.98

        # 3. DOI and unique indexed scientific software package name match
        doi = (parsed.get("doi") or "").lower().strip()
        if doi and (hit := self.by_doi.get(doi)) and hit != citing:
            return hit, "doi", 1.0
        pkg_name = (parsed.get("package_name") or "").strip().lower().replace("_", "-")
        if pkg_name and (hit := self.by_package.get(pkg_name)) and hit != citing:
            return hit, "package", 0.92

        # 4. Exact normalized title match
        raw_folded_low = fold_latex_text(raw).lower()
        raw_years = [int(y) for y in YEAR_RE.findall(raw)]
        latest_raw_year = max(raw_years) if raw_years else None
        cand_title = parsed.get("title") or ""
        if cand_title:
            nt = norm_title(cand_title)
            hits = [
                h for h in self.by_norm_title.get(nt, [])
                if h != citing and self._year_compatible(latest_raw_year, h)
                and not (self.by_id[h]["source"] in ("palomar", "lean") and "palomar" not in raw_folded_low and "lean" not in raw_folded_low)
            ]
            if len(hits) == 1:
                return hits[0], "title_exact", 0.95

        # 5. Repo-root / AI-source high-confidence match (OpenAI Math slug/Lean-module/family/title, Hexagon, Palomar, Cogentic)
        raw_low = raw_folded_low
        if tid == "github/openai__math" or "openai" in raw_low:
            if oai_hit := self._resolve_openai_math_hint(raw, cand_title, all_urls, citing):
                return oai_hit

        # 5b. Bare 2610/2611/2612.NNNNN IDs without prefix: verify with title-word or author-surname overlap
        if not (tid and tid.startswith(("arxiv/", "hexagon/"))):
            for bm in BARE_YYMM_RE.finditer(raw):
                num = bm[1]
                have = set(title_words(f"{cand_title} {raw}"))
                cands = []
                for pref in ("hexagon", "arxiv"):
                    cid = f"{pref}/{num}"
                    if cid in self.by_id and cid != citing:
                        info = self.by_id[cid]
                        overlap = len(set(title_words(info["title"])) & have)
                        author_hit = any(s in raw_low for s in info["surnames"])
                        if overlap >= 2 or (overlap >= 1 and author_hit):
                            cands.append((overlap + (2 if author_hit else 0), cid))
                if len(cands) == 1 or (len(cands) > 1 and cands[0][0] > cands[1][0]):
                    cands.sort(reverse=True)
                    return cands[0][1], "bare_id", 0.95

        allowed_sources: set[str] | None = None
        if tid == "github/openai__math" or "openai" in raw_low:
            allowed_sources = {"openai-math"}
        elif "hexagon" in raw_low:
            allowed_sources = {"hexagon"}
        elif "palomar" in raw_low:
            allowed_sources = {"palomar"}
        elif "cogentic" in raw_low:
            allowed_sources = {"cogentic"}

        if allowed_sources:
            matches = self.title_candidates(f"{cand_title} {raw}", allowed_sources=allowed_sources, raw_year=latest_raw_year, top=2)
            if matches and matches[0][0] >= 0.82 and (len(matches) == 1 or matches[0][0] - matches[1][0] >= 0.12):
                best_score, best_id = matches[0]
                if best_id != citing:
                    return best_id, "title_fuzzy", round(min(0.95, best_score), 3)

        # 6. Plain-text URL-less bibliography fallback: verbatim distinctive title (>=28 chars) + author surname match
        if not cand_title and raw:
            raw_nt = norm_title(raw_folded_low)
            if hit := self._match_raw_title_phrase(raw_folded_low, raw_nt, latest_raw_year, citing):
                return hit, "title_exact", 0.95

        return None, None, 1.0

    def resolve_all(self, ref: dict[str, Any]) -> list[tuple[str, str, float]]:
        """Returns all distinct indexed targets cited by a single reference (primary match first, plus secondary URLs/IDs)."""
        citing = ref["citing_id"]
        raw = self._clean_raw_for_match(ref.get("raw_text") or "")
        turl = ref.get("target_url")
        out: list[tuple[str, str, float]] = []
        seen: set[str] = set()

        def _push(rid: str | None, method: str | None, conf: float) -> None:
            if rid and rid != citing and rid not in seen:
                seen.add(rid)
                out.append((rid, method or "url", conf))

        primary, method, conf = self.resolve_one(ref)
        _push(primary, method, conf)

        urls: list[str] = []
        if cu := clean_url(turl):
            urls.append(cu)
        for u in extract_urls(raw):
            if u not in urls:
                urls.append(u)
        for u in urls:
            _push(self._resolve_url(u, citing), "url", 1.0)
        if raw and self._bare_url_re:
            for bm in self._bare_url_re.finditer(raw):
                _push(self.by_bare_url.get(bm[0].lower()), "url", 0.98)
        if raw:
            for hm in HEX_RE.finditer(raw):
                _push(self.canonical_id(f"hexagon/{strip_ver(hm[1])}"), "id", 1.0)
            for im in IACR_RE.finditer(raw):
                _push(self.canonical_id(f"iacr/{im[1].replace('/', '__')}"), "id", 1.0)
            for am in ARXIV_RE.finditer(raw):
                _push(self.canonical_id(f"arxiv/{strip_ver(am[1])}"), "id", 1.0)
            for pm in PALOMAR_RE.finditer(raw):
                _push(self.canonical_id(f"palomar/{pm[1]}"), "id", 1.0)
            for dm in DOI_RE.finditer(raw):
                d = dm[1].rstrip(".,;)").lower()
                if d.startswith("10.48550/arxiv."):
                    _push(self.canonical_id(f"arxiv/{strip_ver(d.split('arxiv.', 1)[1])}"), "doi", 1.0)
                else:
                    _push(self.by_doi.get(d), "doi", 1.0)
        return out

    def _year_compatible(self, raw_year: int | None, rid: str) -> bool:
        if raw_year is None:
            return True
        pub = self.by_id[rid].get("published")
        if not pub:
            return True
        pub_year = pub.year if hasattr(pub, "year") else int(str(pub)[:4])
        return abs(raw_year - pub_year) <= 1

    def title_candidates(
        self,
        text: str,
        *,
        allowed_sources: set[str] | None = None,
        raw_year: int | None = None,
        top: int = 3,
    ) -> list[tuple[float, str]]:
        have = set(title_words(text))
        if len(have) < 3:
            return []
        text_low = text.lower()
        cand_idxs: Counter[int] = Counter()
        for w in have:
            for idx in self.word_postings.get(w, ()):
                cand_idxs[idx] += 1
        scored: list[tuple[float, str]] = []
        for idx, shared_n in cand_idxs.items():
            if shared_n < 3:
                continue
            rid, src, ws, total = self.non_arxiv_index[idx]
            if allowed_sources and src not in allowed_sources:
                continue
            if not self._year_compatible(raw_year, rid):
                continue
            if src in ("palomar", "lean") and "palomar" not in text_low and "lean" not in text_low and "formaliz" not in text_low:
                if not (self.by_id[rid]["surnames"] and any(s in text_low for s in self.by_id[rid]["surnames"])):
                    continue
            shared = ws & have
            if len(shared) < min(3, len(ws)):
                continue
            score = sum(self.idf[w] for w in shared) / total
            if score >= 0.55:
                scored.append((score, rid))
        scored.sort(key=lambda x: -x[0])
        return scored[:top]

    def same_group(self, citing_id: str, cited_id: str) -> bool:
        a = self.by_id.get(citing_id)
        b = self.by_id.get(cited_id)
        if not a or not b:
            return False
        if a["source"] == "openai-math" and b["source"] == "openai-math":
            return True
        if a["family"] and a["family"] == b["family"] and a["source"] == b["source"]:
            return True
        if a["gh_repo"] and a["gh_repo"] == b["gh_repo"] and a["gh_repo"] not in self.shared_gh_repos:
            return True
        if a["repo_owner"] and a["repo_owner"] == b["repo_owner"] and a["repo_owner"] not in COMMUNITY_GH_ORGS:
            return True
        if a["surnames"] and b["surnames"] and (a["surnames"] & b["surnames"]):
            return True
        if a["full_names"] and b["full_names"] and (a["full_names"] & b["full_names"]):
            return True
        return False


def load_resolver(sources: Iterable[str] | None = None) -> Resolver:
    # Query per source via the `records_source` B-tree index and avoid detoasting wide JSONB / abstract columns on bulk sources.
    rich_sources = frozenset({
        "github", "lean", "app", "doi", "zenodo", "palomar", "openai-math",
        "hexagon", "aixiv-online", "cogentic", "yang-mills-group", "anthropic-science", "anthropic-crypto-notes", "web",
    })
    if sources is not None:
        src_list = list(dict.fromkeys(sources))
    else:
        src_list = [
            row[0]
            for row in store.conn().execute("SELECT DISTINCT source FROM open_index.records").fetchall()
            if row[0]
        ]

    rows: list[tuple[Any, ...]] = []
    for src in src_list:
        for attempt in range(3):
            try:
                c = store.conn()
                if src in rich_sources:
                    batch = c.execute(
                        """
                        SELECT r.id, r.source, r.url, r.title, r.authors, r.family, r.published,
                               coalesce(f.doi, ''), coalesce(f.repo, ''),
                               CASE WHEN r.source IN ('github', 'lean', 'app', 'openai-math', 'web')
                                    THEN left(r.abstract, 240) ELSE '' END,
                               coalesce(f.repo_owner, ''), coalesce(f.pdf, '')
                        FROM open_index.records r
                        -- Keep the source scan on the outside. The resolver uses input order for ties.
                        LEFT JOIN LATERAL (
                            SELECT doi, repo, repo_owner, pdf FROM open_index.record_resources WHERE id = r.id LIMIT 1
                        ) f ON true
                        WHERE r.source = %s
                        """,
                        [src],
                    ).fetchall()
                else:
                    batch = c.execute(
                        """
                        SELECT id, source, url, title, authors, family, published,
                               '', '', '', '', ''
                        FROM open_index.records
                        WHERE source = %s
                        """,
                        [src],
                    ).fetchall()
                rows.extend(batch)
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise

    people_surnames: dict[str, set[str]] = {}
    try:
        for login, name in store.conn().execute("SELECT login, name FROM open_index.people WHERE coalesce(name, '') <> ''").fetchall():
            if ss := surnames(name):
                people_surnames[login.lower()] = ss
    except Exception:
        pass

    aliases: dict[str, str] = {}
    try:
        for old_id, target_id in store.conn().execute(
            "SELECT id, entry->>'merged_into' FROM open_index.entries WHERE entry ? 'merged_into' AND coalesce(entry->>'merged_into', '') <> ''"
        ).fetchall():
            aliases[old_id] = target_id
        for canon_id, same_as in store.conn().execute(
            "SELECT id, record->'same_as' FROM open_index.records WHERE record ? 'same_as'"
        ).fetchall():
            if isinstance(same_as, list):
                for sid in same_as:
                    if isinstance(sid, str) and sid and sid != canon_id:
                        aliases.setdefault(sid, canon_id)
    except Exception:
        pass

    return Resolver(rows, people_surnames=people_surnames, aliases=aliases)
