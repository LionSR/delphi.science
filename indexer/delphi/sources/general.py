"""Core general-purpose source adapters: GitHub, arXiv, Zenodo, HuggingFace, DOI, and Web."""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import tarfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Iterator

import delphi.sources as S
from delphi.sources import (
    NotFound,
    ROOT,
    Source,
    SourceError,
    clean,
    iso_date,
    iso_time,
    markdown_text,
    readme_lead,
    trim,
)


def owner_name(login: str) -> str:
    """A GitHub account's display name (Anthropic for anthropics), or its login when it has none."""
    try:
        return clean(S.get_json(f"https://api.github.com/users/{login}").get("name")) or login
    except (NotFound, SourceError):
        return login


MINOR_WORDS = frozenset({"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "via", "with"})


def repo_title(name: str) -> str:
    """Turns an all-lowercase slug like 'riemann-hypothesis' into 'Riemann Hypothesis'; keeps mixed-case names like 'nanoGPT' as-is."""
    words = re.sub(r"[-_]+", " ", name).strip()
    if words != words.lower():
        return words
    return " ".join(w if i > 0 and w in MINOR_WORDS else w[:1].upper() + w[1:] for i, w in enumerate(words.split()))


def _parse_citation_cff(text: str) -> dict[str, Any]:
    """Parses a CITATION.cff (YAML) file into clean title, authors, summary, doi, license, and keywords."""
    import delphi.manifests as RP
    return RP.parse_citation_cff_metadata(text)


RESERVOIR_TARBALL = "https://codeload.github.com/leanprover/reservoir-index/tar.gz/refs/heads/master"
RESERVOIR_DEV_KEYWORDS = frozenset({
    "devtool", "web", "http", "database", "ffi", "cli", "tui", "gui", "game",
    "editor", "lsp", "parser", "serialization", "json", "xml", "yaml",
})
RESERVOIR_RESEARCH_KEYWORDS = frozenset({
    "math", "mathematics", "physics", "formalization", "formal-verification", "palomar",
    "combinatorics", "additive-combinatorics", "number-theory", "probability", "measure-theory",
    "algebra", "algebraic-geometry", "analysis", "geometry", "topology", "cryptography", "logic",
    "quantum", "verification", "category-theory", "spectral-theory",
})


def _claimed_github_repos() -> set[str]:
    """Lowercased owner/repo slugs already canonically represented by app/* or standalone lean/* records."""
    import delphi.core as CC
    import delphi.db.store as store

    try:
        rows = store.conn().execute(
            """
            SELECT source, url, coalesce(record->>'repo', '')
            FROM open_index.records
            WHERE NOT gone AND source IN ('app', 'lean')
            """
        ).fetchall()
    except (Exception, SystemExit):
        return set()
    claimed: set[str] = set()
    for src, url, repo in rows:
        if src == "lean" and CC.GH_SUBPATH_RE.search(url or ""):
            continue
        if slug := (CC.norm_gh_repo(repo) or CC.norm_gh_repo(url)):
            claimed.add(slug.lower())
    return claimed


def _reservoir_entries(min_stars: int, limit: int, stored: set[str]) -> Iterator[dict[str, Any]]:
    """Harvests Lean 4 research libraries from the official leanprover/reservoir-index tarball (1 HTTP request)."""
    import delphi.core as CC

    raw = S.get(RESERVOIR_TARBALL)
    pkgs: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not (member.isfile() and member.name.endswith("/metadata.json")):
                continue
            f = tf.extractfile(member)
            if not f:
                continue
            try:
                meta = json.loads(f.read().decode("utf-8", "replace"))
            except json.JSONDecodeError:
                continue
            gh = next((s for s in (meta.get("sources") or []) if isinstance(s, dict) and s.get("host") == "github"), None)
            full_name = str((gh or {}).get("fullName") or "").strip()
            if not full_name or "/" not in full_name:
                continue
            kws = [clean(str(k)) for k in (meta.get("keywords") or []) if clean(str(k))]
            desc = trim(meta.get("description"))
            pkg_name = clean(str(meta.get("name") or ""))
            if CC.is_non_research_github_repo(full_name, title=pkg_name, description=desc, topics=kws):
                continue
            kw_low = {k.lower() for k in kws}
            if kw_low and kw_low <= RESERVOIR_DEV_KEYWORDS:
                continue
            stars = int(meta.get("stars") or 0)
            has_research_kw = bool(kw_low & RESERVOIR_RESEARCH_KEYWORDS)
            if stars < min_stars and not (desc and has_research_kw):
                continue
            if not desc and stars < max(5, min_stars):
                continue
            pkgs.append((stars, full_name, meta, gh or {}))

    # Highest-starred libraries first, deduplicated by canonical GitHub owner/repo.
    pkgs.sort(key=lambda x: (-x[0], x[1].lower()))
    stored_low = {s.lower() for s in stored}
    claimed = _claimed_github_repos()
    seen: set[str] = set()
    yielded = 0
    gh_src = GitHub()
    for stars, full_name, meta, gh in pkgs:
        low = full_name.lower()
        if low in seen or low in claimed:
            continue
        seen.add(low)
        key = full_name.replace("/", "__")
        if f"github/{key}".lower() in stored_low:
            continue
        owner, repo_name = full_name.split("/", 1)
        pkg_name = clean(str(meta.get("name") or ""))
        title = pkg_name if pkg_name and pkg_name.lower() != repo_name.lower() and any(c.isupper() for c in pkg_name) else repo_title(repo_name)
        repo_url = str(gh.get("repoUrl") or f"https://github.com/{full_name}").rstrip("/")
        lic = clean(str(meta.get("license") or ""))
        if lic == "NOASSERTION":
            lic = ""
        kws = [clean(str(k)) for k in (meta.get("keywords") or []) if clean(str(k))]
        tags = list(dict.fromkeys(["lean4", *kws]))[:12]
        yield gh_src.entry(
            key,
            url=repo_url,
            repo=repo_url,
            title=title,
            authors=[owner],
            summary=trim(meta.get("description")),
            tags=tags,
            published=iso_date(meta.get("createdAt")),
            updated=iso_date(meta.get("updatedAt")),
            stars=stars,
            formalized=True,
            license=lic,
        )
        yielded += 1
        if yielded >= limit:
            break


def _cited_github_repos(min_cites: int, limit: int, stored: set[str]) -> list[str]:
    """Finds unresolved research GitHub owner/repo slugs cited by >= min_cites distinct indexed works."""
    import delphi.db.citations as DC

    rows = DC.unresolved_cited_github_repos(
        min_cites, limit, exclude_stored=stored, exclude_repos=_claimed_github_repos(),
    )
    return [repo for repo, _, _ in rows]


_FORMALIZATION_YAML_SKIP_REPOS = frozenset({
    "leanpool/lean-pool",
    "mathlib-initiative/formalization.yaml",
    "google-deepmind/formal-conjectures",
    "n1stal/conjecture-lab",
    "ajt60gaibb/openproblemsinnla",
    "facebookresearch/atlas-lean",
    "openai/math",
})


def _formalization_yaml_repos(limit: int, stored: set[str]) -> list[str]:
    """Discovers public GitHub repositories shipping a mathlib-initiative formalization.yaml manifest."""
    claimed = _claimed_github_repos()
    stored_low = {s.lower() for s in stored}
    out: list[str] = []
    seen: set[str] = set()
    q = urllib.parse.quote(
        "filename:formalization.yaml sources: -org:google-deepmind -repo:LeanPool/lean-pool -repo:mathlib-initiative/formalization.yaml"
    )
    max_pages = max(1, min(5, (limit + 99) // 100 + 1))
    for page in range(1, max_pages + 1):
        try:
            data = S.get_json(f"https://api.github.com/search/code?q={q}&per_page=100&page={page}")
        except (NotFound, SourceError):
            break
        items = data.get("items") if isinstance(data, dict) else None
        if not items:
            break
        for it in items:
            repo_obj = it.get("repository") if isinstance(it, dict) else None
            slug = str((repo_obj or {}).get("full_name") or "").strip()
            low = slug.lower()
            if not slug or low in seen or low in claimed or low in _FORMALIZATION_YAML_SKIP_REPOS:
                continue
            if (repo_obj or {}).get("fork") or (repo_obj or {}).get("private"):
                continue
            if f"github/{low.replace('/', '__')}" in stored_low:
                continue
            seen.add(low)
            out.append(slug)
            if len(out) >= limit:
                return out
        if len(items) < 100:
            break
    return out


_NON_REPO_GH_OWNERS = frozenset({
    "topics", "orgs", "users", "settings", "features", "marketplace", "sponsors", "apps",
    "codespaces", "user-attachments", "notifications", "pulls", "issues", "explore", "login", "signup",
})


class GitHub(Source):
    name, label = "github", "GitHub"
    patterns = [r"^(?:https?://)?github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?(?:/.*)?$", r"^(?!10\.\d)([\w.-]+/[\w.-]+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        owner = m.group(1).split("/", 1)[0].lower()
        if owner in _NON_REPO_GH_OWNERS:
            return ""
        return m.group(1).replace("/", "__")

    def fetch(self, key: str) -> dict[str, Any]:
        repo = key.replace("__", "/", 1)
        d = S.get_json(f"https://api.github.com/repos/{repo}")
        if d.get("private"):
            raise NotFound(repo)
        return self.from_api(d)

    def from_api(self, d: dict[str, Any]) -> dict[str, Any]:
        repo = d["full_name"]
        branch = d.get("default_branch") or "main"
        try:
            listing = S.get_json(f"https://api.github.com/repos/{repo}/contents/")
            files = {f["name"] for f in listing} if isinstance(listing, list) else set()
        except (NotFound, SourceError):
            files = set()
        cff: dict[str, Any] = {}
        if "CITATION.cff" in files:
            try:
                cff = _parse_citation_cff(S.get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/CITATION.cff"))
            except (NotFound, SourceError):
                cff = {}
        import delphi.missions as M

        def _fetch_raw(rel_path: str) -> str | None:
            try:
                return S.get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/{rel_path}")
            except (NotFound, SourceError):
                return None

        homepage = str(d.get("homepage") or "").strip()
        manifest_file, mission = M.discover_repo_mission(repo, branch, files, _fetch_raw, homepage=homepage)
        fyaml_txt = _fetch_raw("formalization.yaml") if "formalization.yaml" in files else None
        if not fyaml_txt and "lean" in files:
            fyaml_txt = _fetch_raw("lean/formalization.yaml")
        fyaml_formalizes: list[dict[str, Any]] = []
        fyaml_models: list[str] = []
        if fyaml_txt:
            import delphi.manifests as RP

            fmeta = RP.parse_formalization_yaml_meta(fyaml_txt)
            fyaml_models = list(fmeta.get("models") or [])
            for ref in RP.parse_formalization_yaml_refs(fyaml_txt):
                if ref.get("relation") != "formalizes":
                    continue
                p = ref.get("parsed") or {}
                item: dict[str, Any] = {
                    "title": clean(p.get("title") or ""),
                    "identifier": clean(p.get("id") or p.get("url") or ref.get("target_url") or ""),
                    "relationship": "formalizes",
                }
                if ref.get("target_id"):
                    item["record"] = ref["target_id"]
                fyaml_formalizes.append(item)
            fyaml_formalizes = fyaml_formalizes[:16]
        is_lean = bool(fyaml_txt) or bool(files & {"lakefile.toml", "lakefile.lean"}) or (d.get("language") or "").lower() == "lean"
        has_fyaml = bool(fyaml_txt) or ("formalization.yaml" in files)
        spdx = ((d.get("license") or {}).get("spdx_id") or "").strip()
        if spdx == "NOASSERTION":
            spdx = ""
        topics = list(dict.fromkeys([*(d.get("topics") or []), *(cff.get("keywords") or [])]))[:12]
        summary = trim(d.get("description")) or cff.get("summary") or ""
        readme_txt = ""
        if "README.md" in files and (not summary or (is_lean and not has_fyaml)):
            try:
                readme_txt = S.get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/README.md")
                if not summary:
                    _, para = readme_lead(readme_txt)
                    summary = trim(markdown_text(para))
            except (NotFound, SourceError):
                pass
        if is_lean and not has_fyaml and readme_txt:
            import delphi.manifests as RP

            for ref in RP.extract_readme_formalizes(readme_txt, is_lean_repo=True):
                fyaml_formalizes.append({
                    "title": "",
                    "identifier": ref["target_url"] or ref["raw_text"],
                    "record": ref["target_id"],
                    "relationship": "formalizes",
                })
        parent = (d.get("parent") or {}).get("full_name") or (d.get("template_repository") or {}).get("full_name") or ""
        owner_login = ((d.get("owner") or {}).get("login") or "").strip()
        import delphi.code_languages as CL

        gh_langs: list[str] = []
        try:
            lang_bytes = S.get_json(f"https://api.github.com/repos/{repo}/languages", max_age=3600)
            if isinstance(lang_bytes, dict):
                gh_langs = CL.normalize_linguist_languages(lang_bytes)
        except (NotFound, SourceError):
            pass
        if not gh_langs and d.get("language"):
            gh_langs = CL.normalize_linguist_languages({str(d["language"]): 1})
        topic_langs, gh_tools = CL.extract_github_topics_stack(topics)
        gh_langs = CL.normalize_languages([*gh_langs, *topic_langs], preserve_order=True)
        if is_lean and "lean" not in gh_langs:
            gh_langs = CL.normalize_languages(["lean", *gh_langs], preserve_order=True)
        return self.entry(
            repo.replace("/", "__"),
            url=d["html_url"],
            repo=d["html_url"],
            title=cff.get("title") or repo_title(d["name"]),
            authors=cff.get("authors") or ([owner_name(owner_login)] if owner_login else []),
            summary=summary,
            tags=topics,
            published=iso_date(d.get("created_at")),
            updated=iso_date(d.get("pushed_at")),
            stars=d.get("stargazers_count", 0),
            agent_ready=bool(files & {"AGENTS.md", "CLAUDE.md"}) or bool(manifest_file),
            citation_cff="CITATION.cff" in files,
            formalized=is_lean,
            **({"languages": gh_langs} if gh_langs else {}),
            **({"code_tools": gh_tools} if gh_tools else {}),
            **({"languages_by": "github"} if (gh_langs or gh_tools) else {}),
            **({"formalizes": fyaml_formalizes} if fyaml_formalizes else {}),
            **({"ai_models": fyaml_models} if fyaml_models else {}),
            doi=cff.get("doi") or "",
            license=cff.get("license") or spdx,
            fork_of=parent,
            repo_owner=owner_login.lower(),
            reproduction_manifest=manifest_file,
            mission=mission or None,
        )

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        q_raw = (query or "").strip()
        # Mode 1: Official Lean 4 Reservoir index tarball ("reservoir" or "reservoir:min_stars=3")
        if q_raw == "reservoir" or q_raw.startswith("reservoir:"):
            min_stars = 3
            if m := re.search(r"min_stars=(\d+)", q_raw):
                min_stars = int(m[1])
            yield from _reservoir_entries(min_stars=min_stars, limit=limit, stored=self.stored)
            return
        # Mode 2: Citation-driven discovery from open_index.record_references ("cited:3")
        if m := re.fullmatch(r"cited:(\d+)", q_raw):
            import delphi.core as CC

            repos = _cited_github_repos(min_cites=int(m[1]), limit=limit, stored=self.stored)
            for repo in repos:
                try:
                    d = S.get_json(f"https://api.github.com/repos/{repo}")
                    if d.get("private") or d.get("fork"):
                        continue
                    entry = self.from_api(d)
                    if CC.is_non_research_github_repo(
                        d.get("full_name") or repo,
                        title=str(entry.get("title") or ""),
                        description=str(entry.get("summary") or d.get("description") or ""),
                        topics=entry.get("tags") or d.get("topics") or (),
                        has_citation_cff=bool(entry.get("citation_cff")),
                    ):
                        continue
                    yield entry
                except (NotFound, SourceError):
                    continue
            return
        # Mode 2b: Public GitHub repositories shipping mathlib-initiative formalization.yaml
        if q_raw == "formalization_yaml" or q_raw.startswith("formalization_yaml:"):
            import delphi.core as CC

            min_stars = 1
            if m := re.search(r"min_stars=(\d+)", q_raw):
                min_stars = int(m[1])
            repos = _formalization_yaml_repos(limit=limit * 2, stored=self.stored)
            yielded = 0
            for repo in repos:
                try:
                    d = S.get_json(f"https://api.github.com/repos/{repo}")
                    if d.get("private") or d.get("fork") or int(d.get("stargazers_count") or 0) < min_stars:
                        continue
                    entry = self.from_api(d)
                    if not entry.get("formalized"):
                        continue
                    if CC.is_non_research_github_repo(
                        d.get("full_name") or repo,
                        title=str(entry.get("title") or ""),
                        description=str(entry.get("summary") or d.get("description") or ""),
                        topics=entry.get("tags") or d.get("topics") or (),
                        has_citation_cff=bool(entry.get("citation_cff")),
                    ):
                        continue
                    yield entry
                    yielded += 1
                    if yielded >= limit:
                        return
                except (NotFound, SourceError):
                    continue
            return
        # Mode 3: Explicit space-separated owner/repo list
        tokens = q_raw.split()
        if tokens and all(re.fullmatch(r"[\w.-]+/[\w.-]+", tok) for tok in tokens):
            for tok in tokens[:limit]:
                key = tok.replace("/", "__")
                if f"github/{key}" in self.stored:
                    continue
                try:
                    yield self.fetch(key)
                except (NotFound, SourceError):
                    continue
            return
        # Mode 4: GitHub repository search query
        import delphi.core as CC

        claimed = _claimed_github_repos()
        stored_low = {s.lower() for s in self.stored}
        q = urllib.parse.quote(q_raw)
        items = S.get_json(f"https://api.github.com/search/repositories?q={q}&sort=updated&per_page={min(limit, 100)}").get("items", [])
        for d in items[:limit]:
            full_name = str(d.get("full_name") or "")
            low = full_name.lower()
            if not full_name or d.get("fork") or d.get("private") or low in claimed:
                continue
            if f"github/{low.replace('/', '__')}" in stored_low:
                continue
            entry = self.from_api(d)
            if CC.is_non_research_github_repo(
                full_name,
                title=str(entry.get("title") or ""),
                description=str(entry.get("summary") or d.get("description") or ""),
                topics=entry.get("tags") or d.get("topics") or (),
                has_citation_cff=bool(entry.get("citation_cff")),
            ):
                continue
            yield entry


class ArXiv(Source):
    name, label = "arxiv", "arXiv"
    patterns = [r"^(?:https?://)?(?:www\.)?arxiv\.org/(?:abs|pdf|html)/([\w./-]+?)(?:v\d+)?(?:\.pdf)?/?$", r"^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$"]
    NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    PAGE = 1000

    def _feed(self, params: str, cache: bool = True) -> tuple[int, list[ET.Element]]:
        """The total hits and this page's entries. The API reports its own failures as an entry."""
        url = f"https://export.arxiv.org/api/query?{params}"
        raw = S.get(url, cache=cache)
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            S.invalidate_cache(url)
            raise SourceError(f"arXiv did not return XML for {params}") from None
        entries = root.findall("a:entry", self.NS)
        if any("/api/errors" in e.findtext("a:id", "", self.NS) for e in entries):
            S.invalidate_cache(url)
            raise SourceError(f"arXiv API error for {params}")
        total = int(root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults", "0"))
        return total, [e for e in entries if e.find("a:title", self.NS) is not None]

    def _entry(self, e: ET.Element) -> dict[str, Any]:
        t = lambda p: (e.findtext(p, "", self.NS) or "").strip()  # noqa: E731
        key = re.sub(r"v\d+$", "", t("a:id").rsplit("/abs/", 1)[-1])
        cat = e.find("x:primary_category", self.NS)
        return self.entry(
            key,
            url=f"https://arxiv.org/abs/{key}",
            title=clean(t("a:title")),
            authors=[clean(a.findtext("a:name", "", self.NS)) for a in e.findall("a:author", self.NS)],
            summary=trim(t("a:summary")),
            domain=cat.get("term", "") if cat is not None else "",
            tags=[c.get("term", "") for c in e.findall("a:category", self.NS)],
            published=iso_date(t("a:published")),
            published_at=iso_time(t("a:published")),
            updated=iso_date(t("a:updated")),
            doi=clean(t("x:doi")),
            journal_ref=clean(t("x:journal_ref")),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        total, found = self._feed(f"id_list={urllib.parse.quote(key)}")
        if not found:
            if total:  # it knows the paper, but sent an empty page
                raise SourceError(f"arXiv sent no entry for {key}")
            raise NotFound(f"arXiv:{key}")
        return self._entry(found[0])

    def fetch_many(self, keys: list[str], batch: int = 25, *, cache: bool = True) -> dict[str, dict[str, Any]]:
        """Batch-fetches arXiv entries via comma-separated id_list (much faster than sequential fetch)."""
        out: dict[str, dict[str, Any]] = {}
        clean_keys = list(dict.fromkeys(re.sub(r"v\d+$", "", k.strip()) for k in keys if k.strip()))
        for i in range(0, len(clean_keys), batch):
            chunk = clean_keys[i : i + batch]
            _, found = self._feed(f"id_list={urllib.parse.quote(','.join(chunk))}&max_results={len(chunk)}", cache=cache)
            for elem in found:
                try:
                    item = self._entry(elem)
                    out[item["key"]] = item
                except SourceError:
                    continue
        return out

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        q = urllib.parse.quote(query or "")
        start, total = 0, limit
        while start < min(limit, total):
            params = f"search_query={q}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={min(self.PAGE, limit - start)}"
            why = "an empty page"
            for wait in (10, 30, 90, 0):  # the API sometimes answers with an error or an empty page: retry uncached
                try:
                    total, page = self._feed(params, cache=wait == 10)
                except SourceError as err:
                    page, why = [], str(err)
                if page or start >= total:
                    break
                time.sleep(wait)
            if not page:
                if start >= total:
                    return
                raise SourceError(f"arXiv returned nothing at {start} of {total} for {query!r}: {why}")
            yield from map(self._entry, page)
            start += len(page)


class IacrEprint(Source):
    """IACR Cryptology ePrint Archive via its official OAI-PMH endpoint."""

    name, label = "iacr", "IACR ePrint"
    OAI = "https://eprint.iacr.org/oai"
    patterns = [
        r"^(?:https?://)?(?:www\.)?eprint\.iacr\.org/(\d{4}/\d+)(?:\.pdf)?/?$",
        r"^(?:iacr|eprint):(\d{4}/\d+)$",
    ]
    NS = {
        "oai": "http://www.openarchives.org/OAI/2.0/",
        "dc": "http://purl.org/dc/elements/1.1/",
    }

    def key_of(self, m: re.Match[str]) -> str:
        return m.group(1).replace("/", "__")

    def _oai(self, params: str, *, cache: bool = True) -> ET.Element:
        url = f"{self.OAI}?{params}"
        raw = S.get(url, cache=cache)
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            S.invalidate_cache(url)
            raise SourceError(f"IACR OAI-PMH did not return XML for {params}") from None
        return root

    def _entry_from_record(self, rec: ET.Element) -> dict[str, Any] | None:
        header = rec.find("oai:header", self.NS)
        if header is None or header.get("status") == "deleted":
            return None
        ident = (header.findtext("oai:identifier", "", self.NS) or "").strip()
        m = re.search(r":(\d{4}/\d+)$", ident)
        if not m:
            return None
        ep = m.group(1)
        key = ep.replace("/", "__")
        dc_el = rec.find(".//{http://www.openarchives.org/OAI/2.0/oai_dc/}dc")
        if dc_el is None:
            return None
        texts = lambda tag: [clean(el.text) for el in dc_el.findall(tag, self.NS) if clean(el.text)]  # noqa: E731
        raw_dates = sorted(d.strip() for d in (el.text or "" for el in dc_el.findall("dc:date", self.NS)) if d.strip())
        earliest = raw_dates[0] if raw_dates else ""
        latest = raw_dates[-1] if raw_dates else ""
        title = " ".join(texts("dc:title"))
        if not title:
            return None
        return self.entry(
            key,
            url=f"https://eprint.iacr.org/{ep}",
            pdf=f"https://eprint.iacr.org/{ep}.pdf",
            title=title,
            authors=texts("dc:creator"),
            summary=trim(" ".join(texts("dc:description"))),
            domain="cs.CR",
            tags=list(dict.fromkeys(texts("dc:subject")))[:12],
            published=iso_date(earliest),
            published_at=iso_time(earliest),
            updated=iso_date(latest),
            license=(texts("dc:rights") or [""])[0],
        )

    def fetch(self, key: str) -> dict[str, Any]:
        ep = key.replace("__", "/", 1)
        root = self._oai(
            f"verb=GetRecord&metadataPrefix=oai_dc&identifier={urllib.parse.quote(f'oai:eprint.iacr.org:{ep}', safe='/:')}"
        )
        err = root.find("oai:error", self.NS)
        if err is not None:
            code = err.get("code", "")
            if code == "idDoesNotExist":
                raise NotFound(f"iacr/{key}")
            raise SourceError(f"IACR OAI-PMH error ({code}) for {ep}: {(err.text or '').strip()}")
        rec = root.find(".//oai:GetRecord/oai:record", self.NS)
        if rec is None:
            raise NotFound(f"iacr/{key}")
        entry = self._entry_from_record(rec)
        if entry is None:
            raise NotFound(f"iacr/{key}")
        return entry

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        q_raw = (query or "").strip()
        from_m = re.search(r"\bfrom=(\d{4}-\d{2}-\d{2})\b", q_raw)
        until_m = re.search(r"\buntil=(\d{4}-\d{2}-\d{2})\b", q_raw)
        since_m = re.search(r"\bsince=(\d{4}-\d{2}-\d{2})\b", q_raw)
        from_date = from_m.group(1) if from_m else ""
        until_date = until_m.group(1) if until_m else ""
        since_date = since_m.group(1) if since_m else ""
        since_year = int(since_date[:4]) if since_date else 0

        params_dict: dict[str, str] = {"verb": "ListRecords", "metadataPrefix": "oai_dc"}
        if from_date:
            params_dict["from"] = from_date
        if until_date:
            params_dict["until"] = until_date
        params = urllib.parse.urlencode(params_dict)

        seen: set[str] = set()
        yielded = 0
        while yielded < limit:
            root = self._oai(params, cache=not from_date and not until_date)
            err = root.find("oai:error", self.NS)
            if err is not None:
                code = err.get("code", "")
                if code == "noRecordsMatch":
                    return
                raise SourceError(f"IACR OAI-PMH error ({code}) for {params}: {(err.text or '').strip()}")
            for rec in root.findall(".//oai:ListRecords/oai:record", self.NS):
                entry = self._entry_from_record(rec)
                if entry is None:
                    continue
                key = entry["key"]
                if key in seen:
                    continue
                seen.add(key)
                if since_date:
                    pub = entry.get("published") or ""
                    ep_year = int(key.split("__", 1)[0])
                    if (pub and pub < since_date) or (not pub and ep_year < since_year):
                        continue
                yield entry
                yielded += 1
                if yielded >= limit:
                    return
            token_el = root.find(".//oai:ListRecords/oai:resumptionToken", self.NS)
            token = (token_el.text or "").strip() if token_el is not None else ""
            if not token:
                return
            params = urllib.parse.urlencode({"verb": "ListRecords", "resumptionToken": token})


class Zenodo(Source):
    name, label = "zenodo", "Zenodo"
    patterns = [r"^(?:https?://)?zenodo\.org/(?:records?|doi/10\.5281/zenodo\.)/?(\d+)", r"^(?:https?://doi\.org/)?10\.5281/zenodo\.(\d+)$"]

    def _entry(self, d: dict[str, Any], *, key: str | None = None) -> dict[str, Any]:
        m = d.get("metadata", {})
        # Zenodo answers an older version id with the latest concept record. A fetch
        # by the id a citation already uses keeps that id, so the record matches the edge.
        returned = str(d["id"])
        rid = key or returned
        pinned = key is not None and key != returned
        raw_tags = m.get("keywords") or []
        if not isinstance(raw_tags, list):
            raw_tags = [raw_tags] if isinstance(raw_tags, str) else []
        return self.entry(
            rid,
            url=f"https://zenodo.org/records/{rid}" if pinned else (d.get("links", {}).get("self_html") or f"https://zenodo.org/records/{returned}"),
            title=clean(m.get("title")),
            authors=[clean(c.get("name")) for c in m.get("creators", [])],
            summary=trim(m.get("description")),
            tags=[t for t in raw_tags if isinstance(t, str)],
            domain=(m.get("resource_type") or {}).get("type", ""),
            published=iso_date(m.get("publication_date")),
            doi=f"10.5281/zenodo.{rid}" if pinned else d.get("doi", ""),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        return self._entry(S.get_json(f"https://zenodo.org/api/records/{key}"), key=key)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        import delphi.core as CC

        yielded, page = 0, 1
        seen: set[str] = set()
        while yielded < limit:
            params = urllib.parse.urlencode({"q": query or "", "sort": "mostrecent", "size": 25, "page": page})
            hits = S.get_json(f"https://zenodo.org/api/records?{params}").get("hits", {}).get("hits", [])
            if not hits:
                return
            for d in hits:
                key = str(d["id"])
                if key in seen:
                    continue
                seen.add(key)
                m = d.get("metadata") or {}
                title = clean(m.get("title"))
                authors = [clean(c.get("name")) for c in (m.get("creators") or []) if isinstance(c, dict)]
                desc = trim(m.get("description"))
                lang = str(m.get("language") or "")
                pub = iso_date(m.get("publication_date"))
                if CC.is_suspicious_zenodo_record(title, authors=authors, summary=desc, language=lang, published=pub):
                    continue
                yield self._entry(d)
                yielded += 1
                if yielded >= limit:
                    return
            if len(hits) < 25:
                return
            page += 1


class HuggingFace(Source):
    name, label = "huggingface", "Hugging Face"
    patterns = [r"^(?:https?://)?huggingface\.co/((?:datasets/|spaces/)?[\w.-]+/[\w.-]+)/?$"]

    def key_of(self, m: re.Match[str]) -> str:
        path = m.group(1)
        kind = path.split("/")[0] if path.startswith(("datasets/", "spaces/")) else "models"
        return f"{kind}__{path.removeprefix(kind + '/').replace('/', '__')}"

    def fetch(self, key: str) -> dict[str, Any]:
        kind, rest = key.split("__", 1)
        repo = rest.replace("__", "/", 1)
        d = S.get_json(f"https://huggingface.co/api/{kind}/{repo}")
        page = "" if kind == "models" else f"{kind}/"
        card = d.get("cardData") or {}
        return self.entry(
            key,
            url=f"https://huggingface.co/{page}{repo}",
            title=repo_title(repo.split("/")[-1]),
            authors=[d.get("author") or repo.split("/")[0]],
            summary=trim(card.get("description") or (d.get("description") if isinstance(d.get("description"), str) else "")),
            tags=[t for t in d.get("tags", []) if ":" not in t][:12],
            domain=kind.rstrip("s"),
            published=iso_date(d.get("createdAt")),
            updated=iso_date(d.get("lastModified")),
        )




class Doi(Source):
    """Any DOI, resolved through doi.org content negotiation (Crossref, DataCite, …)."""

    name, label = "doi", "DOI"
    patterns = [r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        return m.group(1).replace("/", "__")

    def fetch(self, key: str) -> dict[str, Any]:
        doi = key.replace("__", "/")
        d = S.get_json(f"https://doi.org/{urllib.parse.quote(doi, safe='/')}", accept="application/vnd.citationstyles.csl+json")
        parts = ((d.get("issued") or {}).get("date-parts") or [[]])[0]
        return self.entry(
            key,
            url=f"https://doi.org/{doi}",
            title=clean(d.get("title") if isinstance(d.get("title"), str) else (d.get("title") or [""])[0]),
            authors=[clean(f"{a.get('given', '')} {a.get('family', '')}") or clean(a.get("literal")) for a in d.get("author", [])],
            summary=trim(d.get("abstract")),
            domain=d.get("type", ""),
            published="-".join(f"{p:02d}" for p in parts) if len(parts) == 3 else "",
            doi=doi,
        )


def web_key(url: str) -> str:
    """Readable, deterministic key for a web URL: '<host>__<path-slug>' (matching source-fetch.ts webKey)."""
    u = urllib.parse.urlsplit(url.strip())
    host = (u.hostname or "").lower().removeprefix("www.")
    raw = re.sub(r"\.(?:html?|pdf)$", "", u.path.rstrip("/"), flags=re.I)
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    normalized = f"{u.scheme.lower()}://{u.netloc.lower()}{u.path or '/'}{('?' + u.query) if u.query else ''}"
    h = hashlib.sha1(normalized.encode()).hexdigest()[:6]
    if not slug:
        return f"{host}__{h}"
    if u.query or len(slug) > 64:
        return f"{host}__{slug[:57].rstrip('-')}-{h}"
    return f"{host}__{slug}"


class Web(Source):
    """Anything else: the page's own citation_* or Open Graph tags."""

    name, label = "web", "Web"
    patterns = [r"^(https?://\S+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        return web_key(m.group(1))

    def fetch_url(self, url: str) -> dict[str, Any]:
        try:
            result = subprocess.run(["node", "--experimental-strip-types", "site/scripts/read-web.ts"],
                                    cwd=ROOT, input=json.dumps({"url": url}), text=True, capture_output=True, timeout=12)
            if result.returncode or len(result.stdout) > 16_384:
                raise SourceError("bounded webpage retrieval could not complete")
            data = json.loads(result.stdout)
            if isinstance(data, dict) and data.get("error") == "not_found":
                raise NotFound("public webpage not found")
            if not isinstance(data, dict) or data.get("source") != "web" or not data.get("title"):
                raise SourceError("public HTML metadata is unavailable or unsupported")
            return data
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise SourceError("bounded webpage retrieval requires Node.js") from error

    def refetch(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {**self.fetch_url(entry["url"]), "key": entry["key"]}


