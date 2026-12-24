#!/usr/bin/env python3
"""All-fields 'Note added' extraction and backfill CLI delegating to `delphi.citations.note_added`.

Usage:
    python3 indexer/note_added.py extract 2610.12345 [--cache-root PATH] [--offline]
    python3 indexer/note_added.py scan --cached-only [--since 2026-01-01] [--division math] [--dry-run]
    python3 indexer/note_added.py scan --openalex [--since 2026-01-01] [--apply] [--attach-responses]
    python3 indexer/note_added.py scan --inspire [--since 2026-01-01] [--apply] [--attach-responses]
    python3 indexer/note_added.py scan --abstracts [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

from delphi.citations.note_added import print_extract, scan
from delphi.cli import run

COMMANDS = {
    "extract": print_extract,
    "scan": scan,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Extract and backfill 'Note added' cross-references across all fields.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract", help="inspect 'Note added' section(s) from one arXiv paper's HTML (DB-free)")
    ex.add_argument("arxiv_id", help="arXiv ID (e.g. 2610.12345)")
    ex.add_argument("--cache-root", type=Path, default=None, help="override repo .cache directory")
    ex.add_argument("--refresh", action="store_true")
    ex.add_argument("--offline", action="store_true")

    sc = sub.add_parser("scan", help="scan cached HTML, OpenAlex/INSPIRE full-text, or abstracts for 'Note added' links")
    sc.add_argument("--cached-only", action="store_true", help="scan already-cached arXiv HTML files (zero network)")
    sc.add_argument("--openalex", action="store_true", help="discover candidates across all arXiv fields via OpenAlex full-text search")
    sc.add_argument("--inspire", action="store_true", help="discover candidates via INSPIRE-HEP full-text search")
    sc.add_argument("--abstracts", action="store_true", help="scan live record abstracts mentioning 'Note added'")
    sc.add_argument("--ids", nargs="*", default=None, help="explicit arXiv IDs to scan")
    sc.add_argument("--since", default="2026-01-01")
    sc.add_argument("--until", default="")
    sc.add_argument("--division", default="")
    sc.add_argument("--cache-root", type=Path, default=None, help="override repo .cache directory")
    sc.add_argument("--limit", type=int, default=None)
    sc.add_argument("--workers", type=int, default=8)
    sc.add_argument("--dry-run", action="store_true", default=True, help="report stats and samples without DB writes (default)")
    sc.add_argument("--apply", action="store_true", help="upsert citation edges into record_references and citations")
    sc.add_argument("--attach-responses", action="store_true", help="with --apply, attach high-confidence links to Entry.discussion[]")
    sc.add_argument("--target-sources", default="", help="comma-separated target sources filter (empty = all)")
    sc.add_argument("--samples", type=int, default=10, help="number of sample resolved edges to print")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv, needs_database={"scan"})


if __name__ == "__main__":
    sys.exit(main())
