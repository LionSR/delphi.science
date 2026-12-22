"""Finds new items that may respond to indexed records using the modular discovery strategies in
`delphi.responses`:

  - Preprints & archives: arXiv lab-mention search, IACR ePrint
  - Citations & anomaly audits: INSPIRE, Semantic Scholar (+ OpenAlex fallback), Zenodo, unified citation graph,
    and undiscussed-flagship (`discussed = 0`) anomaly audit
  - Feeds: research blogs/magazines (`delphi/data/blogs.json`) and Fediverse/Mathstodon researchers (`delphi/data/hubs.json`)
  - Curated non-RSS commentary hubs: static HTML indexes and GitHub commentary repos (`delphi/data/hubs.json`)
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

import delphi.core as CC
from delphi.cli import csv_list
from delphi.responses import default_registry
from delphi.responses.search import find_responses


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--until", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--out", type=Path, help="write the report here (default: print it)")
    ap.add_argument("--only", help="comma-separated strategy categories or names to run (e.g. citation_graph,audit,hub)")
    ap.add_argument("--exclude", help="comma-separated strategy categories or names to skip")
    ap.add_argument("--list-strategies", action="store_true", help="list registered discovery strategies and exit")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    a = parser().parse_args(list(argv) if argv is not None else None)
    registry = default_registry()
    if a.list_strategies:
        for st in registry.strategies:
            print(f"{st.category:15s}  {st.name}")
        return 0

    CC.set_github_token(CC.github_token())
    only, exclude = csv_list(a.only), csv_list(a.exclude)
    text, errors = find_responses(
        registry,
        a.until - dt.timedelta(days=a.days - 1),
        a.until,
        only=only,
        exclude=exclude,
        reports_dir=a.out.parent if a.out else None,
    )
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
        print(a.out)
    else:
        sys.stdout.write(text)
    selected = registry.select(only=only, exclude=exclude)
    return 1 if selected and len(errors) == len(selected) else 0


if __name__ == "__main__":
    sys.exit(main())
