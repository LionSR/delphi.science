#!/usr/bin/env python3
"""Extracts bibliographic references and builds the citation graph in open_index.record_references and open_index.citations.

Core pipeline modules live in `delphi.citations`:
  - `delphi.citations.extractors`  — per-source reference extractors and cached HTTP helpers
  - `delphi.citations.resolver`    — `Resolver` in-memory matching index and `load_resolver`
  - `delphi.citations.storage`     — shared-README guards, citation row builders, batch upserts
  - `delphi.citations.llm_resolve` — unresolved inspection and DeepSeek Flash disambiguation

Usage:
    python3 indexer/citations.py extract [--sources hexagon,palomar,openai-math,zenodo] [--fraction 0.2 | --limit N] [--dry-run]
    python3 indexer/citations.py resolve [--dry-run]
    python3 indexer/citations.py inspect-unresolved [--limit 40] [--out path.json]
    python3 indexer/citations.py stats
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

import delphi.core as CC
from delphi.citations.external.backfill import (
    backfill_formalized_arxiv,
    index_cited_ai,
    index_cited_arxiv,
    index_citing_arxiv,
)
from delphi.citations.external.openalex import sync_openalex
from delphi.citations.external.proposals import verify_proposals
from delphi.citations.llm_resolve import MIN_CONFIDENCE, inspect_unresolved, resolve_llm, retract_llm
from delphi.citations.pipeline import extract_references, print_stats
from delphi.citations.software import sync_reproductions
from delphi.citations.storage import resolve_references
from delphi.cli import run
from delphi.prove2me.sync import sync_prove2me

COMMANDS = {
    "extract": extract_references,
    "resolve": resolve_references,
    "inspect-unresolved": inspect_unresolved,
    "resolve-llm": resolve_llm,
    "retract-llm": retract_llm,
    "sync-openalex": sync_openalex,
    "verify-proposals": verify_proposals,
    "sync-reproductions": sync_reproductions,
    "sync-prove2me": sync_prove2me,
    "backfill-formalized-arxiv": backfill_formalized_arxiv,
    "index-citing-arxiv": index_citing_arxiv,
    "index-cited-ai": index_cited_ai,
    "index-cited-arxiv": index_cited_arxiv,
    "stats": print_stats,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract", help="extract references from core records and resolve into citations")
    ex.add_argument("--sources", default=",".join(CC.DEFAULT_SOURCES))
    ex.add_argument("--fraction", type=float, help="fraction of each source to extract (e.g. 0.2 for 20%%)")
    ex.add_argument("--limit", type=int, help="max records per source to extract")
    ex.add_argument("--workers", type=int, default=12)
    ex.add_argument("--force", action="store_true")
    ex.add_argument("--dry-run", action="store_true")

    rs = sub.add_parser("resolve", help="re-run resolution on unresolved record_references")
    rs.add_argument("--dry-run", action="store_true")

    iu = sub.add_parser("inspect-unresolved", help="inspect unresolved references and DeepSeek candidates")
    iu.add_argument("--limit", type=int, default=25)
    iu.add_argument("--out", help="optional JSON output path")

    rl = sub.add_parser("resolve-llm", help="resolve pre-filtered ambiguous references with DeepSeek Flash")
    rl.add_argument("--limit", type=int, default=50)
    rl.add_argument("--batch-size", type=int, default=25)
    rl.add_argument("--min-confidence", type=float, default=MIN_CONFIDENCE)
    rl.add_argument("--allow-paid-deepseek", action="store_true")
    rl.add_argument("--max-cost-usd", type=float)
    rl.add_argument("--dry-run", action="store_true")
    rl.add_argument("--verbose", action="store_true")

    rt = sub.add_parser("retract-llm", help=f"take back matches below {MIN_CONFIDENCE} that a model stored since a time")
    rt.add_argument("--since", required=True, help="ISO time, e.g. 2026-12-23T20:00:00Z")
    rt.add_argument("--dry-run", action="store_true")

    oa = sub.add_parser("sync-openalex", help="sync external scholarly citations from OpenAlex for human-indexable papers")
    oa.add_argument("--sources", default="arxiv,doi,zenodo,github,app")
    oa.add_argument("--limit", type=int, default=500)
    oa.add_argument("--ingest-citing", action="store_true", help="also pull citing papers from OpenAlex into open_index.citations")
    oa.add_argument("--max-citing-per-work", type=int, default=25)
    oa.add_argument("--dry-run", action="store_true")

    vp = sub.add_parser("verify-proposals", help="verify pending community citation proposals against upstream evidence")
    vp.add_argument("--limit", type=int, default=50)
    vp.add_argument("--dry-run", action="store_true")

    sr = sub.add_parser("sync-reproductions", help="harvest missions and structured reproductions (mission.yaml, gaussianx, CertifiedGaps)")
    sr.add_argument("--sources", default="github,app,lean")
    sr.add_argument("--ids", help="comma-separated record IDs to sync specifically (e.g. github/LionSR__gaussianx,app/APP-261217-0000)")
    sr.add_argument("--limit", type=int, default=200)
    sr.add_argument("--index-targets", action="store_true", help="also promote unindexed arXiv target papers referenced by reproductions")
    sr.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("sync-prove2me", help="sync public Prove2Me Lean 4 formal-verification missions into open_index.reproductions")
    sp.add_argument("--mode", choices=("auto", "public", "api"), default="auto", help="sync source: public web catalog, authenticated API, or both (default: auto)")
    sp.add_argument("--types", default="ResearchPaper,OpenProblem", help="comma-separated public Prove2Me mission types to scan")
    sp.add_argument("--workers", type=int, default=6, help="concurrent HTTP workers for public catalog sync")
    sp.add_argument("--limit-pages", type=int, default=0, help="max catalog pages per mission type (0 = all)")
    sp.add_argument("--refresh", action="store_true", help="bypass local Prove2Me HTML cache")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--with-history", action="store_true", help="also fetch milestone edit histories for statement-mismatch notes")
    sp.add_argument("--index-targets", action="store_true", help="also promote verified unindexed arXiv target papers referenced by Prove2Me missions")
    sp.add_argument("--backfill-limit", type=int, default=0, help="max unmatched Prove2Me ResearchPaper missions to scan for arXiv backfilling (0 = all)")
    sp.add_argument("--dry-run", action="store_true")

    bf = sub.add_parser("backfill-formalized-arxiv", help="promote unindexed arXiv papers named in formalizes[] (Palomar, Lean repos, Formal Conjectures) and cross-link both directions")
    bf.add_argument("--limit", type=int, default=500)
    bf.add_argument("--dry-run", action="store_true")

    ic = sub.add_parser("index-citing-arxiv", help="auto-index human arXiv papers (any category) that cite indexed AI/formal/code works")
    ic.add_argument("--sources", default=",".join(CC.AI_CITED_SOURCES))
    ic.add_argument("--limit", type=int, default=100)
    ic.add_argument("--dry-run", action="store_true")

    ia = sub.add_parser("index-cited-ai", help="auto-index unindexed AI/formal/software works cited by normal or indexed papers")
    ia.add_argument("--min-citations", type=int, default=1)
    ia.add_argument("--limit", type=int, default=100)
    ia.add_argument("--dry-run", action="store_true")

    iar = sub.add_parser("index-cited-arxiv", help="auto-index unindexed arXiv papers heavily cited by indexed works")
    iar.add_argument("--min-citations", type=int, default=5)
    iar.add_argument("--limit", type=int, default=500)
    iar.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="summarize citation graph and top cited records")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main())
