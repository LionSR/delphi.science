"""One run of the response search: the selected strategies, companions of the records they matched, and the report."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable, Iterable

import delphi.sources as S
from delphi.index.common import rid as rid_of
from delphi.responses.base import SKIP_SOURCES, SearchContext, StrategyRegistry, live, new_papers
from delphi.responses.matching import CompanionPropagator, Matched, Matcher, attached, cited_companions, report, reported


def find_responses(
    registry: StrategyRegistry,
    start: dt.date,
    end: dt.date,
    *,
    only: Iterable[str] = (),
    exclude: Iterable[str] = (),
    reports_dir: Path | None = None,
    decide: Callable[[Matched], tuple[Matched, list[str]]] | None = None,
) -> tuple[str, list[str]]:
    """The Markdown report for these days, and the strategies that failed. What a report in reports_dir lists is left out.
    `decide` settles some of the matches before the report is written (delphi.responses.attach)."""
    entries = live("source <> ALL(%s)", [sorted(SKIP_SOURCES)])
    ctx = SearchContext(start=start, end=end, live_fn=live, new_papers_fn=new_papers)
    result = registry.run(ctx, only=only, exclude=exclude)

    ids = sorted({r for c in result.candidates for r in c["records"] if not r.startswith("https://")})
    linked = {rid_of(e): e for e in live("id = ANY(%s)", [ids])} if ids else {}
    if any(r.startswith("https://") for c in result.candidates for r in c["records"]):
        for e in live("source = 'web'", []):
            if e.get("url"):
                linked[S.identity(e["url"])] = e

    propagator = CompanionPropagator.build([*entries, *linked.values()], cited_companions())
    missing_comp = sorted(
        {cid for rid in {rid_of(e) for e in linked.values()} for cid in propagator.edges.get(rid, ()) if cid not in linked}
    )
    records_by_id = {rid_of(e): e for e in [*entries, *linked.values()]}
    if missing_comp:
        for e in live("id = ANY(%s)", [missing_comp]):
            records_by_id[rid_of(e)] = e

    known = attached([*entries, *records_by_id.values()]) | (reported(reports_dir, start, end) if reports_dir else set())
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
        decide=decide,
    )
    return text, result.errors
