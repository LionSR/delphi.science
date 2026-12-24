"""Post-discovery matching, companion-family propagation, deduplication, and Markdown report rendering."""

from __future__ import annotations

import datetime as dt
import math
import re
import shlex
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable

import delphi.db.store as store
import delphi.index as I
import delphi.sources as S
import delphi.sources.base as SB

from .base import MIN_CONFIDENCE, Candidate, linked_ids, words

COMMAND = re.compile(r"`python3 (?:indexer/)?index\.py discuss (.+?)`")


def attached(entries: Iterable[dict[str, Any]]) -> set[tuple[str, str]]:
    """(record id, link identity) for every link already attached, so an item is reported once for each record."""
    return {(I.rid(e), S.identity(d["url"])) for e in entries for d in e.get("discussion") or []}


def reported(folder: Path, start: dt.date, end: dt.date) -> set[tuple[str, str]]:
    """(record id, link identity) for each command in earlier reports overlapping the window."""
    out = set()
    for p in folder.glob("*.md"):
        if start.isoformat() <= p.stem < end.isoformat():
            for m in COMMAND.finditer(p.read_text()):
                rid, url = shlex.split(m[1])[:2]
                out.add((rid, S.identity(url)))
    return out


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


class CompanionPropagator:
    """Bidirectional companion graph linking multi-artifact breakthroughs (lab announcement <-> preprint <-> Lean repo).

    Nodes with high fan-out (umbrella repositories holding many unrelated papers) do not propagate companions.
    """

    MAX_COMPANIONS = 4

    def __init__(self, edges: dict[str, list[str]] | None = None):
        self.edges: dict[str, list[str]] = {
            k: list(v) for k, v in (edges or {}).items() if 0 < len(v) <= self.MAX_COMPANIONS
        }

    @classmethod
    def build(cls, entries: Iterable[dict[str, Any]], *, load_db: bool = True) -> CompanionPropagator:
        graph: dict[str, set[str]] = {}

        def link(a: str, b: str) -> None:
            if a and b and a != b:
                graph.setdefault(a, set()).add(b)
                graph.setdefault(b, set()).add(a)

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
                rows = store.conn().execute(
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
        return cls({k: sorted(v) for k, v in graph.items()})

    def expand(
        self,
        direct: list[tuple[float, str, dict[str, Any]]],
        by_id: dict[str, dict[str, Any]],
        url_identity: str,
    ) -> list[tuple[float, str, dict[str, Any]]]:
        if not direct or not self.edges:
            return direct
        matched_ids = {I.rid(e) for _, _, e in direct}
        extra: list[tuple[float, str, dict[str, Any]]] = []
        for _, _, e in direct:
            rid = I.rid(e)
            for comp_id in self.edges.get(rid, ()):
                if comp_id not in matched_ids and comp_id in by_id and comp_id != url_identity:
                    matched_ids.add(comp_id)
                    extra.append((0.95, f"companion of {rid}", by_id[comp_id]))
        return [*direct, *extra]


def companion_map(entries: Iterable[dict[str, Any]], *, load_db: bool = True) -> dict[str, list[str]]:
    """Returns the raw bidirectional companion adjacency list for indexed entries."""
    return CompanionPropagator.build(entries, load_db=load_db).edges


Match = tuple[float, str, dict[str, Any]]  # score, how it was found, and the record's entry
Matched = list[tuple[Candidate, list[Match]]]


def match_all(
    candidates: list[Candidate],
    matcher: Matcher,
    linked: dict[str, dict[str, Any]],
    known: set[tuple[str, str]],
    *,
    companions: dict[str, list[str]] | CompanionPropagator | None = None,
    records_by_id: dict[str, dict[str, Any]] | None = None,
) -> Matched:
    """The candidates that match a record they are not known for, those that name it first."""
    seen = {u for _, u in known}
    propagator = companions if isinstance(companions, CompanionPropagator) else CompanionPropagator(companions)
    by_id = records_by_id or {I.rid(e): e for e in linked.values()}

    def matches(c: Candidate) -> list[Match]:
        url = S.identity(c["url"])
        found = [(1.0, c["how"], linked[r]) for r in c["records"] if r in linked and r != url]
        if found:
            found = propagator.expand(found, by_id, url)
        if not found and url not in seen:
            found = [(s, f"title {s:.0%}", e) for s, e in matcher.match(f"{c['title']} {c['text']}", c["labs"])]
        return [m for m in found if (I.rid(m[2]), url) not in known]

    return sorted(((c, m) for c in candidates if (m := matches(c))), key=lambda cm: (cm[1][0][1].startswith("title"), -cm[1][0][0]))


def discuss_command(c: Candidate, e: dict[str, Any]) -> str:
    author = f" --author {shlex.quote(c['author'])}" if c["author"] else ""
    return f"`python3 indexer/index.py discuss {I.rid(e)} {shlex.quote(c['url'])}{author}`"


def report(
    candidates: list[Candidate],
    matcher: Matcher,
    linked: dict[str, dict[str, Any]],
    known: set[tuple[str, str]],
    start: dt.date,
    end: dt.date,
    errors: list[str],
    *,
    companions: dict[str, list[str]] | CompanionPropagator | None = None,
    records_by_id: dict[str, dict[str, Any]] | None = None,
    decide: Callable[[Matched], tuple[Matched, list[str]]] | None = None,
) -> str:
    """Renders the Markdown review report listing `index.py discuss` commands for unmatched candidate responses.
    `decide` may settle some of them first; it returns the ones left for a person and its own lines."""
    lines = [
        f"# Candidate responses, {start} to {end}",
        "",
        "Found by `candidates.py`; nothing under these headings is attached. Read each one, and if it responds to the record, run the command "
        "under it (only voices with a public scholarly record, as the README says).",
        "",
    ]
    lines += [f"> Not searched: {e}" for e in errors] + ([""] if errors else [])
    matched = match_all(candidates, matcher, linked, known, companions=companions, records_by_id=records_by_id)
    done: list[str] = []
    if decide:
        matched, done = decide(matched)
    if not matched:
        return "\n".join(lines + [f"No candidates ({len(candidates)} new items read, none left to review).", *done, ""])
    lines.append(f"{len(matched)} of {len(candidates)} new items match a record.")
    by_title = False
    for c, m in matched:
        if not by_title and (by_title := m[0][1].startswith("title")):
            lines += [
                "",
                "---",
                "",
                "The items below name no record. They name an AI lab and share words with these records' titles, so "
                "check that they are about the record.",
            ]
        who = ", ".join(c["authors"][:4]) + (" et al." if len(c["authors"]) > 4 else "")
        lines += ["", f"## [{c['title'] or SB.trim(c['text'], 80)}]({c['url']})", f"{c['where']}, {c['date']}, {who}", ""]
        for _, how, e in m:
            lines.append(f"- {how} `{I.rid(e)}`: {e.get('title')}")
            lines.append(f"  {discuss_command(c, e)}")
    return "\n".join(lines + done) + "\n"
