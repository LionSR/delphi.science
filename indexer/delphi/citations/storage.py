"""Shared-README umbrella repo guards, citation-row builder, and transactional batch upserts."""

from __future__ import annotations

import argparse
import re
import time
from collections import Counter
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

import delphi.core as CC
import delphi.db.citations as citation_db
import delphi.db.store as store

from .resolver import Resolver, load_resolver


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


# Text read from a PDF can hold NUL characters and halves of surrogate pairs, which Postgres refuses.
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def _storable(value: Any) -> Any:
    """The value with every character Postgres refuses replaced by a space."""
    if isinstance(value, str):
        return _UNSTORABLE.sub(" ", value)
    if isinstance(value, dict):
        return {k: _storable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_storable(v) for v in value]
    return value


def upsert_batch(
    refs: list[dict[str, Any]],
    resolver: Resolver,
    dry_run: bool,
    *,
    shared_repos: set[str] | frozenset[str] = frozenset(),
) -> tuple[int, int]:
    if not refs:
        return 0, 0
    refs = _storable(refs)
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
                    citation_db.upsert_citations(cit_payload, mode="enrich", cursor=cur)
            break
        except (psycopg.OperationalError, psycopg.errors.ReadOnlySqlTransaction):
            store.reset()
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    return len(ref_payload), len(cit_payload)


def sync_internal_links(resolver: Resolver, dry_run: bool) -> int:
    """Syncs curated record.discussion[] (indexed follow-up papers) and record.formalizes[] into open_index.citations."""
    c = store.conn()
    cit_rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    disc_rows = c.execute(
        """
        SELECT r.id AS cited_id, d->>'record' AS citing_id, coalesce(d->>'stance', '') AS stance,
               coalesce(d->>'date', '') AS d_date, left(coalesce(d->>'text', ''), 280) AS snippet
        FROM open_index.records r, jsonb_array_elements(r.record->'discussion') d
        WHERE r.discussed > 0 AND coalesce(d->>'record', '') <> ''
        """
    ).fetchall()
    stance_to_rel = {"extends": "extends", "simplifies": "extends", "confirms": "cites", "solves": "cites"}
    for cited_id, citing_id, stance, d_date, snippet in disc_rows:
        if citing_id == cited_id or citing_id not in resolver.by_id or cited_id not in resolver.by_id:
            continue
        rel = stance_to_rel.get(stance, "cites")
        key = (citing_id, cited_id, rel)
        if key in seen:
            continue
        seen.add(key)
        cited_at = d_date if re.match(r"^\d{4}-\d{2}-\d{2}$", d_date) else None
        cit_rows.append(
            build_citation_row(
                citing_id=citing_id,
                cited_id=cited_id,
                relation=rel,
                extractor="discussion",
                confidence=1.0,
                resolver=resolver,
                context=snippet,
                cited_at=cited_at,
            )
        )

    form_rows = c.execute(
        """
        SELECT r.id AS citing_id, f->>'record' AS cited_id, coalesce(f->>'relationship', 'formalizes') AS rel
        FROM open_index.records r, jsonb_array_elements(r.record->'formalizes') f
        WHERE r.source IN ('formal-conjectures', 'lean')
          AND jsonb_typeof(r.record->'formalizes') = 'array'
          AND coalesce(f->>'record', '') <> ''
        """
    ).fetchall()
    for citing_id, cited_id, rel in form_rows:
        if citing_id == cited_id or citing_id not in resolver.by_id or cited_id not in resolver.by_id:
            continue
        if rel not in CC.VALID_RELATIONS:
            rel = "formalizes"
        key = (citing_id, cited_id, rel)
        if key in seen:
            continue
        seen.add(key)
        cit_rows.append(
            build_citation_row(
                citing_id=citing_id,
                cited_id=cited_id,
                relation=rel,
                extractor="formalizes",
                confidence=1.0,
                resolver=resolver,
            )
        )

    if cit_rows and not dry_run:
        citation_db.upsert_citations(cit_rows, mode="ignore")
    return len(cit_rows)


