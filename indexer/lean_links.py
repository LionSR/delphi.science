#!/usr/bin/env python3
"""Lean 4 formalization linker and CLI for Delphi (`open_index.reproductions`).

Collects Lean 4 formalization evidence across four streams:
1. `sync-curated` (`delphi.formal.curated`): primary-source-verified entries in `curated_formalizations.json`.
2. `sync-corpora` (`delphi.formal.corpora`): multi-package `formalization.yaml` monorepos (Formal Papers, LeanPool).
3. `sync` (`delphi.formal.links`):
   - Palomar registry entries and GitHub/Lean companions from `record->'formalized_by'`, `formalizations[]`,
     and `open_index.citations WHERE relation = 'formalizes'` (with live `formalization.yaml` epistemic checks).
   - Author-linked GitHub/GitLab/Codeberg repositories and arXiv ancillary files in arXiv comments/abstracts.

Usage:
    python3 indexer/lean_links.py sync [--since 2026-01-01] [--index-targets] [--dry-run]
    python3 indexer/lean_links.py sync-curated [--dry-run]
    python3 indexer/lean_links.py sync-corpora [--corpus all|formal-papers|lean-pool] [--years 2026,2025] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

from delphi.cli import csv_list, run
from delphi.formal.corpora import sync_corpora
from delphi.formal.curated import sync_curated
from delphi.formal.links import sync_links

COMMANDS = {
    "sync": sync_links,
    "sync-curated": sync_curated,
    "sync-corpora": sync_corpora,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("sync", help="link Lean formalizations from Palomar, citations, companions, and arXiv")
    sp.add_argument("--since", help="earliest arXiv submission date for arXiv API scan (YYYY-MM-DD); default: Jan 1")
    sp.add_argument("--max-results", type=int, default=6000, help="cap on arXiv API hits to scan")
    sp.add_argument("--skip-arxiv", action="store_true", help="only use links already in the index (no arXiv API scan, no pruning)")
    sp.add_argument("--skip-yaml", action="store_true", help="skip live formalization.yaml verification checks")
    sp.add_argument("--index-targets", action="store_true", help="index arXiv papers with Lean links that are not yet in Delphi")
    sp.add_argument("--index-limit", type=int, default=200)
    sp.add_argument("--dry-run", action="store_true")

    sc = sub.add_parser("sync-curated", help="sync primary-source-verified curated formalizations manifest")
    sc.add_argument("--manifest", dest="manifest_path", metavar="MANIFEST", type=Path,
                    help="path to curated formalizations JSON (default: the library's curated_formalizations.json)")
    sc.add_argument("--dry-run", action="store_true")

    sm = sub.add_parser("sync-corpora", help="sync multi-package formalization.yaml monorepos (Formal Papers, LeanPool)")
    sm.add_argument("--corpus", choices=("all", "formal-papers", "lean-pool"), default="all")
    sm.add_argument("--years", type=csv_list, help="comma-separated years for google-deepmind/formal-papers-YYYY (default: auto)")
    sm.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv, needs_database=COMMANDS)


if __name__ == "__main__":
    sys.exit(main())
