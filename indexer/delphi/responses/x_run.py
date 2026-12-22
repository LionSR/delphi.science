"""One run of the X search: build the queries, run a backend's strategies, and print the report."""

from __future__ import annotations

import datetime as dt
import sys

import psycopg

from delphi.responses.x_queries import attached_ids, build_queries, citation_counts, lab_entries
from delphi.responses.x_report import report
from delphi.responses.x_strategies import (
    DEFAULT_XAI_DELAY,
    DEFAULT_XAI_MODEL,
    Records,
    XApiSearchStrategy,
    XRunResult,
    XSearchContext,
    XSearchStrategy,
    XaiHandleSweepStrategy,
    XaiQueryStrategy,
    deduplicate_retweets,
    expand_shortlink,
    verify_oembed,
    x_api_search,
    xai_search,
)


def search_x(
    backend: str,
    api_key: str,
    *,
    days: int = 4,
    max_results: int = 25,
    xai_model: str = DEFAULT_XAI_MODEL,
    records_filter: list[str] | None = None,
    dynamic_limit: int = 12,
    static_only: bool = False,
    handles: bool = False,
    xai_delay: float = DEFAULT_XAI_DELAY,
) -> int:
    """Searches with `backend` ("x" or "xai") and prints the report; 1 when every query failed."""
    try:
        entries = lab_entries()
    except (psycopg.Error, SystemExit) as err:  # no database here: search anyway, against nothing attached
        print(f"records not loaded ({type(err).__name__}); linked posts cannot be matched", file=sys.stderr)
        entries = []
    citations = citation_counts() if entries and not static_only and not records_filter else {}
    records = Records(entries)
    known = attached_ids(entries)

    end = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    span = min(days, 7) if backend == "x" else max(days, 1)
    start = end - dt.timedelta(days=span) + dt.timedelta(minutes=1)
    recent_since = end.date() - dt.timedelta(days=30)

    include_static = backend == "x" or static_only
    dyn_limit = 0 if static_only else dynamic_limit
    queries = build_queries(
        entries,
        records_filter=records_filter,
        citations=citations,
        since=recent_since,
        dynamic_limit=dyn_limit,
        include_static=include_static,
    )

    strategies: list[XSearchStrategy] = []
    if backend == "x":
        strategies.append(XApiSearchStrategy(queries, api_key, search_fn=x_api_search))
    else:
        strategies.append(
            XaiQueryStrategy(
                queries,
                api_key,
                model=xai_model,
                delay=xai_delay,
                xai_search_fn=xai_search,
                verify_fn=verify_oembed,
                expand_fn=expand_shortlink,
            )
        )
        if handles and entries:
            strategies.append(
                XaiHandleSweepStrategy(
                    api_key,
                    model=xai_model,
                    delay=xai_delay,
                    xai_search_fn=xai_search,
                    verify_fn=verify_oembed,
                    expand_fn=expand_shortlink,
                )
            )

    ctx = XSearchContext(start=start, end=end, records=records, known=known, max_results=max_results, entries=entries)
    result = XRunResult()
    for strategy in strategies:
        strategy.run(ctx, result)

    deduped = deduplicate_retweets(list(result.posts_by_id.values()))
    sys.stdout.write(report(deduped, records, start.date(), end.date(), result.errors, bool(entries), backend=backend))
    return 1 if result.errors and len(result.errors) == len(queries) else 0
