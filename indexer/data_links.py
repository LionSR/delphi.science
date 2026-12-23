#!/usr/bin/env python3
"""Link author-declared data and code repositories from arXiv full text to paper records.

Core modules live in `indexer/delphi/datasets/`:
  - `delphi.datasets.extract` — DB-free HTML availability parser, canonical URL normalization, and classification
  - `delphi.datasets.sync`    — OpenAlex candidate discovery, artifact promotion, and `Entry.repositories` sync

Usage:
    python3 indexer/data_links.py extract 2609.19282 [more arXiv ids ...]
    python3 indexer/data_links.py sync [--days 14 | --since 2026-01-01 | --ids arxiv/2609.19282] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

from delphi.cli import run
from delphi.datasets.sync import print_repositories, sync_repositories

COMMANDS = {
    "extract": print_repositories,
    "sync": sync_repositories,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract", help="print repository links found in arXiv HTML without a database")
    ex.add_argument("arxiv_ids", nargs="+")
    ex.add_argument("--refresh", action="store_true")
    sp = sub.add_parser("sync", help="link repositories on indexed arXiv records")
    sp.add_argument("--ids", help="comma-separated arXiv ids, bypassing OpenAlex discovery")
    sp.add_argument("--days", type=int, default=14)
    sp.add_argument("--since", help="earliest publication date for discovery (YYYY-MM-DD)")
    sp.add_argument("--all-indexed", action="store_true", help="scan every indexed arXiv paper since the cutoff instead of OpenAlex host matches")
    sp.add_argument("--max-pages", type=int, default=5)
    sp.add_argument("--limit", type=int, default=500, help="maximum papers to scan; raise this for complete backfills")
    sp.add_argument("--workers", type=int, default=6)
    sp.add_argument("--refresh", action="store_true")
    sp.add_argument("--no-index-repositories", dest="index_repositories", action="store_false")
    sp.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv, needs_database={"sync"})


if __name__ == "__main__":
    sys.exit(main())
