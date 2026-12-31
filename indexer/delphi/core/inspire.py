"""Full-text search of INSPIRE-HEP for arXiv papers, in date windows small enough to read whole."""

from __future__ import annotations

import datetime as dt
import time
import urllib.parse
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import delphi.core as CC
from delphi.core.constants import INSPIRE_LIT

PAGE_SIZE = 100


def date_windows(since: str, until: str = "", chunk_days: int = 62) -> list[tuple[str, str]]:
    """Splits [since, until) into bounded date windows so high-volume queries never truncate older months."""
    start = dt.date.fromisoformat(since)
    end = dt.date.fromisoformat(until) if until else (dt.date.today() + dt.timedelta(days=1))
    if end <= start:
        return [(start.isoformat(), (start + dt.timedelta(days=1)).isoformat())]
    windows: list[tuple[str, str]] = []
    cur = start
    while cur < end:
        nxt = min(end, cur + dt.timedelta(days=chunk_days))
        windows.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt
    return windows


def halves(start: str, end: str) -> list[tuple[str, str]]:
    """The two halves of a date window, or nothing for a window of one day."""
    first, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if (last - first).days <= 1:
        return []
    middle = (first + dt.timedelta(days=(last - first).days // 2)).isoformat()
    return [(start, middle), (middle, end)]


def fulltext_arxiv_ids(
    queries: Iterable[str],
    *,
    since: str,
    until: str = "",
    max_pages: int = 8,
    refresh: bool = False,
    bucket: str,
    cache_root: Path,
    user_agent: str,
) -> set[str]:
    """The arXiv papers any of the queries finds. A window with more results than `max_pages` can hold is halved."""
    found: set[str] = set()

    def read(query: str, page: int) -> dict[str, Any]:
        params = urllib.parse.urlencode({"q": query, "size": PAGE_SIZE, "page": page, "fields": "arxiv_eprints"})
        data = CC.cached_json(f"{INSPIRE_LIT}?{params}", bucket, timeout=20, refresh=refresh, cache_root=cache_root, user_agent=user_agent)
        return (data or {}).get("hits") or {}

    def search(terms: str, start: str, end: str) -> None:
        query = f"({terms}) and de >= {start} and de < {end}"
        reply = read(query, 1)
        if int(reply.get("total") or 0) > max_pages * PAGE_SIZE and (parts := halves(start, end)):
            for part in parts:
                search(terms, *part)
            return
        for page in range(1, max_pages + 1):
            hits = (reply if page == 1 else read(query, page)).get("hits") or []
            for hit in hits:
                eprints = (hit.get("metadata") or {}).get("arxiv_eprints") or []
                if eprints and eprints[0].get("value"):
                    found.add(CC.strip_ver(str(eprints[0]["value"])))
            if len(hits) < PAGE_SIZE:
                break
            time.sleep(0.12)

    terms = list(queries)
    for start, end in date_windows(since, until):
        for term in terms:
            search(term, start, end)
    return found
