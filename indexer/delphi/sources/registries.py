"""AI research, formalization registry, and preprint platform adapters."""

from __future__ import annotations

import datetime as dt
import functools
import itertools
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterator

import delphi.sources.base as SB
from delphi.sources.base import (
    BLOCKED_VENUE_META_RE,
    MetaParser,
    NotFound,
    Source,
    SourceError,
    blocked,
    clean,
    iso_date,
    iso_time,
    markdown_text,
    readme_lead,
    trim,
)
from delphi.sources.general import owner_name


class OpenAIMath(Source):
    """github.com/openai/math: manuscripts by an OpenAI model, grouped into result families.

    Read from four files: CONTENTS.md (manuscripts and abstracts by family), overview.tex (each family's
    discipline), lean/formalization.yaml (formalized papers), and history.md (withdrawals). The key drops
    the folder's date, so a revised edition replaces the earlier one.
    """

    name, label, origin = "openai-math", "OpenAI Math", "ai-generated"
    REPO, RAW = "openai/math", "https://raw.githubusercontent.com/openai/math/main"
    # Any branch or commit of the repository, and the community's mirror with its reactions to each paper.
    # A family in parts keeps each part in a folder with its Roman numeral: preprints/<folder>/VII.A.
    patterns = [r"^(?:https?://)?(?:github\.com/openai/math/(?:blob|tree)|raw\.githubusercontent\.com/openai/math)/[^/]+/preprints/"
                r"([^/]+)(?:/(?P<part>[IVXLC]+(?:\.[A-Z])?)(?=/|$))?(?:/.*)?$",
                r"^(?:https?://)?mathcommunity\.github\.io/oai-math-revised/papers/([^/]+?)(?:/.*)?$"]
    MONTHS = "January February March April May June July August September October November December".split()
    DATED = re.compile(rf"-({'|'.join(MONTHS)})-(\d{{1,2}})-(\d{{4}})$")

    def key_of(self, m: re.Match[str]) -> str:
        part = m.groupdict().get("part")
        return self.DATED.sub("", m.group(1)) + (f"__{part}" if part else "")

    def _date(self, folder: str) -> str:
        m = self.DATED.search(folder)
        return f"{m[3]}-{self.MONTHS.index(m[1]) + 1:02d}-{int(m[2]):02d}" if m else ""

    @staticmethod
    def _norm(title: str) -> str:
        return re.sub(r"[^a-z0-9]", "", title.lower())

    @functools.cached_property
    def catalogue(self) -> dict[str, dict[str, Any]]:
        contents = SB.get_text(f"{self.RAW}/CONTENTS.md", max_age=3600)
        overview = SB.get_text(f"{self.RAW}/overview.tex", max_age=3600)
        lean = SB.get_text(f"{self.RAW}/lean/formalization.yaml", max_age=3600)
        history = SB.get_text(f"{self.RAW}/history.md", max_age=3600)

        discipline, current = {}, ""
        for m in re.finditer(r"\\cataloguesection\{([^}]*)\}\{\d+\}|\\resultentry\{(\d{3})\}", overview):
            if m[1]:
                current = m[1]
            elif current:
                discipline[m[2]] = current
        formalized = set(re.findall(r"id: \.\./preprints/(\S+)/", lean))  # <folder>, or <folder>/<part>

        records: dict[str, dict[str, Any]] = {}
        family = family_title = ""
        for block in re.split(r"</td>\s*</tr></tbody>", contents):
            fam = re.search(r"\*\*(\d{3})\.\s+(.+?)\.\*\*", block)
            if fam:
                family, family_title = fam[1], clean(fam[2])
                continue
            # Folder names can contain parentheses ("CAT(0)"), so a link ends at ".pdf)".
            # Multi-part families (e.g. family 389) nest parts under preprints/<folder>/<part>/<file>.pdf.
            ms = re.search(r"&emsp;\[(.+?)\]\(preprints/([^/]+)/(?:([^/]+)/)?([^/]+?)\.pdf\)\s*(.*)", block, re.S)
            if not ms or not family:
                continue
            folder, part, file = ms[2], ms[3] or "", ms[4]
            sub = f"{folder}/{part}" if part else folder
            key = f"{self.DATED.sub('', folder)}__{part}" if part else self.DATED.sub("", folder)
            if key in records:  # two editions both listed, or two papers in one folder: keep both
                key = sub.replace("/", "__") if file == "paper" else f"{sub.replace('/', '__')}__{file}"
            records[key] = self.entry(
                key,
                url=f"https://github.com/{self.REPO}/tree/main/preprints/{sub}",
                pdf=f"https://github.com/{self.REPO}/blob/main/preprints/{sub}/{file}.pdf",
                title=clean(ms[1]),
                authors=["OpenAI"],
                summary=trim(ms[5]),
                domain=discipline.get(family, ""),
                published=self._date(folder),
                family=family,
                family_title=family_title,
                formalized=sub in formalized,
            )
        listed = contents.count("&emsp;[")
        if len(records) != listed:
            raise SourceError(f"{self.RAW}/CONTENTS.md lists {listed} manuscripts but {len(records)} were parsed")
        if len(records) < 100:
            raise SourceError(f"{self.RAW}/CONTENTS.md: only {len(records)} manuscripts parsed; the layout may have changed")

        # Withdrawn manuscripts are gone from CONTENTS.md; history.md names them, and their folders remain.
        withdrawn = re.findall(r"^- (.+)$", history.split("**Withdrawals**", 1)[-1].split("**Fixes**", 1)[0], re.M)
        if withdrawn:
            folders = [f["name"] for f in SB.get_json(f"https://api.github.com/repos/{self.REPO}/contents/preprints", max_age=3600)]
            for title in withdrawn:
                hits = sorted(f for f in folders if self._norm(self.DATED.sub("", f)) == self._norm(title))
                if hits:
                    records.setdefault(self.DATED.sub("", hits[-1]), self._withdrawn(hits[-1], title))
        return records

    def _withdrawn(self, folder: str, title: str) -> dict[str, Any]:
        """A withdrawn manuscript, from the withdrawal notice in its folder's README."""
        notice = SB.get_text(f"{self.RAW}/preprints/{folder}/README.md", max_age=3600)
        body = notice.split("## Archived manuscript", 1)[0]
        body = re.sub(r"^#.*$|^OpenAI\s*$|\*\*Withdrawn on [^*]+\*\*", "", body, flags=re.M)
        on = re.search(r"Withdrawn on ([A-Z][a-z]+ \d{1,2}, \d{4})", notice)
        archived = re.search(r"\[Pre-withdrawal PDF\]\((https://[^)]+)\)", notice)
        return self.entry(
            self.DATED.sub("", folder), url=f"https://github.com/{self.REPO}/tree/main/preprints/{folder}", title=clean(title),
            authors=["OpenAI"], published=self._date(folder), withdrawn=True,
            withdrawn_on=dt.datetime.strptime(on[1], "%B %d, %Y").date().isoformat() if on else "",
            pdf=archived[1] if archived else "",
            summary=trim("Withdrawal notice: " + re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        rec = self.catalogue.get(key)
        if not rec:
            raise NotFound(f"openai/math: {key}")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self.catalogue.values())[:limit]


class Palomar(Source):
    """palomar-registry.org: Lean 4 formalizations checked at a pinned commit (CC0 JSON API).

    The full record (one more request) adds provenance: the papers a result formalizes or adapts.
    """

    name, label = "palomar", "Palomar"
    DATA = "https://data.palomar-registry.org"
    patterns = [r"^(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})$", r"^(?:https?://)?data\.palomar-registry\.org/(?:entries|versions)/(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})"]

    def _entry(self, e: dict[str, Any], full: dict[str, Any] | None) -> dict[str, Any]:
        src = e.get("source") or {}
        repo, commit, path = (src.get(k) or "" for k in ("repository", "commit", "project_path"))
        url = f"https://github.com/{repo}/tree/{commit}/{path}".rstrip("/") if repo else f"{self.DATA}/{e['path']}"
        cls = e.get("classification") or {}
        prov = (full or {}).get("provenance") or {}
        sources = [{k: clean(m.get(k)) for k in ("title", "identifier", "relationship")}
                   for m in prov.get("mathematical_sources", []) if m.get("relationship") in ("formalizes", "adapts")][:5]
        review = (full or {}).get("review") or {}
        return self.entry(
            e["id"],
            url=url,
            json=f"{self.DATA}/{e['path']}" if e.get("path") else "",
            title=clean(e.get("title")),
            authors=[clean(a.get("name")) for a in e.get("authors", [])],
            summary=trim(e.get("abstract")),
            domain=(cls.get("arxiv") or [""])[0],
            tags=[*(cls.get("arxiv") or []), *(f"msc:{m}" for m in cls.get("msc2020") or [])],
            published=iso_date(e.get("published_at") or (full or {}).get("first_registered_on")),
            formalized=True,
            verified=e.get("status") == "registered",  # Palomar lists a result once Lean kernels checked it at the pinned commit
            trust=(e.get("trust") or {}).get("level", ""),
            formalizes=sources,
            reviewer_models=review.get("reviewer_models", []),
            repo=f"https://github.com/{repo}" if repo else "",
            commit=commit,
        )

    def _full(self, e: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return SB.get_json(f"{self.DATA}/{e['path']}") if e.get("path") else None
        except (NotFound, SourceError):
            return None

    def fetch(self, key: str) -> dict[str, Any]:
        found = SB.get_json(f"{self.DATA}/api/v1/results?id={key}").get("entries", [])
        if not found:
            raise NotFound(f"Palomar {key}")
        return self._entry(found[0], self._full(found[0]))

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Newest first, each result not yet indexed. A cursor belongs to one revision of the registry: when a result
        is registered during the read, the next page answers HTTP 409 and the read starts again."""
        cursor, restarts = None, 0
        seen: set[str] = set()
        while True:
            qs = "order=registered" + (f"&q={urllib.parse.quote(query)}" if query else "") + (f"&cursor={cursor}" if cursor else "")
            try:
                page = SB.get_json(f"{self.DATA}/api/v1/results?{qs}", max_age=0 if restarts else 3600)
            except SourceError as err:
                if "HTTP 409" not in str(err) or restarts == 5:
                    raise
                cursor, restarts = None, restarts + 1
                continue
            for e in page.get("entries", []):
                if e["id"] in seen or f"{self.name}/{e['id']}" in self.stored:
                    continue
                seen.add(e["id"])
                yield self._entry(e, self._full(e))
            cursor = page.get("next")
            if not cursor:
                return


AI_NAMES = re.compile(r"\b(Claude|Anthropic|OpenAI|GPT[-\w.]*|Gemini|AlphaProof|AlphaEvolve|Aristotle|Codex|Grok|DeepSeek|Kimi|Qwen)\b", re.I)


class Formalization(Source):
    """Any GitHub project with a formalization.yaml (mathlib-initiative v0.4), e.g. anthropics/formal-math.

    The query names repositories ("owner/repo owner/repo"); the root and each top-level folder are checked.
    AI involvement comes from the file: automation.methods[].models, or AI authors.
    """

    name, label = "lean", "Lean project"
    # Only links to the file itself; other GitHub links are GitHub records.
    patterns = [r"^(?:https?://)?github\.com/([\w.-]+/[\w.-]+)/blob/[^/]+/(?:([\w./-]+?)/)?formalization\.yaml$"]

    def key_of(self, m: re.Match[str]) -> str:
        return m[1].replace("/", "__") + (f"__{m[2].replace('/', '__')}" if m[2] else "")

    def _read(self, repo: str, folder: str) -> dict[str, Any] | None:
        import yaml  # optional dependency, needed only here

        info = SB.get_json(f"https://api.github.com/repos/{repo}")
        branch = info.get("default_branch", "main")
        raw = f"https://raw.githubusercontent.com/{repo}/{branch}/" + (f"{folder}/" if folder else "")
        readme = ""
        try:
            doc = yaml.safe_load(SB.get_text(raw + "formalization.yaml")) or {}
        except NotFound:
            doc = None
        if doc is None:  # no catalogue file: the folder's README heading and first paragraph
            try:
                readme = SB.get_text(raw + "README.md")
            except NotFound:
                return None
            head, para = readme_lead(readme)
            doc = {"project": {"name": head or folder, "description": para}}
        proj = doc.get("project") or {}
        models = sorted({str(m) for meth in (doc.get("automation") or {}).get("methods", []) or [] for m in meth.get("models", []) or []})
        authors = [str(a) for a in proj.get("authors", []) or []]
        ai = models or [a for a in authors if AI_NAMES.search(a)]
        import delphi.core as CC
        import delphi.manifests as RP

        papers: list[dict[str, Any]] = []
        role = clean(str((doc.get("repository") or {}).get("role") or "")).lower()
        if role not in RP.STATEMENT_ONLY_ROLES:
            for x in doc.get("sources", []) or []:
                if not isinstance(x, dict) or x.get("type") not in ("article", "paper", None):
                    continue
                rel = clean(str(x.get("relationship") or "")).lower()
                if rel and rel != "formalizes":
                    continue
                ident = clean(str(x.get("id") or x.get("url") or ""))
                tid, _, _ = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=ident)
                if tid and tid in RP.SKIP_FORMALIZE_TARGETS:
                    continue
                papers.append({
                    "title": clean(x.get("title")),
                    "identifier": ident,
                    **({"record": tid} if tid else {}),
                    "relationship": "formalizes",
                })
            papers = papers[:8]
        if not papers and readme:
            for ref in RP.extract_readme_formalizes(readme, is_lean_repo=True):
                papers.append({
                    "title": "",
                    "identifier": ref["target_url"] or ref["raw_text"],
                    "record": ref["target_id"],
                    "relationship": "formalizes",
                })
        key = f"{repo.replace('/', '__')}__{folder.replace('/', '__')}" if folder else repo.replace("/", "__")
        published = iso_date(proj.get("published") or proj.get("date") or doc.get("date"))
        updated = ""
        if folder and not published:
            try:
                commits = SB.get_json(
                    f"https://api.github.com/repos/{repo}/commits?path={urllib.parse.quote(folder)}&per_page=100",
                    max_age=3600,
                )
            except (NotFound, SourceError):
                commits = []
            if isinstance(commits, list) and commits:
                dates = [
                    iso_date(((c.get("commit") or {}).get("committer") or (c.get("commit") or {}).get("author") or {}).get("date"))
                    for c in commits
                    if isinstance(c, dict)
                ]
                dates = [d for d in dates if d]
                if dates:
                    published = min(dates)
                    updated = max(dates)
        return self.entry(
            key,
            url=f"https://github.com/{repo}/tree/{branch}/{folder}".rstrip("/"),
            title=clean(proj.get("name")) or folder or repo,
            authors=authors or [owner_name(repo.split("/")[0])],
            summary=trim(proj.get("description")),
            published=published or iso_date(info.get("created_at")),
            updated=updated or iso_date(info.get("pushed_at")),
            formalized=True,
            languages=["lean"],
            languages_by="github",
            formalizes=papers,
            ai_models=models,
            license=str(proj.get("license") or (info.get("license") or {}).get("spdx_id") or ""),
            repo=f"https://github.com/{repo}",
            **({"origin": "ai-generated"} if ai else {}),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        parts = key.split("__")
        rec = self._read("/".join(parts[:2]), "/".join(parts[2:]))
        if not rec:
            raise NotFound(key)
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        for repo in (query or "").split():
            listing = SB.get_json(f"https://api.github.com/repos/{repo}/contents/")
            names = {f["name"] for f in listing}
            folders = [""] if "formalization.yaml" in names else [f["name"] for f in listing if f["type"] == "dir" and not f["name"].startswith(".")]
            for folder in folders:
                rec = self._read(repo, folder)
                if rec:
                    yield rec




class AnthropicScience(Source):
    """anthropic.com/science: Anthropic's posts on research done with Claude."""

    name, label = "anthropic-science", "Anthropic Science"
    patterns = [r"^(?:https?://)?(?:www\.)?anthropic\.com/research/([\w-]+)/?$"]

    def fetch(self, key: str) -> dict[str, Any]:
        url = f"https://www.anthropic.com/research/{key}"
        m = MetaParser(SB.get_text(url))
        one = m.one
        return self.entry(
            key, url=url, title=clean(one("og:title") or m.title), authors=["Anthropic"],
            summary=trim(one("og:description") or one("description")), published=iso_date(one("article:published_time")),
        )

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        page = SB.get_text("https://www.anthropic.com/science", max_age=3600)
        keys = list(dict.fromkeys(re.findall(r'href="/research/([a-z0-9-]+)"', page)))
        if not keys:
            raise SourceError("https://www.anthropic.com/science: no posts found; the page layout may have changed")
        for key in keys[:limit]:
            yield self.fetch(key)


class AnthropicCryptoNotes(Source):
    """github.com/anthropics/crypto-notes: numbered cryptography, complexity, and mathematics notes authored by Claude."""

    name, label, origin = "anthropic-crypto-notes", "Anthropic Crypto Notes", "ai-generated"
    REPO = "anthropics/crypto-notes"
    RAW = f"https://raw.githubusercontent.com/{REPO}/main"
    INDEX_FOLDER = "000017-index-of-encryption-and-complexity-notes"
    RELEASE_DATE = "2026-12-22"
    patterns = [
        rf"^(?:https?://)?(?:github\.com/{REPO}/(?:blob|tree)/[^/]+|raw\.githubusercontent\.com/{REPO}/[^/]+)/notes/(\d{{6}}-[\w.-]+)(?:/.*)?$",
    ]
    NOTE_DIR_RE = re.compile(r"^\d{6}-[\w.-]+$")
    TITLE_PREFIX_RE = re.compile(r"^#+\s*\d{4,}:\s*")
    LOCAL_PDF_RE = re.compile(r"\]\((?:\./)?([^)\s#:/]+\.pdf)\)", re.I)
    LOCAL_LEAN_RE = re.compile(r"\]\((?:\./)?(?:lean(?:/|\)|#)|SOUNDNESS\.md(?:\)|#))")
    MATH_HEADING_SUBJECTS: dict[str, str] = {
        "circuit lower bounds": "cs.CC",
        "time, memory and depth": "cs.CC",
        "the length of proofs": "cs.CC",
        "algorithms": "cs.DS",
        "hardness by reduction": "cs.CC",
        "questions with no algorithm": "cs.LO",
        "groups": "math.GR",
        "codes and randomness": "cs.IT",
        "polynomials": "math.NT",
        "combinatorics and geometry": "math.CO",
        "quantum information": "quant-ph",
    }
    LEAD_PREFIX_SUBJECTS: dict[str, str] = {
        "000139-": "cs.CC",
        "000140-": "quant-ph",
        "000141-": "cs.CC",
        "000142-": "math.GT",
    }

    @functools.cached_property
    def _subjects(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        try:
            math_md = SB.get_text(f"{self.RAW}/notes/{self.INDEX_FOLDER}/mathematics.md", max_age=3600)
        except (NotFound, SourceError):
            return mapping
        current = "cs.CC"
        for line in math_md.splitlines():
            if line.startswith("### "):
                heading = line[4:].strip().lower()
                current = self.MATH_HEADING_SUBJECTS.get(heading, "cs.CC")
                continue
            for folder in re.findall(r"\.\./(\d{6}-[\w.-]+)/README\.md", line):
                if folder in mapping:
                    continue
                subj = next((code for pref, code in self.LEAD_PREFIX_SUBJECTS.items() if folder.startswith(pref)), current)
                mapping[folder] = subj
        return mapping

    def _subject_for(self, folder: str) -> str:
        return self._subjects.get(folder, "cs.CR")

    def _parse_readme(self, folder: str, readme: str) -> dict[str, Any]:
        h1 = next((line.strip() for line in readme.splitlines() if line.startswith("# ")), "")
        title = self.TITLE_PREFIX_RE.sub("", h1).strip() if h1 else re.sub(r"^\d{6}-", "", folder).replace("-", " ")
        # Lead prose before the first section heading, skipping the H1 and "By Claude." attribution line.
        before_h2 = re.split(r"^##\s+", readme, maxsplit=1, flags=re.M)[0]
        paras: list[str] = []
        for block in re.split(r"\n\s*\n", before_h2):
            b = block.strip()
            if not b or b.startswith("#") or b.lower() in ("by claude.", "by claude"):
                continue
            paras.append(b)
            if sum(len(p) for p in paras) >= 500:
                break
        summary = "\n\n".join(paras)
        pdf_match = self.LOCAL_PDF_RE.search(readme)
        pdf_url = f"https://github.com/{self.REPO}/blob/main/notes/{folder}/{pdf_match[1]}" if pdf_match else ""
        formalized = folder != self.INDEX_FOLDER and bool(self.LOCAL_LEAN_RE.search(readme))
        return self.entry(
            folder,
            url=f"https://github.com/{self.REPO}/tree/main/notes/{folder}",
            pdf=pdf_url,
            repo=f"https://github.com/{self.REPO}",
            title=title,
            authors=["Anthropic"],
            summary=summary,
            domain=self._subject_for(folder),
            published=self.RELEASE_DATE,
            ai_models=["Claude"],
            license="MIT OR CC0-1.0",
            **({"formalized": True} if formalized else {}),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        if not self.NOTE_DIR_RE.match(key) or key.startswith("000000-"):
            raise NotFound(f"{self.REPO}: {key}")
        try:
            readme = SB.get_text(f"{self.RAW}/notes/{key}/README.md", max_age=3600)
        except (NotFound, SourceError) as exc:
            raise NotFound(f"{self.REPO}: {key}") from exc
        return self._parse_readme(key, readme)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        listing = SB.get_json(f"https://api.github.com/repos/{self.REPO}/contents/notes", max_age=3600)
        folders = sorted(
            item["name"]
            for item in listing
            if item.get("type") == "dir" and self.NOTE_DIR_RE.match(str(item.get("name") or "")) and not str(item.get("name") or "").startswith("000000-")
        )
        if not folders:
            raise SourceError(f"https://github.com/{self.REPO}/tree/main/notes: no note directories found")
        yielded = 0
        for folder in folders:
            if yielded >= limit:
                break
            if f"{self.name}/{folder}" in self.stored:
                continue
            yield self.fetch(folder)
            yielded += 1


class Cogentic(Source):
    """google-research/google-research/cogentic_research_papers: papers written by Cogentic (arXiv:2609.40324),
    Google's agent harness for proof discovery, one folder each.

    The directory's README lists the papers under date headings; each folder's README gives the abstract, either
    under "## Abstract" or as the text before the first heading, and may name the base model.
    """

    name, label, origin = "cogentic", "Cogentic", "ai-generated"
    REPO, DIR = "google-research/google-research", "cogentic_research_papers"
    RAW = f"https://raw.githubusercontent.com/{REPO}/master/{DIR}"
    patterns = [rf"^(?:https?://)?(?:github\.com/{REPO}/(?:blob|tree)/[^/]+|raw\.githubusercontent\.com/{REPO}/[^/]+)/{DIR}/([\w.-]+)(?:/.*)?$"]
    DATE = re.compile(r"^###\s+([A-Z][a-z]+ \d{1,2}, \d{4})\s*$")
    PAPER = re.compile(r"^\*\s+\[\*?(.+?)\*?\]\(([\w.-]+)/?\)\s*\(\[PDF[^\]]*\]\(([^)]+)\)\)")
    MODEL = re.compile(r"(?:using |used (?:an internal version of )?)(Gemini[\w .-]*?)(?: as the base model|\.(?:\s|$)|[,;\n]| and\b)")

    def _entry(self, key: str, folder: str, title: str, pdf: str, published: str, *, shared: bool = False) -> dict[str, Any]:
        readme = SB.get_text(f"{self.RAW}/{folder}/README.md", max_age=3600)
        abstract = re.search(r"^## Abstract\s*$(.*?)(?=^## |\Z)", readme, re.M | re.S)
        lead = re.sub(r"^# .*$", "", re.split(r"^## ", readme, maxsplit=1, flags=re.M)[0], count=1, flags=re.M)
        body = abstract[1] if abstract else lead
        if shared:
            pdf_name = pdf.rstrip("/").rsplit("/", 1)[-1]
            bullet = re.search(rf"^\*\s+[^\n]*{re.escape(pdf_name)}.*?(?=^\*\s+|^## |\Z)", readme, re.M | re.S)
            if bullet:
                body = re.sub(r"\s+", " ", re.sub(r"^\*\s+", "", bullet[0])).strip()
        model = self.MODEL.search(readme)
        pdf_url = pdf if pdf.startswith(("http://", "https://")) else f"https://github.com/{self.REPO}/blob/master/{self.DIR}/{pdf}"
        url = pdf_url if (shared and pdf.startswith(("http://", "https://"))) else f"https://github.com/{self.REPO}/tree/master/{self.DIR}/{folder}"
        formalized = bool(re.search(r"^## Lean 4 Formalization\b", readme, re.M))
        return self.entry(
            key,
            url=url,
            pdf=pdf_url,
            title=clean(title),
            authors=["Google"],
            summary=trim(markdown_text(body)),
            published=published,
            ai_models=[model[1].strip()] if model else [],
            license="CC-BY-4.0" if "(CC-BY-4.0)" in readme else "Apache-2.0",  # the folder's own, else the repository's
            repo=f"https://github.com/{self.REPO}",
            **({"formalized": True} if formalized else {}),
        )

    @functools.cached_property
    def catalogue(self) -> dict[str, dict[str, Any]]:
        rows: list[tuple[str, str, str, str]] = []
        listed, published = 0, ""
        for line in SB.get_text(f"{self.RAW}/README.md", max_age=3600).splitlines():
            if d := self.DATE.match(line):
                published = dt.datetime.strptime(d[1], "%B %d, %Y").date().isoformat()
            elif re.match(r"^\*\s+\[", line):
                listed += 1
                if (p := self.PAPER.match(line)) and published:
                    rows.append((p[2], p[1], p[3], published))
        counts: dict[str, int] = {}
        for folder, *_ in rows:
            counts[folder] = counts.get(folder, 0) + 1
        records: dict[str, dict[str, Any]] = {}
        for folder, title, pdf, pub in rows:
            shared = counts[folder] > 1
            stem = re.sub(r"\.pdf$", "", pdf.rstrip("/").rsplit("/", 1)[-1], flags=re.I)
            key = f"{folder}__{stem}" if shared else folder
            records[key] = self._entry(key, folder, title, pdf, pub, shared=shared)
        if not records or len(records) != listed:
            raise SourceError(f"{self.RAW}/README.md lists {listed} papers but {len(records)} were parsed; the layout may have changed")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        rec = self.catalogue.get(key)
        if not rec:
            raise NotFound(f"{self.REPO}/{self.DIR}: {key}")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self.catalogue.values())[:limit]


class YangMillsGroup(Source):
    """github.com/yang-mills-group: the proofs submitted to the Yang–Mills group, which David Gross chairs at KITP to check
    claimed constructions of four-dimensional gauge theories. One record per original-submission repository.

    Read from the group's index, submissions/README.md: a section heading names the submitter ("## OpenAI submissions"),
    and each table row gives the date received and links the submission. The repository gives the title (its README
    heading, else the index's link text), the summary (its description, else its README's first paragraph), a PDF at
    its root, and whether it holds Lean code. The group's assessments are responses, attached with index.py discuss.
    """

    name, label = "yang-mills-group", "Yang–Mills group"
    ORG = "yang-mills-group"
    patterns = [rf"^(?:https?://)?github\.com/{ORG}/([\w.-]+?)(?:\.git)?(?:/.*)?$"]
    SECTION = re.compile(r"^##\s+(.+?)\s+submissions\s*$")
    ROW = re.compile(rf"^\|\s*([^|]*?)\s*\|\s*\[([^\]]+)\]\(https://github\.com/{ORG}/([\w.-]+)/?\)")
    DAY = re.compile(r"(\d{1,2}) ([A-Z][a-z]+) (\d{4})")

    def _entry(self, repo: str, link_text: str, received: str, submitter: str) -> dict[str, Any]:
        api = f"https://api.github.com/repos/{self.ORG}/{repo}"
        info = SB.get_json(api, max_age=3600)
        files = SB.get_json(f"{api}/contents/", max_age=3600)
        readme = next((f for f in files if f["name"].lower() == "readme.md"), None)
        head, lead = readme_lead(SB.get_text(readme["download_url"], max_age=3600)) if readme else ("", "")
        pdf = next((f["html_url"] for f in files if f["name"].lower().endswith(".pdf")), "")
        day = self.DAY.findall(received)
        import delphi.code_languages as CL

        lang_map = SB.get_json(f"{api}/languages", max_age=3600)
        gh_langs = CL.normalize_linguist_languages(lang_map if isinstance(lang_map, dict) else {})
        return self.entry(
            repo,
            url=info["html_url"],
            repo=info["html_url"],
            pdf=pdf,
            title=clean(markdown_text(head or link_text)),
            authors=[submitter],
            summary=trim(info.get("description") or markdown_text(lead)),
            published=dt.datetime.strptime(" ".join(day[-1]), "%d %B %Y").date().isoformat() if day else "",
            updated=iso_date(info.get("pushed_at")),
            formalized="Lean" in (lang_map if isinstance(lang_map, dict) else {}),
            **({"languages": gh_langs, "languages_by": "github"} if gh_langs else {}),
            license=(info.get("license") or {}).get("spdx_id") or "",
        )

    @functools.cached_property
    def catalogue(self) -> dict[str, dict[str, Any]]:
        index = SB.get_text(f"https://raw.githubusercontent.com/{self.ORG}/submissions/main/README.md", max_age=3600)
        records: dict[str, dict[str, Any]] = {}
        submitter = ""
        for line in index.splitlines():
            if s := self.SECTION.match(line):
                submitter = s[1]
            elif (row := self.ROW.match(line)) and submitter and row[3] not in records:
                records[row[3]] = self._entry(row[3], row[2], row[1], submitter)
        if not records:
            raise SourceError(f"github.com/{self.ORG}/submissions: no submissions found; the README layout may have changed")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        rec = self.catalogue.get(key)
        if not rec:
            raise NotFound(f"github.com/{self.ORG}/{key} is not listed as a submission")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self.catalogue.values())[:limit]


class Hexagon(Source):
    """hexagonmath.org: an arXiv-style archive for LLM-assisted mathematics, with a JSON API.

    Records keep the deposit's declarations (authorship, how much a human understood) for readers to judge.
    """

    name, label = "hexagon", "Hexagon"
    API = "https://hexagonmath.org/api/v1/works"
    # The bare form is arXiv's too, so a bare id needs the hexagon: prefix.
    patterns = [r"^(?:https?://)?(?:www\.)?hexagonmath\.org/(?:abs/|pdf/|src/|api/v1/works/)?(\d{4}\.\d{4,5})(?:v\d+)?/?$", r"^hexagon:(\d{4}\.\d{4,5})(?:v\d+)?$"]

    def _entry(self, w: dict[str, Any]) -> dict[str, Any]:
        links = w.get("links") or {}
        formal = [f.get("url") for f in w.get("formalizations") or [] if f.get("url")]
        formal += [w[k] for k in ("mathlibCommitUrl", "palomarUrl", "prove2Url") if w.get(k) and w[k] not in formal]
        return self.entry(
            w["identifier"],
            url=links.get("record") or f"https://hexagonmath.org/abs/{w['identifier']}",
            pdf=links.get("pdf", ""),
            title=clean(w.get("title")),
            authors=[clean(a.get("name")) for a in w.get("authors", [])],
            summary=trim(w.get("abstract")),
            domain=w.get("subject") or "",
            tags=[*(w.get("crossListSubjects") or []), *(f"msc:{m}" for m in w.get("mscCodes") or []), *(w.get("tags") or [])][:12],
            published=iso_date(w.get("publishedAt") or w.get("createdAt")),
            published_at=iso_time(w.get("publishedAt")),
            updated=iso_date(w.get("versionCreatedAt")),
            version=w.get("versionNumber"),
            doi=w.get("doi") or "",
            ai_models=[t["name"] for t in w.get("tools") or [] if t.get("name") and t["name"] != "Lean"],
            authorship=w.get("authorshipMode") or "",
            human_understanding=w.get("humanUnderstanding") or "",
            **({"origin": "ai-generated"} if w.get("authorshipMode") != "human" else {}),
            formalized=bool(formal),
            formalizations=formal,
            withdrawn=bool(w.get("withdrawnAt")) or w.get("status") == "withdrawn",
            withdrawn_on=iso_date(w.get("withdrawnAt")),
        )

    def _detail(self, versioned: str) -> dict[str, Any]:
        return SB.get_json(f"{self.API}/{versioned}")["work"]

    def fetch(self, key: str) -> dict[str, Any]:
        try:
            return self._entry(self._detail(key))
        except (NotFound, SourceError):
            pass
        latest = None  # the API may require a version: try v1, v2, ... and keep the last one found
        for v in range(1, 51):
            try:
                latest = self._detail(f"{key}v{v}")
            except NotFound:
                break
        if latest is None:
            raise NotFound(f"Hexagon {key}")
        return self._entry(latest)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Newest first, each work not yet indexed. The detail record adds the formalization links the list leaves out;
        without it the list record is enough to index the work."""
        import delphi.core as CC

        def detail(w: dict[str, Any]) -> dict[str, Any]:
            return (CC.cached_json(f"{self.API}/{w['id'].removeprefix('hexagon:')}", "hexagon-works") or {}).get("work") or {}

        cursor = None
        while True:
            page = SB.get_json(f"{self.API}?limit=100" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""), max_age=3600)
            new = [w for w in page.get("works", []) if f"{self.name}/{w['identifier']}" not in self.stored]
            with ThreadPoolExecutor(max_workers=CC.HOST_CONCURRENCY["hexagonmath.org"]) as pool:
                details = list(pool.map(detail, new))
            for w, more in zip(new, details):
                yield self._entry({**w, **more})
            pg = page.get("page") or {}
            cursor = pg.get("next_cursor")
            if not pg.get("has_more") or not cursor:
                return


class AiXivOnline(Source):
    """aixiv.online: open archive for AI-assisted research packets (paper + verifiable repo + agent process).

    Harvests strictly high-signal native submissions (skipping mirrored arXiv/Hexagon/Zenodo records):
    requires a verified public repository, editorial pick, or independent reproduction.
    """

    name, label = "aixiv-online", "aiXiv.online"
    API = "https://aixiv.online/api/v1/papers"
    patterns = [
        r"^(?:https?://)?(?:www\.)?aixiv\.online/(?:abs|pdf|api/v1/papers)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?$",
        r"^aixiv-online:(\d{4}\.\d{4,5})(?:v\d+)?$",
    ]
    _NON_AI_TOOLS = re.compile(
        r"^(?:python|lean(?:\s|$)|mathlib(?:\s|$)|julia|mathematica|sage|sagemath|rust|c\+\+|coq|isabelle)",
        re.I,
    )

    @classmethod
    def _is_reproduced(cls, p: dict[str, Any]) -> bool:
        st = str(p.get("reproduction_status") or "").strip().lower()
        return bool(st) and st not in {"none", "unverified", "unreproduced", "claimed"} and not st.startswith("no ")

    @classmethod
    def _is_high_signal_native(cls, p: dict[str, Any]) -> bool:
        if p.get("kind") != "native" or p.get("withdrawn") or p.get("listed") is False:
            return False
        meta_text = " ; ".join([
            *(clean(a) for a in (p.get("authors") or []) if clean(a)),
            clean(p.get("title")),
            clean(p.get("abstract")),
        ])
        if BLOCKED_VENUE_META_RE.search(meta_text):
            return False
        repo = p.get("repository") if isinstance(p.get("repository"), dict) else {}
        repo_url = str(repo.get("url") or "").strip()
        if repo_url and blocked(repo_url):
            return False
        has_verified_repo = bool(repo_url and repo.get("verified") is True and re.match(r"^https?://", repo_url, re.I))
        return has_verified_repo or bool(p.get("editors_pick")) or cls._is_reproduced(p)

    def _entry(self, p: dict[str, Any]) -> dict[str, Any]:
        aid = re.sub(r"v\d+$", "", str(p.get("aixiv_id") or "").strip(), flags=re.I)
        repo = p.get("repository") if isinstance(p.get("repository"), dict) else {}
        repo_url = str(repo.get("url") or "").strip()
        if not (repo_url and re.match(r"^https?://", repo_url, re.I) and not blocked(repo_url)):
            repo_url = ""
        proc = p.get("ai_process") if isinstance(p.get("ai_process"), dict) else {}
        raw_models = [clean(x) for x in str(proc.get("models") or "").split(",") if clean(x)]
        ai_models = [m for m in raw_models if not self._NON_AI_TOOLS.match(m)][:10]
        has_lean = any(re.search(r"\blean\b", m, re.I) for m in raw_models) or bool(p.get("lean_formalization"))
        contrib = clean(proc.get("contribution_level"))
        is_ai_gen = contrib.lower() in {"ai-authored", "ai-discovered", "ai-derived"}
        ver_m = re.search(r"(\d+)", str(p.get("latest_version") or ""))
        tags = list(dict.fromkeys([
            *(clean(c) for c in (p.get("categories") or []) if clean(c)),
            *([f"msc:{clean(p.get('msc_class'))}"] if clean(p.get("msc_class")) else []),
        ]))[:12]
        return self.entry(
            aid,
            url=clean(p.get("url")) or f"https://aixiv.online/abs/{aid}",
            pdf=clean(p.get("pdf_url")) or f"https://aixiv.online/pdf/{aid}",
            repo=repo_url,
            title=clean(p.get("title")),
            authors=[clean(a) for a in (p.get("authors") or []) if clean(a)],
            summary=trim(p.get("abstract")),
            domain=clean(p.get("primary_category")),
            tags=tags,
            published=iso_date(p.get("published")),
            updated=iso_date(p.get("updated_at")),
            version=int(ver_m[1]) if ver_m else None,
            license=clean(p.get("license")),
            ai_models=ai_models,
            authorship=contrib,
            **({"origin": "ai-generated"} if is_ai_gen else {}),
            formalized=has_lean,
            withdrawn=bool(p.get("withdrawn")),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        p = SB.get_json(f"{self.API}/{urllib.parse.quote(key)}")
        if not isinstance(p, dict) or not p.get("aixiv_id"):
            raise NotFound(f"aixiv-online/{key}")
        if p.get("kind") != "native":
            raise ValueError(f"aixiv-online/{key} is mirrored from another archive; submit the original link instead")
        meta_text = " ; ".join([
            *(clean(a) for a in (p.get("authors") or []) if clean(a)),
            clean(p.get("title")),
            clean(p.get("abstract")),
        ])
        repo = p.get("repository") if isinstance(p.get("repository"), dict) else {}
        repo_url = str(repo.get("url") or "").strip()
        if BLOCKED_VENUE_META_RE.search(meta_text) or (repo_url and blocked(repo_url)):
            raise ValueError(f"not taken: aixiv-online/{key} belongs to a venue this index does not list")
        return self._entry(p)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Yields high-signal native aiXiv.online papers (verified repo, editors' pick, or reproduced)."""
        seen: set[str] = set()
        for p in itertools.chain(self._reproduced(), self._native(max_scan=max(limit * 10, 2000))):
            aid = re.sub(r"v\d+$", "", str(p.get("aixiv_id") or "").strip(), flags=re.I)
            if not aid or aid in seen or not self._is_high_signal_native(p):
                continue
            seen.add(aid)
            yield self._entry(p)
            if len(seen) >= limit:
                return

    def _reproduced(self) -> list[dict[str, Any]]:
        """Independently reproduced papers; none if the site cannot list them."""
        try:
            return SB.get_json(f"{self.API}?reproduced=1&limit=100", max_age=3600).get("papers") or []
        except (SourceError, NotFound):
            return []

    def _native(self, max_scan: int) -> Iterator[dict[str, Any]]:
        """Native submissions, newest first."""
        for offset in range(0, max_scan, 100):
            batch = SB.get_json(f"{self.API}?kind=native&limit=100&offset={offset}", max_age=3600).get("papers") or []
            yield from batch
            if len(batch) < 100:
                return


