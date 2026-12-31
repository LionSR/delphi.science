"""Unified Postgres persistence for open_index.citations, open_index.reproductions, and unresolved repo queries."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from typing import Any

from psycopg.types.json import Jsonb

from delphi.core.constants import DEDICATED_MONOREPOS
from delphi.core.identity import is_catalog_repo, is_non_research_infra
from delphi.core.openalex import oa_short
from delphi.db import store


def unresolved_cited_github_repos(
    min_cites: int,
    limit: int,
    *,
    exclude_stored: set[str] | None = None,
    exclude_repos: set[str] | None = None,
) -> list[tuple[str, int, int]]:
    """Returns unresolved research GitHub repos cited by >= min_cites distinct works as (owner/repo, n_citing, n_refs)."""
    rows = store.conn().execute(
        """
        SELECT target_id, count(distinct citing_id) AS n_citing, count(*) AS n_refs
        FROM open_index.record_references
        WHERE resolved_id IS NULL AND target_id LIKE 'github/%%'
        GROUP BY 1
        HAVING count(distinct citing_id) >= %s
        ORDER BY 2 DESC, 3 DESC, 1
        """,
        [min_cites],
    ).fetchall()
    stored_low = {s.lower() for s in exclude_stored} if exclude_stored else set()
    claimed_low = {r.lower() for r in exclude_repos} if exclude_repos else set()
    out: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    for tid, n_cit, n_ref in rows:
        if stored_low and tid.lower() in stored_low:
            continue
        repo = tid[7:].replace("__", "/", 1)
        if "/" not in repo or repo.lower() in seen or repo.lower() in claimed_low:
            continue
        if is_non_research_infra(repo) or repo.lower() in DEDICATED_MONOREPOS or is_catalog_repo(repo):
            continue
        seen.add(repo.lower())
        out.append((repo, int(n_cit), int(n_ref)))
        if len(out) >= limit:
            break
    return out


# ---- Unified open_index.citations SQL persistence ----

_CIT_SQL_BASE = """
INSERT INTO open_index.citations
  (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
   citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at)
SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
       citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at
FROM jsonb_to_recordset(%s::jsonb) AS x(
  citing_key text, citing_id text, citing_source text, cited_id text, relation text,
  same_group boolean, eligible boolean, evidence_url text,
  citing_title text, citing_authors text, citing_url text,
  extractor text, confidence real, context text, cited_at date
)
"""

_CIT_CONFLICT_SQL = {
    "ignore": "ON CONFLICT (citing_key, cited_id, relation) DO NOTHING",
    "enrich": """ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
      citing_id    = coalesce(excluded.citing_id, open_index.citations.citing_id),
      same_group   = excluded.same_group,
      eligible     = excluded.eligible,
      evidence_url = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url),
      confidence   = greatest(open_index.citations.confidence, excluded.confidence),
      cited_at     = coalesce(excluded.cited_at, open_index.citations.cited_at)""",
    "external": """ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
      citing_id      = coalesce(excluded.citing_id, open_index.citations.citing_id),
      same_group     = excluded.same_group,
      eligible       = excluded.eligible,
      evidence_url   = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url),
      confidence     = greatest(open_index.citations.confidence, excluded.confidence),
      context        = CASE WHEN open_index.citations.context = '' THEN excluded.context ELSE open_index.citations.context END,
      citing_title   = CASE WHEN open_index.citations.citing_title = '' THEN excluded.citing_title ELSE open_index.citations.citing_title END,
      citing_authors = CASE WHEN open_index.citations.citing_authors = '' THEN excluded.citing_authors ELSE open_index.citations.citing_authors END,
      citing_url     = CASE WHEN open_index.citations.citing_url = '' THEN excluded.citing_url ELSE open_index.citations.citing_url END,
      cited_at       = coalesce(excluded.cited_at, open_index.citations.cited_at)""",
}


def _normalize_citation_row(row: dict[str, Any]) -> dict[str, Any]:
    citing_key = str(row["citing_key"] or "").strip()
    if re.match(r"^https?://openalex\.org/W\d+", citing_key, re.I):
        citing_key = f"openalex/{oa_short(citing_key)}"
    cited_at = row.get("cited_at")
    if isinstance(cited_at, dt.datetime):
        cited_at = cited_at.date().isoformat()
    elif isinstance(cited_at, dt.date):
        cited_at = cited_at.isoformat()
    return {
        "citing_key": citing_key,
        "citing_id": row.get("citing_id"),
        "citing_source": row.get("citing_source") or citing_key.split("/", 1)[0],
        "cited_id": row["cited_id"],
        "relation": row.get("relation") or "cites",
        "same_group": bool(row.get("same_group", False)),
        "eligible": bool(row.get("eligible", True)),
        "evidence_url": str(row.get("evidence_url") or ""),
        "citing_title": str(row.get("citing_title") or ""),
        "citing_authors": str(row.get("citing_authors") or ""),
        "citing_url": str(row.get("citing_url") or ""),
        "extractor": str(row.get("extractor") or ""),
        "confidence": float(row.get("confidence", 1.0)),
        "context": str(row.get("context") or ""),
        "cited_at": cited_at,
    }


def upsert_citations(
    rows: list[dict[str, Any]],
    *,
    mode: str = "enrich",
    dry_run: bool = False,
    cursor: Any = None,
) -> int:
    """Single schema-consistent upsert into open_index.citations with retry on transient pooler drops."""
    if not rows:
        return 0
    if dry_run:
        return len(rows)
    if mode not in _CIT_CONFLICT_SQL:
        raise ValueError(f"unknown upsert_citations mode: {mode}")
    payload = [_normalize_citation_row(r) for r in rows]
    sql = _CIT_SQL_BASE + _CIT_CONFLICT_SQL[mode]
    if cursor is not None:
        cursor.execute(sql, [Jsonb(payload)])
        return len(payload)
    store.retrying(lambda conn: conn.execute(sql, [Jsonb(payload)]))
    return len(payload)


_REFERENCE_UPSERT_SQL = """
INSERT INTO open_index.record_references
  (citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence)
