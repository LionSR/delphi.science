"""Pages through an arXiv API search, newest first."""

from __future__ import annotations

import datetime as dt
import http.client
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import TypedDict

import delphi.sources.base as SB
from delphi.core.identity import clean_text, strip_arxiv_version

ARXIV_NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
ARXIV_API = "https://export.arxiv.org/api/query"


class ArxivHit(TypedDict):
    id: str
    title: str
    authors: list[str]
    comment: str
    summary: str
    published: str  # YYYY-MM-DD


def submitted_between(since: dt.date, until: dt.date) -> str:
    return f"submittedDate:[{since:%Y%m%d}0000 TO {until:%Y%m%d}2359]"


def parse_arxiv_feed(xml_text: str) -> tuple[int, list[ArxivHit]]:
    """The total number of hits and the papers of one Atom page. The API reports its own errors as an entry, left out here."""
    root = ET.fromstring(xml_text)
    total = int(root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults", "0") or 0)
    hits: list[ArxivHit] = []
    for e in root.findall("a:entry", ARXIV_NS):
        raw_id = (e.findtext("a:id", "", ARXIV_NS) or "").strip()
        if "/api/errors" in raw_id or e.find("a:title", ARXIV_NS) is None:
            continue
        hits.append({
            "id": strip_arxiv_version(raw_id.rsplit("/abs/", 1)[-1]),
            "title": clean_text(e.findtext("a:title", "", ARXIV_NS), 300),
            "authors": [clean_text(a.findtext("a:name", "", ARXIV_NS), 80) for a in e.findall("a:author", ARXIV_NS)],
            "comment": clean_text(e.findtext("x:comment", "", ARXIV_NS), 2000),
            "summary": clean_text(e.findtext("a:summary", "", ARXIV_NS), 4000),
            "published": (e.findtext("a:published", "", ARXIV_NS) or "")[:10],
        })
    return total, hits


def search_arxiv(query: str, *, max_results: int, page_size: int) -> tuple[list[ArxivHit], bool]:
    """The papers matching `query`, and whether every page was read: a page that fails three times ends the search."""
    quoted = urllib.parse.quote(query, safe=":()[]")
    start, total = 0, max_results
    out: list[ArxivHit] = []
    while start < min(total, max_results):
        size = min(page_size, max_results - start)
        url = f"{ARXIV_API}?search_query={quoted}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={size}"
        page: list[ArxivHit] = []
        for attempt in range(3):
            try:
                total, page = parse_arxiv_feed(SB.get(url, cache=False).decode("utf-8", "replace"))
            except (SB.SourceError, SB.NotFound, OSError, http.client.HTTPException, ET.ParseError) as err:
                print(f"arXiv search: page {start} failed ({err}); retrying", flush=True)
            if page or start >= total:
                break
            time.sleep(5 * (attempt + 1))
        if not page:
            return out, start >= total
        out.extend(page)
        start += len(page)
        if start < min(total, max_results):
            time.sleep(3)
    return out, start >= total
