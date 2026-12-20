"""Finds new items that may respond to indexed records: posts on the research blogs in indexer/blogs.json, arXiv and Zenodo
papers that name an AI lab or cite a record and name it in their abstract, MathOverflow, CSTheory and Physics Stack Exchange
posts, and Bluesky posts that link the labs' records.

An item names its records when it links them (any URL or arXiv id that an adapter in sources.py recognizes) or cites
them; for an arXiv paper that names a lab, that includes the AI-made records its bibliography links. An item that
names no record but names a lab is matched against the titles of that lab's records, ranked by IDF-weighted title
overlap. Writes a Markdown report with the `python3 indexer/index.py discuss` command that attaches each match after review,
leaving out what the earlier reports in the same folder already listed. Nothing is attached.

  python3 indexer/candidates.py [--days 7] [--until 2026-10-25] [--out reports/responses/2026-10-25.md]

Citations of physics papers come from INSPIRE, and of the others from Semantic Scholar, whose keyless rate limit is
shared by everyone: set S2_API_KEY to use a key.
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import functools
import html
import json
import math
import os
import re
import shlex
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator, Literal, TypedDict

import citations as CG
import index as I
import sources as S

# The AI labs, by the names that mark a text as being about their work, with the sources that hold their records. Names
# match whole and with their case, so "hexagonal" and "the hexagon of exponents" are not mentions.
LABS: dict[str, tuple[str, ...]] = {
    "OpenAI": ("openai-math", "yang-mills-group"),
    "GPT": ("openai-math", "yang-mills-group"),
    "Anthropic": ("anthropic-science", "lean"),
    "Claude": ("anthropic-science", "lean"),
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
PAPERS = ("arxiv/", "doi/")
# Records matched only by link or citation, not by title: arXiv has tens of thousands of papers.
SKIP_SOURCES = {"arxiv"}
MIN_CONFIDENCE = 0.45
STOP = set("a an and are as at be by for from in into is it of on or our the this to via we with without new "
           "proof proofs paper note result results theorem conjecture problem problems open some two one".split())
SE_SITES = (
    "mathoverflow.net",
    "cstheory.stackexchange.com",
    "physics.stackexchange.com",
    "crypto.stackexchange.com",
    "quantumcomputing.stackexchange.com",
)
S2_BATCH = ("https://api.semanticscholar.org/graph/v1/paper/batch"
            "?fields=title,abstract,authors,publicationDate,externalIds,references.externalIds,references.authors")
S2_IDS = 100  # papers per batch request, to keep replies with their references small
OPENALEX = "https://api.openalex.org/works"
OPENALEX_ARXIV = "S4306400194"  # arXiv's OpenAlex source id
OPENALEX_IDS = 50
INSPIRE = "https://inspirehep.net/api/literature"
INSPIRE_FIELDS = "arxiv_eprints,titles,authors.full_name,abstracts.value,preprint_date,references.reference.arxiv_eprint,references.reference.authors.full_name"
INSPIRE_DOMAINS = ("hep-", "gr-qc", "nucl-", "quant-ph", "math-ph")  # arXiv categories INSPIRE lists
INSPIRE_IDS = 50
BSKY = "https://api.bsky.app/xrpc"
# Searches for posts linking the labs' pages or verification indices; other records are found by URL.
BSKY_SEARCHES: tuple[dict[str, str], ...] = (
    {"url": "https://github.com/openai/math"},
    {"domain": "mathcommunity.github.io"},
    {"url": "https://www.anthropic.com/research"},
    {"domain": "hexagonmath.org"},
    {"domain": "palomar-registry.org"},
    {"url": "https://github.com/google-deepmind/formal-papers"},
    {"url": "https://github.com/google-deepmind/superhuman"},
    {"url": "https://serfatysylvia.github.io/AI-proofs-commentary"},
    {"q": "math.mit.edu/~drew"},
    {"q": "cogentic_research_papers"},
)
BSKY_RECENT_SOURCES = ("openai-math", "yang-mills-group", "anthropic-science", "cogentic", "lean", "web")
SUTHERLAND = "https://math.mit.edu/~drew/"
SERFATY_HUB = "https://serfatysylvia.github.io/AI-proofs-commentary/"
IACR_SEARCH = "https://eprint.iacr.org/search"
IACR_QUERIES = ("OpenAI", "Anthropic", "Claude", "Cogentic", "DeepMind", "Gemini", "Boolean tensor", "Exponential Time Hypothesis", "Hexagon", "ECDLP")
RESPONSE_RE = re.compile(
    r"\b(audit|verif\w*|formaliz\w*|revisit\w*|alternat\w*|simplif\w*|improv\w*|tighten\w*|"
    r"barrier\w*|obstruct\w*|critiq\w*|errat\w*|exposit\w*|reproduc\w*|reconstruct\w*|"
    r"counterexample\w*|conditional consequences|discrepanc\w*|triangulat\w*|machine-checked|without galactic)\b",
    re.I,
)
HEXAGON_RESPONSE_RE = RESPONSE_RE
GH_SEARCH_QUERIES = (
    '"openai/math"',
    '"hexagonmath.org"',
    '"anthropics/formal-math"',
    '"google-deepmind/formal-papers"',
    '"google-deepmind/superhuman"',
    '"cogentic_research_papers"',
    '"palomar-registry.org"',
)
GH_LAB_ORGS = ("openai/", "anthropics/", "google-research/", "google-deepmind/")
FLAGSHIP_SOURCES = ("openai-math", "cogentic", "anthropic-science", "yang-mills-group", "lean", "web")
CITATION_CITING_SOURCES = ("arxiv", "hexagon", "palomar", "github")
CITATION_CITED_SOURCES = ("openai-math", "hexagon", "palomar", "cogentic", "anthropic-science", "lean", "web", "yang-mills-group", "github", "arxiv")
CITATION_RELATIONS = ("cites", "formalizes", "extends", "reproduces")
if not S.TOKEN:
    S.TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
FEED_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}
BOT = re.compile(r"bot\b|arxiv", re.I)  # accounts that post every new paper


class Blog(TypedDict, total=False):
    name: str
    feed: str
    authors: dict[str, str]  # the feed's author names, by the full names to credit
    author: str  # the full name for posts whose feed entry names no author


def load_blogs(path: Path) -> list[Blog]:
    blogs = json.loads(path.read_text())["blogs"]
    for b in blogs:
        if not (set(b) <= set(Blog.__annotations__) and isinstance(b.get("name"), str) and isinstance(b.get("feed"), str)
                and isinstance(b.get("authors", {}), dict) and isinstance(b.get("author", ""), str)):
            raise ValueError(f"{path.name}: not a blog entry: {b!r}")
    return blogs


BLOGS = load_blogs(Path(__file__).with_name("blogs.json"))


class Hub(TypedDict, total=False):
    name: str
    kind: Literal["html-index", "github-repo"]
    url: str
    repo: str
    author: str
    line_filter: str
    href_pattern: str
    exclude_hrefs: list[str]
    path_pattern: str


class FediverseAccount(TypedDict):
    name: str
    feed: str
    author: str


def load_hubs(path: Path) -> tuple[list[Hub], list[FediverseAccount]]:
    if not path.exists():
        return [], []
    data = json.loads(path.read_text())
    hubs = data.get("hubs") or []
    fedi = data.get("fediverse") or []
    for h in hubs:
        if not (set(h) <= set(Hub.__annotations__) and isinstance(h.get("name"), str) and h.get("kind") in ("html-index", "github-repo")):
            raise ValueError(f"{path.name}: not a hub entry: {h!r}")
    for f in fedi:
        if not (set(f) <= set(FediverseAccount.__annotations__) and isinstance(f.get("name"), str)
                and isinstance(f.get("feed"), str) and isinstance(f.get("author"), str)):
            raise ValueError(f"{path.name}: not a fediverse entry: {f!r}")
    return hubs, fedi


HUBS, FEDIVERSE = load_hubs(Path(__file__).with_name("hubs.json"))


class Candidate(TypedDict):
    """An item that may respond to records."""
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


def candidate(url: str, title: str, authors: Iterable[str], date: str, text: str, where: str, *, records: Iterable[str] = (),
              how: Literal["links", "cites"] = "links", full: str = "", author: str = "") -> Candidate:
    """An item; `full` is its whole text, read for lab names."""
    labs = sorted({src for name in MENTIONS.findall(full) for src in LABS[name]})
    return Candidate(url=url, title=title, authors=list(authors), date=date, text=text, where=where, records=list(records),
                     how=how, labs=labs, author=author)


def words(text: str | None) -> list[str]:
    """Distinctive words, roughly singularized: Sidorenko's and counterexamples match Sidorenko and counterexample."""
    found = re.findall(r"[a-z][a-z0-9-]+", S.clean(text).lower().replace("’s", "").replace("'s", ""))
    return [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in found if w not in STOP and len(w) > 2]


