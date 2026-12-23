"""Zenodo works that cite indexed arXiv papers in the formalization / spectral-gap class."""

from __future__ import annotations

import re
import sys
import time
from collections import Counter
from typing import Any, Callable

import delphi.core as CC
import delphi.db.store as store
import delphi.sources as S
import delphi.sources.base as SB
from delphi.citations.repo_discover import upsert_external_citations

# OpenAlex source for Zenodo deposits. Filter on the primary location, which is how the
# 2026-12-20 backfill was collected (https://openalex.org/S4306400562).
OPENALEX_ZENODO_SOURCE = "s4306400562"
ZENODO_CITER_SINCE = "2026-01-01"
ZENODO_CITER_DOMAINS = frozenset({
    "quant-ph", "hep-th", "hep-lat", "math-ph",
    "cs.CC", "cs.DS", "cs.DM", "cs.GT", "cs.LO", "cs.CG", "cs.FL", "cs.PL", "cs.SC", "cs.CR", "cs.DC",
})
# Bare "formal" and "formalism" are not this class. British spelling, a double hyphen
# in Yang--Mills, a hyphen in spectral-gap, and "formally verified" / "formal verification" are.
ZENODO_CITER_TITLE = re.compile(
    r"haldane|yang\W{1,3}mills|mass[-\s]?gap|auto-?formal|formaliz|formalis(?!m)|formal proof|"
    r"(?<![A-Za-z])formal(?:ly)?[-\s]verif|\bLean\b|proof assistant|"
    r"spectral[-\s]?gap|transfer[-\s]?gap|\bAKLT\b",
    re.I,
)
ZENODO_CITER_JOB = "harvest:zenodo-citers"
_OPENALEX_SELECT = "id,doi,title,publication_date,authorships,ids,referenced_works"


def in_zenodo_citer_class(paper: dict[str, Any], *, since: str = ZENODO_CITER_SINCE) -> bool:
    """2026 arXiv in the harvest subjects whose title names a formalization or a gap result."""
    domain = str(paper.get("domain") or "")
    published = str(paper.get("published") or "")
    if published < since:
        return False
    if domain not in ZENODO_CITER_DOMAINS and not domain.startswith("math."):
        return False
    return bool(ZENODO_CITER_TITLE.search(str(paper.get("title") or "")))


def paper_from_entry(rid: str, entry: dict[str, Any]) -> dict[str, Any]:
    authors = entry.get("authors") or []
    if isinstance(authors, list):
        text = "; ".join(str(a) for a in authors if a)
    else:
        text = str(authors)
    return {
        "id": rid,
        "title": entry.get("title") or "",
        "domain": entry.get("domain") or "",
        "published": entry.get("published") or "",
        "authors": text,
    }


def openalex_ids_for_arxiv(aids: list[str], get_json: Callable[[str], Any], *, batch_size: int = 40) -> dict[str, str]:
    """Maps an arXiv id to its OpenAlex work id when that work has been cited."""
    best: dict[str, tuple[str, int]] = {}
    for start in range(0, len(aids), batch_size):
        chunk = [a for a in aids[start:start + batch_size] if a]
        if not chunk:
            continue
        params = {
            "filter": "doi:" + "|".join(f"10.48550/arxiv.{a}" for a in chunk),
            "per-page": min(200, max(len(chunk), 25)),
            "select": "id,doi,cited_by_count",
        }
        data = get_json(CC.openalex_works_url(params)) or {}
        for w in data.get("results") or []:
            if not isinstance(w, dict):
                continue
            aid = CC.openalex_arxiv_id(w)
            count = int(w.get("cited_by_count") or 0)
            oid = CC.oa_short(w.get("id"))
            if not aid or not oid or count <= 0:
                continue
            prev = best.get(aid)
            if prev and prev[1] >= count:
                continue
            best[aid] = (oid, count)
    return {aid: oid for aid, (oid, _) in best.items()}


def collect_zenodo_citing_works(
    oa_ids: list[str],
    get_json: Callable[[str], Any],
    *,
    batch_size: int = 10,
    page_size: int = 100,
    max_pages: int = 20,
) -> list[dict[str, Any]]:
    """Zenodo-hosted works citing these OpenAlex ids.

    Pages with `cursor`. A page that is shorter than `page_size` but short of `meta.count`
    is followed when OpenAlex sends `next_cursor` (a 50-result page once hid five works).
    """
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for start in range(0, len(oa_ids), batch_size):
        batch = [i for i in oa_ids[start:start + batch_size] if i]
        if not batch:
            continue
        cursor = "*"
        collected = 0
        for _ in range(max_pages):
            params = {
                "filter": f"cites:{'|'.join(batch)},primary_location.source.id:{OPENALEX_ZENODO_SOURCE}",
                "per-page": page_size,
                "cursor": cursor,
                "select": _OPENALEX_SELECT,
            }
            data = get_json(CC.openalex_works_url(params)) or {}
            results = [w for w in (data.get("results") or []) if isinstance(w, dict)]
            for w in results:
                wid = CC.oa_short(w.get("id"))
                if not wid or wid in seen:
                    continue
                seen.add(wid)
                found.append(w)
            collected += len(results)
            meta = data.get("meta") or {}
            nxt = str(meta.get("next_cursor") or "")
            count = int(meta.get("count") or 0)
            if not results or not nxt or nxt == cursor:
                break
            if len(results) < page_size and collected >= count:
                break
            cursor = nxt
    return found


