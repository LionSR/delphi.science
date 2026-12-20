"""Finds recent X posts that may respond to indexed AI-generated records, orchestrated over the X discovery
strategies in `indexer/response_strategies/x_strategies.py`:

  - `XApiSearchStrategy`: X API v2 recent search (`X_BEARER_TOKEN`, up to 7 days)
  - `XaiQueryStrategy`: xAI Responses API `x_search` (`XAI_API_KEY`, arbitrary date range + live X oEmbed verification)
  - `XaiHandleSweepStrategy`: xAI `allowed_x_handles` sweep across approved researchers in batches of 10 (`--handles`)

Prints a Markdown report to stdout: nothing is attached, and nothing is written to disk (X post text is never kept).

  X_BEARER_TOKEN=... python3 indexer/x_candidates.py [--days 4] [--max-results 25]
  XAI_API_KEY=...    python3 indexer/x_candidates.py [--days 7] [--record openai-math/The-abc-conjecture]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request
from typing import Any, Iterable

import sources as S
from response_strategies.x_strategies import (
    DEFAULT_XAI_DELAY,
    DEFAULT_XAI_MODEL,
    HANDLE_FROM_URL,
    HREF_URL,
    NOT_RETWEETS,
    RESEARCHER,
    SEARCH,
    SKIP_HANDLES,
    STATUS_URL,
    XAI_RATE_LIMIT,
    XAI_RESPONSES,
    Records,
    XApiSearchStrategy,
    XRunResult,
    XSearchContext,
    XSearchStrategy,
    XaiHandleSweepStrategy,
    XaiQueryStrategy,
    approved_handles,
    deduplicate_retweets,
    expand_shortlink,
    extract_xai_status_ids,
    handle_batch_prompt,
    norm,
    verify_oembed,
    x_api_posts,
    x_api_search,
    xai_posts,
    xai_prompt,
    xai_search,
)

# (query, records it is about); with an empty list, each post's links identify the record.
QUERIES: list[tuple[str, list[str]]] = [
    ('url:"github.com/openai/math" OR url:"mathcommunity.github.io/oai-math-revised" OR url:"math.mit.edu/~drew" OR url:"serfatysylvia.github.io/AI-proofs-commentary"', []),
    ('url:"github.com/anthropics" OR url:"anthropic.com/research" OR url:"hexagonmath.org" OR url:"palomar-registry.org"', []),
    ('url:"github.com/google-deepmind/formal-papers" OR url:"github.com/google-deepmind/superhuman" OR url:"cogentic_research_papers"', []),
    ('"Exponential Time Hypothesis" OR "ETH is false" OR "refutation of ETH"',
     ["openai-math/The-Exponential-Time-Hypothesis-is-False", "lean/anthropics__formal-math__eth"]),
    ('("local smoothing" OR "Kakeya conjecture") (OpenAI OR proof)', ["openai-math/Local-smoothing-for-the-Euclidean-wave-equation"]),
    ('"quasi-Riemann" OR "quasi Riemann hypothesis"', ["openai-math/The-Quasi-Riemann-Hypothesis"]),
    ('"Siegel zero" OR "Siegel zeros" OR "Siegel zeroes" OR "Landau-Siegel"', ["openai-math/Uniform-exclusion-of-Landau-Siegel-zeros"]),
    ('"Unique Games" (OpenAI OR proof OR proved OR theorem)', ["openai-math/The-Unique-Games-Theorem"]),
    ('"matrix multiplication" ("2.25" OR "9/4")', ["openai-math/Matrix-Multiplication-Nine-Fourths"]),
    ('"integer multiplication" "n log n"', ["openai-math/Integer-multiplication-below-n-log-n"]),
    ('"Fermat\'s Last Theorem" (Lean OR Claude OR formalized OR formalised)',
     ["anthropic-science/formalizing-fermats-last-theorem", "lean/anthropics__fermats-last-theorem"]),
    ('(3SUM OR APSP) (Claude OR Anthropic OR subquadratic OR subcubic)', ["lean/anthropics__formal-math__3sum-apsp"]),
    ('("zeta zeros" OR "critical line") (Claude OR Anthropic)', ["anthropic-science/riemann-zeta", "lean/anthropics__formal-math__zeta23"]),
    ('("nine loops" OR "nine-loop" OR "9-loop") (amplitude OR Claude)', ["anthropic-science/yes-claude-can-do-nine-loops"]),
    ('"Navier-Stokes" (OpenAI OR blowup OR "blow-up")', ["web/openai-navier-stokes", "github/openai__NavierStokesAndEuler"]),
    ('"Haldane gap" (OpenAI OR proof)', ["openai-math/The-periodic-spin-one-Haldane-gap"]),
    ('("Cohen-Lenstra" OR "5-torsion" OR "3-torsion") (DeepMind OR Pagano OR Cogentic OR Bhargava)',
     ["cogentic/cohen_lenstra__average_5_torsion", "cogentic/cohen_lenstra__second_moment_3_torsion"]),
    ('("formal-papers" OR "PaperLib") (DeepMind OR Lean)', ["github/google-deepmind__formal-papers"]),
    ('("Fable 5.2" OR "Hawking-Page" OR "spinless modular bootstrap") (Anthropic OR Claude)',
     ["anthropic-science/claude-black-hole-physics", "hexagon/2611.00174", "hexagon/2611.00175"]),
    ('("exotic four-sphere" OR "exotic 4-sphere") (OpenAI OR Khovanov OR Lean)',
     ["openai-math/Exotic-four-spheres-detected-by-Khovanov-homology", "openai-math/Polynomial-monopole-degrees-and-infinitely-many-exotic-four-spheres"]),
    ('("MIP*=RE" OR "MIP* = RE") (Lean OR Vidick OR channel capacity)',
     ["palomar/PALOMAR-2026-10-09-000012", "github/LionSR__MIPStarRE"]),
    ('("Birch and Swinnerton-Dyer" OR "BSD conjecture" OR "Tate-Shafarevich" OR "Tate conjecture" OR "openai-bsd" OR "weakBSD" OR "family 386") (OpenAI OR Lean OR Sutherland OR Calegari OR Gowers OR Kominers)',
     [
         "openai-math/On-the-Birch-and-Swinnerton-Dyer-Conjecture-for-elliptic-curves-over-Q",
         "openai-math/Finiteness-of-Tate-Shafarevich-groups-of-abelian-varieties-over-number-fields",
         "openai-math/The-Riemann-hypothesis-for-elliptic-curves-over-Q-and-their-symmetric-powers",
         "openai-math/The-Tate-conjecture-for-divisors-in-positive-characteristic",
     ]),
]
LAB_SOURCES = ("openai-math", "yang-mills-group", "anthropic-science", "cogentic", "hexagon", "palomar", "web", "lean")
SOURCE_QUALIFIERS = {
    "openai-math": '(OpenAI OR Lean OR Sutherland OR "arithmetic tensor")',
    "yang-mills-group": "(OpenAI OR Yang-Mills OR Lean)",
    "anthropic-science": "(Anthropic OR Claude OR Lean)",
    "lean": "(Lean OR formalization OR Claude OR OpenAI)",
    "cogentic": "(Cogentic OR Google OR DeepMind)",
    "hexagon": "(Hexagon OR hexagonmath OR Lean)",
    "palomar": "(Palomar OR palomar-registry OR Lean)",
    "web": "(proof OR Lean OR OpenAI OR Claude)",
    "github": "(Lean OR formalization OR PaperLib OR formal-papers OR OpenAI OR DeepMind)",
}

# Backward-compatible aliases preserving existing patchable hooks on this module
search = x_api_search
posts = x_api_posts


def record_query(entry: dict[str, Any]) -> str:
    """Builds a focused X search query from a record's title and source lab."""
    title = S.clean(entry.get("title") or "")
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