def live(where: str, params: list[Any]) -> list[dict[str, Any]]:
    """The entries matching a condition that are not gone."""
    return [e for _, e in I.load(f"({where}) AND NOT coalesce((entry->>'gone')::boolean, false) AND entry->>'merged_into' IS NULL", params)]


def attached(entries: Iterable[dict[str, Any]]) -> set[tuple[str, str]]:
    """(record id, link identity) for every link already attached, so an item is reported once for each record."""
    return {(I.rid(e), S.identity(d["url"])) for e in entries for d in e.get("discussion") or []}


COMMAND = re.compile(r"`python3 (?:indexer/)?index\.py discuss (.+?)`")


def reported(folder: Path, start: dt.date, end: dt.date) -> set[tuple[str, str]]:
    """(record id, link identity) for each command in the earlier reports in the folder that overlap the window (named
    by date, from start until before end), so a daily run lists only what they did not."""
    out = set()
    for p in folder.glob("*.md"):
        if start.isoformat() <= p.stem < end.isoformat():
            for m in COMMAND.finditer(p.read_text()):
                rid, url = shlex.split(m[1])[:2]
                out.add((rid, S.identity(url)))
    return out


LINK = re.compile(r"""href=["'](https?://[^"']+)|\barXiv:\s?(\d{4}\.\d{4,5})""", re.I)


def linked_ids(urls: Iterable[str]) -> list[str]:
    """The ids of the records the URLs or arXiv ids point at (or canonical URL for plain web pages so custom and legacy web keys resolve by URL)."""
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


class Matcher:
    """Scores an item's text against the titles of the records of the labs it names: the IDF-weighted share of a title's
    words that the item uses, counted when it uses at least three of them (all of a shorter title)."""

    TOP = 3
    SHARED = 3

    def __init__(self, entries: list[dict[str, Any]]):
        titled = [(e, set(words(f"{e.get('title')} {e.get('family_title', '')}"))) for e in entries]
        titled = [(e, t) for e, t in titled if len(t) >= 2]  # a one-word title matches anything
        df = Counter(w for _, t in titled for w in t)
        self.idf = {w: math.log((1 + len(titled)) / (1 + n)) + 1 for w, n in df.items()}
        self.records = [(e, t, sum(self.idf[w] for w in t)) for e, t in titled]

    def match(self, text: str, sources: Iterable[str]) -> list[tuple[float, dict[str, Any]]]:
        have, sources = set(words(text)), set(sources)
        scored: dict[str, tuple[float, dict[str, Any]]] = {}
        for e, title, total in self.records:
            shared = title & have
            if e["source"] not in sources or len(shared) < min(self.SHARED, len(title)):
                continue
            score = sum(self.idf[w] for w in shared) / total
            # One line per family: versions of one OpenAI manuscript share a family.
            group = f"{e['source']}:{e.get('family') or e['key']}"
            if score >= MIN_CONFIDENCE and score > scored.get(group, (0.0, {}))[0]:
                scored[group] = (score, e)
        return sorted(scored.values(), key=lambda s: -s[0])[: self.TOP]


# ---- Finders: each returns the candidates dated in the window ----


def in_window(day: str, start: dt.date, end: dt.date) -> bool:
    return start.isoformat() <= day[:10] <= end.isoformat()


def bibliography(key: str) -> list[str]:
    """The AI-made records a paper's bibliography links, read from its arXiv HTML; none when arXiv has no HTML for it."""
    try:
        page = S.get_text(f"https://arxiv.org/html/{key}")
    except (S.NotFound, S.SourceError):
        return []
    return [r for r in named(page) if not r.startswith(PAPERS)]


def arxiv_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    window = f"submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
    vendors = " OR ".join(f"cat:{c}" for c in VENDOR_CATEGORIES)
    query = f"({' OR '.join(f'abs:{name}' for name in ARXIV_LABS)}) AND {window} ANDNOT ({vendors})"
    return [candidate(e["url"], e["title"], e.get("authors", []), e.get("published", ""), e.get("summary", ""), "arXiv",
                      records=[*named(e.get("summary")), *bibliography(e["key"])], how="cites", full=f"{e['title']} {e.get('summary', '')}")
            for e in S.ArXiv().harvest(query, 500) if MENTIONS.search(f"{e['title']} {e.get('summary', '')}")]


def surname(name: str | None) -> str:
    """Craig from "Nathaniel Craig" or "Craig, N." (INSPIRE)."""
    name = (name or "").strip()
    return name.split(",")[0].strip() if "," in name else (name.split() or [""])[-1]


