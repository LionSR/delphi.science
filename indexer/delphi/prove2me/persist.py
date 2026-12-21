"""Postgres persistence, record-linked mission lookup, and stale mission pruning for Prove2Me sync."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from psycopg.types.json import Jsonb

import delphi.db.store as store

from .urls import merge_formalizations_list, mission_id_from_url, stale_prove2me_keys


def _record_linked_prove2me_missions(c: Any) -> dict[str, list[str]]:
    """Finds Prove2me mission IDs already referenced in indexed records' formalizations[] (e.g. Hexagon prove2Url)."""
    by_mission: dict[str, list[str]] = {}
    rows = c.execute(
        """
        SELECT f.id, elem
        FROM open_index.record_resources f
        JOIN open_index.records r ON r.id = f.id
        CROSS JOIN LATERAL jsonb_array_elements_text(
          CASE WHEN jsonb_typeof(f.formalizations) = 'array' THEN f.formalizations ELSE '[]'::jsonb END
        ) AS elem
        WHERE NOT r.gone AND f.formalizations IS NOT NULL AND elem ILIKE '%prove2.me/missions/%'
        """
    ).fetchall()
    for record_id, url in rows:
        mid = mission_id_from_url(url)
        if not mid:
            continue
        lst = by_mission.setdefault(mid, [])
        if record_id not in lst:
            lst.append(record_id)
    return by_mission


def _patch_record_formalization(cur: Any, target_id: str, artifact_url: str, mark_verified: bool) -> bool:
    """Monotonically updates formalized/verified/formalizations on both open_index.records and open_index.entries."""
    return store.add_record_formalization(cur, target_id, artifact_url, mark_verified=mark_verified)


