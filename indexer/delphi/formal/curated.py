"""Primary-source-verified curated Lean 4 formalizations manifest expansion and Postgres sync.

Manifest format (`indexer/curated_formalizations.json`):
- `repos`: per-repository metadata defaults (`source_record_id`, `repo`, `branch`, `toolchain`,
  `audit_url`, `platform`, `platform_label`, `evidence`), so updating a library's toolchain or audit
  URL edits a single place instead of every theorem link.
- `links`: concise theorem-level links specifying `repo`, `target_id`, `file` (or explicit
  `artifact_url`), `coverage`, and `goal_titles`, with optional per-link overrides (including
  `audit_url: null` to suppress a repo-level audit URL).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import delphi.core as CC
import delphi.db.citations as citation_db
from delphi.formal.discrepancies import (
    CURATED_DISCREPANCIES_MANIFEST,
    attach_discrepancies_to_report,
    load_discrepancy_manifest,
)

CURATED_SYNC_TAG = "curated-formalization"
CURATED_MANIFEST = CC.HERE / "curated_formalizations.json"
SUPERSEDED_SYNCS = ("lean-links", "formalizes-backfill")


def expand_curated_manifest(
    raw: dict[str, Any] | list[dict[str, Any]],
    *,
    discrepancies_by_key: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Normalizes the compact `{repos, links}` manifest (or a flat list) into reproduction reports."""
    if isinstance(raw, list):
        return [dict(item) for item in raw]
    if not isinstance(raw, dict):
        raise ValueError("curated formalizations manifest must be a JSON object or list")

    repos = raw.get("repos") or {}
    links = raw.get("links") or []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for link in links:
        repo_key = str(link["repo"])
        if repo_key not in repos:
            raise ValueError(f"curated link references unknown repo {repo_key!r}")
        rdef = repos[repo_key]
        gh_repo = str(rdef.get("repo") or repo_key)
        branch = str(link.get("branch") or rdef.get("branch") or "main")
        fpath = str(link.get("file") or "").lstrip("/")
        artifact_url = str(link.get("artifact_url") or (f"https://github.com/{gh_repo}/blob/{branch}/{fpath}" if fpath else ""))
        if not artifact_url.startswith("https://"):
            raise ValueError(f"curated link for {link.get('target_id')} lacks a valid https artifact_url")

        target_id = str(link["target_id"])
        pair = (target_id, artifact_url)
        if pair in seen:
            raise ValueError(f"duplicate curated link for {pair!r}")
        seen.add(pair)

        srid = link.get("source_record_id", rdef.get("source_record_id"))
        lib_id = link.get("library_id", rdef.get("library_id", srid))
        verified = bool(link.get("verified", rdef.get("verified", True)))
        audited = bool(link.get("audited", rdef.get("audited", verified)))
        outcome = str(link.get("outcome", "reproduced" if verified else "partial"))
        platform = str(link.get("platform", rdef.get("platform", "github")))
        platform_label = str(link.get("platform_label", rdef.get("platform_label", gh_repo)))
        artifact_label = str(link.get("artifact_label") or (fpath.rsplit("/", 1)[-1] if fpath else platform_label))
        toolchain = link.get("toolchain", rdef.get("toolchain"))
        audit_url = link["audit_url"] if "audit_url" in link else rdef.get("audit_url")
        evidence = list(link.get("evidence", rdef.get("evidence", ["github"])))
        goals = list(link.get("goal_titles") or [])

        metrics: dict[str, Any] = {
            "kind": "formal",
            "sync": CURATED_SYNC_TAG,
            "status": str(link.get("status", "checked" if verified else "linked")),
            "audited": audited,
            "platform": platform,
            "platform_label": platform_label,
            "repo": gh_repo,
            "artifact_label": artifact_label,
            "evidence": evidence,
        }
        if audit_url:
            metrics["audit_url"] = str(audit_url)
        if toolchain:
            metrics["toolchain"] = str(toolchain)
        if goals:
            metrics["goal_titles"] = goals

        report = {
            "target_id": target_id,
            "source_record_id": srid,
            "library_id": lib_id,
            "artifact_url": artifact_url,
            "coverage": CC.clean_text(link["coverage"], 240),
            "outcome": outcome,
            "verified": verified,
            "metrics": metrics,
        }
        if discrepancies_by_key:
            findings = discrepancies_by_key.get((repo_key, target_id)) or discrepancies_by_key.get((gh_repo, target_id))
            if findings:
                report = attach_discrepancies_to_report(report, findings)
        out.append(report)
    return out