def citing(papers: Iterable[dict[str, Any] | None]) -> list[Candidate]:
    """The papers (in Semantic Scholar's shape) whose abstract names a paper they cite, by its arXiv id or an author's
    surname ("a variant of the algorithm described by Craig"). A cited paper that shares a surname with the citing
    paper's authors is their own earlier work, so it does not count."""
    out = []
    for p in filter(None, papers):
        abstract, own = p.get("abstract") or "", {surname(a.get("name")) for a in p.get("authors") or []}
        ids = []
        for r in p.get("references") or []:
            arxiv = (r.get("externalIds") or {}).get("ArXiv")
            names = {surname(a.get("name")) for a in r.get("authors") or []} - {""}
            if arxiv and not names & own and (arxiv in abstract or any(re.search(rf"\b{re.escape(n)}\b", abstract) for n in names)):
                ids.append(f"arxiv/{arxiv}")
        if ids and (key := (p.get("externalIds") or {}).get("ArXiv")):
            out.append(candidate(f"https://arxiv.org/abs/{key}", p.get("title") or "", [a.get("name") or "" for a in p.get("authors") or []],
                                 p.get("publicationDate") or "", S.trim(abstract), "arXiv", records=ids, how="cites"))
    return out


@functools.cache
def new_papers(start: dt.date, end: dt.date) -> tuple[dict[str, Any], ...]:
    """Indexed arXiv papers published in the window."""
    return tuple(live("source = 'arxiv' AND entry->>'published' BETWEEN %s AND %s", [start.isoformat(), end.isoformat()]))


def cited_record_id(ref: dict[str, Any]) -> str:
    """Canonical indexed id for an extracted reference, including a DOI that names a Zenodo record."""
    tid, url = ref.get("target_id") or "", ref.get("target_url") or ""
    if url:
        try:
            src, key = S.detect(url)
        except ValueError:
            pass
        else:
            if src.name != "web":
                return f"{src.name}/{key}"
    return tid


def zenodo_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Zenodo works whose abstracts name an independently authored indexed work in their bibliography."""
    papers = live("source = 'zenodo' AND entry->>'published' BETWEEN %s AND %s", [start.isoformat(), end.isoformat()])
    refs_by_id = {
        I.rid(e): CG.extract_zenodo({"id": I.rid(e), "source": e["source"], "url": e.get("url"), "record": e})
        for e in papers
    }
    ids = sorted({rid for refs in refs_by_id.values() for ref in refs if (rid := cited_record_id(ref))})
    linked = {I.rid(e): e for e in live("id = ANY(%s)", [ids])} if ids else {}
    out = []
    for e in papers:
        citing_id = I.rid(e)
        own = {surname(a) for a in e.get("authors") or []} - {""}
        abstract = S.clean(e.get("summary"))
        records = []
        for ref in refs_by_id[citing_id]:
            rid = cited_record_id(ref)
            target = linked.get(rid)
            if not target or rid == citing_id:
                continue
            names = {surname(a) for a in target.get("authors") or []} - {""}
            if names & own:
                continue
            identifiers = [target.get("url") or "", target.get("doi") or ""]
            if target["source"] in ("arxiv", "zenodo"):
                identifiers.append(target["key"])
            named_in_abstract = any(x and x.lower() in abstract.lower() for x in identifiers)
            named_in_abstract = named_in_abstract or any(
                re.search(rf"\b{re.escape(n)}\b", abstract, re.I) for n in names
            )
            if named_in_abstract:
                records.append(rid)
        if records:
            out.append(candidate(
                e.get("url") or f"https://zenodo.org/records/{e['key']}", e.get("title") or "", e.get("authors") or [],
                e.get("published") or "", S.trim(abstract), "Zenodo", records=dict.fromkeys(records), how="cites",
                full=f"{e.get('title', '')} {abstract}",
            ))
    return out


def physics(e: dict[str, Any]) -> bool:
    return (e.get("domain") or "").startswith(INSPIRE_DOMAINS)


def inspire_paper(m: dict[str, Any]) -> dict[str, Any]:
    """An INSPIRE record in Semantic Scholar's shape."""
    names = lambda authors: [{"name": a.get("full_name")} for a in authors or []]  # noqa: E731
    return {"externalIds": {"ArXiv": m["arxiv_eprints"][0]["value"]}, "title": m["titles"][0]["title"], "authors": names(m.get("authors")),
            "abstract": (m.get("abstracts") or [{}])[0].get("value", ""), "publicationDate": m.get("preprint_date", ""),
            "references": [{"externalIds": {"ArXiv": r["reference"].get("arxiv_eprint")}, "authors": names(r["reference"].get("authors"))}
                           for r in m.get("references") or []]}


def inspire_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """New physics papers that cite a record and name it in their abstract, with references from INSPIRE."""
    keys = [e["key"] for e in new_papers(start, end) if physics(e)]
    out = []
    for i in range(0, len(keys), INSPIRE_IDS):
        q = urllib.parse.urlencode({"q": " or ".join(f"arxiv:{k}" for k in keys[i:i + INSPIRE_IDS]), "size": INSPIRE_IDS, "fields": INSPIRE_FIELDS})
        hits = S.get_json(f"{INSPIRE}?{q}", cache=False)["hits"]["hits"]
        out += citing(inspire_paper(h["metadata"]) for h in hits if h["metadata"].get("arxiv_eprints"))
    return out


def openalex_abstract(inv: dict[str, list[int]] | None) -> str:
    """Reconstructs an abstract string from OpenAlex's inverted index."""
    if not inv:
        return ""
    words_by_pos = sorted((pos, word) for word, positions in inv.items() for pos in positions)
    return " ".join(word for _, word in words_by_pos)


ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)


def openalex_arxiv_id(w: dict[str, Any]) -> str:
    """Extracts an arXiv id from an OpenAlex work's DOI or locations."""
    if m := ARXIV_DOI.search(w.get("doi") or ""):
        return m[1]
    for loc in w.get("locations") or []:
        if m := ARXIV_URL.search(loc.get("landing_page_url") or loc.get("pdf_url") or ""):
            return m[1]
    return ""


def openalex_authors(w: dict[str, Any]) -> list[dict[str, str]]:
    return [{"name": (a.get("author") or {}).get("display_name") or ""} for a in w.get("authorships") or []]


def openalex_papers(keys: list[str]) -> list[dict[str, Any]]:
    """OpenAlex fallback when Semantic Scholar rate-limits keyless requests; returns Semantic Scholar's paper shape."""
    works: list[dict[str, Any]] = []
    for i in range(0, len(keys), OPENALEX_IDS):
        dois = "|".join(f"https://doi.org/10.48550/arXiv.{k}" for k in keys[i:i + OPENALEX_IDS])
        q = urllib.parse.urlencode({
            "filter": f"doi:{dois}",
            "select": "id,doi,title,publication_date,authorships,abstract_inverted_index,referenced_works,locations",
            "per-page": OPENALEX_IDS,
        })
        works.extend(S.get_json(f"{OPENALEX}?{q}", cache=False).get("results") or [])
    ref_ids = sorted({r.rsplit("/", 1)[-1] for w in works if w.get("abstract_inverted_index") for r in w.get("referenced_works") or []})
    resolved: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ref_ids), OPENALEX_IDS):
        ids = "|".join(ref_ids[i:i + OPENALEX_IDS])
        q = urllib.parse.urlencode({
            "filter": f"ids.openalex:{ids},locations.source.id:{OPENALEX_ARXIV}",
            "select": "id,doi,locations,authorships",
            "per-page": OPENALEX_IDS,
        })
        for rw in S.get_json(f"{OPENALEX}?{q}", cache=False).get("results") or []:
            if arxiv := openalex_arxiv_id(rw):
                resolved[rw["id"]] = {"externalIds": {"ArXiv": arxiv}, "authors": openalex_authors(rw)}
    out = []
    for w in works:
        if not (arxiv := openalex_arxiv_id(w)):
            continue
        out.append({
            "externalIds": {"ArXiv": arxiv},
            "title": w.get("title") or "",
            "authors": openalex_authors(w),
            "abstract": openalex_abstract(w.get("abstract_inverted_index")),
            "publicationDate": w.get("publication_date") or "",
            "references": [resolved[r] for r in w.get("referenced_works") or [] if r in resolved],
        })
    return out


