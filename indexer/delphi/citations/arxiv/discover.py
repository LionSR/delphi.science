"""Candidate arXiv paper discovery across OpenAlex, INSPIRE-HEP, and local indexed arXiv records."""

from __future__ import annotations

import datetime as dt
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

import delphi.core as CC
import delphi.db.store as store
import delphi.sources.base as SB
from delphi.citations.arxiv.resolve import load_ai_resolver, upsert_citations
from delphi.citations.arxiv.source_parse import CACHE, build_openai_folder_map, extract_one_arxiv

INSPIRE_LIT = "https://inspirehep.net/api/literature"

# Full-text search phrases for OpenAlex (filtered to arXiv) and INSPIRE-HEP.
OPENALEX_FULLTEXT_QUERIES: tuple[str, ...] = (
    '"openai/math"',
    '"oai-math-revised"',
    '"hexagonmath.org"',
    '"palomar-registry.org"',
    '"anthropics/formal-math"',
    '"anthropic.com/research"',
    '"agenticpapers.app"',
    '"alpo.ge"',
    '"alpoge-anon-claude"',
    '"arithmetic tensor geometry"',
)
INSPIRE_FULLTEXT_QUERIES: tuple[str, ...] = (
    '"openai/math"',
    '"oai-math-revised"',
    '"hexagonmath.org"',
    '"palomar-registry.org"',
    '"anthropics/formal-math"',
)
LOCAL_ABSTRACT_PATTERN = (
    r"openai/math|hexagonmath|palomar-registry|oai-math-revised|"
    r"anthropics/formal-math|agenticpapers\.app|arithmetic tensor geometry|alpo\.ge|alpoge-anon-claude|ExoticFourSphere"
)
LOCAL_RECENT_LAB_PATTERN = r"\y(?:OpenAI|Anthropic|Claude|Cogentic|Hexagon|Palomar)\y"
VENDOR_DOMAINS = ("cs.AI", "cs.CL", "cs.LG", "cs.SE", "cs.CR", "cs.HC", "cs.CY", "cs.MA", "cs.IR", "cs.RO", "cs.CV")


def openalex_authors(w: dict[str, Any]) -> str:
    return CC.openalex_authors(w, max_authors=12)


def _api_json(url: str, bucket: str, *, timeout: int = 20, refresh: bool = False) -> Any:
    """Fetches a JSON API endpoint with disk cache (overridable via refresh=True)."""
    return CC.cached_json(
        url,
        bucket,
        timeout=timeout,
        refresh=refresh,
        cache_root=CACHE,
        user_agent=SB.USER_AGENT,
    )


def _merge_candidate(
    found: dict[str, dict[str, Any]],
    aid: str,
    *,
    title: str,
    authors: str,
    published: str,
    via_tag: str,
) -> None:
    """Merges candidate metadata for `aid` into `found`, keeping first non-empty fields and accumulating `via` tags."""
    cur = found.setdefault(aid, {
        "arxiv_id": aid,
        "title": title,
        "authors": authors,
        "published": published,
        "via": [],
    })
    if not cur["title"] and title:
        cur["title"] = title
    if not cur["authors"] and authors:
        cur["authors"] = authors
    if not cur["published"] and published:
        cur["published"] = published
    if via_tag not in cur["via"]:
        cur["via"].append(via_tag)


