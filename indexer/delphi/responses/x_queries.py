"""Which searches of X to run: the reviewed list in `x_queries.json`, and queries built from recent or cited lab records."""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Iterable


import delphi.db.store as store
import delphi.sources.base as SB
from delphi.core.constants import DATA

# (query, records it is about), loaded from x_queries.json; with an empty list, each post's links identify the record.
QUERIES: list[tuple[str, list[str]]] = [
    (str(item["query"]), [str(r) for r in item.get("records") or []])
    for item in json.loads((DATA / "x_queries.json").read_text(encoding="utf-8"))
]
LAB_SOURCES = ("openai-math", "yang-mills-group", "anthropic-science", "anthropic-crypto-notes", "cogentic", "hexagon", "palomar", "web", "lean")
SOURCE_QUALIFIERS = {
    "openai-math": '(OpenAI OR Lean OR Sutherland OR "arithmetic tensor")',
    "yang-mills-group": "(OpenAI OR Yang-Mills OR Lean)",
    "anthropic-science": "(Anthropic OR Claude OR Lean)",
    "anthropic-crypto-notes": "(Anthropic OR Claude OR crypto-notes OR Lean)",
    "lean": "(Lean OR formalization OR Claude OR OpenAI)",
    "cogentic": "(Cogentic OR Google OR DeepMind)",
    "hexagon": "(Hexagon OR hexagonmath OR Lean)",
    "palomar": "(Palomar OR palomar-registry OR Lean)",
    "web": "(proof OR Lean OR OpenAI OR Claude)",
    "github": "(Lean OR formalization OR PaperLib OR formal-papers OR OpenAI OR DeepMind)",
}


def record_query(entry: dict[str, Any]) -> str:
    """Builds a focused X search query from a record's title and source lab."""
    title = SB.clean(entry.get("title") or "")
    title = re.sub(r"\$[^$]*\$", " ", title)  # strip inline LaTeX
    title = title.replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")
    if ":" in title:
        head = title.split(":", 1)[0].strip()
        if len(head.split()) >= 2:
            title = head
    title = re.sub(r"^(?:The|A|An|On)\s+", "", title, flags=re.I).strip()
    title = re.sub(r'["`()\[\]{}]', "", title)
    words_list = title.split()[:6]
    while len(words_list) > 2 and words_list[-1].lower().strip(" ,.;:-") in {"a", "an", "and", "for", "in", "of", "on", "the", "to", "with"}:
        words_list.pop()
    phrase = " ".join(words_list).strip(" ,.;:-")
    if not phrase:
        phrase = entry.get("key", "").replace("-", " ")
    qualifier = SOURCE_QUALIFIERS.get(entry.get("source", ""), "(OpenAI OR Anthropic OR Lean)")
    return f'"{phrase}" {qualifier}'


def dynamic_queries(
    entries: Iterable[dict[str, Any]],
    *,
    citations: dict[str, int] | None = None,
    since: dt.date | None = None,
    limit: int = 12,
    existing: Iterable[tuple[str, list[str]]] = QUERIES,
) -> list[tuple[str, list[str]]]:
    """Generates queries for recent or top-cited lab records not already covered by static QUERIES."""
    if limit <= 0:
        return []
    citations = citations or {}
    covered = {rid for _, rids in existing for rid in rids}
    cutoff = since.isoformat() if since else ""
    ranked: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for e in entries:
        rid = f"{e['source']}/{e['key']}"
        if rid in covered or not e.get("title"):
            continue
        cites = citations.get(rid, 0)
        pub = (e.get("published") or "")[:10]
        if cites <= 0 and not (cutoff and pub >= cutoff):
            continue
        discussed = len(e.get("discussion") or [])
        ranked.append(((1 if discussed == 0 else 0, cites, pub), e))
    ranked.sort(key=lambda x: x[0], reverse=True)
    out: list[tuple[str, list[str]]] = []
    seen_families: set[str] = set()
    for _, e in ranked:
        fam = f"{e['source']}:{e.get('family') or e['key']}"
        if fam in seen_families:
            continue
        seen_families.add(fam)
        rid = f"{e['source']}/{e['key']}"
        out.append((record_query(e), [rid]))
        if len(out) >= limit:
            break
    return out


def build_queries(
    entries: Iterable[dict[str, Any]],
    *,
    records_filter: list[str] | None = None,
    citations: dict[str, int] | None = None,
    since: dt.date | None = None,
    dynamic_limit: int = 12,
    include_static: bool = True,
) -> list[tuple[str, list[str]]]:
    """Assembles the queries for a run: explicit --record targets, or static QUERIES plus dynamic recent/top-cited records."""
    by_id = {f"{e['source']}/{e['key']}": e for e in entries}
    if records_filter:
        out = []
        for rid in records_filter:
            if e := by_id.get(rid):
                out.append((record_query(e), [rid]))
            else:
                slug = rid.split("/", 1)[-1].replace("-", " ").replace("_", " ")
                out.append((f'"{slug}" (OpenAI OR Anthropic OR Lean)', [rid]))
        return out
    base = list(QUERIES) if include_static else list(QUERIES[:3])
    return base + dynamic_queries(entries, citations=citations, since=since, limit=dynamic_limit, existing=base)


def attached_ids(entries: Iterable[dict[str, Any]]) -> set[str]:
    """Status ids of X posts already attached to any record."""
    return {m[1] for e in entries for d in e.get("discussion") or [] if (m := re.search(r"/status/(\d+)", d.get("url", "")))}


def lab_entries() -> list[dict[str, Any]]:
    return [e for _, e in store.load("source = ANY(%s)", [list(LAB_SOURCES)])]


def citation_counts() -> dict[str, int]:
    """Citation counts from open_index.records for prioritizing dynamic queries."""
    rows = store.conn().execute(
        "SELECT id, citations_count FROM open_index.records WHERE source = ANY(%s) AND citations_count > 0",
        [list(LAB_SOURCES)],
    ).fetchall()
    return {rid: int(cnt) for rid, cnt in rows}