def semantic_scholar_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """New papers outside physics that cite a record and name it in their abstract, with references from Semantic Scholar
    (falling back to OpenAlex when Semantic Scholar returns HTTP 429)."""
    keys = [e["key"] for e in new_papers(start, end) if not physics(e)]
    api_key = os.environ.get("S2_API_KEY", "").strip()
    out = []
    for i in range(0, len(keys), S2_IDS):
        body = json.dumps({"ids": [f"ARXIV:{k}" for k in keys[i:i + S2_IDS]]}).encode()
        try:
            out += citing(S.get_json(S2_BATCH, data=body, cache=False, headers={"x-api-key": api_key} if api_key else None))
        except S.SourceError as err:
            if "HTTP 429" in str(err):
                out += citing(openalex_papers(keys[i:]))
                break
            raise S.SourceError(f"{err}{'' if api_key else '; set S2_API_KEY'}") from None
    return out


def stackexchange_candidates(host: str, start: dt.date, end: dt.date) -> list[Candidate]:
    """Questions and answers posted in the window that link a record or name an AI lab. One listing per kind,
    filtered here, uses less of the keyless API quota than a search per term."""
    window = {"fromdate": int(dt.datetime.combine(start, dt.time()).timestamp()), "todate": int(dt.datetime.combine(end, dt.time.max).timestamp())}
    out = []
    for kind in ("questions", "answers"):
        for page in range(1, 11):
            q = urllib.parse.urlencode({"site": S.STACKEXCHANGE[host], **window, "pagesize": 100, "page": page, "filter": "withbody"})
            data = S.get_json(f"https://api.stackexchange.com/2.3/{kind}?{q}", cache=False)
            time.sleep(data.get("backoff", 0))  # the API refuses the next request until then
            for item in data.get("items", []):
                full = f"{item.get('title', '')} {item.get('body', '')}"
                if (ids := named(item.get("body"))) or MENTIONS.search(full):
                    link = S.stackexchange_item(item)
                    url = item["link"] if kind == "questions" else f"https://{host}/a/{item['answer_id']}"  # an answer link credits its author
                    out.append(candidate(url, link["title"] or f"An answer on {host}", [link["author"]], link["date"], link["text"], host,
                                         records=ids, full=full))
            if not data.get("has_more") or data.get("quota_remaining") == 0:
                break
    return out


FEED = {"a": "http://www.w3.org/2005/Atom", "dc": "http://purl.org/dc/elements/1.1/", "content": "http://purl.org/rss/1.0/modules/content/"}


def rss_date(text: str) -> str:
    try:
        return email.utils.parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError):
        return S.iso_date(text)


def posts(feed: bytes) -> Iterator[dict[str, str]]:
    """Each post in an RSS or Atom feed: its link, title, author as the feed names it, date, and body (HTML)."""
    root = ET.fromstring(feed)

    def t(el: ET.Element, *paths: str) -> str:
        return next((x for p in paths if (x := (el.findtext(p, "", FEED) or "").strip())), "")

    def body(el: ET.Element, *paths: str) -> str:
        """Escaped HTML, or Atom's inline XHTML serialized with its links."""
        for found in (el.find(p, FEED) for p in paths):
            if found is not None and (x := ((found.text or "") + "".join(ET.tostring(c, encoding="unicode") for c in found)).strip()):
                return x
        return ""

    for it in root.iter("item"):
        yield {"link": t(it, "link"), "title": t(it, "title"), "author": t(it, "dc:creator"), "date": rss_date(t(it, "pubDate")),
               "body": body(it, "content:encoded", "description")}
    owner = t(root, "a:author/a:name")
    for it in root.iter(f"{{{FEED['a']}}}entry"):
        link = next((x.get("href", "") for x in it.findall("a:link", FEED) if x.get("rel", "alternate") == "alternate"), "")
        yield {"link": link, "title": t(it, "a:title"), "author": t(it, "a:author/a:name") or owner,
               "date": S.iso_date(t(it, "a:published", "a:updated")), "body": body(it, "a:content", "a:summary")}


def fetch_feed(url: str) -> bytes:
    """Fetches an RSS/Atom feed; retries once with browser headers when a host (e.g. Substack) returns HTTP 403."""
    try:
        return S.get(url, cache=False)
    except S.SourceError as err:
        if "HTTP 403" not in str(err):
            raise
        return S.get(url, cache=False, headers=FEED_HEADERS)


def blog_candidates(blog: Blog, start: dt.date, end: dt.date) -> list[Candidate]:
    """The blog's posts dated in the window, credited to the full name blogs.json gives for the feed's author."""
    out = []
    for p in posts(fetch_feed(blog["feed"])):
        if in_window(p["date"], start, end):
            body = p["body"]
            records = named(body)
            full = f"{p['title']} {body}"
            excerpt = S.trim(body, 4000)
            has_direct = any(not r.startswith("https://") for r in records)
            # Summary-only RSS feeds (e.g. Quanta) truncate the post; fetch the full page when an in-window teaser has no match yet.
            if p["link"] and not has_direct and not MENTIONS.search(full) and len(S.clean(body)) < 500:
                try:
                    page = fetch_feed(p["link"]).decode("utf-8", "replace")
                    body_html = (m[0] if (m := re.search(r"<(?:article|main)\b[^>]*>.*?</(?:article|main)>", page, flags=re.S | re.I)) else page)
                    records = named(body_html)
                    clean_page = S.clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body_html, flags=re.S | re.I))
                    full = f"{p['title']} {clean_page}"
                    excerpt = S.trim(clean_page, 4000)
                except (S.NotFound, S.SourceError):
                    pass
            author = blog.get("authors", {}).get(p["author"], "") if p["author"] else blog.get("author", "")
            out.append(candidate(p["link"], S.clean(p["title"]), [author or p["author"]], p["date"], excerpt, blog["name"],
                                 records=records, full=full, author=author))
    return out


MONTH_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2})(?:,\s*(\d{4}))?\b")
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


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


