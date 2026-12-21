"""AI-target citation resolution, Postgres persistence, AI resolver loading, and stats reporting."""

from __future__ import annotations

import argparse
import datetime as dt
from typing import Any, Iterable

import delphi.common as CC
import delphi.db.store as store
import delphi.sources as S
from delphi.citations.arxiv import facade_attr
from delphi.citations.arxiv.source_parse import AI_VENUE_HINT_RE, _detect_direct_url
from delphi.citations.resolver import Resolver

AI_TARGET_SOURCES = CC.AI_TARGET_SOURCES


def _date_compatible(citing_date: str, target_published: Any) -> bool:
    """Rejects impossible citations where the citing paper predates the AI preprint by more than 14 days."""
    if not citing_date or not target_published:
        return True
    try:
        cday = dt.date.fromisoformat(citing_date[:10])
        tday = target_published if isinstance(target_published, dt.date) else dt.date.fromisoformat(str(target_published)[:10])
        return cday >= tday - dt.timedelta(days=14)
    except ValueError:
        return True


def _resolve_citing_context(
    arxiv_id: str,
    meta: dict[str, Any],
    resolver: Resolver,
) -> dict[str, Any]:
    """Resolves normalized citing paper metadata and author tokens from the index or discovery payload."""
    c_mod = facade_attr("C", CC)
    citing_key = f"arxiv/{arxiv_id}"
    in_index = citing_key in resolver.by_id
    citing_id = citing_key if in_index else None
    if in_index:
        rec = resolver.by_id[citing_key]
        title = rec["title"]
        authors = rec["authors"]
        pub = rec.get("published")
        pub_date = pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else meta.get("published") or "")
    else:
        title = meta.get("title") or ""
        authors = meta.get("authors") or ""
        pub_date = meta.get("published") or ""

    return {
        "arxiv_id": arxiv_id,
        "citing_key": citing_key,
        "citing_id": citing_id,
        "title": title,
        "authors": authors,
        "pub_date": pub_date,
        "c_surnames": c_mod.surnames(authors),
        "c_full": c_mod.full_names(authors),
    }


def _build_ai_edge(
    ctx: dict[str, Any],
    target_id: str,
    method: str,
    conf: float,
    context: str,
    resolver: Resolver,
    *,
    extractor: str,
) -> dict[str, Any] | None:
    """Validates guards (self-cite, AI target source, publication chronology) and builds one citation edge row."""
    ai_sources = facade_attr("AI_TARGET_SOURCES", AI_TARGET_SOURCES)
    cc = facade_attr("CC", CC)
    s_mod = facade_attr("S", S)
    date_ok = facade_attr("_date_compatible", _date_compatible)

    citing_key = ctx["citing_key"]
    if target_id == citing_key or target_id not in resolver.by_id:
        return None
    tinfo = resolver.by_id[target_id]
    if tinfo.get("source") not in ai_sources:
        return None
    if not date_ok(ctx["pub_date"], tinfo.get("published")):
        return None

    citing_id = ctx["citing_id"]
    same = bool(
        (citing_id and resolver.same_group(citing_id, target_id))
        or cc.authors_overlap(
            a_surnames=ctx["c_surnames"],
            b_surnames=tinfo.get("surnames") or set(),
            a_full=ctx["c_full"],
            b_full=tinfo.get("full_names") or set(),
        )
    )
    return {
        "citing_key": citing_key,
        "citing_id": citing_id,
        "citing_source": "arxiv",
        "cited_id": target_id,
        "relation": "cites",
        "same_group": same,
        "extractor": f"{extractor}:{method}",
        "confidence": round(conf, 3),
        "context": s_mod.clean(context)[:280],
        "citing_title": s_mod.clean(ctx["title"])[:240],
        "citing_authors": s_mod.clean(ctx["authors"])[:240],
        "citing_url": f"https://arxiv.org/abs/{ctx['arxiv_id']}",
        "cited_at": s_mod.iso_date(ctx["pub_date"]) or None,
    }


def _resolve_bibitem_matches(
    item: dict[str, Any],
    citing_key: str,
    resolver: Resolver,
    oai_folders: dict[str, str],
) -> list[tuple[str, str, float, str]]:
    """Resolves one bibliography item to candidate `(target_id, method, confidence, context)` tuples."""
    c_mod = facade_attr("C", CC)
    ai_sources = facade_attr("AI_TARGET_SOURCES", AI_TARGET_SOURCES)
    detect_url = facade_attr("_detect_direct_url", _detect_direct_url)

    raw = item.get("raw_text") or ""
    urls = item.get("urls") or []
    parsed = item.get("parsed") or {}
    if not urls and not AI_VENUE_HINT_RE.search(raw):
        return []

    url_matches: list[tuple[str, str, float, str]] = []
    for u in urls:
        if target := detect_url(u, resolver, oai_folders):
            url_matches.append((target, "bib_url", 1.0, raw))
    if url_matches:
        return url_matches

    # Fall back to citations.Resolver (slug, OpenAI family, bare Hexagon/Palomar/web URLs, high-confidence title match).
    first_url = urls[0] if urls else None
    try:
        tid, turl, doi = c_mod.canonical_target(url=first_url, doi=parsed.get("doi"), raw_text=raw)
        ref = {
            "citing_id": citing_key,
            "target_id": tid,
            "target_url": turl,
            "parsed": {**parsed, **({"doi": doi} if doi else {})},
            "raw_text": raw,
        }
        resolved_targets = resolver.resolve_all(ref)
    except ValueError:
        return []

    matches: list[tuple[str, str, float, str]] = []
    for resolved_id, method, conf in resolved_targets:
        if not resolved_id or resolved_id not in resolver.by_id:
            continue
        if resolver.by_id[resolved_id]["source"] not in ai_sources:
            continue
        # Guard title matches: require an explicit AI-venue hint in the bibitem so classic titles never false-match.
        if method in ("title_exact", "title_fuzzy") and not AI_VENUE_HINT_RE.search(raw):
            continue
        matches.append((resolved_id, method or "bib", conf, raw))
    return matches