def cmd_resolve(args: argparse.Namespace) -> int:
    print("Loading record index...", flush=True)
    resolver = load_resolver()
    internal_n = sync_internal_links(resolver, args.dry_run)
    print(f"Synced {internal_n} curated discussion/formalizes citation edges.", flush=True)

    # Paginate unresolved references by primary key (citing_id, ref_index) to avoid pooler SSL timeouts.
    rows: list[tuple[Any, ...]] = []
    last_key: tuple[str, int] | None = None
    batch_size = 25000
    while True:
        batch = None
        for attempt in range(3):
            try:
                c = store.conn()
                if last_key is None:
                    batch = c.execute(
                        """
                        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
                               target_id, target_url, relation, extractor
                        FROM open_index.record_references
                        WHERE resolved_id IS NULL
                        ORDER BY citing_id, ref_index
                        LIMIT %s
                        """,
                        [batch_size],
                    ).fetchall()
                else:
                    batch = c.execute(
                        """
                        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
                               target_id, target_url, relation, extractor
                        FROM open_index.record_references
                        WHERE resolved_id IS NULL AND (citing_id, ref_index) > (%s, %s)
                        ORDER BY citing_id, ref_index
                        LIMIT %s
                        """,
                        [last_key[0], last_key[1], batch_size],
                    ).fetchall()
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < batch_size:
            break
        last_key = (batch[-1][0], batch[-1][1])

    print(f"Checking {len(rows):,} unresolved references...", flush=True)
    updates = []
    cit_rows = []
    seen: set[tuple[str, str, str]] = set()
    by_method: Counter[str] = Counter()
    for citing_id, ref_index, raw_text, p_title, p_doi, target_id, target_url, relation, extractor in rows:
        parsed = {k: v for k, v in (("title", p_title), ("doi", p_doi)) if v}
        ref = {"citing_id": citing_id, "raw_text": raw_text, "parsed": parsed, "target_id": target_id, "target_url": target_url}
        targets = resolver.resolve_all(ref)
        if not targets:
            continue
        resolved_id, method, conf = targets[0]
        by_method[method or "unknown"] += 1
        updates.append({"resolved_id": resolved_id, "match_method": method, "confidence": conf, "citing_id": citing_id, "ref_index": ref_index})
        for target_rid, _t_method, t_conf in targets:
            key = (citing_id, target_rid, relation)
            if key not in seen:
                seen.add(key)
                cit_rows.append(
                    build_citation_row(
                        citing_id=citing_id,
                        cited_id=target_rid,
                        relation=relation,
                        extractor=extractor,
                        confidence=t_conf,
                        resolver=resolver,
                    )
                )

    multi_url_rows: list[tuple[Any, ...]] = []
    for attempt in range(3):
        try:
            multi_url_rows = store.conn().execute(
                """
                SELECT citing_id, raw_text, target_url, resolved_id, relation, extractor
                FROM open_index.record_references
                WHERE resolved_id IS NOT NULL
                  AND raw_text LIKE '%http%http%'
                """
            ).fetchall()
            break
        except Exception:
            store.reset()
            if attempt == 2:
                raise
    extra_multi = 0
    for citing_id, raw_text, target_url, primary_resolved, relation, extractor in multi_url_rows:
        for target_rid, _t_method, t_conf in resolver.resolve_all({
            "citing_id": citing_id,
            "raw_text": raw_text,
            "target_url": target_url,
            "target_id": primary_resolved,
            "parsed": {},
        }):
            if target_rid == primary_resolved:
                continue
            key = (citing_id, target_rid, relation)
            if key not in seen:
                seen.add(key)
                extra_multi += 1
                cit_rows.append(
                    build_citation_row(
                        citing_id=citing_id,
                        cited_id=target_rid,
                        relation=relation,
                        extractor=extractor,
                        confidence=t_conf,
                        resolver=resolver,
                    )
                )

    print(
        f"Newly resolved: {len(updates):,} refs (+{extra_multi:,} secondary multi-URL targets) "
        f"-> {len(cit_rows):,} citation edges ({dict(by_method)})",
        flush=True,
    )
    if args.dry_run:
        pruned = prune_shared_readme_citations(True)
        if pruned:
            print(f"[dry-run] Would prune {pruned:,} shared umbrella readme_url citation edges.", flush=True)
        return 0
    if not updates and not cit_rows:
        pruned = prune_shared_readme_citations(False)
        if pruned:
            print(f"Pruned {pruned:,} shared umbrella readme_url citation edges.", flush=True)
        return 0
    for i in range(0, len(updates), 1000):
        chunk = updates[i : i + 1000]
        for attempt in range(3):
            try:
                with store.conn().cursor() as cur:
                    cur.execute(
                        """
                        UPDATE open_index.record_references r
                        SET resolved_id = x.resolved_id, match_method = x.match_method, confidence = x.confidence
                        FROM jsonb_to_recordset(%s::jsonb) AS x(
                          citing_id text, ref_index integer, resolved_id text, match_method text, confidence real
                        )
                        WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index
                        """,
                        [Jsonb(chunk)],
                    )
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
    for i in range(0, len(cit_rows), 1000):
        citation_db.upsert_citations(cit_rows[i : i + 1000], mode="ignore")
    print("Applied updates to database.", flush=True)
    pruned = prune_shared_readme_citations(args.dry_run)
    if pruned:
        print(f"Pruned {pruned:,} shared umbrella readme_url citation edges.", flush=True)
    return 0