def _hub_page_author(hub: Hub, m: S.MetaParser, title: str) -> str:
    """Extracts the commentator name for a hub subpage (explicit hub author, meta tag, or leading 'Name · ...' title)."""
    if hub.get("author"):
        return hub["author"]
    meta_author = S.page_author(m)
    if meta_author:
        return meta_author
    parts = re.split(r"\s*[·•|—–]\s*", S.clean(m.title or title))
    if len(parts) >= 2 and 2 <= len(parts[0].split()) <= 4 and not re.search(r"[:/\d]", parts[0]):
        return parts[0].strip()
    return ""


def _github_recent_files(repo: str, start: dt.date, end: dt.date, *, max_commits: int = 10) -> dict[str, str]:
    """Maps repo-relative filenames touched in [start, end] to their most recent commit date."""
    q = urllib.parse.urlencode({"since": f"{start.isoformat()}T00:00:00Z", "until": f"{end.isoformat()}T23:59:59Z", "per_page": max_commits})
    commits = S.get_json(f"https://api.github.com/repos/{repo}/commits?{q}", cache=False)
    touched: dict[str, str] = {}
    for c in (commits if isinstance(commits, list) else [])[:max_commits]:
        sha = c.get("sha")
        cdate = S.iso_date(((c.get("commit") or {}).get("committer") or (c.get("commit") or {}).get("author") or {}).get("date"))
        if not sha or not in_window(cdate, start, end):
            continue
        try:
            detail = S.get_json(f"https://api.github.com/repos/{repo}/commits/{sha}", cache=False)
        except (S.NotFound, S.SourceError):
            continue
        for f in detail.get("files") or []:
            fn = f.get("filename") or ""
            if fn and f.get("status") != "removed" and fn not in touched:
                touched[fn] = cdate
    return touched


def commentary_hub_candidates(hub: Hub, start: dt.date, end: dt.date) -> list[Candidate]:
    """Curated academic verification or peer-commentary hub (non-RSS static HTML index or GitHub commentary repo)."""
    kind = hub["kind"]
    out: list[Candidate] = []
    if kind == "html-index":
        base = hub["url"]
        index_html = S.get_text(base, cache=False)
        line_filter = hub.get("line_filter") or ""
        href_re = re.compile(hub["href_pattern"], re.I) if hub.get("href_pattern") else None
        exclude = set(hub.get("exclude_hrefs") or [])
        repo_dates = _github_recent_files(hub["repo"], start, end) if hub.get("repo") else None
        candidates_hrefs: list[tuple[str, str]] = []
        seen: set[str] = set()
        for line in index_html.splitlines():
            if line_filter and line_filter not in line:
                continue
            fallback_date = ""
            if line_filter:
                dates = parse_line_dates(line, end)
                if not dates or not any(start <= d <= end for d in dates):
                    continue
                fallback_date = max(d for d in dates if d <= end).isoformat()
            for href in re.findall(r'href=["\']([^"\']+)["\']', line):
                if href.startswith(("http://", "https://", "#", "mailto:")) or href.endswith(".pdf") or href in exclude:
                    continue
                if href_re and not href_re.search(href):
                    continue
                if repo_dates is not None:
                    rel = href.lstrip("./")
                    matched_date = repo_dates.get(rel) or next(
                        (d for fn, d in repo_dates.items() if fn.endswith("/" + rel)), ""
                    )
                    if not matched_date:
                        continue
                    fallback_date = matched_date
                url = urllib.parse.urljoin(base, href)
                if url not in seen:
                    seen.add(url)
                    candidates_hrefs.append((url, fallback_date))
        for url, fallback_date in candidates_hrefs:
            try:
                page = S.get_text(url, cache=False)
            except (S.NotFound, S.SourceError):
                continue
            m = S.MetaParser(page)
            title = S.clean(m.title or m.h1 or url.rsplit("/", 1)[-1])
            body = S.clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I))
            day = S.iso_date(body[:600]) or fallback_date
            if not day or not in_window(day, start, end):
                continue
            who = _hub_page_author(hub, m, title)
            extra_labs = (
                (" OpenAI" if "openai/math" in page.lower() else "")
                + (" Anthropic Claude" if "anthropic" in page.lower() or "claude" in page.lower() else "")
                + (" DeepMind" if "google-deepmind" in page.lower() else "")
            )
            where = urllib.parse.urlsplit(base).hostname or hub["name"]
            if base == SUTHERLAND:
                where = "math.mit.edu/~drew"
            out.append(candidate(url, title, [who or hub["name"]], day, S.trim(body), where,
                                 records=named(page), full=f"{title} {body[:1600]}{extra_labs}", author=who))
        return out

    if kind == "github-repo":
        repo = hub["repo"]
        path_re = re.compile(hub["path_pattern"], re.I) if hub.get("path_pattern") else None
        touched = _github_recent_files(repo, start, end)
        if not touched:
            return []
        info = S.get_json(f"https://api.github.com/repos/{repo}", max_age=3600)
        branch = info.get("default_branch") or "main"
        who = hub.get("author") or repo.split("/")[0]
        for fn, day in touched.items():
            if path_re and not path_re.search(fn):
                continue
            if fn.lower().endswith(".pdf") and f"{fn[:-4]}.tex" in touched:
                continue  # prefer companion .tex when both updated together
            url = f"https://github.com/{repo}/blob/{branch}/{fn}"
            text = ""
            if not fn.lower().endswith(".pdf"):
                try:
                    text = S.get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/{fn}", cache=False)[:8000]
                except (S.NotFound, S.SourceError):
                    pass
            md_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", text)]
            title = S.clean(re.sub(r"[-_]+", " ", fn.rsplit("/", 1)[-1].rsplit(".", 1)[0]))
            full = f"{title} {text}"
            out.append(candidate(url, f"{hub['name']}: {title}", [who], day, S.trim(text or title), hub["name"],
                                 records=dict.fromkeys([*named(text), *linked_ids(md_urls)]), full=full, author=who))
    return out


def sutherland_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Independent Lean verification reports listed on Andrew Sutherland's MIT homepage (math.mit.edu/~drew/)."""
    hub: Hub = {"name": "Andrew Sutherland (MIT)", "kind": "html-index", "url": SUTHERLAND,
                "author": "Andrew Sutherland", "line_filter": "Verification of"}
    return commentary_hub_candidates(hub, start, end)


def fediverse_candidates(account: FediverseAccount, start: dt.date, end: dt.date) -> list[Candidate]:
    """Posts from an active researcher's Fediverse/Mathstodon RSS feed in the window."""
    out: list[Candidate] = []
    host = urllib.parse.urlsplit(account["feed"]).hostname or "Mathstodon"
    where = "Mathstodon" if host == "mathstodon.xyz" else host
    for p in posts(fetch_feed(account["feed"])):
        if not in_window(p["date"], start, end):
            continue
        body = p["body"] or ""
        clean_body = S.clean(body)
        if not clean_body:
            continue
        raw_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", body)]
        records = list(dict.fromkeys([*named(body), *linked_ids(raw_urls)]))
        if not records and not MENTIONS.search(clean_body):
            continue
        title = S.clean(p["title"]) or S.trim(clean_body, 90)
        out.append(candidate(
            p["link"], title, [account["author"]], p["date"], S.trim(clean_body, 1200),
            where, records=records, full=clean_body, author=account["author"],
        ))
    return out


