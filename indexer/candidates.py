"""Finds new items that may respond to indexed records using the modular discovery strategies in
`indexer/response_strategies/`:

  - Preprints & archives: arXiv lab-mention search, IACR ePrint
  - Citations & anomaly audits: INSPIRE, Semantic Scholar (+ OpenAlex fallback), Zenodo, unified citation graph,
    and undiscussed-flagship (`discussed = 0`) anomaly audit
  - Feeds: research blogs/magazines (`indexer/blogs.json`) and Fediverse/Mathstodon researchers (`indexer/hubs.json`)
  - Curated non-RSS commentary hubs: static HTML indexes and GitHub commentary repos (`indexer/hubs.json`)
  - Community & code: Stack Exchange Q&A, Bluesky, and independent GitHub formalizations

Matched records also propagate to unattached companion records (lab post <-> preprint <-> Lean repo) via
`CompanionPropagator`. Writes a Markdown report with `python3 indexer/index.py discuss` commands; nothing is attached.

  python3 indexer/candidates.py [--days 7] [--until 2026-10-25] [--out reports/responses/2026-10-25.md]
  python3 indexer/candidates.py --only citation_graph,audit,hub --days 7
  python3 indexer/candidates.py --list-strategies
"""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import sys
from pathlib import Path
from typing import Iterable

import citations as CG
import index as I
import sources as S
from response_strategies import (
    ARXIV_LABS,
    BOT,
    BSKY,
    BSKY_RECENT_SOURCES,
    BSKY_SEARCHES,
    CITATION_CITED_SOURCES,
    CITATION_CITING_SOURCES,
    CITATION_RELATIONS,
    COMMAND,
    FEED,
    FEED_HEADERS,
    FLAGSHIP_SOURCES,
    GH_LAB_ORGS,
    GH_SEARCH_QUERIES,
    HEXAGON_FAMILY_RE,
    HEXAGON_RESPONSE_RE,
    IACR_QUERIES,
    IACR_SEARCH,
    INSPIRE,
    INSPIRE_DOMAINS,
    INSPIRE_FIELDS,
    INSPIRE_IDS,
    LABS,
    LINK,
    MENTIONS,
    MIN_CONFIDENCE,
    OPENALEX,
    OPENALEX_ARXIV,
    OPENALEX_IDS,
    PAPERS,
    PROBLEM_CATALOG_SOURCES,
    PROBLEM_GENERIC_WORDS,
    RESPONSE_RE,
    S2_BATCH,
    S2_IDS,
    SERFATY_HUB,
    SE_SITES,
    SKIP_SOURCES,
    STOP,
    SUTHERLAND,
    VENDOR_CATEGORIES,
    ArxivLabStrategy,
    Blog,
    BlogFeedStrategy,
    BlueskyStrategy,
    Candidate,
    CitationGraphStrategy,
    CompanionPropagator,
    DatabaseCitationStrategy,
    DiscoveryStrategy,
    FediverseAccount,
    FediverseFeedStrategy,
    FeedStrategy,
    GitHubFormalizationStrategy,
    GitHubRepoHubStrategy,
    HexagonRecentStrategy,
    HtmlIndexHubStrategy,
    Hub,
    HubStrategy,
    IacrEprintStrategy,
    InspireCitationStrategy,
    Matcher,
    SearchContext,
    SemanticScholarStrategy,
    StackExchangeStrategy,
    StrategyRegistry,
    StrategyRunResult,
    UndiscussedFlagshipStrategy,
    UnlinkedProblemStrategy,
    ZenodoCitationStrategy,
    attached,
    bibliography,
    bluesky_record_targets,
    build_hub_strategy,
    candidate,
    candidates_from_citation_rows,
    citation_signal,
    cited_record_id,
    citing,
    companion_map,
    default_registry,
    fetch_feed,
    github_recent_files,
    hub_page_author,
    in_window,
    inspire_paper,
    linked_ids,
    live,
    load_blogs,
    load_hubs,
    named,
    new_papers,
    openalex_abstract,
    openalex_arxiv_id,
    openalex_authors,
    openalex_papers,
    parse_line_dates,
    physics,
    post_links,
    posts,
    problem_core_tokens,
    report,
    reported,
    rss_date,
    surname,
    words,
)

# Declarative registries loaded from sibling JSON files
BLOGS = load_blogs(Path(__file__).with_name("blogs.json"))
HUBS, FEDIVERSE = load_hubs(Path(__file__).with_name("hubs.json"))

# Backward-compatible aliases & thin wrappers preserving patch-safe hooks on this module
_citation_signal = citation_signal
_candidates_from_citation_rows = candidates_from_citation_rows
_github_recent_files = github_recent_files
_hub_page_author = hub_page_author


def arxiv_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return ArxivLabStrategy().find(SearchContext(start, end))


def hexagon_recent_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return HexagonRecentStrategy().find(SearchContext(start, end))