def resolve_arxiv_ai_citations(
    arxiv_id: str,
    meta: dict[str, Any],
    bibitems: list[dict[str, Any]],
    all_urls: list[str],
    resolver: Resolver,
    oai_folders: dict[str, str],
    *,
    extractor: str,
) -> list[dict[str, Any]]:
    """Resolves extracted bibliography items and explicit page URLs to verified AI-target citation rows."""
    detect_url = facade_attr("_detect_direct_url", _detect_direct_url)
    ctx = _resolve_citing_context(arxiv_id, meta, resolver)
    edges: dict[str, dict[str, Any]] = {}

    def _record(target_id: str, method: str, conf: float, context: str) -> None:
        if target_id in edges and edges[target_id]["confidence"] >= conf:
            return
        if edge := _build_ai_edge(ctx, target_id, method, conf, context, resolver, extractor=extractor):
            edges[target_id] = edge

    # 1. Explicit AI-venue URLs anywhere in the paper (body footnotes, tables, bibliography links)
    for u in all_urls:
        if target := detect_url(u, resolver, oai_folders):
            _record(target, "url", 1.0, f"Links {u}")

    # 2. Bibliography items (catches URL links inside bibitems AND title/slug/family/bare-ID references)
    for item in bibitems:
        for target_id, method, conf, context in _resolve_bibitem_matches(item, ctx["citing_key"], resolver, oai_folders):
            _record(target_id, method, conf, context)

    return list(edges.values())


def upsert_citations(rows: list[dict[str, Any]], dry_run: bool) -> int:
    """Upserts discovered arXiv citation edges into open_index.citations (triggering citations_count refresh)."""
    cc = facade_attr("CC", CC)
    return cc.upsert_citations(rows, mode="external", dry_run=dry_run)


def load_ai_resolver(candidate_arxiv_ids: Iterable[str] = ()) -> Resolver:
    """Loads only AI-research target records plus the candidate citing arXiv records (~11k rows vs 138k)."""
    store_mod = facade_attr("store", store)
    c_mod = facade_attr("C", None)
    resolver_cls = getattr(c_mod, "Resolver", Resolver) if c_mod is not None else Resolver
    ai_sources = facade_attr("AI_TARGET_SOURCES", AI_TARGET_SOURCES)
    citing_ids = [f"arxiv/{a}" for a in candidate_arxiv_ids]
    rows = (
        store_mod.conn()
        .execute(
            """
            SELECT r.id, r.source, r.url, r.title, r.authors, r.family, r.published,
                   coalesce(f.doi, ''), coalesce(f.repo, ''),
                   left(r.abstract, 240), coalesce(f.repo_owner, '')
            FROM open_index.records r
            -- Keep the source scan on the outside. The resolver uses input order for ties.
            LEFT JOIN LATERAL (
                SELECT doi, repo, repo_owner FROM open_index.record_resources WHERE id = r.id LIMIT 1
            ) f ON true
            WHERE r.source = ANY(%s) OR r.id = ANY(%s)
            """,
            [sorted(ai_sources), citing_ids],
        )
        .fetchall()
    )
    return resolver_cls(rows)


def cmd_stats(_: argparse.Namespace) -> int:
    """Summarizes arXiv vs. AI-repo citations to AI-research records."""
    store_mod = facade_attr("store", store)
    ai_sources = sorted(facade_attr("AI_TARGET_SOURCES", AI_TARGET_SOURCES))
    c = store_mod.conn()
    print("=== Citations pointing to AI-research records, by citing_source ===")
    for row in c.execute(
        """
        SELECT c.citing_source, count(DISTINCT (c.citing_key, c.cited_id)) AS edges,
               count(DISTINCT c.citing_key) AS citing_works,
               count(DISTINCT c.cited_id) AS cited_records
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE r.source = ANY(%s) AND NOT c.same_group
        GROUP BY c.citing_source
        ORDER BY edges DESC
        """,
        [ai_sources],
    ).fetchall():
        print(f"  {row[0] or '(none)':18s} edges={row[1]:5d}  citing_works={row[2]:5d}  cited_records={row[3]:5d}")

    print("\n=== Top 20 AI records by independent arXiv citations ===")
    for row in c.execute(
        """
        SELECT c.cited_id, count(DISTINCT c.citing_key) AS arxiv_cites, r.citations_count AS total_indep, r.title
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE r.source = ANY(%s) AND c.citing_source IN ('arxiv', 'doi') AND NOT c.same_group
        GROUP BY c.cited_id, r.citations_count, r.title
        ORDER BY arxiv_cites DESC, total_indep DESC
        LIMIT 20
        """,
        [ai_sources],
    ).fetchall():
        print(f"  {row[1]:3d} arXiv / {row[2]:3d} total  {row[0]} — {(row[3] or '')[:60]}")
    return 0
