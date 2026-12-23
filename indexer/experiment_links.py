#!/usr/bin/env python3
"""Experimental-realization CLI entrypoint delegating to `delphi.experiments`.

Usage:
    python3 indexer/experiment_links.py sync-curated [--no-index-missing] [--dry-run]
    python3 indexer/experiment_links.py extract 2309.10552 [more arXiv ids ...]
    python3 indexer/experiment_links.py sync [--days 14 | --since 2026-01-01 | --ids arxiv/2309.10552] [--index-targets] [--dry-run]
    python3 indexer/experiment_links.py discover-arxiv [--since 2024-01-01 --until 2025-12-31] [--index-targets] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

from delphi.cli import run
from delphi.experiments.extract import print_implementations
from delphi.experiments.sync import discover_arxiv, sync_curated, sync_db_candidates

COMMANDS = {
    "sync-curated": sync_curated,
    "extract": print_implementations,
    "sync": sync_db_candidates,
    "discover-arxiv": discover_arxiv,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Index experimental realizations of theoretical proposals.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sc = sub.add_parser("sync-curated", help="sync primary-source-verified entries from curated_experiments.json")
    sc.add_argument("--manifest", dest="manifest_path", metavar="MANIFEST", type=Path, help="override manifest JSON path")
    sc.add_argument("--no-index-missing", dest="index_missing", action="store_false", help="skip auto-indexing missing arXiv/DOI targets/sources")
    sc.add_argument("--dry-run", action="store_true")

    ex = sub.add_parser("extract", help="extract experimental implementation links from arXiv HTML (DB-free)")
    ex.add_argument("ids", nargs="+", help="arXiv IDs (e.g. 2309.10552)")
    ex.add_argument("--refresh", action="store_true")

    sy = sub.add_parser("sync", help="scan indexed experimental arXiv papers and link implemented theory proposals")
    sy.add_argument("--days", type=int, default=14)
    sy.add_argument("--since", default="")
    sy.add_argument("--ids", nargs="*", default=[])
    sy.add_argument("--limit", type=int, default=200)
    sy.add_argument("--workers", type=int, default=6)
    sy.add_argument("--index-targets", action="store_true")
    sy.add_argument("--index-limit", type=int, default=50)
    sy.add_argument("--min-score", type=int, default=5)
    sy.add_argument("--refresh", action="store_true")
    sy.add_argument("--dry-run", action="store_true")

    da = sub.add_parser("discover-arxiv", help="query arXiv API directly for experimental quantum papers and link implemented proposals")
    da.add_argument("--days", type=int, default=180)
    da.add_argument("--since", default="")
    da.add_argument("--until", default="")
    da.add_argument("--max-results", type=int, default=400)
    da.add_argument("--workers", type=int, default=6)
    da.add_argument("--index-targets", action="store_true")
    da.add_argument("--index-limit", type=int, default=150)
    da.add_argument("--min-score", type=int, default=6)
    da.add_argument("--refresh", action="store_true")
    da.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main())
