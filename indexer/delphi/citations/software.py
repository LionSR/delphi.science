"""Software, Lean 4 Lake, CITATION.cff, GitHub fork, and reproduction.yaml/mission.yaml citation extractors.

Pure parsers live in `delphi.manifests`; shared constants/helpers live in `delphi.core`; single-pass
repository extraction lives in `delphi.citations.repo_extract`. This module holds
fork-divergence gating, Lean dependency helper, and `sync_reproductions`.
"""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse
from typing import Any

import delphi.core as CC
import delphi.db.citations as citation_db
import delphi.db.store as store
import delphi.manifests as RP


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

    prefixes = [f"{subpath.rstrip('/')}/", ""] if subpath else [""]
    blob_set = set(blobs) if blobs is not None else None
    found: dict[str, tuple[dict[str, str], str]] = {}

    def fetch_rel(rel: str) -> str | None:
        if blob_set is not None and rel not in blob_set:
            return None
        return CC.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(rel)}", "github-files")

    for pref in prefixes:
        for fname, fn in (("lakefile.toml", RP.parse_lakefile_toml), ("lakefile.lean", RP.parse_lakefile_lean), ("lake-manifest.json", RP.parse_lake_manifest)):
            rel = f"{pref}{fname}"
            txt = fetch_rel(rel)
            if not txt:
                continue
            ev_url = f"https://github.com/{owner_repo}/blob/{branch}/{rel}"
            for dep in fn(txt):
                u = dep.get("url") or ""
                key = CC.github_repo(u) or dep.get("name", "").lower()
                if key and key != owner_repo.lower() and key not in found:
                    found[key] = (dep, ev_url)

    out: list[dict[str, Any]] = []
    for dep, ev_url in found.values():
        u = dep.get("url") or ""
        tid, turl, _ = CC.canonical_target(url=u, raw_text=u)
        if tid == citing_id:
            continue
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"Lean Lake dependency {dep['name']}: {u}"[:1200],
            "parsed": {
                "package_name": dep["name"], "url": u, "manifest": dep["source"],
                "evidence_url": ev_url, **({"rev": dep["rev"]} if dep.get("rev") else {}),
            },
            "target_id": tid, "target_url": turl or u,
            "relation": "uses", "extractor": "lean_lake", "evidence_url": ev_url,
        })
    return out


def extract_github_repo_refs(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Delegates to the unified single-pass repo extractor in `delphi.citations.repo_extract`."""
    from delphi.citations.repo_extract import extract_repo_references

    return extract_repo_references(rec)


def sync_reproductions(
    *,
    sources: str = "github,app,lean",
    ids: str | None = None,
    limit: int = 200,
    index_targets: bool = False,
    dry_run: bool = False,
) -> int:
    """Syncs mission metadata, structured reproductions, and `reproduces` edges for github/app/lean repositories."""
    import delphi.citations.external.arxiv_promote as AP
    import delphi.citations.resolver as R
    import delphi.missions as M

    token = CC.github_token()
    CC.set_github_token(token)

    c = store.conn()
    sources = [s.strip() for s in (sources or "github,app,lean").split(",") if s.strip()]
    only_ids = [x.strip() for x in (ids or "").split(",") if x.strip()]
    limit = limit or 200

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

    resolver = R.load_resolver()
    synced_reps = synced_missions = synced_edges = indexed_targets = 0
    for rid, _src, url, rec in rows:
        repo = (rec or {}).get("repo") or url or ""
        m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git|/|$)", repo)
        if not m:
            continue
        owner_repo = m[1]
        info = CC.cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta") or {}
        branch = info.get("default_branch") or "main"
        homepage = str(info.get("homepage") or "").strip()
        listing = CC.cached_json(f"https://api.github.com/repos/{owner_repo}/contents", "github-dir", timeout=15)
        root_files = {x["name"] for x in listing if isinstance(x, dict) and x.get("name")} if isinstance(listing, list) else set()
        docs_sha = next((str(x.get("sha") or "") for x in (listing or []) if isinstance(x, dict) and x.get("type") == "dir" and x.get("name") == "docs"), "")

        def fetch_blob(rel_path: str) -> str | None:
            return CC.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(rel_path)}", "github-files")

        def list_benchmark_ymls() -> list[str]:
            if not docs_sha:
                return []
            tree = CC.cached_json(f"https://api.github.com/repos/{owner_repo}/git/trees/{docs_sha}?recursive=1", "github-subtree", timeout=15)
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
                promoted = AP.promote_arxiv_targets(
                    c, missing_aids, added_by="harvest:reproduction-target", dry_run=dry_run,
                )
                indexed_targets += len(promoted)
                if not dry_run and promoted:
                    resolver = R.load_resolver()

        if mission:
            synced_missions += 1
            if dry_run:
                print(f"  [dry-run] mission {rid}: {mission.get('title', '')} ({len(mission.get('tasks') or [])} tasks)")
            else:
                patch = {"mission": mission, **({"reproduction_manifest": manifest_file} if manifest_file else {})}
                with c.cursor() as cur:
                    store.patch_record_json(cur, rid, patch)

        # The tasks it answers are kept on its own record, so a report is seen at its task also if its paper is not indexed.
        if "reproduction.yaml" in root_files and (text := fetch_blob("reproduction.yaml")):
            agents = (fetch_blob("AGENTS.md") or "") if "AGENTS.md" in root_files else ""
            report = RP.parse_report(text, agents, f"https://github.com/{owner_repo}/blob/{branch}/reproduction.yaml")
            old = (rec or {}).get("task_report") or {}
            if report and (report["items"] or old):
                same = old.get("since") and old.get("version") == report.get("version")
                report["since"] = old["since"] if same else dt.date.today().isoformat()
                if dry_run:
                    print(f"  [dry-run] {rid} answers {', '.join(i['task'] for i in report['items']) or 'no task'}")
                elif report != old:
                    with c.cursor() as cur:
                        store.patch_record_json(cur, rid, {"task_report": report})

        valid_reports = [rep for rep in reports if rep["target_id"] in resolver.by_id]
        synced_reps += len(valid_reports)
        if dry_run:
            for rep in valid_reports[:10]:
                print(f"  [dry-run] {rid} reproduces {rep['target_id']} ({rep['outcome']}, {rep['coverage']})")
        elif valid_reports:
            prepared = [
                {
                    **rep,
                    "source_record_id": rid,
                    "library_id": rep["library_id"] if rep["library_id"] in resolver.by_id else rid,
                    "source_kind": "manifest",
                }
                for rep in valid_reports
            ]
            with c.cursor() as cur:
                citation_db.upsert_reproductions(prepared, cursor=cur)
                citation_db.prune_manifest_reproductions(
                    source_record_id=rid,
                    keep_keys=[(rep["target_id"], rep["artifact_url"]) for rep in prepared],
                    cursor=cur,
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
                    "eligible": is_diverged_fork(info),
                    "evidence_url": str(r.get("evidence_url") or (r.get("parsed") or {}).get("evidence_url") or ""),
                    "extractor": r["extractor"],
                    "confidence": conf,
                    "context": "",
                    "cited_at": cited_at,
                })
            # Upsert citation edges directly so syncing reproductions never overwrites normal extractor record_references indexes.
            synced_edges += citation_db.upsert_citations(cit_rows, mode="enrich", dry_run=dry_run)

    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}Synced {synced_missions} missions, {synced_reps} reproductions, {synced_edges} citation edges ({indexed_targets} new arXiv targets).")
    return 0