def zenodo_citer_rows(
    works: list[dict[str, Any]],
    targets_by_oa: dict[str, dict[str, Any]],
    *,
    indexed: set[str],
) -> list[dict[str, Any]]:
    """Citation edges from Zenodo works to the indexed papers their OpenAlex references name.

    arXiv citers are dropped. `citing_id` is set only when that Zenodo id is already a record.
    """
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for w in works:
        ckey, csrc, curl = CC.openalex_citing_key(w)
        title = SB.clean(str(w.get("title") or ""))
        authors = CC.openalex_authors(w)
        if csrc != "zenodo" or not ckey or not title or CC.is_suspicious_zenodo_record(
            title,
            authors=authors,
            language=str(w.get("language") or ""),
            published=SB.iso_date(w.get("publication_date")),
        ):
            continue
        refs = {CC.oa_short(r) for r in (w.get("referenced_works") or [])}
        for oa_id, target in targets_by_oa.items():
            cited_id = str(target.get("id") or "")
            if oa_id not in refs or not cited_id.startswith("arxiv/"):
                continue
            target_authors = str(target.get("authors") or "")
            same = CC.authors_overlap(authors, target_authors)
            key = (ckey, cited_id, "cites")
            if key in rows:
                continue
            aid = cited_id.split("/", 1)[1]
            rows[key] = {
                "citing_key": ckey,
                "citing_id": ckey if ckey in indexed else None,
                "citing_source": "zenodo",
                "cited_id": cited_id,
                "relation": "cites",
                "same_group": same,
                "extractor": "openalex_cites",
                "confidence": 0.98,
                "context": f"Cites arXiv:{aid} (OpenAlex)",
                "citing_title": title[:240],
                "citing_authors": SB.clean(authors)[:240],
                "citing_url": curl,
                "cited_at": SB.iso_date(w.get("publication_date")) or None,
            }
    return list(rows.values())


