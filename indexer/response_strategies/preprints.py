"""Preprint archive response discovery strategies: arXiv lab-mention search and IACR ePrint."""

from __future__ import annotations

import re
import urllib.parse

import sources as S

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


def bibliography(key: str) -> list[str]:
    """The AI-made records a paper's bibliography links, read from its arXiv HTML; none when arXiv has no HTML."""
    try:
        page = S.get_text(f"https://arxiv.org/html/{key}")
    except (S.NotFound, S.SourceError):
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
                listing = S.get_text(url, cache=False, headers=FEED_HEADERS)
            except (S.NotFound, S.SourceError):
                continue
            for ep in dict.fromkeys(re.findall(rf'href="/({year}/\d+)"', listing)):
                if ep in seen:
                    continue
                seen.add(ep)
                ep_url = f"https://eprint.iacr.org/{ep}"
                try:
                    page = S.get_text(ep_url, cache=False, headers=FEED_HEADERS)
                except (S.NotFound, S.SourceError):
                    continue
                dates = sorted(set(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", page)))
                day = next((d for d in reversed(dates) if in_window(d, ctx.start, ctx.end)), "")
                if not day:
                    continue
                m = S.MetaParser(page)
                title = S.clean(m.h1 or m.title or ep)
                body = S.clean(re.sub(r"<(script|style|nav)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I))
                ab_m = re.search(r"\bAbstract\b\s*(.{40,1800})", body)
                abstract = ab_m[1] if ab_m else body[:1200]
                authors = [
                    S.clean(a)
                    for a in re.findall(r'<meta[^>]+name=["\']citation_author["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
                ]
                out.append(
                    candidate(
                        ep_url,
                        title,
                        authors or ["IACR ePrint"],
                        day,
                        S.trim(abstract),
                        "IACR ePrint",
                        records=named(page),
                        full=f"{title} {abstract}",
                    )
                )
        return out