def post_links(p: dict[str, Any]) -> list[str]:
    """The URLs a Bluesky post links: in its text and its link card."""
    record = p.get("record") or {}
    facets = [f.get("uri", "") for facet in record.get("facets") or [] for f in facet.get("features") or []]
    return [u for u in [*facets, ((record.get("embed") or {}).get("external") or {}).get("uri", "")] if u]


def bluesky_record_targets(end: dt.date) -> list[tuple[dict[str, str], str]]:
    """Records to check on Bluesky by URL: undiscussed high-cited records first, then recent lab and discussed records."""
    cutoff = (end - dt.timedelta(days=30)).isoformat()
    targets: dict[str, str] = {}
    try:
        rows = I.store.conn().execute(
            "SELECT id, url FROM open_index.records WHERE discussed = 0 AND citations_count > 0 AND url IS NOT NULL "
            "ORDER BY citations_count DESC LIMIT 40"
        ).fetchall()
        for rid, url in rows:
            if url:
                targets.setdefault(url, rid)
        rows = I.store.conn().execute(
            "SELECT id, url FROM open_index.records WHERE citations_count > 0 AND url IS NOT NULL "
            "ORDER BY citations_count DESC LIMIT 40"
        ).fetchall()
        for rid, url in rows:
            if url:
                targets.setdefault(url, rid)
    except (Exception, SystemExit):
        pass
    recent = sorted(live("source = ANY(%s) AND entry->>'published' >= %s", [list(BSKY_RECENT_SOURCES), cutoff]),
                    key=lambda e: e.get("published") or "", reverse=True)
    for e in recent[:50]:
        if e.get("url"):
            targets.setdefault(e["url"], I.rid(e))
    for e in live(I.DISCUSSED, []):
        if e.get("url"):
            targets.setdefault(e["url"], I.rid(e))
    return [({"url": url}, rid) for url, rid in targets.items()]


def bluesky_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Posts in the window that link the labs' records, verification pages, or discussed/recent/top-cited records.
    Accounts that post every new paper are left out; each author's profile text is shown so a person can tell who they are."""
    searches: list[tuple[dict[str, str], str | None]] = [(q, None) for q in BSKY_SEARCHES] + bluesky_record_targets(end)
    found: dict[str, tuple[dict[str, Any], list[str]]] = {}
    ok = 0
    last_err: Exception | None = None
    for search, rid in searches:
        params = {**({"q": "*"} if "q" not in search else {}), **search, "sort": "latest", "limit": 100}
        q = urllib.parse.urlencode(params)
        try:
            posts_list = S.get_json(f"{BSKY}/app.bsky.feed.searchPosts?{q}", cache=False).get("posts", [])
            ok += 1
        except S.SourceError as err:
            last_err = err
            continue
        for p in posts_list:
            a = p.get("author") or {}
            text = (p.get("record") or {}).get("text") or ""
            ids = [rid] if rid else linked_ids(post_links(p))
            if (ids or MENTIONS.search(text)) and in_window(p["record"].get("createdAt", ""), start, end) and not BOT.search(f"{a.get('handle', '')} {a.get('displayName', '')}"):
                found.setdefault(p["uri"], (p, []))[1].extend(ids)
    if not ok and last_err:
        raise last_err
    dids = sorted({p["author"]["did"] for p, _ in found.values()})
    bios = {}
    for i in range(0, len(dids), 25):
        q = urllib.parse.urlencode([("actors", d) for d in dids[i:i + 25]])
        bios |= {x["did"]: x.get("description") or "" for x in S.get_json(f"{BSKY}/app.bsky.actor.getProfiles?{q}", cache=False).get("profiles", [])}
    out = []
    for p, ids in found.values():
        a = p["author"]
        text = p["record"].get("text") or ""
        name = f"{a.get('displayName') or a['handle']} (@{a['handle']}; {S.trim(bios.get(a['did']), 120) or 'no profile text'})"
        out.append(candidate(f"https://bsky.app/profile/{a['handle']}/post/{p['uri'].rsplit('/', 1)[-1]}", "", [name], p["record"]["createdAt"][:10],
                             S.trim(text), "Bluesky", records=dict.fromkeys(ids), full=text))
    return out


def _citation_signal(title: str, summary: str, citing_authors: str, relation: str,
                     cited_id: str, cited_source: str, cited_authors: str, cited_cites: int) -> bool:
    """True when an independent citing paper/repo shows direct response signal (not a passing bibliography entry or Lake import)."""
    if relation in ("formalizes", "extends", "reproduces"):
        return True
    text = f"{title or ''} {summary or ''}"
    cited_surnames = {surname(a) for a in re.split(r"[;,]", cited_authors or "")} - {""}
    own_surnames = {surname(a) for a in re.split(r"[;,]", citing_authors or "")} - {""}
    indep_surnames = {n for n in (cited_surnames - own_surnames) if len(n) >= 4}
    if indep_surnames and any(re.search(rf"\b{re.escape(n)}\b", text) for n in indep_surnames):
        return True
    cited_key = cited_id.split("/", 1)[1] if "/" in cited_id else cited_id
    if cited_source in ("arxiv", "hexagon", "palomar") and cited_key in text:
        return True
    if cited_source in ("github", "lean") and "__" in cited_key:
        repo_slug = cited_key.split("__", 1)[1]
        if len(repo_slug) >= 6 and repo_slug.lower() in text.lower():
            return True
    high_impact = cited_source != "arxiv" or cited_cites >= 5
    if high_impact and (MENTIONS.search(text) or RESPONSE_RE.search(title or "")):
        return True
    return False


def _candidates_from_citation_rows(rows: Iterable[tuple[Any, ...]], *, max_per_target: int = 0) -> list[Candidate]:
    """Converts (citing, cited) DB citation rows into deduplicated Candidate items."""
    grouped: dict[str, tuple[tuple[Any, ...], list[str]]] = {}
    per_target: Counter[str] = Counter()
    for row in rows:
        citing_id, cited_id, url, title, authors, published, summary, source, relation, cited_source, cited_authors, cited_cites = row
        if max_per_target and per_target[cited_id] >= max_per_target:
            continue
        if not _citation_signal(title or "", summary or "", authors or "", relation or "",
                                cited_id, cited_source or "", cited_authors or "", int(cited_cites or 0)):
            continue
        per_target[cited_id] += 1
        grouped.setdefault(citing_id, (row, []))[1].append(cited_id)
    where_map = {"arxiv": "arXiv", "hexagon": "Hexagon", "palomar": "Palomar", "github": "GitHub"}
    out: list[Candidate] = []
    for citing_id, (row, cited_ids) in grouped.items():
        _, _, url, title, authors, published, summary, source, *_ = row
        author_list = [a.strip() for a in re.split(r";", authors or "") if a.strip()]
        fallback_url = f"https://hexagonmath.org/{citing_id.split('/', 1)[1]}v1" if source == "hexagon" else ""
        out.append(candidate(
            url or fallback_url, S.clean(title), author_list, (published or "")[:10], S.trim(summary or ""),
            where_map.get(source, source), records=dict.fromkeys(cited_ids), how="cites",
            full=f"{title or ''} {summary or ''}",
        ))
    return out


