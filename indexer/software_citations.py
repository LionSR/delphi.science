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
    """Syncs mission metadata, structured reproductions, and `reproduces` edges for github/app/lean repositories."""
    import citations as C
    import external_citations as EXT
    import index as I
    import missions as M
    import sources as S

    C.GH_TOKEN = C.github_token()
    c = store.conn()
    sources = [s.strip() for s in (getattr(args, "sources", None) or "github,app,lean").split(",") if s.strip()]
    only_ids = [x.strip() for x in (getattr(args, "ids", None) or "").split(",") if x.strip()]
    limit = int(getattr(args, "limit", 200) or 200)
    index_targets = bool(getattr(args, "index_targets", False))

    if only_ids:
        rows = c.execute(
            "SELECT id, source, url, record FROM open_index.records WHERE id = ANY(%s) AND NOT gone ORDER BY id",
            [only_ids],
        ).fetchall()
    else:
        rows = c.execute(
            """
            SELECT r.id, r.source, r.url, r.record
            FROM open_index.records r
            LEFT JOIN (
              SELECT source_record_id, max(updated_at) AS last_synced
              FROM open_index.reproductions
              WHERE source_record_id IS NOT NULL
              GROUP BY 1
            ) rs ON rs.source_record_id = r.id
            WHERE r.source = ANY(%s) AND NOT r.gone
              AND (r.record ? 'mission' OR coalesce(r.record->>'reproduction_manifest', '') <> '' OR r.agent_ready)
            ORDER BY (r.record ? 'mission' OR coalesce(r.record->>'reproduction_manifest', '') <> '') DESC,
                     rs.last_synced ASC NULLS FIRST,
                     md5(r.id || current_date::text),
                     r.id
            LIMIT %s
            """,
            [sources, limit],
        ).fetchall()

    resolver = C.load_resolver()
    synced_reps = synced_missions = synced_edges = indexed_targets = 0
    for rid, _src, url, rec in rows:
        repo = (rec or {}).get("repo") or url or ""
        m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git|/|$)", repo)
        if not m:
            continue
        owner_repo = m[1]
        info = C.cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta") or {}
        branch = info.get("default_branch") or "main"
        homepage = str(info.get("homepage") or "").strip()
        listing = C.cached_json(f"https://api.github.com/repos/{owner_repo}/contents", "github-dir", timeout=15)
        root_files = {x["name"] for x in listing if isinstance(x, dict) and x.get("name")} if isinstance(listing, list) else set()
        docs_sha = next((str(x.get("sha") or "") for x in (listing or []) if isinstance(x, dict) and x.get("type") == "dir" and x.get("name") == "docs"), "")

        def fetch_blob(rel_path: str) -> str | None:
            return C.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(rel_path)}", "github-files")

        def list_benchmark_ymls() -> list[str]:
            if not docs_sha:
                return []
            tree = C.cached_json(f"https://api.github.com/repos/{owner_repo}/git/trees/{docs_sha}?recursive=1", "github-subtree", timeout=15)
            return [
                f"docs/{x['path']}" for x in (tree or {}).get("tree") or []
                if x.get("type") == "blob" and str(x.get("path") or "").startswith("benchmarks/") and str(x.get("path")).endswith(".yml")
            ]

        reports, refs, page_map = M.discover_repo_reproductions(
            rid, owner_repo, branch, root_files, fetch_blob,
            list_benchmark_ymls=list_benchmark_ymls, homepage=homepage,
        )
        all_papers = list(dict.fromkeys(rp["target_id"] for rp in reports if rp.get("target_id")))
        discrepancy_count = sum(1 for rp in reports if rp.get("outcome") == "discrepancy")
        manifest_file, mission = M.discover_repo_mission(
            owner_repo, branch, root_files, fetch_blob,
            homepage=homepage, page_to_papers=page_map, all_papers=all_papers,
            completed_count=len(all_papers), discrepancy_count=discrepancy_count,
        )

        # Optional: promote missing arXiv target papers referenced by this mission's reproductions so every row resolves.
        if index_targets and reports:
            missing_aids = list(dict.fromkeys(
                rp["target_id"][6:] for rp in reports
                if rp["target_id"].startswith("arxiv/") and rp["target_id"] not in resolver.by_id
            ))
            if missing_aids:
                fetched = S.ArXiv().fetch_many(missing_aids)
                day = S.today()
                for aid, raw in fetched.items():
                    entry = {**raw, "added": day, "added_by": "harvest:reproduction-target", "refreshed": day}
                    item = I.to_item(entry)
                    if not item:
                        continue
                    indexed_targets += 1
                    if not args.dry_run:
                        with c.cursor() as cur:
                            EXT._upsert_promoted_entry(cur, entry, item)
                if not args.dry_run and fetched:
                    resolver = C.load_resolver()

        if mission:
            synced_missions += 1
            if args.dry_run:
                print(f"  [dry-run] mission {rid}: {mission.get('title', '')} ({len(mission.get('tasks') or [])} tasks)")
            else:
                with c.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE open_index.records
                        SET record = record || jsonb_build_object('mission', %s::jsonb)
                                     || CASE WHEN %s <> '' THEN jsonb_build_object('reproduction_manifest', %s) ELSE '{}'::jsonb END
                        WHERE id = %s
                        """,
                        [Jsonb(mission), manifest_file, manifest_file, rid],
                    )
                    cur.execute(
                        """
                        UPDATE open_index.entries
                        SET entry = entry || jsonb_build_object('mission', %s::jsonb)
                                    || CASE WHEN %s <> '' THEN jsonb_build_object('reproduction_manifest', %s) ELSE '{}'::jsonb END,
                            version = version + 1,
                            updated_at = now()
                        WHERE id = %s
                        """,
                        [Jsonb(mission), manifest_file, manifest_file, rid],
                    )

        valid_reports = [rep for rep in reports if rep["target_id"] in resolver.by_id]
        synced_reps += len(valid_reports)
        if args.dry_run:
            for rep in valid_reports[:10]:
                print(f"  [dry-run] {rid} reproduces {rep['target_id']} ({rep['outcome']}, {rep['coverage']})")
        elif valid_reports:
            with c.cursor() as cur:
                for rep in valid_reports:
                    lib_id = rep["library_id"] if rep["library_id"] in resolver.by_id else rid
                    cur.execute(
                        """
                        INSERT INTO open_index.reproductions
                          (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                           compute, runtime, metrics, source_kind, verified)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'manifest', %s)
                        ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
                        DO UPDATE SET library_id = excluded.library_id, coverage = excluded.coverage,
                          outcome = excluded.outcome, discrepancy = excluded.discrepancy, compute = excluded.compute,
                          runtime = excluded.runtime, metrics = excluded.metrics, verified = excluded.verified,
                          updated_at = now()
                        """,
                        [
                            rep["target_id"], rid, lib_id, rep["artifact_url"], rep["coverage"], rep["outcome"],
                            rep["discrepancy"], rep["compute"], rep["runtime"], Jsonb(rep["metrics"]), rep["verified"],
                        ],
                    )

        if refs:
            cinfo = resolver.by_id.get(rid) or {}
            pub = cinfo.get("published")
            cited_at = pub.isoformat() if hasattr(pub, "isoformat") else (pub or None)
            cit_rows: list[dict[str, Any]] = []
            seen_cits: set[tuple[str, str]] = set()
            for r in refs:
                resolved_id, _, conf = resolver.resolve_one(r)
                if not resolved_id or resolved_id == rid:
                    continue
                ck = (resolved_id, r["relation"])
                if ck in seen_cits:
                    continue
                seen_cits.add(ck)
                cit_rows.append({
                    "citing_key": rid,
                    "citing_id": rid,
                    "citing_source": cinfo.get("source") or rid.split("/", 1)[0],
                    "cited_id": resolved_id,
                    "relation": r["relation"],
                    "same_group": resolver.same_group(rid, resolved_id),
                    "eligible": True,
                    "evidence_url": str(r.get("evidence_url") or (r.get("parsed") or {}).get("evidence_url") or ""),
                    "extractor": r["extractor"],
                    "confidence": conf,
                    "context": "",
                    "cited_at": cited_at,
                })
            # Upsert citation edges directly so syncing reproductions never overwrites normal extractor record_references indexes.
            synced_edges += CC.upsert_citations(cit_rows, mode="enrich", dry_run=args.dry_run)

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Synced {synced_missions} missions, {synced_reps} reproductions, {synced_edges} citation edges ({indexed_targets} new arXiv targets).")
    return 0
