#!/usr/bin/env python3
"""Discovers citations from arXiv preprints (and peer-reviewed DOIs) to Delphi's AI-research records.

Traditional citation APIs (OpenAlex `cites:`, Semantic Scholar, Crossref) cannot track citations to
venues without DOIs or arXiv IDs (OpenAI Math, Hexagon, Palomar, Anthropic Science, Cogentic, Yang–Mills,
APP). Rather than parsing 100k+ arXiv PDFs, this script uses a two-stage funnel over existing free APIs:

  1. Candidate discovery: OpenAlex full-text search (filtered to arXiv), INSPIRE-HEP full-text search,
     and local Supabase arXiv abstracts/titles narrow the corpus to the ~1,000 arXiv papers that mention
     or link an AI-research venue.
  2. Exact bibliography verification: for each candidate arXiv paper, fetches its clean LaTeXML HTML
     (`https://arxiv.org/html/<id>`, falling back to `.bbl`/`.bib`/`.tex` inside `arxiv.org/e-print/<id>`)
     and resolves each bibliography item and explicit AI-venue link against `open_index.records` via
     `citations.Resolver`, enforcing venue and temporal guards before upserting into `open_index.citations`.

Core modules live in `indexer/delphi/citations/arxiv/`:
  - `delphi.citations.arxiv.discover`     — candidate discovery across OpenAlex, INSPIRE-HEP, and local indexed arXiv papers
  - `delphi.citations.arxiv.source_parse` — arXiv HTML/source archive parsing & direct AI-venue URL detection
  - `delphi.citations.arxiv.resolve`      — AI citation resolution, persistence, resolver loading, and summary stats

Usage:
    python3 indexer/arxiv_citations.py discover [--since 2026-08-01] [--limit N] [--workers 6] [--dry-run]
    python3 indexer/arxiv_citations.py discover --arxiv 2612.21913,2612.21460 [--dry-run]
    python3 indexer/arxiv_citations.py stats
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

import citation_common as CC
import citations as C
import sources as S
import store

from delphi.citations.arxiv.discover import (  # noqa: E402
    INSPIRE_FULLTEXT_QUERIES,
    INSPIRE_LIT,
    LOCAL_ABSTRACT_PATTERN,
    LOCAL_RECENT_LAB_PATTERN,
    OPENALEX_ARXIV_SOURCE,
    OPENALEX_FULLTEXT_QUERIES,
    OPENALEX_WORKS,
    VENDOR_DOMAINS,
    _api_json,
    cmd_discover,
    discover_inspire_candidates,
    discover_local_arxiv_candidates,
    discover_openalex_candidates,
    openalex_arxiv_id,
    openalex_authors,
)
from delphi.citations.arxiv.resolve import (  # noqa: E402
    AI_TARGET_SOURCES,
    _date_compatible,
    cmd_stats,
    load_ai_resolver,
    resolve_arxiv_ai_citations,
    upsert_citations,
)
from delphi.citations.arxiv.source_parse import (  # noqa: E402
    AI_VENUE_HINT_RE,
    ARXIV_DOI_RE,
    ARXIV_URL_RE,
    CACHE,
    HREF_RE,
    LTX_BIBITEM_RE,
    OAI_FOLDER_RE,
    _arxiv_fetch,
    _detect_direct_url,
    build_openai_folder_map,
    extract_one_arxiv,
    parse_arxiv_html,
    parse_arxiv_source_archive,
)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover", help="discover and extract arXiv citations to AI-research records")
    d.add_argument("--since", default="2026-08-01", help="earliest citing paper publication date (YYYY-MM-DD)")
    d.add_argument("--days", type=int, help="shortcut: discover papers published in the last N days (overrides --since)")
    d.add_argument("--arxiv", help="comma-separated arXiv IDs to inspect directly (skips search discovery)")
    d.add_argument("--limit", type=int, help="max candidate arXiv papers to inspect")
    d.add_argument("--workers", type=int, default=6, help="parallel bibliography fetchers")
    d.add_argument("--skip-openalex", action="store_true")
    d.add_argument("--skip-inspire", action="store_true")
    d.add_argument("--skip-local", action="store_true")
    d.add_argument("--refresh", action="store_true", help="bypass cached search/HTML results")
    d.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="summarize arXiv vs. AI-repo citations to AI records")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    return cmd_discover(args) if args.cmd == "discover" else cmd_stats(args)


if __name__ == "__main__":
    sys.modules.setdefault("arxiv_citations", sys.modules[__name__])
    sys.exit(main())