def inspire_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return InspireCitationStrategy().find(SearchContext(start, end, new_papers_fn=new_papers))


def semantic_scholar_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return SemanticScholarStrategy().find(SearchContext(start, end, new_papers_fn=new_papers))


def zenodo_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return ZenodoCitationStrategy(extract_fn=CG.extract_zenodo).find(SearchContext(start, end, live_fn=live))


def citation_graph_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return CitationGraphStrategy().find(SearchContext(start, end))


hexagon_citation_candidates = citation_graph_candidates


def undiscussed_flagship_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return UndiscussedFlagshipStrategy().find(SearchContext(start, end))


def unlinked_problem_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return UnlinkedProblemStrategy().find(SearchContext(start, end))


def iacr_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return IacrEprintStrategy().find(SearchContext(start, end))


def github_formalization_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return GitHubFormalizationStrategy().find(SearchContext(start, end))


def stackexchange_candidates(host: str, start: dt.date, end: dt.date) -> list[Candidate]:
    return StackExchangeStrategy(host).find(SearchContext(start, end))


def blog_candidates(blog: Blog, start: dt.date, end: dt.date) -> list[Candidate]:
    return BlogFeedStrategy(blog, fetch_fn=fetch_feed).find(SearchContext(start, end))


def commentary_hub_candidates(hub: Hub, start: dt.date, end: dt.date) -> list[Candidate]:
    return build_hub_strategy(hub, recent_files_fn=_github_recent_files).find(SearchContext(start, end))


def sutherland_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    hub: Hub = {
        "name": "Andrew Sutherland (MIT)",
        "kind": "html-index",
        "url": SUTHERLAND,
        "author": "Andrew Sutherland",
        "line_filter": "Verification of",
    }
    return commentary_hub_candidates(hub, start, end)


def fediverse_candidates(account: FediverseAccount, start: dt.date, end: dt.date) -> list[Candidate]:
    return FediverseFeedStrategy(account, fetch_fn=fetch_feed).find(SearchContext(start, end))


def bluesky_candidates(start: dt.date, end: dt.date) -> list[Candidate]:
    return BlueskyStrategy().find(SearchContext(start, end, live_fn=live))


REGISTRY = default_registry(blogs=BLOGS, hubs=HUBS, fediverse=FEDIVERSE)
FINDERS = tuple((st.name, st) for st in REGISTRY.strategies)


def _csv_list(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--until", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--out", type=Path, help="write the report here (default: print it)")
    ap.add_argument("--only", help="comma-separated strategy categories or names to run (e.g. citation_graph,audit,hub)")
    ap.add_argument("--exclude", help="comma-separated strategy categories or names to skip")
    ap.add_argument("--list-strategies", action="store_true", help="list registered discovery strategies and exit")
    a = ap.parse_args(list(argv) if argv is not None else None)

    registry = default_registry(blogs=BLOGS, hubs=HUBS, fediverse=FEDIVERSE)
    if a.list_strategies:
        for st in registry.strategies:
            print(f"{st.category:15s}  {st.name}")
        return 0

    start, end = a.until - dt.timedelta(days=a.days - 1), a.until
    entries = live("source <> ALL(%s)", [sorted(SKIP_SOURCES)])
    ctx = SearchContext(start=start, end=end, live_fn=live, new_papers_fn=new_papers)
    only, exclude = _csv_list(a.only), _csv_list(a.exclude)
    selected = registry.select(only=only, exclude=exclude)
    result = registry.run(ctx, only=only, exclude=exclude)

    ids = sorted({r for c in result.candidates for r in c["records"] if not r.startswith("https://")})
    linked = {I.rid(e): e for e in live("id = ANY(%s)", [ids])} if ids else {}
    if any(r.startswith("https://") for c in result.candidates for r in c["records"]):
        for e in live("source = 'web'", []):
            if e.get("url"):
                linked[S.identity(e["url"])] = e

    propagator = CompanionPropagator.build([*entries, *linked.values()])
    missing_comp = sorted(
        {cid for rid in {I.rid(e) for e in linked.values()} for cid in propagator.edges.get(rid, ()) if cid not in linked}
    )
    records_by_id = {I.rid(e): e for e in [*entries, *linked.values()]}
    if missing_comp:
        for e in live("id = ANY(%s)", [missing_comp]):
            records_by_id[I.rid(e)] = e

    known = attached([*entries, *records_by_id.values()]) | (reported(a.out.parent, start, end) if a.out else set())
    text = report(
        result.candidates,
        Matcher(entries),
        linked,
        known,
        start,
        end,
        result.errors,
        companions=propagator,
        records_by_id=records_by_id,
    )
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
        print(a.out)
    else:
        sys.stdout.write(text)
    return 1 if selected and len(result.errors) == len(selected) else 0


if __name__ == "__main__":
    sys.exit(main())