SELECT citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence
FROM jsonb_to_recordset(%s::jsonb) AS x(
  citing_id text, ref_index integer, raw_text text, parsed jsonb, target_id text, target_url text,
  resolved_id text, relation text, extractor text, match_method text, confidence real
)
ON CONFLICT (citing_id, ref_index) DO UPDATE SET
  raw_text = excluded.raw_text,
  parsed = excluded.parsed,
  target_id = excluded.target_id,
  target_url = excluded.target_url,
  resolved_id = coalesce(excluded.resolved_id, open_index.record_references.resolved_id),
  relation = excluded.relation,
  extractor = excluded.extractor,
  match_method = coalesce(excluded.match_method, open_index.record_references.match_method),
  confidence = excluded.confidence,
  extracted_at = now()
"""


def upsert_references(rows: list[dict[str, Any]]) -> None:
    """Upserts references read from a paper into open_index.record_references. A match found earlier is kept."""
    store.retrying(lambda conn: conn.execute(_REFERENCE_UPSERT_SQL, [Jsonb(rows)]))


# ---- Unified open_index.reproductions SQL persistence ----

# A result its own author reported stays verified, once someone else verified it, until its outcome changes.
_REPRO_VERIFIED_SQL = """(excluded.verified OR (
    coalesce(excluded.metrics->>'status', '') = 'reported' AND open_index.reproductions.verified
    AND open_index.reproductions.outcome = excluded.outcome))"""

_REPRO_CONFLICT_SQL = f"""ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
DO UPDATE SET
  library_id  = excluded.library_id,
  coverage    = excluded.coverage,
  outcome     = excluded.outcome,
  discrepancy = excluded.discrepancy,
  compute     = excluded.compute,
  runtime     = excluded.runtime,
  metrics     = excluded.metrics,
  verified    = {_REPRO_VERIFIED_SQL},
  updated_at  = now()
"""

_REPRO_UPSERT_SQL = """
INSERT INTO open_index.reproductions
  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
   compute, runtime, metrics, source_kind, verified)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
""" + _REPRO_CONFLICT_SQL


_REPRO_UPSERT_BATCH_SQL = """
INSERT INTO open_index.reproductions
  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
   compute, runtime, metrics, source_kind, verified)
SELECT
  x.target_id, x.source_record_id, x.library_id, x.artifact_url, x.coverage, x.outcome,
  x.discrepancy, x.compute, x.runtime, x.metrics, x.source_kind, x.verified
