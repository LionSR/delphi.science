"""Core types, abstractions, and shared text/URL helpers for response discovery strategies."""

from __future__ import annotations

import abc
import datetime as dt
import functools
import html
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Literal, NotRequired, TypedDict

import delphi.index as I
import delphi.sources as S
import delphi.sources.base as SB

# The AI labs, by the names that mark a text as being about their work, with the sources that hold their records. Names
# match whole and with their case, so "hexagonal" and "the hexagon of exponents" are not mentions.
LABS: dict[str, tuple[str, ...]] = {
    "OpenAI": ("openai-math", "yang-mills-group"),
    "GPT": ("openai-math", "yang-mills-group"),
    "Anthropic": ("anthropic-science", "anthropic-crypto-notes", "lean"),
    "Claude": ("anthropic-science", "anthropic-crypto-notes", "lean"),
    "Cogentic": ("cogentic",),
    "DeepMind": ("cogentic", "github", "lean"),
    "Gemini": ("cogentic", "github", "lean"),
    "Aletheia": ("cogentic", "github"),
    "PaperLib": ("github",),
    "Axiom": ("github", "lean"),
    "Hexagon": ("hexagon",),
    "Palomar": ("palomar",),
}
# arXiv's abs: search is case-insensitive, so generic words like "hexagon", "palomar", or "axiom" would flood its 500-paper cap.
ARXIV_LABS = ("OpenAI", "GPT", "Anthropic", "Claude", "Cogentic", "DeepMind", "Gemini", "Aletheia")
MENTIONS = re.compile(rf"\b(?:{'|'.join(LABS)})\b")
# arXiv categories whose papers name the labs as vendors of the models they study, not as authors of a result.
VENDOR_CATEGORIES = ("cs.AI", "cs.CL", "cs.LG", "cs.SE", "cs.HC", "cs.CY", "cs.MA", "cs.IR", "cs.RO", "cs.CV")
# Sources of papers. A bibliography cites them as ordinary references; the citation finders take the ones an abstract names.
PAPERS = ("arxiv/", "doi/", "iacr/")
# Records matched only by link or citation, not by title: arXiv and IACR ePrint have tens of thousands of papers.
SKIP_SOURCES = {"arxiv", "iacr"}
MIN_CONFIDENCE = 0.45
SLOW_SECONDS = 10  # a strategy that takes longer is named in the log
STOP = set(
    "a an and are as at be by for from in into is it of on or our the this to via we with without new "
    "proof proofs paper note result results theorem conjecture problem problems open some two one".split()
)
RESPONSE_RE = re.compile(
    r"\b(audit|verif\w*|formaliz\w*|revisit\w*|alternat\w*|simplif\w*|improv\w*|tighten\w*|"
    r"barrier\w*|obstruct\w*|critiq\w*|errat\w*|exposit\w*|reproduc\w*|reconstruct\w*|"
    r"counterexample\w*|conditional consequences|discrepanc\w*|triangulat\w*|machine-checked|without galactic)\b",
    re.I,
)
HEXAGON_RESPONSE_RE = RESPONSE_RE
FLAGSHIP_SOURCES = ("openai-math", "cogentic", "anthropic-science", "anthropic-crypto-notes", "yang-mills-group", "lean", "web")
CITATION_CITING_SOURCES = ("arxiv", "hexagon", "palomar", "github")
CITATION_CITED_SOURCES = (
    "openai-math", "hexagon", "palomar", "cogentic", "anthropic-science",
    "anthropic-crypto-notes", "lean", "web", "yang-mills-group", "github", "arxiv",
)
CITATION_RELATIONS = ("cites", "formalizes", "extends", "reproduces")
FEED_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}
LINK = re.compile(r"""href=["'](https?://[^"']+)|\barXiv:\s?(\d{4}\.\d{4,5})""", re.I)
MONTH_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2})(?:,\s*(\d{4}))?\b")
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


class Candidate(TypedDict):
    """An item that may respond to indexed records."""
    url: str
    title: str
    authors: list[str]
    date: str
    text: str  # an excerpt
    where: str  # arXiv, the blog's name, or the site
    records: list[str]  # the records it names
    how: Literal["links", "cites"]  # how it names them
    labs: list[str]  # the sources of the labs its full text names, whose titles it is matched against if it names no record
    author: str  # the full name to attach it with (--author), or ""
    via: NotRequired[str]  # the category of the strategy that found it


def candidate(
    url: str,
    title: str,
    authors: Iterable[str],
    date: str,
    text: str,
    where: str,
    *,
    records: Iterable[str] = (),
    how: Literal["links", "cites"] = "links",
    full: str = "",
    author: str = "",
) -> Candidate:
    """Builds a Candidate; `full` is its whole text, scanned for lab mentions."""
    labs = sorted({src for name in MENTIONS.findall(full) for src in LABS[name]})
    return Candidate(
        url=url,
        title=title,
        authors=list(authors),
        date=date,
        text=text,
        where=where,
        records=list(records),
        how=how,
        labs=labs,
        author=author,
    )


def words(text: str | None) -> list[str]:
    """Distinctive words, roughly singularized: Sidorenko's and counterexamples match Sidorenko and counterexample."""
    found = re.findall(r"[a-z][a-z0-9-]+", SB.clean(text).lower().replace("’s", "").replace("'s", ""))
    return [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in found if w not in STOP and len(w) > 2]