def report(
    found: list[dict[str, Any]],
    records: Records,
    start: dt.date,
    end: dt.date,
    errors: list[str],
    checked: bool,
    backend: str = "x",
) -> str:
    lines = [
        f"# X posts, {start} to {end}",
        "",
        f"Found by `x_candidates.py` ({backend} backend); nothing is attached. Keep only identifiable researchers, labs and journals "
        "(no anonymous accounts, aggregators or reposts), and only posts about that record's result.",
        "",
    ]
    lines += [f"> Not searched: {e}" for e in errors] + ([] if checked else ["> Not checked against attached links (no SUPABASE_DB_URL)."])
    if not found:
        return "\n".join(lines + ["", "No new posts.", ""])
    lines.append(f"{len(found)} posts.")
    for p in sorted(found, key=lambda p: (not p["researcher"], -p["followers"], p["date"])):
        mark = "bio suggests a researcher" if p["researcher"] else "bio does not say"
        meta = f"{mark}, {p['followers']} followers" if p["followers"] else mark
        lines += [
            "",
            f"## {p['name']} (@{p['handle']}), {p['date']}: {meta}",
            f"> {S.trim(p['bio'], 200) or 'no bio returned (check profile on X)'}",
            "",
            S.trim(p["text"], 300),
            "",
        ]
        for rid in p["records"]:
            title = (records.by_id.get(rid) or {}).get("title", "")[:90]
            lines.append(f"- `{rid}`: {title}")
            lines.append(f"  `python3 indexer/index.py discuss {rid} {p['url']}`")
    return "\n".join(lines) + "\n"


