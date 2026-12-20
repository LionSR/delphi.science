"""Software, Lean 4 Lake, CITATION.cff, GitHub fork, and reproduction.yaml/mission.yaml citation extractors.

Pure parsers live in `repo_parsers.py`; shared constants live in `citation_common.py`; single-pass
repository extraction lives in `repo_citations.extract_repo_references`. This module retains the
public re-exports, fork-divergence gating, Lean dependency helper, and `cmd_sync_reproductions`.
"""

from __future__ import annotations

import argparse
import re
import urllib.parse
from typing import Any

from psycopg.types.json import Jsonb

import citation_common as CC
import repo_parsers as RP
import store

# Re-export canonical constants and pure parsers for callers and unit tests.
LEAN_STDLIB_NAMES = CC.LEAN_STDLIB_NAMES
LEAN_STDLIB_REPOS = CC.LEAN_STDLIB_REPOS
GENERIC_REPO_NAMES = CC.GENERIC_REPO_NAMES
PYTHON_STD_ECOSYSTEM_PKGS = CC.PYTHON_STD_ECOSYSTEM_PKGS
DEV_OPTIONAL_GROUPS = CC.DEV_OPTIONAL_GROUPS
MAX_BIB_ENTRIES = CC.MAX_BIB_ENTRIES
MAX_BENCH_READMES = CC.MAX_BENCH_READMES
VALID_OUTCOMES = CC.VALID_OUTCOMES
GH_REPO_RE = CC.GH_REPO_RE

_gh_repo = CC.github_repo
_is_lean_stdlib_dep = CC.is_lean_stdlib_dep

parse_lakefile_toml = RP.parse_lakefile_toml
parse_lakefile_lean = RP.parse_lakefile_lean
parse_lake_manifest = RP.parse_lake_manifest
parse_citation_cff_refs = RP.parse_citation_cff_refs
parse_pyproject_deps = RP.parse_pyproject_deps
parse_git_manifest_urls = RP.parse_git_manifest_urls
parse_reproduction_manifest = RP.parse_reproduction_manifest


def is_diverged_fork(repo_meta: dict[str, Any] | None) -> bool:
    """True unless the GitHub repo is an unmodified mirror fork (created after parent's last push with no new pushes)."""
    if not isinstance(repo_meta, dict) or not repo_meta.get("fork"):
        return True
    pushed = str(repo_meta.get("pushed_at") or "")
    created = str(repo_meta.get("created_at") or "")
    parent_pushed = str((repo_meta.get("parent") or {}).get("pushed_at") or "")
    if not pushed:
        return False
    if parent_pushed and pushed <= parent_pushed:
        return False
    if created and pushed <= created:
        return False
    return True


def extract_lean_deps_from_repo(
    citing_id: str,
    owner_repo: str,
    branch: str,
    subpath: str = "",
    blobs: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetches lakefile.toml / lakefile.lean / lake-manifest.json and emits `uses` reference rows for non-stdlib Lean deps."""
    import citations as C

    prefixes = [f"{subpath.rstrip('/')}/", ""] if subpath else [""]
    blob_set = set(blobs) if blobs is not None else None
    found: dict[str, tuple[dict[str, str], str]] = {}

    def fetch_rel(rel: str) -> str | None:
        if blob_set is not None and rel not in blob_set:
            return None
        return C.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(rel)}", "github-files")

    for pref in prefixes:
        for fname, fn in (("lakefile.toml", parse_lakefile_toml), ("lakefile.lean", parse_lakefile_lean), ("lake-manifest.json", parse_lake_manifest)):
            rel = f"{pref}{fname}"
            txt = fetch_rel(rel)
            if not txt:
                continue
            ev_url = f"https://github.com/{owner_repo}/blob/{branch}/{rel}"
            for dep in fn(txt):
                u = dep.get("url") or ""
                key = _gh_repo(u) or dep.get("name", "").lower()
                if key and key != owner_repo.lower() and key not in found:
                    found[key] = (dep, ev_url)

    out: list[dict[str, Any]] = []
    for dep, ev_url in found.values():
        u = dep.get("url") or ""
        tid, turl, _ = C.canonical_target(url=u, raw_text=u)
        if tid == citing_id:
            continue
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"Lean Lake dependency {dep['name']}: {u}"[:1200],
            "parsed": {
                "package_name": dep["name"], "url": u, "manifest": dep["manifest"],
                "evidence_url": ev_url, **({"rev": dep["rev"]} if dep.get("rev") else {}),
            },
            "target_id": tid, "target_url": turl or u,
            "relation": "uses", "extractor": "lean_lake", "evidence_url": ev_url,
        })
    return out


def extract_github_repo_refs(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Delegates to the unified single-pass repo extractor in repo_citations."""
    import repo_citations as RC

    return RC.extract_repo_references(rec)


def cmd_sync_reproductions(args: argparse.Namespace) -> int:
    """Scans github/app/lean records for reproduction.yaml / mission.yaml and syncs open_index.reproductions."""
    import citations as C

    C.GH_TOKEN = C.github_token()
    c = store.conn()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    rows = c.execute(
        "SELECT id, source, url, record FROM open_index.records WHERE source = ANY(%s) AND NOT gone ORDER BY id",
        [sources],
    ).fetchall()
    resolver = C.load_resolver()
    synced = 0
    for rid, _src, url, rec in rows:
        repo = (rec or {}).get("repo") or url or ""
        m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git|/|$)", repo)
        if not m:
            continue
        owner_repo = m[1]
        info = C.cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta")
        branch = (info or {}).get("default_branch") or "main"
        for rmf in ("reproduction.yaml", "mission.yaml"):
            txt = C.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{rmf}", "github-files")
            if not txt:
                continue
            ev = f"https://github.com/{owner_repo}/blob/{branch}/{rmf}"
            _, reports = parse_reproduction_manifest(txt, rid, manifest_url=ev)
            for rep in reports:
                resolved = rep["target_id"] if rep["target_id"] in resolver.by_id else None
                if not resolved:
                    continue
                lib_id = rep["library_id"] if rep["library_id"] in resolver.by_id else rid
                synced += 1
                if args.dry_run:
                    print(f"  [dry-run] {rid} reproduces {resolved} ({rep['outcome']}, {rep['coverage']})")
                    continue
                c.execute(
                    """
                    INSERT INTO open_index.reproductions
                      (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                       compute, runtime, metrics, source_kind, verified)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'manifest', %s)
                    ON CONFLICT (target_id, library_id, artifact_url) WHERE library_id IS NOT NULL
                    DO UPDATE SET coverage = excluded.coverage, outcome = excluded.outcome,
                      discrepancy = excluded.discrepancy, compute = excluded.compute, runtime = excluded.runtime,
                      metrics = excluded.metrics, verified = excluded.verified, updated_at = now()
                    """,
                    [
                        resolved, rid, lib_id, rep["artifact_url"], rep["coverage"], rep["outcome"],
                        rep["discrepancy"], rep["compute"], rep["runtime"], Jsonb(rep["metrics"]), rep["verified"],
                    ],
                )
    print(f"{'[dry-run] ' if args.dry_run else ''}Synced {synced} structured reproduction reports.")
    return 0
