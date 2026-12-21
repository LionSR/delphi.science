"""OpenAlex scholarly citation sync for human-indexable records."""

from __future__ import annotations

import argparse
import os
from collections import defaultdict
from typing import Any

from psycopg.types.json import Jsonb

import delphi.common as CC
import delphi.db.store as store
from delphi.citations.external import facade_attr

# Re-export canonical OpenAlex parsers from citation_common.
openalex_doi_for_record = CC.openalex_doi_for_record
parse_openalex_work = CC.parse_openalex_work
parse_openalex_citing_work = CC.parse_openalex_citing_work


def _load_doi_targets(
    conn: Any,
    sources: list[str],
    limit: int | None,
) -> tuple[dict[str, list[str]], list[str]]:
    """Loads live records for `sources` and groups them by normalized OpenAlex DOI."""
    doi_for_record = facade_attr("openalex_doi_for_record", openalex_doi_for_record)
    rows = conn.execute(
        """
        SELECT r.id, r.source, coalesce(f.doi, '')
        FROM open_index.records r
        LEFT JOIN open_index.record_resources f ON f.id = r.id
        WHERE NOT r.gone AND r.source = ANY(%s)
        ORDER BY r.published DESC NULLS LAST, r.id
        """,
        [sources],
    ).fetchall()
    doi_to_rids: dict[str, list[str]] = defaultdict(list)
    for rid, src, doi in rows:
        if d := doi_for_record(rid, src, doi):
            doi_to_rids[d].append(rid)
    all_dois = list(doi_to_rids.keys())[:limit] if limit else list(doi_to_rids.keys())
    return doi_to_rids, all_dois


def _fetch_citing_edges(
    summary: dict[str, Any],
    rid: str,
    resolver: Any,
    *,
    max_citing_per_work: int,
    mailto: str,
    cached_json_fn: Any,
) -> list[dict[str, Any]]:
    """Fetches and formats OpenAlex citing works as `open_index.citations` payloads for one target record."""
    cc = facade_attr("CC", CC)
    parse_citing = facade_attr("parse_openalex_citing_work", parse_openalex_citing_work)
    curl = cc.openalex_works_url({
        "filter": f"cites:{summary['id']}",
        "per-page": str(min(50, max_citing_per_work)),
        "sort": "publication_date:desc",
        "select": "id,doi,ids,display_name,publication_date,publication_year,authorships",
        "mailto": mailto,
    })
    cdata = cached_json_fn(curl, "openalex-cites", timeout=20)
    edges: list[dict[str, Any]] = []
    tinfo = resolver.by_id.get(rid) or {}
    for cw in (cdata or {}).get("results") or []:
        parsed_c = parse_citing(cw)
        if not parsed_c or parsed_c["citing_key"] == rid:
            continue
        cid = parsed_c["citing_key"] if parsed_c["citing_key"] in resolver.by_id else None
        same_grp = resolver.same_group(cid, rid) if cid else cc.authors_overlap(
            parsed_c["citing_authors"],
            b_surnames=tinfo.get("surnames") or set(),
            b_full=tinfo.get("full_names") or set(),
        )
        edges.append({
            **parsed_c,
            "citing_id": cid,
            "cited_id": rid,
            "relation": "cites",
            "same_group": same_grp,
            "eligible": True,
            "evidence_url": summary["url"],
            "extractor": "openalex",
            "confidence": 1.0,
            "context": "",
        })
    return edges


def _sync_openalex_chunk(
    chunk: list[str],
    doi_to_rids: dict[str, list[str]],
    resolver: Any,
    *,
    ingest_citing: bool,
    max_citing_per_work: int,
    mailto: str,
    cached_json_fn: Any,
) -> tuple[list[tuple[Any, str]], list[dict[str, Any]]]:
    """Queries OpenAlex for up to 50 DOIs and returns (record_updates, citing_edge_payloads)."""
    cc = facade_attr("CC", CC)
    parse_work = facade_attr("parse_openalex_work", parse_openalex_work)
    url = cc.openalex_works_url({
        "filter": "doi:" + "|".join(f"https://doi.org/{d}" for d in chunk),
        "per-page": "50",
        "select": "id,doi,cited_by_count,ids",
        "mailto": mailto,
    })
    data = cached_json_fn(url, "openalex", timeout=20)
    if not isinstance(data, dict):
        return [], []

    updates: list[tuple[Any, str]] = []
    citing_payload: list[dict[str, Any]] = []
    for work in data.get("results") or []:
        summary = parse_work(work)
        w_doi = cc.normalize_doi(str(work.get("doi") or ""))
        if not summary or w_doi not in doi_to_rids:
            continue
        for rid in doi_to_rids[w_doi]:
            updates.append((Jsonb(summary), rid))
            if ingest_citing and summary["count"] > 0:
                citing_payload.extend(
                    _fetch_citing_edges(
                        summary,
                        rid,
                        resolver,
                        max_citing_per_work=max_citing_per_work,
                        mailto=mailto,
                        cached_json_fn=cached_json_fn,
                    )
                )
    return updates, citing_payload


def _persist_openalex_chunk(
    conn: Any,
    updates: list[tuple[Any, str]],
    citing_payload: list[dict[str, Any]],
    *,
    dry_run: bool,
) -> None:
    """Writes one OpenAlex batch of external_citations summaries and optional citing edges."""
    if dry_run or not updates:
        return
    cc = facade_attr("CC", CC)
    with conn.cursor() as cur:
        cur.executemany("UPDATE open_index.records SET external_citations = %s WHERE id = %s", updates)
        if citing_payload:
            cc.upsert_citations(citing_payload, mode="ignore", cursor=cur)


def cmd_sync_openalex(args: argparse.Namespace) -> int:
    """Syncs OpenAlex scholarly citation counts (and optionally citing edges) for human-indexable records."""
    from delphi.citations.resolver import load_resolver

    store_mod = facade_attr("store", store)
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    resolver = CC.facade_attr("citations", "load_resolver", load_resolver)()
    cached_json_fn = CC.facade_attr("citations", "cached_json", CC.cached_json)
    conn = store_mod.conn()
    doi_to_rids, all_dois = _load_doi_targets(conn, sources, args.limit)
    print(f"Querying OpenAlex for {len(all_dois):,} DOI-addressable records ({', '.join(sources)})...", flush=True)
    if not all_dois:
        return 0

    mailto = os.environ.get("OPENALEX_MAILTO", "admin@delphi.science")
    ingest_citing = bool(args.ingest_citing)
    max_citing = int(args.max_citing_per_work) if ingest_citing else 0
    updated = edges_added = 0
    for i in range(0, len(all_dois), 50):
        chunk = all_dois[i : i + 50]
        updates, citing_payload = _sync_openalex_chunk(
            chunk,
            doi_to_rids,
            resolver,
            ingest_citing=ingest_citing,
            max_citing_per_work=max_citing,
            mailto=mailto,
            cached_json_fn=cached_json_fn,
        )
        updated += len(updates)
        edges_added += len(citing_payload)
        _persist_openalex_chunk(conn, updates, citing_payload, dry_run=bool(args.dry_run))
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}OpenAlex sync complete: {updated:,} records updated, {edges_added:,} citing edges synced.")
    return 0
