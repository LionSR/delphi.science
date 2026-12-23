"""Preprint archive response discovery strategies: arXiv lab-mention search, Hexagon recent API scan, and IACR ePrint."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Callable

import delphi.sources as S
import delphi.sources.base as SB

from .base import (
    ARXIV_LABS,
    FEED_HEADERS,
    MENTIONS,
    PAPERS,
    VENDOR_CATEGORIES,
    Candidate,
    DiscoveryStrategy,
    SearchContext,
    candidate,
    in_window,
    named,
)

IACR_SEARCH = "https://eprint.iacr.org/search"
IACR_QUERIES = (
    "OpenAI", "Anthropic", "Claude", "Cogentic", "DeepMind", "Gemini",
    "Boolean tensor", "Exponential Time Hypothesis", "Hexagon", "ECDLP",
)
HEXAGON_FAMILY_RE = re.compile(r"\b(?:Family|BSD26|RH26)\s*(\d{3})?\b", re.I)


def bibliography(key: str) -> list[str]:
    """The AI-made records a paper's bibliography links, read from its arXiv HTML; none when arXiv has no HTML."""
    try:
        page = SB.get_text(f"https://arxiv.org/html/{key}")
    except (SB.NotFound, SB.SourceError):
        return []
    return [r for r in named(page) if not r.startswith(PAPERS)]


class ArxivLabStrategy(DiscoveryStrategy):
    """Recent arXiv preprints outside vendor categories whose abstracts name an AI lab."""

    name = "arXiv"
    category = "preprint"

    def find(self, ctx: SearchContext) -> list[Candidate]:
        window = f"submittedDate:[{ctx.start:%Y%m%d}0000 TO {ctx.end:%Y%m%d}2359]"
        vendors = " OR ".join(f"cat:{c}" for c in VENDOR_CATEGORIES)
        query = f"({' OR '.join(f'abs:{name}' for name in ARXIV_LABS)}) AND {window} ANDNOT ({vendors})"
        return [
            candidate(
                e["url"],
                e["title"],
                e.get("authors", []),
                e.get("published", ""),
                e.get("summary", ""),
                "arXiv",
                records=[*named(e.get("summary")), *bibliography(e["key"])],
                how="cites",
                full=f"{e['title']} {e.get('summary', '')}",
            )
            for e in S.ArXiv().harvest(query, 500)
            if MENTIONS.search(f"{e['title']} {e.get('summary', '')}")
        ]


class IacrEprintStrategy(DiscoveryStrategy):
    """Recent IACR ePrint cryptography preprints mentioning an AI lab or recent AI-math breakthroughs."""

    name = "IACR ePrint"
    category = "archive"

    def __init__(self, queries: tuple[str, ...] = IACR_QUERIES):
        self.queries = queries

    def find(self, ctx: SearchContext) -> list[Candidate]:
        seen: set[str] = set()
        out: list[Candidate] = []
        year = ctx.end.year
        for query in self.queries:
            url = f"{IACR_SEARCH}?{urllib.parse.urlencode({'q': query})}"
            try:
                listing = SB.get_text(url, cache=False, headers=FEED_HEADERS)
            except (SB.NotFound, SB.SourceError):
                continue
            for ep in dict.fromkeys(re.findall(rf'href="/({year}/\d+)"', listing)):
                if ep in seen:
                    continue
                seen.add(ep)
                ep_url = f"https://eprint.iacr.org/{ep}"
                try:
                    page = SB.get_text(ep_url, cache=False, headers=FEED_HEADERS)
                except (SB.NotFound, SB.SourceError):
                    continue
                dates = sorted(set(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", page)))
                day = next((d for d in reversed(dates) if in_window(d, ctx.start, ctx.end)), "")
                if not day:
                    continue
                m = SB.MetaParser(page)
                title = SB.clean(m.h1 or m.title or ep)
                body = SB.clean(re.sub(r"<(script|style|nav)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I))
                ab_m = re.search(r"\bAbstract\b\s*(.{40,1800})", body)
                abstract = ab_m[1] if ab_m else body[:1200]
                authors = [
                    SB.clean(a)
                    for a in re.findall(r'<meta[^>]+name=["\']citation_author["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
                ]
                out.append(
                    candidate(
                        ep_url,
                        title,
                        authors or ["IACR ePrint"],
                        day,
                        SB.trim(abstract),
                        "IACR ePrint",
                        records=named(page),
                        full=f"{title} {abstract}",
                    )
                )
        return out


class HexagonRecentStrategy(DiscoveryStrategy):
    """Recent Hexagon preprints whose title or abstract explicitly references an AI lab release or Family NNN paper.

    Catches same-day technical follow-ups (e.g. Dec 20 extensions of Dec 19 OpenAI Math releases) before daily
    Hexagon harvesting and citation-graph extraction have run.
    """

    name = "Hexagon recent"
    category = "preprint"

    def __init__(
        self,
        *,
        max_pages: int = 3,
        page_size: int = 100,
        fetch_page_fn: Callable[[str], dict[str, Any]] | None = None,
    ):
        self.max_pages = max_pages
        self.page_size = page_size
        self._fetch_page = fetch_page_fn

    def find(self, ctx: SearchContext) -> list[Candidate]:
        fetch = self._fetch_page or (lambda url: SB.get_json(url, max_age=1800))
        api = S.Hexagon.API
        cursor: str | None = None
        seen: set[str] = set()
        out: list[Candidate] = []
        for _ in range(self.max_pages):
            url = f"{api}?limit={self.page_size}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
            try:
                page = fetch(url)
            except (SB.NotFound, SB.SourceError):
                break
            works = page.get("works") or []
            if not works:
                break
            all_older = True
            for w in works:
                wid = str(w.get("id") or "").removeprefix("hexagon:")
                if not wid or wid in seen:
                    continue
                seen.add(wid)
                day = SB.iso_date(w.get("published_at") or w.get("published_date") or w.get("created_at") or "")
                if day:
                    if day >= ctx.start.isoformat():
                        all_older = False
                    if not in_window(day, ctx.start, ctx.end):
                        continue
                else:
                    all_older = False
                    day = ctx.end.isoformat()
                title = SB.clean(w.get("title") or "")
                abstract = SB.clean(w.get("abstract") or "")
                blob = f"{title} {abstract}"
                if not (MENTIONS.search(blob) or re.search(r"\bFamily\s+\d{3}\b", blob, re.I)):
                    continue
                authors = [
                    SB.clean(a.get("name") if isinstance(a, dict) else str(a))
                    for a in (w.get("authors") or [])
                    if a
                ]
                out.append(
                    candidate(
                        f"https://hexagonmath.org/abs/{wid}",
                        title,
                        authors or ["Hexagon"],
                        day,
                        SB.trim(abstract),
                        "Hexagon",
                        records=named(blob),
                        how="cites",
                        full=blob,
                    )
                )
            pg = page.get("page") or {}
            cursor = pg.get("next_cursor")
            if all_older or not pg.get("has_more") or not cursor:
                break
        return out
