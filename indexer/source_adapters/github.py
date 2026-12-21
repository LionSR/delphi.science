"""GitHub repository adapter, Lean Reservoir tarball harvester, and citation-driven repo discovery."""

from __future__ import annotations

import io
import json
import re
import tarfile
import urllib.parse
from typing import Any, Iterator

from .core import (
    NotFound,
    Source,
    SourceError,
    call_owner_name,
    clean,
    http_get,
    http_get_json,
    http_get_text,
    iso_date,
    markdown_text,
    readme_lead,
    repo_title,
    trim,
)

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
_NON_REPO_GH_OWNERS = frozenset({
    "topics", "orgs", "users", "settings", "features", "marketplace", "sponsors", "apps",
    "codespaces", "user-attachments", "notifications", "pulls", "issues", "explore", "login", "signup",
})


def _parse_citation_cff(text: str) -> dict[str, Any]:
    """Parses a CITATION.cff (YAML) file into clean title, authors, summary, doi, license, and keywords."""
    import repo_parsers as RP

    return RP.parse_citation_cff_metadata(text)


def _claimed_github_repos() -> set[str]:
    """Lowercased owner/repo slugs already canonically represented by app/* or standalone lean/* records."""
    import citation_common as CC
    import store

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


def _reservoir_entries(min_stars: int, limit: int, stored: frozenset[str] | set[str]) -> Iterator[dict[str, Any]]:
    """Harvests Lean 4 research libraries from the official leanprover/reservoir-index tarball (1 HTTP request)."""
    import citation_common as CC

    raw = http_get(RESERVOIR_TARBALL)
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


def _cited_github_repos(min_cites: int, limit: int, stored: frozenset[str] | set[str]) -> list[str]:
    """Finds unresolved research GitHub owner/repo slugs cited by >= min_cites distinct indexed works."""
    import citation_common as CC

    rows = CC.unresolved_cited_github_repos(
        min_cites, limit, exclude_stored=stored, exclude_repos=_claimed_github_repos(),
    )
    return [repo for repo, _, _ in rows]


def _parse_mission_manifest(text: str) -> dict[str, Any]:
    """Parses reproduction.yaml / mission.yaml into an OpenAPI-compliant Mission dict."""
    import missions as M

    return M.parse_mission_manifest(text)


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
        d = http_get_json(f"https://api.github.com/repos/{repo}")
        if d.get("private"):
            raise NotFound(repo)
        return self.from_api(d)

    def from_api(self, d: dict[str, Any]) -> dict[str, Any]:
        repo = d["full_name"]
        branch = d.get("default_branch") or "main"
        try:
            listing = http_get_json(f"https://api.github.com/repos/{repo}/contents/")
            files = {f["name"] for f in listing} if isinstance(listing, list) else set()
        except (NotFound, SourceError):
            files = set()
        cff: dict[str, Any] = {}
        if "CITATION.cff" in files:
            try:
                cff = _parse_citation_cff(http_get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/CITATION.cff"))
            except (NotFound, SourceError):
                cff = {}
        import missions as M

        def _fetch_raw(rel_path: str) -> str | None:
            try:
                return http_get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/{rel_path}")
            except (NotFound, SourceError):
                return None

        homepage = str(d.get("homepage") or "").strip()
        manifest_file, mission = M.discover_repo_mission(repo, branch, files, _fetch_raw, homepage=homepage)
        is_lean = bool(files & {"lakefile.toml", "lakefile.lean"}) or (d.get("language") or "").lower() == "lean"
        spdx = ((d.get("license") or {}).get("spdx_id") or "").strip()
        if spdx == "NOASSERTION":
            spdx = ""
        topics = list(dict.fromkeys([*(d.get("topics") or []), *(cff.get("keywords") or [])]))[:12]
        summary = trim(d.get("description")) or cff.get("summary") or ""
        if not summary and "README.md" in files:
            try:
                _, para = readme_lead(http_get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/README.md"))
                summary = trim(markdown_text(para))
            except (NotFound, SourceError):
                pass
        parent = (d.get("parent") or {}).get("full_name") or (d.get("template_repository") or {}).get("full_name") or ""
        owner_login = ((d.get("owner") or {}).get("login") or "").strip()
        return self.entry(
            repo.replace("/", "__"),
            url=d["html_url"],
            repo=d["html_url"],
            title=cff.get("title") or repo_title(d["name"]),
            authors=cff.get("authors") or ([call_owner_name(owner_login)] if owner_login else []),
            summary=summary,
            tags=topics,
            published=iso_date(d.get("created_at")),
            updated=iso_date(d.get("pushed_at")),
            stars=d.get("stargazers_count", 0),
            agent_ready=bool(files & {"AGENTS.md", "CLAUDE.md"}) or bool(manifest_file),
            citation_cff="CITATION.cff" in files,
            formalized=is_lean,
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
            import citation_common as CC

            repos = _cited_github_repos(min_cites=int(m[1]), limit=limit, stored=self.stored)
            for repo in repos:
                try:
                    d = http_get_json(f"https://api.github.com/repos/{repo}")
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
        import citation_common as CC

        q = urllib.parse.quote(q_raw)
        items = http_get_json(f"https://api.github.com/search/repositories?q={q}&sort=updated&per_page={min(limit, 100)}").get("items", [])
        for d in items[:limit]:
            entry = self.from_api(d)
            if CC.is_non_research_github_repo(
                d.get("full_name") or "",
                title=str(entry.get("title") or ""),
                description=str(entry.get("summary") or d.get("description") or ""),
                topics=entry.get("tags") or d.get("topics") or (),
                has_citation_cff=bool(entry.get("citation_cff")),
            ):
                continue
            yield entry
