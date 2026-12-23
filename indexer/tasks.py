#!/usr/bin/env python3
"""Durable background tasks for metadata enrichment.

New arXiv entries are queued by a Postgres trigger. Workers use leases and FOR UPDATE SKIP LOCKED,
fetch outside database transactions, and commit each metadata patch with its task completion.

    python3 indexer/tasks.py work [--limit 1000]
    python3 indexer/tasks.py enqueue [--missing] [--retry-failed]
    python3 indexer/tasks.py stats
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

from delphi.cli import run
from delphi.tasks import enqueue, print_stats, work

COMMANDS = {
    "work": work,
    "enqueue": enqueue,
    "stats": print_stats,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("work")
    w.add_argument("--limit", type=int, default=1000)
    e = sub.add_parser("enqueue")
    e.add_argument("--missing", action="store_true")
    e.add_argument("--retry-failed", action="store_true")
    sub.add_parser("stats")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    run(parser(), COMMANDS, argv)  # each returns how many tasks it changed
    return 0


if __name__ == "__main__":
    sys.exit(main())