def _persist_reports(c: Any, reports: list[dict[str, Any]], *, dry_run: bool = False) -> tuple[int, int, int]:
    """Batch-upserts formal verification reports into reproductions, and persists flags/links to entries and records."""
    if not reports:
        return 0, 0, 0
    if dry_run:
        return len(reports), sum(1 for r in reports if r.get("mark_formalized")), 0

    import delphi.core.schema as schema

    by_target: dict[str, list[dict[str, Any]]] = {}
    for rep in reports:
        by_target.setdefault(rep["target_id"], []).append(rep)
    target_ids = sorted(by_target)

    # 1. Prefetch existing reproductions, entries, and records in 3 bulk queries.
    existing_repros: dict[tuple[str, str], tuple[str, str, str, Any, bool]] = {}
    for row in c.execute(
        """
        SELECT target_id, artifact_url, coverage, outcome, discrepancy, metrics, verified
        FROM open_index.reproductions
        WHERE source_record_id IS NULL AND target_id = ANY(%s)
        """,
        [target_ids],
    ).fetchall():
        existing_repros[(row[0], row[1])] = (row[2], row[3], row[4], row[5], bool(row[6]))

    existing_entries: dict[str, tuple[int, dict[str, Any]]] = {
        row[0]: (int(row[1]), row[2])
        for row in c.execute(
            "SELECT id, version, entry FROM open_index.entries WHERE id = ANY(%s)",
            [target_ids],
        ).fetchall()
        if isinstance(row[2], dict)
    }

    existing_records: dict[str, tuple[bool, bool, dict[str, Any]]] = {
        row[0]: (bool(row[1]), bool(row[2]), row[3])
        for row in c.execute(
            "SELECT id, formalized, verified, record FROM open_index.records WHERE id = ANY(%s)",
            [target_ids],
        ).fetchall()
        if isinstance(row[3], dict)
    }

    # 2. Compute exact minimal diffs so repeat daily syncs skip unchanged rows.
    repro_writes: list[dict[str, Any]] = []
    entry_writes: list[tuple[str, int, dict[str, Any]]] = []
    record_writes: list[tuple[str, bool, dict[str, Any], str]] = []

    for tid in target_ids:
        target_reps = by_target[tid]
        for rep in target_reps:
            cur_rep = existing_repros.get((tid, rep["artifact_url"]))
            want = (rep["coverage"], rep["outcome"], rep["discrepancy"], rep["metrics"], bool(rep["verified"]))
            if cur_rep != want:
                repro_writes.append(rep)

        mark_formal = any(r.get("mark_formalized") for r in target_reps)
        mark_verified = any(r.get("mark_verified") for r in target_reps)
        urls = [r["artifact_url"] for r in target_reps if r.get("mark_formalized") and r.get("artifact_url")]
        if not mark_formal:
            continue

        if tid in existing_entries:
            ver, entry = existing_entries[tid]
            next_forms = list(entry.get("formalizations") or [])
            for u in urls:
                next_forms = merge_formalizations_list(next_forms, u)
            next_entry = {**entry, "formalized": True, "formalizations": next_forms}
            if mark_verified:
                next_entry["verified"] = True
            if (
                next_entry.get("formalized") != entry.get("formalized")
                or next_entry.get("verified") != entry.get("verified")
                or next_entry.get("formalizations") != entry.get("formalizations")
            ):
                if not schema.problems(next_entry, {"$ref": "#/components/schemas/Entry"}, tid):
                    entry_writes.append((tid, ver, next_entry))

        if tid in existing_records:
            cur_form, cur_ver, rec = existing_records[tid]
            next_forms = list(rec.get("formalizations") or [])
            for u in urls:
                next_forms = merge_formalizations_list(next_forms, u)
            patch: dict[str, Any] = {"formalized": True, "formalizations": next_forms}
            next_ver = cur_ver or mark_verified
            if next_ver:
                patch["verified"] = True
            if (
                not cur_form
                or next_ver != cur_ver
                or rec.get("formalizations") != next_forms
                or not rec.get("formalized")
                or (next_ver and not rec.get("verified"))
            ):
                merged = {**rec, **patch}
                chash = hashlib.sha256(json.dumps(merged, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
                record_writes.append((tid, next_ver, patch, chash))

    # 3. Apply changes in bounded batches of 100.
    batch_size = 100
    synced = entries_patched = records_patched = 0
    with c.cursor() as cur:
        for i in range(0, len(repro_writes), batch_size):
            chunk = repro_writes[i : i + batch_size]
            cur.execute(
                """
                INSERT INTO open_index.reproductions
                  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                   compute, runtime, metrics, source_kind, verified)
                SELECT t.target_id, NULL, NULL, t.artifact_url, t.coverage, t.outcome, t.discrepancy,
                       '', '', t.metrics, 'manifest', t.verified
                FROM unnest(
                  %s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::jsonb[], %s::boolean[]
                ) AS t(target_id, artifact_url, coverage, outcome, discrepancy, metrics, verified)
                ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
                DO UPDATE SET coverage = excluded.coverage, outcome = excluded.outcome,
                  discrepancy = excluded.discrepancy, metrics = excluded.metrics,
                  verified = excluded.verified, updated_at = now()
                """,
                [
                    [r["target_id"] for r in chunk],
                    [r["artifact_url"] for r in chunk],
                    [r["coverage"] for r in chunk],
                    [r["outcome"] for r in chunk],
                    [r["discrepancy"] for r in chunk],
                    [Jsonb(r["metrics"]) for r in chunk],
                    [bool(r["verified"]) for r in chunk],
                ],
            )
            synced += len(chunk)

        for i in range(0, len(entry_writes), batch_size):
            chunk = entry_writes[i : i + batch_size]
            cur.execute(
                """
                UPDATE open_index.entries e
                   SET entry = u.entry,
                       version = e.version + 1,
                       updated_at = now()
                  FROM unnest(%s::text[], %s::int[], %s::jsonb[]) AS u(id, ver, entry)
                 WHERE e.id = u.id AND e.version = u.ver
                """,
                [
                    [x[0] for x in chunk],
                    [x[1] for x in chunk],
                    [Jsonb(x[2]) for x in chunk],
                ],
            )
            entries_patched += cur.rowcount

        for i in range(0, len(record_writes), batch_size):
            chunk = record_writes[i : i + batch_size]
            cur.execute(
                """
                UPDATE open_index.records r
                   SET formalized = true,
                       verified = (r.verified OR u.ver),
                       record = r.record || u.patch,
                       content_hash = u.chash
                  FROM unnest(%s::text[], %s::boolean[], %s::jsonb[], %s::text[]) AS u(id, ver, patch, chash)
                 WHERE r.id = u.id
                """,
                [
                    [x[0] for x in chunk],
                    [x[1] for x in chunk],
                    [Jsonb(x[2]) for x in chunk],
                    [x[3] for x in chunk],
                ],
            )
            records_patched += cur.rowcount

    return synced, records_patched, entries_patched


def _prune_stale_prove2me_missions(
    c: Any,
    emitted_keys: set[tuple[str, str]],
    *,
    dry_run: bool = False,
) -> int:
    """Deletes stale Prove2Me mission reproduction rows absent from a complete, error-free sync."""
    if dry_run or not emitted_keys:
        return 0
    existing = [
        (str(r[0]), str(r[1]))
        for r in c.execute(
            """
            SELECT target_id, artifact_url
            FROM open_index.reproductions
            WHERE source_kind = 'manifest'
              AND metrics->>'platform' = 'prove2me'
              AND artifact_url ILIKE '%/missions/%'
            """
        ).fetchall()
    ]
    stale = stale_prove2me_keys(existing, emitted_keys)
    if not stale:
        return 0
    pruned = 0
    with c.cursor() as cur:
        for tid, url in stale:
            cur.execute(
                """
                DELETE FROM open_index.reproductions
                WHERE source_kind = 'manifest'
                  AND metrics->>'platform' = 'prove2me'
                  AND target_id = %s AND artifact_url = %s
                """,
                [tid, url],
            )
            pruned += cur.rowcount
    c.commit()
    return pruned
