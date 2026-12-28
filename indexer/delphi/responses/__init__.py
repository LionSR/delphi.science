"""Modular response discovery strategies for Delphi.science."""

from __future__ import annotations

from delphi.core.constants import DATA

from .base import (
    ARXIV_LABS,
    FEED_HEADERS,
    LABS,
    PAPERS,
    SKIP_SOURCES,
    VENDOR_CATEGORIES,
    Candidate,
    DiscoveryStrategy,
    SearchContext,
    StrategyRegistry,
    candidate,
    linked_ids,
    named,
    new_papers,
    parse_line_dates,
)
from .citations import (
    CitationGraphStrategy,
    InspireCitationStrategy,
    SemanticScholarStrategy,
    UndiscussedFlagshipStrategy,
    UnlinkedProblemStrategy,
    ZenodoCitationStrategy,
    candidates_from_citation_rows,
    citing,
    inspire_paper,
)
from .community import SE_SITES, BlueskyStrategy, GitHubFormalizationStrategy, StackExchangeStrategy
from .feeds import (
    Blog,
    BlogFeedStrategy,
    FediverseAccount,
    FediverseFeedStrategy,
    YouTubeFeedStrategy,
    fetch_feed,
    load_blogs,
    posts,
)
from .hubs import (
    SUTHERLAND,
    GitHubRepoHubStrategy,
    HtmlIndexHubStrategy,
    Hub,
    build_hub_strategy,
    load_hubs,
    load_youtube,
)
from .matching import (
    CompanionPropagator,
    Matcher,
    companion_map,
    report,
    reported,
)
from .preprints import ArxivLabStrategy, HexagonRecentStrategy, IacrEprintStrategy
from .x_strategies import Records, XRunResult, XSearchContext, XaiHandleSweepStrategy


def default_registry() -> StrategyRegistry:
    """Builds the StrategyRegistry covering all response discovery classes."""
    hubs, fediverse = load_hubs(DATA / "hubs.json")
    strategies: list[DiscoveryStrategy] = [
        ArxivLabStrategy(),
        HexagonRecentStrategy(),
        InspireCitationStrategy(),
        SemanticScholarStrategy(),
        ZenodoCitationStrategy(),
        CitationGraphStrategy(),
        UndiscussedFlagshipStrategy(),
        UnlinkedProblemStrategy(),
        IacrEprintStrategy(),
        GitHubFormalizationStrategy(),
        *(StackExchangeStrategy(host) for host in SE_SITES),
        *(BlogFeedStrategy(blog) for blog in load_blogs(DATA / "blogs.json")),
        *(build_hub_strategy(hub) for hub in hubs),
        *(FediverseFeedStrategy(acct) for acct in fediverse),
        *(YouTubeFeedStrategy(ch) for ch in load_youtube(DATA / "media_whitelist.json")),
        BlueskyStrategy(),
    ]
    return StrategyRegistry(strategies)


__all__ = [
    "ARXIV_LABS",
    "Blog",
    "BlogFeedStrategy",
    "Candidate",
    "CompanionPropagator",
    "DiscoveryStrategy",
    "FEED_HEADERS",
    "FediverseAccount",
    "FediverseFeedStrategy",
    "GitHubFormalizationStrategy",
    "GitHubRepoHubStrategy",
    "HexagonRecentStrategy",
    "HtmlIndexHubStrategy",
    "Hub",
    "IacrEprintStrategy",
    "LABS",
    "Matcher",
    "PAPERS",
    "Records",
    "SE_SITES",
    "SKIP_SOURCES",
    "SUTHERLAND",
    "SearchContext",
    "SemanticScholarStrategy",
    "StrategyRegistry",
    "UnlinkedProblemStrategy",
    "VENDOR_CATEGORIES",
    "XRunResult",
    "XSearchContext",
    "XaiHandleSweepStrategy",
    "ZenodoCitationStrategy",
    "build_hub_strategy",
    "candidate",
    "candidates_from_citation_rows",
    "citing",
    "companion_map",
    "default_registry",
    "fetch_feed",
    "inspire_paper",
    "linked_ids",
    "named",
    "new_papers",
    "parse_line_dates",
    "posts",
    "report",
    "reported",
]