def citation_graph_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Recent independent papers and Lean formalizations (arXiv, Hexagon, Palomar, GitHub) in open_index.citations
    that directly respond to, audit, formalize, or extend an indexed record (excluding Lake library dependency imports)."""
    try:
        rows = I.store.conn().execute(
            "SELECT c.citing_id, c.cited_id, r1.url, r1.title, r1.authors, r1.published::text, "
            "r1.record->>'summary', r1.source, c.relation, "
            "r2.source, r2.authors, r2.citations_count "
            "FROM open_index.citations c "
            "JOIN open_index.records r1 ON r1.id = c.citing_id "
            "JOIN open_index.records r2 ON r2.id = c.cited_id "
            "WHERE c.same_group = false AND c.relation = ANY(%s) "
            "AND r1.source = ANY(%s) AND r1.published BETWEEN %s AND %s "
            "AND r2.source = ANY(%s) "
            "ORDER BY r2.citations_count DESC, r1.published DESC",
            (list(CITATION_RELATIONS), list(CITATION_CITING_SOURCES), start.isoformat(), end.isoformat(), list(CITATION_CITED_SOURCES)),
        ).fetchall()
    except (Exception, SystemExit):
        return []
    return _candidates_from_citation_rows(rows)


hexagon_citation_candidates = citation_graph_candidates


def undiscussed_flagship_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Anomaly-driven audit: finds independent citing/formalizing responses for high-cited or flagship lab records sitting at
    discussed = 0, regardless of the short sliding window, excluding Lake library dependency imports."""
    try:
        targets = [r[0] for r in I.store.conn().execute(
            "SELECT id FROM open_index.records "
            "WHERE discussed = 0 AND citations_count > 0 "
            "AND title NOT ILIKE '%%formal-conjectures%%' "
            "AND (source = ANY(%s) OR (citations_count >= 3 AND (source <> 'github' OR (published >= '2026-06-01' AND (COALESCE((record->>'formalized')::boolean, false) OR title ILIKE '%%formal%%'))))) "
            "ORDER BY citations_count DESC, published DESC NULLS LAST LIMIT 30",
            (list(FLAGSHIP_SOURCES),),
        ).fetchall()]
        if not targets:
            return []
        rows = I.store.conn().execute(
            "SELECT c.citing_id, c.cited_id, r1.url, r1.title, r1.authors, r1.published::text, "
            "r1.record->>'summary', r1.source, c.relation, "
            "r2.source, r2.authors, r2.citations_count "
            "FROM open_index.citations c "
            "JOIN open_index.records r1 ON r1.id = c.citing_id "
            "JOIN open_index.records r2 ON r2.id = c.cited_id "
            "WHERE c.same_group = false AND c.relation = ANY(%s) AND c.cited_id = ANY(%s) "
            "AND r1.source = ANY(%s) AND (r1.published IS NULL OR r1.published <= %s) "
            "ORDER BY r2.citations_count DESC, r1.published DESC NULLS LAST",
            (list(CITATION_RELATIONS), targets, list(CITATION_CITING_SOURCES), end.isoformat()),
        ).fetchall()
    except (Exception, SystemExit):
        return []
    return _candidates_from_citation_rows(rows, max_per_target=3)


