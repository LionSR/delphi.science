"""Lean 4 Lake manifest parsers (`lakefile.toml`, `lakefile.lean`, and `lake-manifest.json`)."""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

import delphi.core as CC

_LAKEFILE_GIT_REQUIRE_RE = re.compile(
    r"""(?m)^\s*require\s+(?:"([^"]+)"|([A-Za-z0-9_.-]+))\s+from\s+git\s+"([^"]+)"(?:\s*@\s*"([^"]+)")?"""
)
_LAKEFILE_RESERVOIR_REQUIRE_RE = re.compile(
    r"""(?m)^\s*require\s+"([A-Za-z0-9_.-]+)"\s*/\s*"([A-Za-z0-9_.-]+)"(?:\s*@\s*(?:git\s+)?"([^"]+)")?"""
)


def parse_lakefile_toml(text: str) -> list[dict[str, str]]:
    """Parses direct `[[require]]` dependencies from a Lean 4 `lakefile.toml` using `tomllib`."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    reqs = doc.get("require") or []
    if not isinstance(reqs, list):
        return []
    out: list[dict[str, str]] = []
    for r in reqs:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "").strip()
        git_url = str(r.get("git") or "").strip()
        scope = str(r.get("scope") or "").strip()
        rev = str(r.get("rev") or "").strip()
        if not git_url and scope and name:
            git_url = f"https://github.com/{scope}/{name}"
        if not git_url or CC.is_lean_stdlib_dep(name, git_url):
            continue
        out.append({
            "name": name or (CC.github_repo(git_url) or git_url),
            "url": git_url.rstrip("/").removesuffix(".git"),
            "rev": rev,
            "source": "lakefile.toml",
        })
    return out


def parse_lakefile_lean(text: str) -> list[dict[str, str]]:
    """Parses direct `require ... from git "..."` and Reservoir dependencies from `lakefile.lean`."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in _LAKEFILE_GIT_REQUIRE_RE.finditer(text):
        name = (m[1] or m[2] or "").strip()
        git_url = m[3].strip().rstrip("/").removesuffix(".git")
        rev = (m[4] or "").strip()
        if not git_url or CC.is_lean_stdlib_dep(name, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": name, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    for m in _LAKEFILE_RESERVOIR_REQUIRE_RE.finditer(text):
        scope, pkg, rev = m[1].strip(), m[2].strip(), (m[3] or "").strip()
        git_url = f"https://github.com/{scope}/{pkg}"
        if CC.is_lean_stdlib_dep(pkg, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": pkg, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    return out


def parse_lakefile_refs(text: str, *, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Parses `lakefile.toml` or `lakefile.lean` into normalized reference dicts (for forward extraction)."""
    deps = parse_lakefile_toml(text)
    if not deps:
        deps = parse_lakefile_lean(text)
    self_low = self_repo.lower()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in deps:
        repo = CC.norm_gh_repo(d["url"])
        if not repo or CC.is_non_research_infra(repo) or repo.lower() == self_low or repo.lower() in seen:
            continue
        seen.add(repo.lower())
        parsed: dict[str, Any] = {
            "repo": repo,
            "url": f"https://github.com/{repo}",
            "lean_dep": d["name"],
            "manifest": d["source"],
        }
        if d.get("rev"):
            parsed["rev"] = d["rev"]
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": f"Direct Lake dependency: https://github.com/{repo}",
            "parsed": parsed,
            "target_id": f"github/{repo.replace('/', '__')}",
            "target_url": f"https://github.com/{repo}",
            "relation": "uses",
            "extractor": "lakefile",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


def parse_lake_manifest_entries(
    text: str,
    *,
    direct_names: set[str] | None = None,
    include_transitive: bool = False,
    self_repo: str = "",
) -> list[dict[str, Any]]:
    """Core Lean 4 `lake-manifest.json` parser shared by direct-only and direct+transitive callers."""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return []
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return []
    self_low = self_repo.lower()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in pkgs:
        if not isinstance(p, dict) or p.get("type") not in ("git", None):
            continue
        name = str(p.get("name") or "").strip()
        url = str(p.get("url") or "").strip().rstrip("/").removesuffix(".git")
        rev = str(p.get("rev") or "").strip()
        inherited = bool(p.get("inherited") is True)
        if not include_transitive and inherited and (not direct_names or name.lower() not in direct_names):
            continue
        if not url or CC.is_lean_stdlib_dep(name, url):
            continue
        repo = CC.norm_gh_repo(url)
        if repo and (CC.is_non_research_infra(repo) or repo.lower() == self_low):
            continue
        dedup_key = (repo or url).lower()
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        out.append({
            "name": name or (repo.split("/", 1)[1] if repo else url),
            "url": f"https://github.com/{repo}" if repo else url,
            "repo": repo or "",
            "rev": rev,
            "inherited": inherited,
            "source": "lake-manifest.json",
        })
    return out


def parse_lake_manifest(text: str, direct_names: set[str] | None = None) -> list[dict[str, str]]:
    """Direct (non-inherited) git dependencies from `lake-manifest.json`."""
    return [
        {"name": e["name"], "url": e["url"], "rev": e["rev"], "source": e["source"]}
        for e in parse_lake_manifest_entries(text, direct_names=direct_names, include_transitive=False)
    ]


def parse_lake_manifest_refs(text: str, *, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Direct + transitive non-infrastructure GitHub dependencies from `lake-manifest.json` as reference dicts."""
    out: list[dict[str, Any]] = []
    for e in parse_lake_manifest_entries(text, include_transitive=True, self_repo=self_repo):
        repo = e["repo"]
        if not repo:
            continue
        rev_short = e["rev"][:12]
        inherited = bool(e["inherited"])
        kind = "Transitive Lake dependency" if inherited else "Pinned Lake dependency"
        raw = f"{kind}: {e['name']} ({repo}" + (f" @ {rev_short})" if rev_short else ")")
        parsed: dict[str, Any] = {"repo": repo, "package": e["name"], "rev": rev_short, "inherited": inherited}
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": raw,
            "parsed": parsed,
            "target_id": f"github/{repo.replace('/', '__')}",
            "target_url": f"https://github.com/{repo}",
            "relation": "uses",
            "extractor": "lake_manifest_transitive" if inherited else "lake_manifest",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out
