"""OpenAlex discovery and Postgres synchronization for author-declared data and code repositories."""

from __future__ import annotations

import datetime as dt
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import delphi.core as CC
import delphi.sources as S
import delphi.sources.base as SB
from delphi.datasets.extract import (
    CACHE,
    REPO_SEARCH_TERMS,
    candidate_record_id,
    enrich_repository_entry,
    extract_repositories,
    merge_repository_links,
)
from delphi.sources.arxiv_html import fetch_arxiv_html


def discover_candidates(since: str, *, max_pages: int, refresh: bool = False) -> list[str]:
    from delphi.citations.arxiv.discover import discover_openalex_candidates

    found = discover_openalex_candidates(
        since=since, queries=REPO_SEARCH_TERMS, max_pages=max_pages, refresh=refresh,
    )
    return sorted(found, reverse=True)


def print_repositories(*, arxiv_ids: list[str], refresh: bool = False) -> int:
    today = dt.date.today().isoformat()
    for aid in arxiv_ids:
        aid = CC.arxiv_key(aid)
        page = fetch_arxiv_html(aid, cache_root=CACHE, refresh=refresh)
        repos = extract_repositories(page or "", extracted_at=today) if page else []
        print(json.dumps({"id": f"arxiv/{aid}", "html": bool(page), "repositories": repos}, ensure_ascii=False, indent=2))
    return 0


def sync_repositories(
    *,
    ids: str | None = None,
    days: int = 14,
    since: str | None = None,
    all_indexed: bool = False,
    max_pages: int = 5,
    limit: int = 500,
    workers: int = 6,
    refresh: bool = False,
    index_repositories: bool = True,
    dry_run: bool = False,
) -> int:
    import delphi.db.store as store
    from delphi.citations.external.arxiv_promote import _upsert_promoted_entry
    from delphi.index import to_item as _to_item


    c = store.conn()
    today = dt.date.today()
    since = since or (today - dt.timedelta(days=days)).isoformat()
    if ids:
        aids = [CC.arxiv_key(a) for a in ids.split(",") if a.strip()]
    elif all_indexed:
        rows = c.execute(
            """
            SELECT id FROM open_index.records
            WHERE source = 'arxiv' AND NOT gone AND (published IS NULL OR published >= %s::date)
            ORDER BY published DESC NULLS LAST, id DESC LIMIT %s
            """,
            [since, limit],
        ).fetchall()
        aids = [rid[6:] for (rid,) in rows]
    else:
        aids = discover_candidates(since, max_pages=max_pages, refresh=refresh)
    aids = list(dict.fromkeys(aids))[: limit]
    record_ids = [f"arxiv/{aid}" for aid in aids]
    rows = c.execute(
        "SELECT id, record FROM open_index.records WHERE source = 'arxiv' AND NOT gone AND id = ANY(%s)",
        [record_ids],
    ).fetchall() if record_ids else []
    papers = {rid: rec for rid, rec in rows if isinstance(rec, dict)}
    print(f"data-links: scanning {len(papers)} indexed papers ({len(aids)} candidates since {since})", flush=True)

    def inspect(aid: str) -> tuple[str, list[dict[str, Any]]]:
        page = fetch_arxiv_html(aid, cache_root=CACHE, refresh=refresh)
        return f"arxiv/{aid}", extract_repositories(page, extracted_at=today.isoformat()) if page else []

    extracted: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for aid, repos in pool.map(inspect, [rid[6:] for rid in papers]):
            if repos:
                extracted[aid] = repos

    parents: dict[str, list[dict[str, Any]]] = {}
    for paper_id, repos in extracted.items():
        for repo in repos:
            if candidate := candidate_record_id(repo["url"]):
                parents.setdefault(candidate, []).append(papers[paper_id])
    candidates = sorted(parents)
    existing_rows = c.execute(
        "SELECT id, record FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [candidates],
    ).fetchall() if candidates else []
    artifact_records = {rid: rec for rid, rec in existing_rows if isinstance(rec, dict)}
    added = enriched = failed = 0
    if index_repositories:
        for rid in candidates:
            stored = store.get(rid)
            try:
                if stored:
                    old_entry = stored[1]
                else:
                    source, key = rid.split("/", 1)
                    old_entry = {
                        **S.BY_NAME[source].fetch(key), "added": today.isoformat(),
                        "added_by": "harvest:paper-data-repository", "refreshed": today.isoformat(),
                    }
                entry = enrich_repository_entry(old_entry, parents[rid], extracted_at=today.isoformat())
                item = _to_item(entry)
                if not item:
                    continue
                old_record = artifact_records.get(rid) or {}
                served = {**old_record, **item}
                changed_record = any(old_record.get(k) != served.get(k) for k in ("category", "subject", "division", "tags"))
                if dry_run:
                    if not stored:
                        print(f"  [dry-run] would index {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}")
                        added += 1
                    elif entry != old_entry or changed_record:
                        print(f"  [dry-run] would classify {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}")
                        enriched += 1
                    artifact_records[rid] = served or item
                    continue
                if not stored:
                    with c.cursor() as cur:
                        _upsert_promoted_entry(cur, entry, item)
                    added += 1
                    print(f"  + indexed {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}", flush=True)
                elif entry != old_entry or changed_record:
                    if entry != old_entry:
                        store.save(stored[0], entry)
                    with c.cursor() as cur:
                        store.upsert_record(cur, served, update=True)
                    enriched += 1
                    print(f"  classified {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}", flush=True)
                artifact_records[rid] = served or item
            except (SB.NotFound, SB.SourceError) as exc:
                failed += 1
                print(f"  skip {rid}: {exc}", file=sys.stderr)

    changed = 0
    for rid, repos in extracted.items():
        linked = []
        for repo in repos:
            repo = dict(repo)
            if candidate := candidate_record_id(repo["url"]):
                if candidate in artifact_records or (dry_run and index_repositories):
                    repo["record_id"] = candidate
                if artifact := artifact_records.get(candidate):
                    repo["title"] = artifact["title"]
                    if artifact.get("category"):
                        repo["category"] = artifact["category"]
                    if artifact.get("subject"):
                        repo["subject"] = artifact["subject"]
            linked.append(repo)
        stored = store.get(rid)
        if not stored:
            continue
        merged = merge_repository_links(stored[1].get("repositories") or [], linked)
        if dry_run:
            for repo in linked:
                print(f"  [dry-run] {rid} -> {repo['url']} ({repo.get('record_id') or 'external'})")
            changed += 1
            continue
        ref, entry = stored
        new_entry = {**entry, "repositories": merged}
        store.save(ref, new_entry)
        with c.cursor() as cur:
            store.upsert_record(cur, {**papers[rid], "repositories": merged}, update=True)
        changed += 1
        print(f"  linked {rid}: {len(linked)} repositories", flush=True)
    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}data-links: linked {sum(map(len, extracted.values()))} repositories on {changed} papers; indexed {added}, classified {enriched}, failed {failed}.")
    return 0
