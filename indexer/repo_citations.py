#!/usr/bin/env python3
"""Forward reference extraction and reverse citation/dependent discovery for Lean libraries and research GitHub repos.

Built to make standalone GitHub repositories and Lean 4 libraries (e.g. TNLean, QICLean, MIPStarRE,
NPTEnt, RigorousNN, PrimeNumberTheoremAnd, TauCeti, PhysLib, AreaLaw2D) first-class nodes in
Delphi's citation graph (`open_index.record_references` and `open_index.citations`).

Core modules live in `delphi.citations`:
  - `delphi.citations.repo_extract`  — single-pass forward reference extraction for github / lean / app repos
  - `delphi.citations.repo_discover` — reverse dependent & citation discovery (GitHub Code Search, OpenAlex, Zenodo)
  - `delphi.citations.zenodo_citers` — Zenodo deposits citing indexed arXiv formalization / gap papers
  - `delphi.citations.maintenance`   — GraphQL star sync and idempotent record/citation consolidation

Usage:
    python3 indexer/repo_citations.py discover [--ids github/LionSR__TNLean,github/LionSR__QICLean] [--owner LionSR] [--dry-run]
    python3 indexer/repo_citations.py discover --all-repos [--skip-github] [--skip-openalex] [--skip-zenodo] [--dry-run]
    python3 indexer/repo_citations.py suggest-repos [--min-cites 5]
    python3 indexer/repo_citations.py zenodo-citers [--since 2026-01-01] [--ids arxiv/2611.11049] [--limit N] [--no-upstream] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

import delphi.db.citations as citation_db

from delphi.citations.repo_discover import (
    cmd_discover,
)
from delphi.citations.maintenance import (
    cmd_consolidate,
    cmd_sync_stars,
)
from delphi.citations.zenodo_citers import (
    ZENODO_CITER_SINCE,
    cmd_zenodo_citers,
)


def cmd_suggest_repos(args: argparse.Namespace) -> int:
    """Lists top unresolved github/* targets already cited in open_index.record_references (excluding Lean infra & dedicated monorepos)."""
    kept = citation_db.unresolved_cited_github_repos(args.min_cites, args.limit)
    print(f"Top unresolved research GitHub repos cited by >= {args.min_cites} indexed works ({len(kept)} found):")
    for repo, n_cit, n_ref in kept:
        print(f"  {n_cit:4d} citing ({n_ref:4d} refs)  {repo}")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    dc = sub.add_parser("discover", help="discover reverse GitHub Lake/NOTICE/code dependents and OpenAlex/Zenodo citations")
    dc.add_argument("--ids", help="comma-separated record IDs (e.g. github/LionSR__TNLean,github/LionSR__QICLean)")
    dc.add_argument("--sources", default="github,lean,app", help="record sources to scan when --ids is omitted")
    dc.add_argument("--owner", help="filter targets to a GitHub owner")
    dc.add_argument("--limit", type=int, help="max target records to scan")
    dc.add_argument("--workers", type=int, default=6, help="concurrent workers when --skip-github is set")
    dc.add_argument("--skip-github", action="store_true")
    dc.add_argument("--skip-openalex", action="store_true")
    dc.add_argument("--skip-zenodo", action="store_true")
    dc.add_argument("--no-code-refs", action="store_true", help="only Lakefiles and NOTICE/THIRD_PARTY (skip .lean/.tex search)")
    dc.add_argument("--refresh", action="store_true", help="bypass 24h GitHub code search cache")
    dc.add_argument("--dry-run", action="store_true")

    ss = sub.add_parser("sync-stars", help="batch-sync GitHub stars via GraphQL for github, standalone lean, app, and single-repo palomar records")
    ss.add_argument("--dry-run", action="store_true")

    co = sub.add_parser("consolidate", help="consolidate 1-to-1 GitHub+Palomar duplicates, duplicate Palomar revisions, and cross-link multi-theorem repos")
    co.add_argument("--dry-run", action="store_true")

    sg = sub.add_parser("suggest-repos", help="list top unresolved GitHub repos already cited in record_references")
    sg.add_argument("--min-cites", type=int, default=5)
    sg.add_argument("--limit", type=int, default=40)

    zc = sub.add_parser("zenodo-citers", help="record Zenodo works that cite indexed arXiv papers in the formalization and gap class")
    zc.add_argument("--since", default=ZENODO_CITER_SINCE, help="publication date lower bound (YYYY-MM-DD)")
    zc.add_argument("--ids", help="comma-separated arxiv/<id> papers; skips the title class")
    zc.add_argument("--limit", type=int, help="max target papers")
    zc.add_argument("--no-upstream", action="store_true", help="write citation edges only")
    zc.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    dispatch = {
        "discover": cmd_discover,
        "sync-stars": cmd_sync_stars,
        "consolidate": cmd_consolidate,
        "zenodo-citers": cmd_zenodo_citers,
        "suggest-repos": cmd_suggest_repos,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