def iacr_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Recent IACR ePrint cryptography preprints mentioning an AI lab or recent AI-math breakthroughs."""
    seen: set[str] = set()
    out: list[Candidate] = []
    year = end.year
    for query in IACR_QUERIES:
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
            day = next((d for d in reversed(dates) if in_window(d, start, end)), "")
            if not day:
                continue
            m = S.MetaParser(page)
            title = S.clean(m.h1 or m.title or ep)
            body = S.clean(re.sub(r"<(script|style|nav)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I))
            ab_m = re.search(r"\bAbstract\b\s*(.{40,1800})", body)
            abstract = ab_m[1] if ab_m else body[:1200]
            authors = [S.clean(a) for a in re.findall(r'<meta[^>]+name=["\']citation_author["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)]
            out.append(candidate(
                ep_url, title, authors or ["IACR ePrint"], day, S.trim(abstract), "IACR ePrint",
                records=named(page), full=f"{title} {abstract}",
            ))
    return out


def github_formalization_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    """Recently created or updated independent GitHub repositories referencing lab proof repos."""
    seen: set[str] = set()
    out: list[Candidate] = []
    window = f"pushed:{start.isoformat()}..{end.isoformat()}"
    for qterm in GH_SEARCH_QUERIES:
        q = urllib.parse.urlencode({"q": f"{qterm} {window}", "sort": "stars", "order": "desc", "per_page": 15})
        try:
            data = S.get_json(f"https://api.github.com/search/repositories?{q}", cache=False)
        except (S.NotFound, S.SourceError):
            continue
        for repo in data.get("items") or []:
            fn = repo.get("full_name") or ""
            if not fn or fn in seen or fn.lower().startswith(GH_LAB_ORGS) or repo.get("fork"):
                continue
            seen.add(fn)
            day = (repo.get("pushed_at") or repo.get("created_at") or "")[:10]
            if not in_window(day, start, end):
                continue
            desc = S.clean(repo.get("description") or "")
            branch = repo.get("default_branch") or "main"
            readme = ""
            try:
                readme = S.get_text(f"https://raw.githubusercontent.com/{fn}/{branch}/README.md", cache=False)[:6000]
            except (S.NotFound, S.SourceError):
                pass
            full = f"{fn} {desc} {readme}"
            owner = (repo.get("owner") or {}).get("login") or fn.split("/")[0]
            md_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", readme)]
            out.append(candidate(
                repo.get("html_url") or f"https://github.com/{fn}", f"{fn}: {desc}" if desc else fn,
                [owner], day, S.trim(desc or readme), "GitHub",
                records=dict.fromkeys([*named(readme), *linked_ids(md_urls)]), full=full,
            ))
    return out


def companion_map(entries: Iterable[dict[str, Any]], *, load_db: bool = True) -> dict[str, list[str]]:
    """Bidirectional map linking companion records of the same breakthrough (e.g., lab announcement <-> preprint <-> Lean formalization)."""
    edges: dict[str, set[str]] = {}

    def link(a: str, b: str) -> None:
        if a and b and a != b:
            edges.setdefault(a, set()).add(b)
            edges.setdefault(b, set()).add(a)

    for e in entries:
        rid = I.rid(e)
        for src in e.get("formalizes") or []:
            if isinstance(src, dict) and (ident := src.get("identifier")):
                for target in linked_ids([ident]):
                    if not target.startswith("https://"):
                        link(rid, target)
        for url in e.get("same_as") or []:
            for target in linked_ids([url]):
                if not target.startswith("https://"):
                    link(rid, target)
    if load_db:
        try:
            rows = I.store.conn().execute(
                "SELECT c.citing_id, c.cited_id FROM open_index.citations c "
                "JOIN open_index.records r1 ON r1.id = c.citing_id "
                "JOIN open_index.records r2 ON r2.id = c.cited_id "
                "WHERE (r1.source IN ('anthropic-science', 'web') AND r2.source IN ('arxiv', 'hexagon', 'palomar', 'openai-math', 'lean', 'github')) "
                "OR (c.same_group = true AND r1.source IN ('lean', 'github') AND r2.source IN ('openai-math', 'hexagon', 'palomar', 'arxiv', 'cogentic', 'web'))"
            ).fetchall()
            for a, b in rows:
                link(a, b)
        except (Exception, SystemExit):
            pass
    return {k: sorted(v) for k, v in edges.items()}


FINDERS = (
    ("arXiv", arxiv_candidates),
    ("INSPIRE citations", inspire_candidates),
    ("Semantic Scholar citations", semantic_scholar_candidates),
    ("Zenodo citations", zenodo_candidates),
    ("Citation graph", citation_graph_candidates),
    ("Undiscussed flagships", undiscussed_flagship_candidates),
    ("IACR ePrint", iacr_candidates),
    ("GitHub formalizations", github_formalization_candidates),
    *((host, functools.partial(stackexchange_candidates, host)) for host in SE_SITES),
    *((b["name"], functools.partial(blog_candidates, b)) for b in BLOGS),
    *((h["name"], functools.partial(commentary_hub_candidates, h)) for h in HUBS),
    *((f"Mathstodon ({f['name']})", functools.partial(fediverse_candidates, f)) for f in FEDIVERSE),
    ("Bluesky", bluesky_candidates),
)


def report(candidates: list[Candidate], matcher: Matcher, linked: dict[str, dict[str, Any]], known: set[tuple[str, str]],
           start: dt.date, end: dt.date, errors: list[str], *,
           companions: dict[str, list[str]] | None = None,
           records_by_id: dict[str, dict[str, Any]] | None = None) -> str:
    """The items that match a record not already linked to them or listed for it. `linked` holds the records the items
    name. An item that names none, and is not linked or listed already, is matched by title if it names an AI lab.
    When `companions` is supplied, direct matches also suggest unattached companion records (e.g., lab post <-> preprint <-> Lean repo)."""
    lines = [f"# Candidate responses, {start} to {end}", "",
             "Found by `candidates.py`; nothing is attached. Read each one, and if it responds to the record, run the command "
             "under it (only voices with a public scholarly record, as the README says).", ""]
    lines += [f"> Not searched: {e}" for e in errors] + ([""] if errors else [])
    seen = {u for _, u in known}
    comp_index = companions or {}
    by_id = records_by_id or {I.rid(e): e for e in linked.values()}

    def matches(c: Candidate) -> list[tuple[float, str, dict[str, Any]]]:
        url = S.identity(c["url"])
        found = [(1.0, c["how"], linked[r]) for r in c["records"] if r in linked and r != url]
        if found and comp_index:
            matched_ids = {I.rid(e) for _, _, e in found}
            extra: list[tuple[float, str, dict[str, Any]]] = []
            for _, _, e in found:
                rid = I.rid(e)
                for comp_id in comp_index.get(rid, ()):
                    if comp_id not in matched_ids and comp_id in by_id and comp_id != url:
                        matched_ids.add(comp_id)
                        extra.append((0.95, f"companion of {rid}", by_id[comp_id]))
            found.extend(extra)
        if not found and url not in seen:
            found = [(s, f"title {s:.0%}", e) for s, e in matcher.match(f"{c['title']} {c['text']}", c["labs"])]
        return [m for m in found if (I.rid(m[2]), url) not in known]

    matched = sorted(((c, m) for c in candidates if (m := matches(c))), key=lambda cm: (cm[1][0][1].startswith("title"), -cm[1][0][0]))
    if not matched:
        return "\n".join(lines + [f"No candidates ({len(candidates)} new items read, none matched a record).", ""])
    lines.append(f"{len(matched)} of {len(candidates)} new items match a record.")
    by_title = False
    for c, m in matched:
        if not by_title and (by_title := m[0][1].startswith("title")):
            lines += ["", "---", "", "The items below name no record. They name an AI lab and share words with these records' titles, so "
                      "check that they are about the record."]
        who = ", ".join(c["authors"][:4]) + (" et al." if len(c["authors"]) > 4 else "")
        lines += ["", f"## [{c['title'] or S.trim(c['text'], 80)}]({c['url']})", f"{c['where']}, {c['date']}, {who}", ""]
        author = f" --author {shlex.quote(c['author'])}" if c["author"] else ""
        for _, how, e in m:
            lines.append(f"- {how} `{I.rid(e)}`: {e.get('title')}")
            lines.append(f"  `python3 indexer/index.py discuss {I.rid(e)} {shlex.quote(c['url'])}{author}`")
    return "\n".join(lines) + "\n"


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--until", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--out", type=Path, help="write the report here (default: print it)")
    a = ap.parse_args(list(argv) if argv is not None else None)
    start, end = a.until - dt.timedelta(days=a.days - 1), a.until
    entries = live("source <> ALL(%s)", [sorted(SKIP_SOURCES)])
    candidates: list[Candidate] = []
    errors = []
    for name, find in FINDERS:
        try:
            candidates += find(start, end)
        except Exception as err:  # a source that is down or changed its replies costs its own items, not the report
            errors.append(f"{name} ({type(err).__name__}: {err})")
    ids = sorted({r for c in candidates for r in c["records"] if not r.startswith("https://")})
    linked = {I.rid(e): e for e in live("id = ANY(%s)", [ids])} if ids else {}
    if any(r.startswith("https://") for c in candidates for r in c["records"]):
        for e in live("source = 'web'", []):
            if e.get("url"):
                linked[S.identity(e["url"])] = e
    companions = companion_map([*entries, *linked.values()])
    missing_comp = sorted({cid for rid in {I.rid(e) for e in linked.values()} for cid in companions.get(rid, ()) if cid not in linked})
    records_by_id = {I.rid(e): e for e in [*entries, *linked.values()]}
    if missing_comp:
        for e in live("id = ANY(%s)", [missing_comp]):
            records_by_id[I.rid(e)] = e
    known = attached([*entries, *records_by_id.values()]) | (reported(a.out.parent, start, end) if a.out else set())
    text = report(candidates, Matcher(entries), linked, known, start, end, errors, companions=companions, records_by_id=records_by_id)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
        print(a.out)
    else:
        sys.stdout.write(text)
    return 1 if len(errors) == len(FINDERS) else 0


if __name__ == "__main__":
    sys.exit(main())