def discover_openalex_candidates(
    *,
    since: str = "2026-08-01",
    queries: Iterable[str] = OPENALEX_FULLTEXT_QUERIES,
    max_pages: int = 10,
    refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Queries OpenAlex full-text search (filtered to arXiv) for papers mentioning Delphi's AI venues."""

    found: dict[str, dict[str, Any]] = {}
    for qterm in queries:
        cursor = "*"
        for _ in range(max_pages):
            url = CC.openalex_works_url({
                "filter": f"fulltext.search:{qterm},locations.source.id:{CC.OPENALEX_ARXIV_SOURCE},from_publication_date:{since}",
                "select": "id,doi,title,publication_date,authorships,locations",
                "per-page": 200,
                "cursor": cursor,
            })
            data = _api_json(url, "openalex-ft", refresh=refresh)
            if not isinstance(data, dict):
                break
            results = data.get("results") or []
            for w in results:
                aid = CC.openalex_arxiv_id(w)
                if not aid:
                    continue
                _merge_candidate(
                    found,
                    aid,
                    title=SB.clean(w.get("title") or ""),
                    authors=openalex_authors(w),
                    published=SB.iso_date(w.get("publication_date") or ""),
                    via_tag="openalex_ft",
                )
            next_cursor = (data.get("meta") or {}).get("next_cursor")
            if not next_cursor or len(results) < 200:
                break
            cursor = next_cursor
            time.sleep(0.12)
    return found


def discover_inspire_candidates(
    *,
    since: str = "2026-08-01",
    queries: Iterable[str] = INSPIRE_FULLTEXT_QUERIES,
    max_pages: int = 5,
    refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Queries INSPIRE-HEP full-text search for physics/quantum arXiv preprints mentioning AI venues."""

    found: dict[str, dict[str, Any]] = {}
    for qterm in queries:
        for page in range(1, max_pages + 1):
            params = urllib.parse.urlencode({
                "q": f"ft {qterm} and de >= {since}",
                "size": 100,
                "page": page,
                "fields": "arxiv_eprints,titles,authors.full_name,preprint_date",
            })
            data = _api_json(f"{INSPIRE_LIT}?{params}", "inspire-ft", refresh=refresh)
            hits = ((data or {}).get("hits") or {}).get("hits") or []
            for h in hits:
                m = h.get("metadata") or {}
                eprints = m.get("arxiv_eprints") or []
                if not eprints or not eprints[0].get("value"):
                    continue
                aid = CC.strip_ver(str(eprints[0]["value"]))
                title = SB.clean(((m.get("titles") or [{}])[0]).get("title") or "")
                authors = "; ".join(SB.clean(a.get("full_name") or "") for a in (m.get("authors") or [])[:12] if a.get("full_name"))
                pub = SB.iso_date(m.get("preprint_date") or "")
                _merge_candidate(found, aid, title=title, authors=authors, published=pub, via_tag="inspire_ft")
            if len(hits) < 100:
                break
            time.sleep(0.25)
    return found


def discover_local_arxiv_candidates(*, since: str = "2026-08-01", recent_days: int = 14) -> dict[str, dict[str, Any]]:
    """Finds indexed arXiv records whose abstract/title names an AI-research venue, plus recent non-AI-vendor
    arXiv papers mentioning an AI lab by name (covering the 24-72h lag before OpenAlex/INSPIRE index full text)."""
    recent_cutoff = max(since, (dt.date.today() - dt.timedelta(days=recent_days)).isoformat())
    rows = store.conn().execute(
        """
        SELECT id, title, authors, published
        FROM open_index.records
        WHERE source = 'arxiv'
          AND (
            ((published IS NULL OR published >= %s::date)
             AND (abstract ~* %s OR title ~* %s))
            OR (published >= %s::date
                AND coalesce(domain, '') <> ALL(%s)
                AND (abstract ~ %s OR title ~ %s))
          )
        """,
        [
            since,
            LOCAL_ABSTRACT_PATTERN,
            LOCAL_ABSTRACT_PATTERN,
            recent_cutoff,
            list(VENDOR_DOMAINS),
            LOCAL_RECENT_LAB_PATTERN,
            LOCAL_RECENT_LAB_PATTERN,
        ],
    ).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for rid, title, authors, pub in rows:
        aid = rid.split("/", 1)[1]
        found[aid] = {
            "arxiv_id": aid,
            "title": SB.clean(title or ""),
            "authors": SB.clean(authors or ""),
            "published": pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else ""),
            "via": ["local_abstract"],
        }
    return found


def _collect_candidates(
    *,
    since: str = "2026-08-01",
    days: int | None = None,
    arxiv: str | None = None,
    skip_openalex: bool = False,
    skip_inspire: bool = False,
    skip_local: bool = False,
    refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Gathers candidate arXiv IDs either from `--arxiv` or across OpenAlex, INSPIRE, and local abstracts."""
    candidates: dict[str, dict[str, Any]] = {}
    if arxiv:
        for raw in arxiv.split(","):
            aid = CC.strip_ver(raw.strip().removeprefix("arxiv/"))
            if aid:
                candidates[aid] = {"arxiv_id": aid, "title": "", "authors": "", "published": "", "via": ["manual"]}
        return candidates

    since = (dt.date.today() - dt.timedelta(days=days)).isoformat() if days else since
    if not skip_openalex:
        oa = discover_openalex_candidates(since=since, refresh=refresh)
        for aid, info in oa.items():
            candidates[aid] = info
        print(f"OpenAlex full-text: {len(oa)} arXiv candidates (since {since})", flush=True)
    if not skip_inspire:
        ins = discover_inspire_candidates(since=since, refresh=refresh)
        for aid, info in ins.items():
            if aid not in candidates:
                candidates[aid] = info
            elif "inspire_ft" not in candidates[aid]["via"]:
                candidates[aid]["via"].append("inspire_ft")
        print(f"INSPIRE full-text:  {len(ins)} arXiv candidates", flush=True)
    if not skip_local:
        loc = discover_local_arxiv_candidates(since=since)
        for aid, info in loc.items():
            if aid not in candidates:
                candidates[aid] = info
            elif "local_abstract" not in candidates[aid]["via"]:
                candidates[aid]["via"].append("local_abstract")
        print(f"Local arXiv abs:    {len(loc)} arXiv candidates", flush=True)
    return candidates


def _dedup_citation_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicates citation edges by (citing_key, cited_id, relation), keeping the highest confidence."""
    dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["citing_key"], row["cited_id"], row["relation"])
        if key not in dedup or row["confidence"] > dedup[key]["confidence"]:
            dedup[key] = row
    return list(dedup.values())


def discover_arxiv_citations(
    *,
    since: str = "2026-08-01",
    days: int | None = None,
    arxiv: str | None = None,
    limit: int | None = None,
    workers: int = 6,
    skip_openalex: bool = False,
    skip_inspire: bool = False,
    skip_local: bool = False,
    refresh: bool = False,
    dry_run: bool = False,
) -> int:
    """Runs the two-stage arXiv -> AI citation discovery funnel and upserts verified edges."""

    candidates = _collect_candidates(
        since=since, days=days, arxiv=arxiv, skip_openalex=skip_openalex, skip_inspire=skip_inspire,
        skip_local=skip_local, refresh=refresh,
    )
    resolver = load_ai_resolver(candidates.keys())
    oai_folders = build_openai_folder_map(resolver)

    ordered = sorted(candidates.items(), key=lambda kv: (kv[1].get("published") or "", kv[0]), reverse=True)
    if limit:
        ordered = ordered[: limit]

    print(f"Inspecting bibliographies for {len(ordered)} unique arXiv papers (workers={workers})...", flush=True)
    all_rows: list[dict[str, Any]] = []
    mode_counts: dict[str, int] = {}
    papers_with_edges = 0

    def _work(item: tuple[str, dict[str, Any]]) -> tuple[str, str, list[dict[str, Any]]]:
        return extract_one_arxiv(item[0], item[1], resolver, oai_folders, refresh=refresh)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for idx, (_aid, mode, rows) in enumerate(pool.map(_work, ordered), 1):
            mode_counts[mode] = mode_counts.get(mode, 0) + 1
            if rows:
                papers_with_edges += 1
                all_rows.extend(rows)
            if idx % 100 == 0 or idx == len(ordered):
                print(f"  [{idx}/{len(ordered)}] modes={mode_counts} papers_citing_ai={papers_with_edges} edges={len(all_rows)}", flush=True)

    final_rows = _dedup_citation_rows(all_rows)
    indep = sum(1 for r in final_rows if not r["same_group"])
    targets = len({r["cited_id"] for r in final_rows})
    print(f"\nResolved {len(final_rows)} arXiv->AI citation edges ({indep} independent) from {papers_with_edges} arXiv papers -> {targets} AI records.")

    # Upsert in chunks of 500 so Postgres triggers stay snappy
    written = 0
    for i in range(0, len(final_rows), 500):
        written += upsert_citations(final_rows[i : i + 500], dry_run=dry_run)
    action = "Would upsert" if dry_run else "Upserted"
    print(f"{action} {written} citation rows into open_index.citations.")
    return 0
