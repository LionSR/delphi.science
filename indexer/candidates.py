"""Finds new items that may respond to indexed records using the modular discovery strategies in
`delphi.responses`:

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
import sys
from pathlib import Path
from typing import Iterable

import delphi.sources as S
from delphi.index.common import rid as rid_of
from delphi.responses import (
    SKIP_SOURCES,
    CompanionPropagator,
    Matcher,
    SearchContext,
    attached,
    default_registry,
    live,
    load_blogs,
    load_hubs,
    load_youtube,
    new_papers,
    report,
    reported,
)

# Declarative registries loaded from sibling JSON files
BLOGS = load_blogs(Path(__file__).with_name("blogs.json"))
HUBS, FEDIVERSE = load_hubs(Path(__file__).with_name("hubs.json"))
_YT_SOURCE = Path(__file__).with_name("media_whitelist.json")
YOUTUBE = load_youtube(_YT_SOURCE if _YT_SOURCE.exists() else Path(__file__).with_name("hubs.json"))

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

    registry = default_registry(blogs=BLOGS, hubs=HUBS, fediverse=FEDIVERSE, youtube=YOUTUBE)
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
    linked = {rid_of(e): e for e in live("id = ANY(%s)", [ids])} if ids else {}
    if any(r.startswith("https://") for c in result.candidates for r in c["records"]):
        for e in live("source = 'web'", []):
            if e.get("url"):
                linked[S.identity(e["url"])] = e

    propagator = CompanionPropagator.build([*entries, *linked.values()])
    missing_comp = sorted(
        {cid for rid in {rid_of(e) for e in linked.values()} for cid in propagator.edges.get(rid, ()) if cid not in linked}
    )
    records_by_id = {rid_of(e): e for e in [*entries, *linked.values()]}
    if missing_comp:
        for e in live("id = ANY(%s)", [missing_comp]):
            records_by_id[rid_of(e)] = e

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