def fetch_zenodo_record(key: str, *, attempts: int = 4, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Fetches one Zenodo record. A missing deposit is not retried; HTTP 429 and transport errors are."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return S.BY_NAME["zenodo"].fetch(key)
        except SB.NotFound:
            raise
        except SB.SourceError as err:
            last = err
            if attempt + 1 == attempts:
                break
            sleep(min(30.0, 4.0 * (attempt + 1)))
    assert last is not None
    raise last


def collect_zenodo_entries(
    keys: list[str],
    *,
    known: set[str],
    fetch: Callable[[str], dict[str, Any]],
    today: str | None = None,
) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """Entries for Zenodo citing keys that are not indexed yet, pinned to the cited id.

    Returns `(new entries, citing keys Zenodo does not serve)`.
    """
    day = today or SB.today()
    new: list[tuple[str, dict[str, Any]]] = []
    missing: list[str] = []
    for ckey in keys:
        if not ckey.startswith("zenodo/") or ckey in known:
            continue
        num = ckey.split("/", 1)[1]
        try:
            entry = fetch(num)
        except SB.NotFound:
            missing.append(ckey)
            continue
        # The cited id wins even if a later change to fetch() follows Zenodo's version redirect.
        entry = {
            **entry,
            "key": num,
            "source": "zenodo",
            "url": f"https://zenodo.org/records/{num}",
            "doi": f"10.5281/zenodo.{num}",
        }
        entry = {k: v for k, v in entry.items() if v not in (None, "", [], {})}
        entry.update(added=day, added_by=ZENODO_CITER_JOB, refreshed=day)
        new.append((ckey, entry))
    return new, missing


def _openalex_json(url: str) -> dict[str, Any]:
    """OpenAlex JSON, cached for a day. HTTP 429 propagates; sources.get already waits out one Retry-After."""
    try:
        data = SB.get_json(url, max_age=86400)
    except SB.NotFound:
        return {}
    except SB.SourceError as err:
        if "429" in str(err):
            raise
        print(f"OpenAlex failed ({err})", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def load_zenodo_citer_targets(since: str, only: list[str] | None, limit: int | None) -> list[dict[str, Any]]:
    """Indexed arXiv papers to scan. `--ids` names papers directly; otherwise the title class."""
    if only:
        rows = store.conn().execute(
            "SELECT id, entry FROM open_index.entries WHERE id = ANY(%s)",
            [only],
        ).fetchall()
        found = {i: e for i, e in rows}
        for i in only:
            if i not in found:
                print(f"no entry {i}", file=sys.stderr)
        papers = [paper_from_entry(i, found[i]) for i in only if i in found and i.startswith("arxiv/")]
        for i in only:
            if i in found and not i.startswith("arxiv/"):
                print(f"skipped {i}: Zenodo citer scan reads arXiv ids", file=sys.stderr)
    else:
        rows = store.conn().execute(
            """
            SELECT id, entry FROM open_index.entries
            WHERE source = 'arxiv'
              AND coalesce(entry->>'published', '') >= %s
              AND (entry->>'domain' = ANY(%s) OR entry->>'domain' LIKE 'math.%%')
            """,
            [since, list(ZENODO_CITER_DOMAINS)],
        ).fetchall()
        papers = []
        for i, e in rows:
            paper = paper_from_entry(i, e)
            if in_zenodo_citer_class(paper, since=since):
                papers.append(paper)
    papers.sort(key=lambda p: p["id"])
    return papers[:limit] if limit else papers


def index_zenodo_citers(
    *,
    since: str = "2026-01-01",
    ids: str | None = None,
    limit: int | None = None,
    no_upstream: bool = False,
    dry_run: bool = False,
) -> int:
    """Finds Zenodo citers of the class, stores the edges, and adds the deposits as records."""
    only = [p.strip() for p in ids.split(",") if p.strip()] if ids else None
    targets = load_zenodo_citer_targets(since, only, limit)
    print(f"{len(targets)} papers to scan", flush=True)
    if not targets:
        return 0
    try:
        oa = openalex_ids_for_arxiv([t["id"].split("/", 1)[1] for t in targets], _openalex_json)
        print(f"{len(oa)} have OpenAlex citations", flush=True)
        by_oa = {oa[t["id"].split("/", 1)[1]]: t for t in targets if t["id"].split("/", 1)[1] in oa}
        if by_oa:
            print(f"asking OpenAlex for Zenodo citers of {len(by_oa)} works", flush=True)
        works = collect_zenodo_citing_works(list(by_oa), _openalex_json) if by_oa else []
    except SB.SourceError as err:
        print(f"OpenAlex stopped: {err}", file=sys.stderr)
        print("No citation edges were written.", file=sys.stderr)
        return 2
    known = store.ids()
    missing: list[str] = []
    added = 0
    preview = zenodo_citer_rows(works, by_oa, indexed=set()) if by_oa else []
    keys = sorted({r["citing_key"] for r in preview})
    if keys and not no_upstream and not dry_run:
        new, missing = collect_zenodo_entries(keys, known=known, fetch=fetch_zenodo_record)
        for rid, entry in new:
            try:
                added += store.add_all([(rid, entry)])
                known.add(rid)
            except Exception as err:  # one deposit must not drop the rest of the batch
                store.reset()
                print(f"  skip {rid}: {err}", file=sys.stderr)
    # citing_id references open_index.records. A deposit added above is linked once it is served.
    in_records: set[str] = set()
    if keys and not dry_run:
        in_records = {
            i for (i,) in store.conn().execute(
                "SELECT id FROM open_index.records WHERE id = ANY(%s)",
                [keys],
            ).fetchall()
        }
    rows = zenodo_citer_rows(works, by_oa, indexed=in_records) if by_oa else []
    upsert_external_citations(rows, dry_run=dry_run)
    same = sum(1 for r in rows if r["same_group"])
    mode = "[dry-run] " if dry_run else ""
    print(
        f"{mode}{len(rows)} Zenodo citation edges from {len({r['citing_key'] for r in rows})} works "
        f"onto {len({r['cited_id'] for r in rows})} papers ({same} same-group)",
        flush=True,
    )
    for rid, n in Counter(r["cited_id"] for r in rows).most_common(8):
        title = next((t["title"] for t in targets if t["id"] == rid), "")
        print(f"  {n:4d}  {rid}  {title[:70]}", flush=True)
    if dry_run:
        return 0
    if no_upstream:
        print("edges only; citing deposits were not fetched", flush=True)
        return 0
    print(f"upstream: {added} new records, {len(missing)} not on Zenodo", flush=True)
    for ckey in missing:
        print(f"  {ckey}", flush=True)
    return 0