def lab_entries() -> list[dict[str, Any]]:
    import index as I  # needs the database only here
    return [e for _, e in I.load("source = ANY(%s)", [list(LAB_SOURCES)])]


def citation_counts() -> dict[str, int]:
    """Citation counts from open_index.records for prioritizing dynamic queries; empty when unavailable."""
    try:
        import store
        if not (store.URL or os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")):
            return {}
        rows = store.conn().execute(
            "SELECT id, citations_count FROM open_index.records WHERE source = ANY(%s) AND citations_count > 0",
            [list(LAB_SOURCES)],
        ).fetchall()
        return {rid: int(cnt) for rid, cnt in rows}
    except (Exception, SystemExit):
        return {}


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=4, help="how far back to search (capped at 7 for X API; arbitrary for xAI)")
    ap.add_argument("--max-results", type=int, default=25, help="posts per query, 10 to 100")
    ap.add_argument("--backend", choices=("auto", "x", "xai"), default="auto",
                    help="search backend: X API v2 (X_BEARER_TOKEN), xAI x_search (XAI_API_KEY), or auto")
    ap.add_argument("--xai-model", default=DEFAULT_XAI_MODEL, help=f"xAI model for --backend xai (default: {DEFAULT_XAI_MODEL})")
    ap.add_argument("--record", action="append", dest="records", help="search only for this record id (repeatable)")
    ap.add_argument("--dynamic-limit", type=int, default=12, help="max dynamic queries for recent/top-cited records (0 to disable)")
    ap.add_argument("--static-only", action="store_true", help="run only the static QUERIES list")
    ap.add_argument("--handles", action="store_true", help="in xai mode, also sweep approved researcher handles in batches of 10")
    ap.add_argument("--xai-delay", type=float, default=DEFAULT_XAI_DELAY, help="seconds to pause between sequential xAI calls")
    a = ap.parse_args(list(argv) if argv is not None else None)

    x_token = os.environ.get("X_BEARER_TOKEN", "").strip()
    xai_key = os.environ.get("XAI_API_KEY", "").strip()
    backend = a.backend
    if backend == "auto":
        backend = "x" if x_token else ("xai" if xai_key else "")
    if backend == "x" and not x_token:
        print("set X_BEARER_TOKEN to an X API bearer token (or use --backend xai with XAI_API_KEY)", file=sys.stderr)
        return 2
    if backend == "xai" and not xai_key:
        print("set XAI_API_KEY to an xAI API key for x_search (or set X_BEARER_TOKEN)", file=sys.stderr)
        return 2
    if not backend:
        print("set X_BEARER_TOKEN (X API recent search) or XAI_API_KEY (xAI x_search)", file=sys.stderr)
        return 2

    try:
        entries = lab_entries()
    except Exception as err:  # no database here: search anyway, against nothing attached
        print(f"records not loaded ({type(err).__name__}); linked posts cannot be matched", file=sys.stderr)
        entries = []
    citations = citation_counts() if entries and not a.static_only and not a.records else {}
    records = Records(entries)
    known = attached_ids(entries)

    end = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    span = min(a.days, 7) if backend == "x" else max(a.days, 1)
    start = end - dt.timedelta(days=span) + dt.timedelta(minutes=1)
    recent_since = end.date() - dt.timedelta(days=30)

    include_static = True if (backend == "x" or a.static_only) else False
    dyn_limit = 0 if a.static_only else a.dynamic_limit
    queries = build_queries(
        entries,
        records_filter=a.records,
        citations=citations,
        since=recent_since,
        dynamic_limit=dyn_limit,
        include_static=include_static,
    )

    strategies: list[XSearchStrategy] = []
    if backend == "x":
        strategies.append(XApiSearchStrategy(queries, x_token, search_fn=search))
    else:
        strategies.append(
            XaiQueryStrategy(
                queries,
                xai_key,
                model=a.xai_model,
                delay=a.xai_delay,
                xai_search_fn=xai_search,
                verify_fn=verify_oembed,
                expand_fn=expand_shortlink,
            )
        )
        if a.handles and entries:
            strategies.append(
                XaiHandleSweepStrategy(
                    xai_key,
                    model=a.xai_model,
                    delay=a.xai_delay,
                    xai_search_fn=xai_search,
                    verify_fn=verify_oembed,
                    expand_fn=expand_shortlink,
                )
            )

    ctx = XSearchContext(start=start, end=end, records=records, known=known, max_results=a.max_results, entries=entries)
    result = XRunResult()
    for strategy in strategies:
        strategy.run(ctx, result)

    deduped = deduplicate_retweets(list(result.posts_by_id.values()))
    sys.stdout.write(report(deduped, records, start.date(), end.date(), result.errors, bool(entries), backend=backend))
    return 1 if result.errors and len(result.errors) == len(queries) else 0


if __name__ == "__main__":
    sys.exit(main())
