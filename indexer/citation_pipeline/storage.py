"""Shared-README umbrella repo guards, citation-row builder, and transactional batch upserts."""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

import citation_common as CC
import store

from .resolver import Resolver


def build_citation_row(
    *,
    citing_id: str,
    cited_id: str,
    relation: str,
    extractor: str,
    confidence: float,
    resolver: Resolver,
    eligible: bool | None = None,
    evidence_url: str | None = None,
    context: str = "",
    cited_at: str | None = None,
) -> dict[str, Any]:
    """Builds a canonical open_index.citations row dict with consistent same_group and cited_at metadata."""
    cinfo = resolver.by_id.get(citing_id) or {}
    pub = cinfo.get("published")
    resolved_date = cited_at if cited_at is not None else (pub.isoformat() if hasattr(pub, "isoformat") else (pub or None))
    row: dict[str, Any] = {
        "citing_key": citing_id,
        "citing_id": citing_id,
        "citing_source": cinfo.get("source") or citing_id.split("/", 1)[0],
        "cited_id": cited_id,
        "relation": relation,
        "same_group": resolver.same_group(citing_id, cited_id),
        "extractor": extractor,
        "confidence": confidence,
        "context": context,
        "cited_at": resolved_date,
    }
    if eligible is not None:
        row["eligible"] = eligible
    if evidence_url is not None:
        row["evidence_url"] = evidence_url
    return row


def is_shared_readme_ref(ref: dict[str, Any], shared_repos: set[str] | frozenset[str]) -> bool:
    """True when a readme_url edge comes from a GitHub repo shared by multiple records (umbrella/index repo)."""
    if not shared_repos or ref.get("extractor") != "readme_url":
        return False
    ev = str(ref.get("evidence_url") or (ref.get("parsed") or {}).get("evidence_url") or "")
    gh = CC.norm_gh_repo(ev)
    return bool(gh and gh.lower() in shared_repos)


def load_shared_github_repos(dry_run: bool = False) -> set[str]:
    """Normalized owner/repo strings (lowercase) referenced as the repo/url of 2+ live records."""
    rows = store.conn().execute(
        """
        SELECT coalesce(record->>'repo', '') AS repo, coalesce(url, '') AS url
        FROM open_index.records
        WHERE NOT gone
        """
    ).fetchall()
    counts: Counter[str] = Counter()
    for repo, url in rows:
        gh = CC.norm_gh_repo(repo or url)
        if gh:
            counts[gh.lower()] += 1
    return {gh for gh, n in counts.items() if n >= 2}


def prune_shared_readme_citations(dry_run: bool) -> int:
    """Removes bogus readme_url citation edges emitted from a single README shared by 2+ citing records."""
    c = store.conn()
    if dry_run:
        return int(
            c.execute(
                """
                WITH shared AS (
                  SELECT evidence_url
                  FROM open_index.citations
                  WHERE extractor = 'readme_url' AND evidence_url <> ''
                  GROUP BY evidence_url
                  HAVING count(DISTINCT citing_id) >= 2
                )
                SELECT count(*)::int
                FROM open_index.citations ci
                JOIN shared s ON s.evidence_url = ci.evidence_url
                WHERE ci.extractor = 'readme_url'
                """
            ).fetchone()[0]
        )
    row = c.execute(
        """
        WITH shared AS (
          SELECT evidence_url
          FROM open_index.citations
          WHERE extractor = 'readme_url' AND evidence_url <> ''
          GROUP BY evidence_url
          HAVING count(DISTINCT citing_id) >= 2
        ),
        deleted AS (
          DELETE FROM open_index.citations ci
          USING shared s
          WHERE ci.extractor = 'readme_url' AND ci.evidence_url = s.evidence_url
          RETURNING 1
        )
        SELECT count(*)::int FROM deleted
        """
    ).fetchone()
    return int(row[0] if row else 0)


def upsert_batch(
    refs: list[dict[str, Any]],
    resolver: Resolver,
    dry_run: bool,
    *,
    shared_repos: set[str] | frozenset[str] = frozenset(),
) -> tuple[int, int]:
    if not refs:
        return 0, 0
    ref_payload: list[dict[str, Any]] = []
    cit_payload: list[dict[str, Any]] = []
    seen_refs: set[tuple[str, int]] = set()
    seen_cits: set[tuple[str, str, str]] = set()
    for r in refs:
        rk = (r["citing_id"], r["ref_index"])
        if rk in seen_refs:
            continue
        seen_refs.add(rk)
        resolved_targets = resolver.resolve_all(r)
        resolved_id, match_method, conf = resolved_targets[0] if resolved_targets else (None, None, 1.0)
        ref_payload.append({
            "citing_id": r["citing_id"],
            "ref_index": r["ref_index"],
            "raw_text": r["raw_text"],
            "parsed": r.get("parsed") or {},
            "target_id": r.get("target_id"),
            "target_url": r.get("target_url"),
            "resolved_id": resolved_id,
            "relation": r["relation"],
            "extractor": r["extractor"],
            "match_method": match_method,
            "confidence": conf,
        })
        skip_shared = is_shared_readme_ref(r, shared_repos)
        ev_url = str(r.get("evidence_url") or (r.get("parsed") or {}).get("evidence_url") or "")
        for target_rid, _t_method, t_conf in resolved_targets:
            if target_rid and target_rid != r["citing_id"] and not skip_shared:
                key = (r["citing_id"], target_rid, r["relation"])
                if key not in seen_cits:
                    seen_cits.add(key)
                    cit_payload.append(
                        build_citation_row(
                            citing_id=r["citing_id"],
                            cited_id=target_rid,
                            relation=r["relation"],
                            extractor=r["extractor"],
                            confidence=t_conf,
                            resolver=resolver,
                            eligible=bool(r.get("eligible", True)),
                            evidence_url=ev_url,
                        )
                    )
    if dry_run:
        return len(ref_payload), len(cit_payload)

    for attempt in range(3):
        try:
            with store.conn().cursor() as cur:
                cur.execute(
                    """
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
                    """,
                    [Jsonb(ref_payload)],
                )
                if cit_payload:
                    CC.upsert_citations(cit_payload, mode="enrich", cursor=cur)
            break
        except (psycopg.OperationalError, psycopg.errors.ReadOnlySqlTransaction):
            store.reset()
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    return len(ref_payload), len(cit_payload)
