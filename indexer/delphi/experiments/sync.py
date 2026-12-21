"""Postgres sync, DOI/arXiv promotion, OpenAlex resolution, and arXiv API discovery for experimental realizations."""

from __future__ import annotations

import datetime as dt
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from delphi.core.http import cached_json
from delphi.core.identity import authors_overlap, clean_text, normalize_doi, strip_arxiv_version
from delphi.core.openalex import openalex_abstract, openalex_arxiv_id, openalex_authors, openalex_work_url, openalex_works_url
from delphi.db import store
from delphi.db.citations import upsert_citations, upsert_reproductions
from delphi.experiments.extract import (
    CANDIDATE_ABSTRACT_RE,
    CANDIDATE_TITLE_RE,
    extract_implementations,
    fetch_arxiv_html,
)
from delphi.experiments.schema import (
    AUTO_SYNC_TAG,
    CACHE,
    CURATED_SYNC_TAG,
    EXPERIMENTAL_SUBJECTS,
    ImplementationMatch,
    load_curated_reports,
)

ARXIV_NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_PAGE = 200


def _iso_date(value: Any) -> str | None:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    s = str(value or "").strip()[:10]
    return s if len(s) == 10 else None


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def promote_doi_targets(
    conn: Any,
    doi_keys: list[str],
    *,
    added_by: str,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Promotes unindexed DOI records (`doi/<prefix>__<suffix>`) via doi.org CSL-JSON with OpenAlex fallback."""
    import delphi.common as CC
    from delphi.index import to_item as _to_item
    import delphi.sources as S

    to_item_fn = CC.facade_attr("index", "to_item", _to_item)

    clean_keys = list(dict.fromkeys(k.strip().lower() for k in doi_keys if k and "__" in k))
    if not clean_keys:
        return []
    candidate_rids = [f"doi/{k}" for k in clean_keys]
    existing_ids = {
        r[0]
        for r in conn.execute("SELECT id FROM open_index.records WHERE id = ANY(%s)", [candidate_rids]).fetchall()
    }
    missing = [k for k in clean_keys if f"doi/{k}" not in existing_ids]
    if not missing:
        return []

    doi_source = S.Doi()
    day = S.today()
    entry_pairs: list[tuple[str, dict[str, Any]]] = []
    items: list[dict[str, Any]] = []

    for key in missing:
        doi = key.replace("__", "/")
        raw: dict[str, Any] | None = None
        try:
            raw = doi_source.fetch(key)
        except Exception:  # noqa: BLE001
            raw = None

        if not raw or not raw.get("title") or not raw.get("published"):
            oa = cached_json(openalex_work_url(doi), "openalex-work", timeout=20, cache_root=CACHE, user_agent=S.USER_AGENT)
            if isinstance(oa, dict) and oa.get("title"):
                pub = str(oa.get("publication_date") or "")
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub):
                    yr = oa.get("publication_year")
                    pub = f"{yr}-01-01" if isinstance(yr, int) else ""
                oa_authors = [a.strip() for a in openalex_authors(oa, max_authors=20).split(";") if a.strip()]
                raw = doi_source.entry(
                    key,
                    url=f"https://doi.org/{doi}",
                    title=clean_text((raw or {}).get("title") or oa.get("title") or "", 300),
                    authors=(raw or {}).get("authors") or oa_authors,
                    summary=clean_text((raw or {}).get("summary") or openalex_abstract(oa), 2000),
                    domain=(raw or {}).get("domain") or str(oa.get("type") or "journal-article"),
                    published=(raw or {}).get("published") or pub,
                    doi=doi,
                )
        if not raw or not raw.get("title"):
            print(f"  [skip-doi-fetch] doi/{key}", flush=True)
            continue
        entry = {**raw, "added": day, "added_by": added_by, "refreshed": day}
        item = to_item_fn(entry)
        if not item:
            continue
        entry_pairs.append((item["id"], entry))
        items.append(item)

    if not dry_run and items:
        store.add_all(entry_pairs)
        with conn.cursor() as cur:
            store.upsert_records(cur, items)
        conn.commit()
    return items


def sync_curated(
    *,
    manifest_path: Path | None = None,
    index_missing: bool = True,
    dry_run: bool = False,
) -> dict[str, int]:
    """Syncs curated experimental realizations into `open_index.reproductions` and `open_index.citations`."""
    import delphi.citations.external.arxiv_promote as AP
    import delphi.common as CC

    promote_arxiv_fn = CC.facade_attr("external_citations", "promote_arxiv_targets", AP.promote_arxiv_targets)

    entries = load_curated_reports(manifest_path)
    c = store.conn()

    needed_ids = sorted(
        {e["target_id"] for e in entries}
        | {e["source_record_id"] for e in entries if e.get("source_record_id")}
    )
    existing_meta = {
        r[0]: {"source": r[1], "title": r[2] or "", "authors": r[3] or "", "url": r[4] or "", "published": r[5]}
        for r in c.execute(
            "SELECT id, source, title, authors, url, published FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
            [needed_ids],
        ).fetchall()
    }

    promoted = 0
    if index_missing:
        missing_arxiv = [rid[6:] for rid in needed_ids if rid.startswith("arxiv/") and rid not in existing_meta]
        if missing_arxiv:
            promoted_items = promote_arxiv_fn(
                c,
                missing_arxiv,
                added_by="harvest:experiment-link",
                dry_run=dry_run,
            )
            promoted += len(promoted_items)
            for item in promoted_items:
                existing_meta[item["id"]] = {
                    "source": item.get("source", "arxiv"),
                    "title": item.get("title", ""),
                    "authors": "; ".join(item.get("authors") or []) if isinstance(item.get("authors"), list) else str(item.get("authors") or ""),
                    "url": item.get("url", ""),
                    "published": item.get("published"),
                }
        missing_dois = [rid[4:] for rid in needed_ids if rid.startswith("doi/") and rid not in existing_meta]
        if missing_dois:
            promoted_dois = promote_doi_targets(
                c,
                missing_dois,
                added_by="harvest:experiment-link",
                dry_run=dry_run,
            )
            promoted += len(promoted_dois)
            for item in promoted_dois:
                existing_meta[item["id"]] = {
                    "source": item.get("source", "doi"),
                    "title": item.get("title", ""),
                    "authors": "; ".join(item.get("authors") or []) if isinstance(item.get("authors"), list) else str(item.get("authors") or ""),
                    "url": item.get("url", ""),
                    "published": item.get("published"),
                }

    valid_reports: list[dict[str, Any]] = []
    cit_rows: list[dict[str, Any]] = []
    skipped = 0

    for rep in entries:
        tid = rep["target_id"]
        if tid not in existing_meta:
            skipped += 1
            print(f"  [skip-missing-target] {tid}", flush=True)
            continue
        srid = rep.get("source_record_id")
        if srid and srid not in existing_meta:
            srid = None
        clean_rep = {k: v for k, v in rep.items() if not k.startswith("_")}
        clean_rep["source_record_id"] = srid
        valid_reports.append(clean_rep)

        if srid:
            sm = existing_meta[srid]
            tm = existing_meta[tid]
            explicit_sg = rep.get("_same_group")
            same_grp = bool(explicit_sg) if explicit_sg is not None else authors_overlap(sm["authors"], tm["authors"])
            cit_rows.append({
                "citing_key": srid,
                "citing_id": srid,
                "citing_source": sm["source"],
                "cited_id": tid,
                "relation": "implements",
                "same_group": same_grp,
                "eligible": True,
                "extractor": "curated_experiment",
                "confidence": 1.0,
                "context": clean_rep["coverage"][:500],
                "cited_at": _iso_date(sm["published"]),
                "citing_title": sm["title"],
                "citing_authors": sm["authors"],
                "citing_url": sm["url"],
                "evidence_url": clean_rep["artifact_url"],
            })
        if dry_run:
            print(f"  [dry-run] {tid} <- {srid or clean_rep['artifact_url']} ({clean_rep['metrics']['experiment_label']})")

    touched_targets = sorted({r["target_id"] for r in valid_reports})
    superseded = 0

    if not dry_run and valid_reports:
        with c.cursor() as cur:
            for row in valid_reports:
                if row["source_record_id"]:
                    cur.execute(
                        """
                        DELETE FROM open_index.reproductions
                        WHERE target_id = %s AND source_record_id = %s
                          AND artifact_url <> %s
                          AND coalesce(metrics->>'sync', '') = %s
                        """,
                        [row["target_id"], row["source_record_id"], row["artifact_url"], AUTO_SYNC_TAG],
                    )
                    superseded += cur.rowcount or 0
            upsert_reproductions(valid_reports, cursor=cur)
            if cit_rows:
                upsert_citations(cit_rows, mode="enrich", cursor=cur)
            for tid in touched_targets:
                cur.execute("SELECT open_index.refresh_citation_counts(%s)", [tid])
        c.commit()

    stats = {
        "synced": len(valid_reports),
        "papers": len(touched_targets),
        "promoted": promoted,
        "superseded": superseded,
        "skipped": skipped,
    }
    print(
        f"experiment-links (curated): synced {stats['synced']} experimental realizations across {stats['papers']} theory papers "
        f"({stats['promoted']} records indexed, {stats['superseded']} auto-linked duplicates replaced, {stats['skipped']} skipped)."
    )
    return stats


def build_auto_report(
    *,
    source_id: str,
    source_url: str,
    source_authors: str,
    source_published: Any,
    target_id: str,
    hit: ImplementationMatch,
) -> dict[str, Any]:
    hw = hit.hardware
    first_surname = ""
    if source_authors:
        first_author = source_authors.split(";", 1)[0].strip()
        if first_author:
            first_surname = first_author.split(",", 1)[0].strip() if "," in first_author else first_author.split()[-1]
    exp_label = clean_text(f"{first_surname} et al. · {hw.platform_label}" if first_surname else hw.platform_label, 48)
    year = str(source_published)[:4] if source_published else ""
    art_label = f"arXiv:{source_id[6:]}" + (f" ({year})" if year else "")
    metrics: dict[str, Any] = {
        "kind": "experimental",
        "sync": AUTO_SYNC_TAG,
        "status": "linked",
        "platform": hw.platform,
        "platform_label": hw.platform_label,
        "experiment_label": exp_label,
        "hardware": hw.summary,
        "artifact_label": art_label,
        "quote": hit.quote,
        "score": hit.score,
        "evidence": ["arxiv-html"],
    }
    if hw.device:
        metrics["device"] = hw.device
    if hw.scale:
        metrics["scale"] = hw.scale.to_dict()
    if hit.section:
        metrics["section"] = hit.section
    return {
        "target_id": target_id,
        "source_record_id": source_id,
        "library_id": None,
        "artifact_url": source_url or f"https://arxiv.org/abs/{source_id[6:]}",
        "coverage": clean_text(hit.quote, 240),
        "outcome": "partial",
        "compute": clean_text(hw.summary, 140),
        "verified": False,
        "metrics": metrics,
    }


def _resolve_dois_via_openalex(dois: list[str], *, user_agent: str) -> dict[str, str]:
    """Resolves publisher DOIs to canonical `arxiv/<id>` identifiers via cached OpenAlex batch queries."""
    resolved: dict[str, str] = {}
    clean_dois = [d for d in dict.fromkeys(dois) if d]
    for i in range(0, len(clean_dois), 40):
        chunk = clean_dois[i : i + 40]
        url = openalex_works_url({
            "filter": "doi:" + "|".join(f"https://doi.org/{d}" for d in chunk),
            "per-page": "50",
            "select": "doi,ids,locations",
        })
        data = cached_json(url, "openalex-doi", timeout=20, cache_root=CACHE, user_agent=user_agent)
        for work in (data or {}).get("results") or []:
            w_doi = normalize_doi(str(work.get("doi") or ""))
            aid = openalex_arxiv_id(work)
            if w_doi and aid:
                resolved[w_doi] = f"arxiv/{aid}"
    return resolved


def _resolve_title_via_openalex(title: str, *, user_agent: str) -> str:
    """Resolves a single bibliography title to an exact-match `arxiv/<id>` via cached OpenAlex lookup."""
    norm = _norm_title(title)
    if len(norm) < 16:
        return ""
    url = openalex_works_url({
        "filter": f"title.search:{title[:160]}",
        "per-page": "5",
        "select": "title,ids,locations",
    })
    data = cached_json(url, "openalex-title", timeout=15, cache_root=CACHE, user_agent=user_agent)
    for work in (data or {}).get("results") or []:
        w_norm = _norm_title(str(work.get("title") or ""))
        if w_norm == norm or (len(norm) >= 24 and (norm in w_norm or w_norm in norm)):
            aid = openalex_arxiv_id(work)
            if aid:
                return f"arxiv/{aid}"
    return ""


def arxiv_experiment_query(since: dt.date, until: dt.date) -> str:
    """arXiv API search query for experimental quantum simulation / hardware realization papers."""
    cats = "(cat:quant-ph OR cat:cond-mat.quant-gas OR cat:cond-mat.str-el OR cat:physics.atom-ph)"
    signals = (
        'ti:"experimental realization" OR ti:"experimental realisation" OR ti:"experimental implementation" '
        'OR ti:"experimental demonstration" OR ti:"quantum processor" OR ti:"quantum simulator" '
        'OR ti:"trapped-ion" OR ti:"trapped ion" OR ti:"superconducting qubit" OR ti:"Rydberg"'
    )
    return f"{cats} AND ({signals}) AND submittedDate:[{since:%Y%m%d}0000 TO {until:%Y%m%d}2359]"


def fetch_arxiv_experiments(since: dt.date, until: dt.date, *, max_results: int = 400) -> list[tuple[Any, ...]]:
    """Pages through the arXiv API returning `(id, title, authors, url, published_date, summary)` tuples."""
    import delphi.sources as S

    query = urllib.parse.quote(arxiv_experiment_query(since, until), safe=":()[]")
    start, total, out = 0, max_results, []
    while start < min(total, max_results):
        page_sz = min(ARXIV_PAGE, max_results - start)
        params = f"search_query={query}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={page_sz}"
        raw = None
        for attempt in range(3):
            try:
                raw = S.get(f"{ARXIV_API}?{params}", cache=False).decode("utf-8", "replace")
                break
            except Exception as exc:  # noqa: BLE001
                print(f"experiment-links: arXiv page {start} failed ({exc}); retrying", flush=True)
                time.sleep(4 * (attempt + 1))
        if not raw:
            break
        root = ET.fromstring(raw)
        total = int(root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults", "0") or 0)
        entries = root.findall("a:entry", ARXIV_NS)
        if not entries:
            break
        for e in entries:
            raw_id = (e.findtext("a:id", "", ARXIV_NS) or "").strip()
            if "/api/errors" in raw_id or e.find("a:title", ARXIV_NS) is None:
                continue
            aid = strip_arxiv_version(raw_id.rsplit("/abs/", 1)[-1])
            title = clean_text(e.findtext("a:title", "", ARXIV_NS), 300)
            authors = "; ".join(clean_text(a.findtext("a:name", "", ARXIV_NS), 80) for a in e.findall("a:author", ARXIV_NS)[:12])
            pub_s = (e.findtext("a:published", "", ARXIV_NS) or "")[:10]
            pub_d = dt.date.fromisoformat(pub_s) if len(pub_s) == 10 else None
            summary = clean_text(e.findtext("a:summary", "", ARXIV_NS), 4000)
            out.append((f"arxiv/{aid}", title, authors, f"https://arxiv.org/abs/{aid}", pub_d, summary))
        start += len(entries)
        if start < min(total, max_results):
            time.sleep(3)
    return out


def _sync_candidate_rows(
    c: Any,
    candidates: list[tuple[Any, ...]],
    *,
    workers: int,
    index_targets: bool,
    index_sources: bool,
    index_limit: int,
    min_score: int,
    refresh: bool,
    dry_run: bool,
) -> int:
    import delphi.citations.external.arxiv_promote as AP
    import delphi.common as CC
    import delphi.sources as S

    promote_arxiv_fn = CC.facade_attr("external_citations", "promote_arxiv_targets", AP.promote_arxiv_targets)

    print(f"experiment-links: scanning {len(candidates)} experimental arXiv candidates...", flush=True)
    if not candidates:
        return 0

    def _scan(row: tuple[Any, ...]) -> tuple[tuple[Any, ...], list[ImplementationMatch]]:
        rid, title, _authors, _url, _pub, summary = row
        page = fetch_arxiv_html(rid[6:], refresh=refresh, user_agent=S.USER_AGENT)
        if not page:
            return row, []
        hits = extract_implementations(page, source_arxiv_id=rid[6:], title=title or "", summary=summary or "")
        if min_score > 0:
            hits = [h for h in hits if h.score >= min_score]
        return row, hits

    if workers <= 1 or len(candidates) <= 1:
        scanned = [_scan(r) for r in candidates]
    else:
        with ThreadPoolExecutor(max_workers=int(workers)) as pool:
            scanned = list(pool.map(_scan, candidates))

    dois_needed = sorted({h.target_doi for _, hits in scanned for h in hits if not h.target_id and h.target_doi})
    doi_to_id: dict[str, str] = {}
    if dois_needed:
        for rid, d in c.execute(
            """
            SELECT f.id, lower(f.doi)
            FROM open_index.record_resources f
            JOIN open_index.records r ON r.id = f.id
            WHERE NOT r.gone AND lower(f.doi) = ANY(%s)
            """,
            [dois_needed],
        ).fetchall():
            if d:
                doi_to_id[d] = rid
        if index_targets:
            unresolved_dois = [d for d in dois_needed if d not in doi_to_id]
            if unresolved_dois:
                doi_to_id.update(_resolve_dois_via_openalex(unresolved_dois, user_agent=S.USER_AGENT))

    title_to_id: dict[str, str] = {}
    titles_needed = sorted({
        h.target_title for _, hits in scanned for h in hits
        if not h.target_id and not h.target_doi and h.target_title
    })
    if titles_needed and index_targets:
        for t in titles_needed[:80]:
            if resolved := _resolve_title_via_openalex(t, user_agent=S.USER_AGENT):
                title_to_id[t] = resolved

    curated_pairs = {
        (tid, srid)
        for tid, srid in c.execute(
            """
            SELECT target_id, source_record_id
            FROM open_index.reproductions
            WHERE source_record_id IS NOT NULL
              AND metrics->>'kind' = 'experimental'
              AND coalesce(metrics->>'sync', '') = %s
            """,
            [CURATED_SYNC_TAG],
        ).fetchall()
    }

    raw_links: list[tuple[tuple[Any, ...], str, ImplementationMatch]] = []
    for row, hits in scanned:
        src_id = row[0]
        for h in hits:
            tid = h.target_id or doi_to_id.get(h.target_doi, "") or title_to_id.get(h.target_title, "")
            if not tid or tid == src_id or (tid, src_id) in curated_pairs:
                continue
            raw_links.append((row, tid, h))

    needed_ids = sorted(
        {tid for _, tid, _ in raw_links}
        | {row[0] for row, _, _ in raw_links}
    )
    rec_meta = {
        r[0]: {"authors": r[1] or "", "published": r[2]}
        for r in c.execute(
            "SELECT id, authors, published FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
            [needed_ids],
        ).fetchall()
    }

    promoted = 0
    to_promote: list[str] = []
    if index_targets:
        to_promote.extend(tid[6:] for tid in sorted({tid for _, tid, _ in raw_links}) if tid.startswith("arxiv/") and tid not in rec_meta)
    if index_sources:
        to_promote.extend(sid[6:] for sid in sorted({row[0] for row, _, _ in raw_links}) if sid.startswith("arxiv/") and sid not in rec_meta)
    to_promote = list(dict.fromkeys(to_promote))[: int(index_limit)]
    if to_promote:
        promoted_items = promote_arxiv_fn(
            c,
            to_promote,
            added_by="harvest:experiment-target",
            dry_run=bool(dry_run),
        )
        promoted = len(promoted_items)
        for item in promoted_items:
            rec_meta[item["id"]] = {
                "authors": "; ".join(item.get("authors") or []) if isinstance(item.get("authors"), list) else str(item.get("authors") or ""),
                "published": dt.date.fromisoformat(item["published"]) if item.get("published") else None,
            }

    reports: list[dict[str, Any]] = []
    cit_rows: list[dict[str, Any]] = []
    for row, tid, h in raw_links:
        src_id, src_title, src_authors, src_url, src_pub, _ = row
        if tid not in rec_meta:
            continue
        t_pub = rec_meta[tid]["published"]
        if src_pub and t_pub and isinstance(src_pub, dt.date) and isinstance(t_pub, dt.date):
            if t_pub > src_pub + dt.timedelta(days=60):
                continue
        srid = src_id if src_id in rec_meta else None
        rep = build_auto_report(
            source_id=src_id,
            source_url=src_url or "",
            source_authors=src_authors or "",
            source_published=src_pub,
            target_id=tid,
            hit=h,
        )
        rep["source_record_id"] = srid
        reports.append(rep)
        cit_rows.append({
            "citing_key": src_id,
            "citing_id": srid,
            "citing_source": "arxiv",
            "cited_id": tid,
            "relation": "implements",
            "same_group": authors_overlap(src_authors or "", rec_meta[tid]["authors"]),
            "eligible": True,
            "extractor": "experiment_links",
            "confidence": 0.85,
            "context": rep["coverage"][:500],
            "cited_at": _iso_date(src_pub),
            "citing_title": src_title or "",
            "citing_authors": src_authors or "",
            "citing_url": src_url or "",
            "evidence_url": rep["artifact_url"],
        })
        if dry_run:
            print(f"  [dry-run] {tid} <- {src_id} ({h.hardware.summary}, score={h.score}) | {h.quote[:110]}")

    touched = sorted({r["target_id"] for r in reports})
    if not dry_run and reports:
        with c.cursor() as cur:
            upsert_reproductions(reports, cursor=cur, only_overwrite_sync=AUTO_SYNC_TAG)
            upsert_citations(cit_rows, mode="ignore", cursor=cur)
            for tid in touched:
                cur.execute("SELECT open_index.refresh_citation_counts(%s)", [tid])
        c.commit()

    print(
        f"experiment-links: synced {len(reports)} auto-linked realizations across {len(touched)} theory papers "
        f"({promoted} arXiv records indexed)."
    )
    return 0


def sync_db_candidates(
    *,
    ids: list[str] | None = None,
    since: str = "",
    days: int = 14,
    limit: int = 200,
    workers: int = 6,
    index_targets: bool = False,
    index_limit: int = 50,
    min_score: int = 5,
    refresh: bool = False,
    dry_run: bool = False,
) -> int:
    c = store.conn()
    if ids:
        rids = [f"arxiv/{strip_arxiv_version(re.sub(r'^arxiv/', '', x.strip()).removesuffix('/'))}" for x in ids]
        candidates = c.execute(
            """
            SELECT id, title, authors, url, published, coalesce(record->>'summary', '')
            FROM open_index.records
            WHERE NOT gone AND source = 'arxiv' AND id = ANY(%s)
            """,
            [rids],
        ).fetchall()
    else:
        since_d = dt.date.fromisoformat(since) if since else dt.date.today() - dt.timedelta(days=max(1, int(days)))
        candidates = c.execute(
            """
            SELECT id, title, authors, url, published, coalesce(record->>'summary', '')
            FROM open_index.records
            WHERE NOT gone AND source = 'arxiv'
              AND subject = ANY(%s)
              AND published >= %s
              AND (title ~* %s OR coalesce(record->>'summary', '') ~* %s)
            ORDER BY published DESC NULLS LAST, id
            LIMIT %s
            """,
            [list(EXPERIMENTAL_SUBJECTS), since_d, CANDIDATE_TITLE_RE, CANDIDATE_ABSTRACT_RE, int(limit)],
        ).fetchall()

    return _sync_candidate_rows(
        c,
        candidates,
        workers=int(workers),
        index_targets=bool(index_targets),
        index_sources=False,
        index_limit=int(index_limit),
        min_score=int(min_score),
        refresh=bool(refresh),
        dry_run=bool(dry_run),
    )


def discover_arxiv(
    *,
    since: str = "",
    until: str = "",
    days: int = 180,
    max_results: int = 400,
    workers: int = 6,
    index_targets: bool = False,
    index_limit: int = 150,
    min_score: int = 6,
    refresh: bool = False,
    dry_run: bool = False,
) -> int:
    today = dt.date.today()
    since_d = dt.date.fromisoformat(since) if since else today - dt.timedelta(days=max(1, int(days)))
    until_d = dt.date.fromisoformat(until) if until else today
    candidates = fetch_arxiv_experiments(since_d, until_d, max_results=int(max_results))
    c = store.conn()
    return _sync_candidate_rows(
        c,
        candidates,
        workers=int(workers),
        index_targets=bool(index_targets),
        index_sources=bool(index_targets),
        index_limit=int(index_limit),
        min_score=int(min_score),
        refresh=bool(refresh),
        dry_run=bool(dry_run),
    )