def load_curated_reports(
    manifest_path: Path | None = None,
    *,
    discrepancies_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Reads and expands `curated_formalizations.json` (plus calibrated discrepancies) into reproduction reports."""
    path = manifest_path or CURATED_MANIFEST
    raw = json.loads(path.read_text(encoding="utf-8"))
    disc_path = discrepancies_path if discrepancies_path is not None else (
        CURATED_DISCREPANCIES_MANIFEST if manifest_path is None and CURATED_DISCREPANCIES_MANIFEST.exists() else None
    )
    disc_by_key: dict[tuple[str, str], list[dict[str, Any]]] | None = None
    if disc_path is not None and disc_path.exists():
        _, disc_by_key = load_discrepancy_manifest(disc_path)
    return expand_curated_manifest(raw, discrepancies_by_key=disc_by_key)


def sync_curated(
    *,
    manifest_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Syncs curated formalizations into reproductions, citations, records, and entries."""
    import delphi.db.store as store

    entries = load_curated_reports(manifest_path)
    c = store.conn()

    target_ids = sorted({e["target_id"] for e in entries})
    source_ids = sorted({e["source_record_id"] for e in entries if e.get("source_record_id")})
    indexed_targets = {
        r[0]
        for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [target_ids]).fetchall()
    }
    source_meta = {
        r[0]: {"source": r[1], "title": r[2] or "", "authors": r[3] or "", "url": r[4] or ""}
        for r in c.execute(
            "SELECT id, source, title, authors, url FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
            [source_ids],
        ).fetchall()
    }

    valid_reports: list[dict[str, Any]] = []
    cit_rows: list[dict[str, Any]] = []
    formal_pairs: list[tuple[str, str, bool]] = []
    skipped_target = 0

    for rep in entries:
        tid = rep["target_id"]
        if tid not in indexed_targets:
            skipped_target += 1
            print(f"  [skip-missing-target] {tid}", flush=True)
            continue
        srid = rep.get("source_record_id")
        if srid and srid not in source_meta:
            srid = None
        lib_id = rep.get("library_id")
        if lib_id and lib_id not in source_meta:
            lib_id = srid
        row = {**rep, "source_record_id": srid, "library_id": lib_id}
        valid_reports.append(row)
        formal_pairs.append((tid, row["artifact_url"], bool(row["verified"])))
        if srid:
            sm = source_meta[srid]
            cit_rows.append({
                "citing_key": srid,
                "citing_id": srid,
                "citing_source": sm["source"],
                "cited_id": tid,
                "relation": "formalizes",
                "same_group": False,
                "eligible": True,
                "extractor": "curated_formalization",
                "confidence": 1.0,
                "context": row["coverage"][:500],
                "citing_title": sm["title"],
                "citing_authors": sm["authors"],
                "citing_url": sm["url"],
                "evidence_url": row["artifact_url"],
            })
        if dry_run:
            print(f"  [dry-run] {tid} <- {srid or row['artifact_url']} (verified={row['verified']})")

    touched_targets = sorted({r["target_id"] for r in valid_reports})
    superseded = patched = 0

    if not dry_run and valid_reports:
        with c.cursor() as cur:
            # Remove lower-grade duplicates (`lean-links` / `formalizes-backfill`) on the same (target, source).
            for row in valid_reports:
                if row["source_record_id"]:
                    cur.execute(
                        """
                        DELETE FROM open_index.reproductions
                        WHERE target_id = %s AND source_record_id = %s
                          AND artifact_url <> %s
                          AND coalesce(metrics->>'sync', '') = ANY(%s)
                        """,
                        [row["target_id"], row["source_record_id"], row["artifact_url"], list(SUPERSEDED_SYNCS)],
                    )
                    superseded += cur.rowcount or 0
            citation_db.upsert_reproductions(valid_reports, cursor=cur)
            if cit_rows:
                citation_db.upsert_citations(cit_rows, mode="enrich", cursor=cur)
            patched = store.add_record_formalizations(cur, formal_pairs)
            for tid in touched_targets:
                cur.execute("SELECT open_index.refresh_citation_counts(%s)", [tid])
        c.commit()

    stats = {
        "synced": len(valid_reports),
        "papers": len(touched_targets),
        "superseded": superseded,
        "patched": patched,
        "skipped": skipped_target,
    }
    print(
        f"lean-links (curated): synced {stats['synced']} formal verifications across {stats['papers']} papers "
        f"({stats['superseded']} lower-grade duplicates replaced, {stats['patched']} records updated, "
        f"{stats['skipped']} missing targets skipped)."
    )
    return stats