FROM jsonb_to_recordset(%s::jsonb) AS x(
  target_id text, source_record_id text, library_id text, artifact_url text,
  coverage text, outcome text, discrepancy text, compute text, runtime text,
  metrics jsonb, source_kind text, verified boolean
)
""" + _REPRO_CONFLICT_SQL


def _normalize_repro_row(rep: dict[str, Any]) -> dict[str, Any]:
    return {
        "target_id": rep["target_id"],
        "source_record_id": rep.get("source_record_id"),
        "library_id": rep.get("library_id"),
        "artifact_url": rep["artifact_url"],
        "coverage": str(rep.get("coverage") or ""),
        "outcome": rep["outcome"],
        "discrepancy": str(rep.get("discrepancy") or ""),
        "compute": str(rep.get("compute") or ""),
        "runtime": str(rep.get("runtime") or ""),
        "metrics": rep.get("metrics") or {},
        "source_kind": str(rep.get("source_kind") or "manifest"),
        "verified": bool(rep.get("verified", False)),
    }


def existing_rich_formal_pairs(
    conn: Any,
    *,
    fallback_syncs: Iterable[str] = ("lean-links", "formalizes-backfill"),
) -> set[tuple[str, str]]:
    """Returns `(target_id, source_record_id)` pairs already backed by a curated/corpus formal row.

    Fallback linkers (`lean-links`, `formalizes-backfill`) check this set so they never emit a
    lower-grade duplicate pointing at a different URL (e.g. repo root vs specific theorem file).
    """
    excluded = ["", *[str(s) for s in fallback_syncs if s]]
    return {
        (tid, srid)
        for tid, srid in conn.execute(
            """
            SELECT target_id, source_record_id
            FROM open_index.reproductions
            WHERE source_record_id IS NOT NULL
              AND metrics->>'kind' = 'formal'
              AND coalesce(metrics->>'sync', '') <> ALL(%s)
            """,
            [excluded],
        ).fetchall()
    }


def upsert_reproductions(
    rows: list[dict[str, Any]],
    *,
    cursor: Any = None,
    dry_run: bool = False,
    only_overwrite_sync: str | None = None,
    batch_size: int = 500,
) -> int:
    """Schema-consistent upsert into open_index.reproductions for repo manifests and external verifiers.

    When `only_overwrite_sync` is given, conflicting rows are updated only when their existing
    `metrics->>'sync'` is empty or matches `only_overwrite_sync` (so fallback syncs never clobber
    richer curated/manifest rows). Batches multi-row payloads via `jsonb_to_recordset` so syncing
    thousands of formalization rows completes in seconds.
    """
    if not rows:
        return 0
    if dry_run:
        return len(rows)

    def _run(cur: Any) -> int:
        if len(rows) == 1:
            norm = _normalize_repro_row(rows[0])
            sql = (
                _REPRO_UPSERT_SQL
                + "WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)\n"
                if only_overwrite_sync
                else _REPRO_UPSERT_SQL
            )
            params: list[Any] = [
                norm["target_id"], norm["source_record_id"], norm["library_id"], norm["artifact_url"],
                norm["coverage"], norm["outcome"], norm["discrepancy"], norm["compute"],
                norm["runtime"], Jsonb(norm["metrics"]), norm["source_kind"], norm["verified"],
            ]
            if only_overwrite_sync:
                params.append(only_overwrite_sync)
            cur.execute(sql, params)
            return cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 1

        # Deduplicate on the unique conflict key within the batch (Postgres rejects duplicate keys in one INSERT).
        dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
        for rep in rows:
            norm = _normalize_repro_row(rep)
            dedup[(norm["target_id"], norm["source_record_id"] or "", norm["artifact_url"])] = norm
        payload = list(dedup.values())
        sql = (
            _REPRO_UPSERT_BATCH_SQL
            + "WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)\n"
            if only_overwrite_sync
            else _REPRO_UPSERT_BATCH_SQL
        )
        written = 0
        for i in range(0, len(payload), batch_size):
            chunk = payload[i : i + batch_size]
            params_b: list[Any] = [Jsonb(chunk)]
            if only_overwrite_sync:
                params_b.append(only_overwrite_sync)
            cur.execute(sql, params_b)
            written += cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else len(chunk)
        return written

    if cursor is not None:
        return _run(cursor)
    with store.conn().cursor() as cur:
        return _run(cur)


def drop_superseded_reproductions(cursor: Any, rows: list[dict[str, Any]], syncs: list[str]) -> int:
    """Deletes what these automatic syncs linked between the same target and source as one of `rows`, a curated report."""
    dropped = 0
    for row in rows:
        if row["source_record_id"]:
            cursor.execute(
                """
                DELETE FROM open_index.reproductions
                WHERE target_id = %s AND source_record_id = %s
                  AND artifact_url <> %s
                  AND coalesce(metrics->>'sync', '') = ANY(%s)
                """,
                [row["target_id"], row["source_record_id"], row["artifact_url"], syncs],
            )
            dropped += cursor.rowcount or 0
    return dropped


def prune_manifest_reproductions(
    *,
    keep_keys: Iterable[tuple[str, str]],
    cursor: Any,
    source_record_id: str | None = None,
    platform: str | None = None,
) -> int:
    """Removes stale manifest rows in open_index.reproductions for one source repository or external platform."""
    if bool(source_record_id) == bool(platform):
        raise ValueError("pass exactly one of source_record_id or platform")
    keep = [f"{tid}\t{url}" for tid, url in keep_keys]
    if source_record_id:
        cursor.execute(
            """
            DELETE FROM open_index.reproductions
            WHERE source_record_id = %s AND source_kind = 'manifest'
              AND NOT ((target_id || E'\\t' || artifact_url) = ANY(%s))
            """,
            [source_record_id, keep],
        )
    else:
        cursor.execute(
            """
            DELETE FROM open_index.reproductions
            WHERE source_kind = 'manifest' AND metrics->>'platform' = %s
              AND NOT ((target_id || E'\\t' || artifact_url) = ANY(%s))
            """,
            [platform, keep],
        )
    return int(cursor.rowcount or 0)
