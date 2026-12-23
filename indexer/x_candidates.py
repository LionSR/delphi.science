"""Finds recent X posts that may respond to indexed AI-generated records, orchestrated over the X discovery
strategies in `delphi.responses.x_strategies`:

  - `XApiSearchStrategy`: X API v2 recent search (`X_BEARER_TOKEN`, up to 7 days)
  - `XaiQueryStrategy`: xAI Responses API `x_search` (`XAI_API_KEY`, arbitrary date range + live X oEmbed verification)
  - `XaiHandleSweepStrategy`: xAI `allowed_x_handles` sweep across approved researchers in batches of 10 (`--handles`)

Prints a Markdown report to stdout: nothing is attached, and nothing is written to disk (X post text is never kept).

  X_BEARER_TOKEN=... python3 indexer/x_candidates.py [--days 4] [--max-results 25]
  XAI_API_KEY=...    python3 indexer/x_candidates.py [--days 7] [--record openai-math/The-abc-conjecture]
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Iterable

from delphi.responses.x_run import search_x
from delphi.responses.x_strategies import DEFAULT_XAI_DELAY, DEFAULT_XAI_MODEL


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=4, help="how far back to search (capped at 7 for X API; arbitrary for xAI)")
    ap.add_argument("--max-results", type=int, default=25, help="posts per query, 10 to 100")
    ap.add_argument("--backend", choices=("auto", "x", "xai"), default="auto",
                    help="search backend: X API v2 (X_BEARER_TOKEN), xAI x_search (XAI_API_KEY), or auto")
    ap.add_argument("--xai-model", default=DEFAULT_XAI_MODEL, help=f"xAI model for --backend xai (default: {DEFAULT_XAI_MODEL})")
    ap.add_argument("--record", action="append", dest="records_filter", metavar="RECORDS", help="search only for this record id (repeatable)")
    ap.add_argument("--dynamic-limit", type=int, default=12, help="max dynamic queries for recent/top-cited records (0 to disable)")
    ap.add_argument("--static-only", action="store_true", help="run only the static QUERIES list")
    ap.add_argument("--handles", action="store_true", help="in xai mode, also sweep approved researcher handles in batches of 10")
    ap.add_argument("--xai-delay", type=float, default=DEFAULT_XAI_DELAY, help="seconds to pause between sequential xAI calls")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    options = vars(parser().parse_args(list(argv) if argv is not None else None))
    backend = options.pop("backend")

    x_token = os.environ.get("X_BEARER_TOKEN", "").strip()
    xai_key = os.environ.get("XAI_API_KEY", "").strip()
    if backend == "auto":
        backend = "x" if x_token else ("xai" if xai_key else "")
    if backend == "x" and not x_token:
        print("set X_BEARER_TOKEN to an X API bearer token (or use --backend xai with XAI_API_KEY)", file=sys.stderr)
        return 2
    if backend == "xai" and not xai_key:
        print("set XAI_API_KEY to an xAI API key for x_search (or set X_BEARER_TOKEN)", file=sys.stderr)
        return 2
    if not backend:
        print("set X_BEARER_TOKEN (X API recent search) or XAI_API_KEY (xAI x_search)", file=sys.stderr)
        return 2
    return search_x(backend, x_token if backend == "x" else xai_key, **options)


if __name__ == "__main__":
    sys.exit(main())