def surname(name: str | None) -> str:
    """Extracts a surname: 'Craig' from 'Nathaniel Craig' or 'Craig, N.' (INSPIRE)."""
    name = (name or "").strip()
    return name.split(",")[0].strip() if "," in name else (name.split() or [""])[-1]


def in_window(day: str, start: dt.date, end: dt.date) -> bool:
    return start.isoformat() <= day[:10] <= end.isoformat()


def live(where: str, params: list[Any]) -> list[dict[str, Any]]:
    """The entries matching a SQL condition that are neither gone nor merged."""
    return [
        e for _, e in I.load(
            f"({where}) AND NOT coalesce((entry->>'gone')::boolean, false) AND entry->>'merged_into' IS NULL",
            params,
        )
    ]


def linked_ids(urls: Iterable[str]) -> list[str]:
    """Canonical record ids named by URLs or arXiv ids (or canonical URL for plain web records)."""
    ids = []
    for url in urls:
        clean = urllib.parse.urldefrag(url.strip())[0]  # a section link names its paper
        try:
            src, key = S.detect(clean)
        except ValueError:
            continue
        ids.append(S.identity(clean) if src.name == "web" else f"{src.name}/{key}")
    return list(dict.fromkeys(ids))


def named(text: str | None) -> list[str]:
    """The ids of the records an HTML text links or names by arXiv id."""
    return linked_ids(html.unescape(m[1] or m[2]) for m in LINK.finditer(text or ""))


def parse_line_dates(line: str, ref_date: dt.date) -> list[dt.date]:
    """Parses human dates like 'Dec 12, 2026' or 'Dec 19' in an index line."""
    out = []
    for m in MONTH_DATE.finditer(line):
        month, day = MONTHS[m[1][:3]], int(m[2])
        year = int(m[3]) if m[3] else ref_date.year
        try:
            d = dt.date(year, month, day)
        except ValueError:
            continue
        if not m[3] and d > ref_date:
            try:
                d = dt.date(year - 1, month, day)
            except ValueError:
                continue
        out.append(d)
    return out


@functools.cache
def new_papers(start: dt.date, end: dt.date) -> tuple[dict[str, Any], ...]:
    """Indexed arXiv papers published in the window."""
    return tuple(live("source = 'arxiv' AND entry->>'published' BETWEEN %s AND %s", [start.isoformat(), end.isoformat()]))


@dataclass
class SearchContext:
    """Shared execution context passed to every DiscoveryStrategy."""
    start: dt.date
    end: dt.date
    live_fn: Callable[[str, list[Any]], list[dict[str, Any]]] = live
    new_papers_fn: Callable[[dt.date, dt.date], tuple[dict[str, Any], ...]] = new_papers

    def papers(self) -> tuple[dict[str, Any], ...]:
        return self.new_papers_fn(self.start, self.end)


class DiscoveryStrategy(abc.ABC):
    """Base class for a response-discovery strategy."""

    name: str = ""
    category: str = "general"

    @abc.abstractmethod
    def find(self, ctx: SearchContext) -> list[Candidate]:
        """Returns candidate responses discovered for `ctx.start..ctx.end`."""

    def __call__(self, start: dt.date, end: dt.date) -> list[Candidate]:
        return self.find(SearchContext(start=start, end=end))


@dataclass
class StrategyRunResult:
    """Aggregated outcome of executing a set of strategies."""
    candidates: list[Candidate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


class StrategyRegistry:
    """Holds ordered DiscoveryStrategy instances with category/name filtering and isolated execution."""

    def __init__(self, strategies: Iterable[DiscoveryStrategy] = ()):
        self._strategies: list[DiscoveryStrategy] = list(strategies)

    def register(self, strategy: DiscoveryStrategy) -> None:
        self._strategies.append(strategy)

    @property
    def strategies(self) -> tuple[DiscoveryStrategy, ...]:
        return tuple(self._strategies)

    def select(self, *, only: Iterable[str] | None = None, exclude: Iterable[str] | None = None) -> list[DiscoveryStrategy]:
        only_set = {s.strip().lower() for s in (only or ()) if s.strip()}
        excl_set = {s.strip().lower() for s in (exclude or ()) if s.strip()}
        out = []
        for st in self._strategies:
            keys = {st.name.lower(), st.category.lower()}
            if only_set and not (keys & only_set):
                continue
            if excl_set and (keys & excl_set):
                continue
            out.append(st)
        return out

    def run(
        self,
        ctx: SearchContext,
        *,
        only: Iterable[str] | None = None,
        exclude: Iterable[str] | None = None,
    ) -> StrategyRunResult:
        res = StrategyRunResult()
        for st in self.select(only=only, exclude=exclude):
            began = time.monotonic()
            try:
                found = st.find(ctx)
                for c in found:
                    c["via"] = st.category
                res.candidates.extend(found)
                res.counts[st.name] = len(found)
            except Exception as err:  # isolate a failing source so the rest of the run still produces a report
                res.errors.append(f"{st.name} ({type(err).__name__}: {err})")
            if (took := time.monotonic() - began) >= SLOW_SECONDS:
                print(f"{st.name}: {took:.0f} s", file=sys.stderr, flush=True)
        return res
