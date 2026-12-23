#!/usr/bin/env python3
"""Command line for AI acknowledgement and 3-state disclosure crawling.

Core logic lives in `delphi.ai_ack`:
  - `delphi.ai_ack.cache`      — cache paths, disclosure state ranking, shared config
  - `delphi.ai_ack.catalog`    — `llm-zoo` catalog loading, compiled alias regex tiers, model normalization
  - `delphi.ai_ack.extract`    — HTML/LaTeX/Markdown/PDF parsing & 3-state AI disclosure classifier
  - `delphi.ai_ack.registries` — per-registry extractors (Hexagon, aiXiv.online, Palomar, GitHub, Zenodo, OpenAI Math, Anthropic Science, Cogentic, Lean, APP, Yang–Mills)
  - `delphi.ai_ack.arxiv`      — INSPIRE-HEP / arXiv comment / local cohort discovery and paper inspection
  - `delphi.ai_ack.crawl`      — the crawls and statistics behind these subcommands
  - `delphi.ai_ack.persist`    — transactional bulk Postgres `unnest()` persistence
  - `delphi.ai_ack.verify`     — Stage-2 adaptive LLM verification triage and learned-alias promotion

Usage:
    python3 indexer/ai_acknowledgements.py crawl-non-arxiv [--dry-run] [--limit N]
    python3 indexer/ai_acknowledgements.py crawl-arxiv [--since 2026-01-01] [--days N] [--workers 8] [--skip-existing]
    python3 indexer/ai_acknowledgements.py resync-cached [--dry-run]
    python3 indexer/ai_acknowledgements.py audit-release-dates [--grace-days 3]
    python3 indexer/ai_acknowledgements.py verify-ambiguous [--reason all] [--export queue.jsonl | --apply-file verdicts.jsonl | --deepseek --max-usd 0.50]
    python3 indexer/ai_acknowledgements.py suggest-aliases [--min-records 2] [--promote]
    python3 indexer/ai_acknowledgements.py stats
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

from delphi.ai_ack.cache import set_cache_root
from delphi.ai_ack.crawl import (
    audit_release_dates,
    crawl_arxiv,
    crawl_non_arxiv,
    print_stats,
    resync_cached,
    suggest_aliases,
    verify_ambiguous,
)
from delphi.ai_ack.verify import REVIEW_REASONS

COMMANDS = {
    "crawl-non-arxiv": crawl_non_arxiv,
    "crawl-arxiv": crawl_arxiv,
    "resync-cached": resync_cached,
    "stats": print_stats,
    "audit-release-dates": audit_release_dates,
    "verify-ambiguous": verify_ambiguous,
    "suggest-aliases": suggest_aliases,
}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Crawl AI model acknowledgements and 3-state disclosures across Delphi.science records.")
    ap.add_argument("--cache-dir", default="", help="Override local citations cache directory (default: .cache/citations).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("crawl-non-arxiv", help="Crawl AI declarations & acknowledgements for all non-arXiv registries.")
    p1.add_argument("--sources", default="")
    p1.add_argument("--days", type=int, default=0, help="Only scan records added or updated within the last N days.")
    p1.add_argument("--limit", type=int, default=0)
    p1.add_argument("--workers", type=int, default=6, help="Concurrent worker threads for network fetches.")
    p1.add_argument("--skip-checked", action="store_true", help="Skip records that already have an ai_disclosure state.")
    p1.add_argument("--fetch-readmes", action="store_true", help="Fetch uncached GitHub READMEs for palomar/github/aixiv-online records.")
    p1.add_argument("--offline", action="store_true")
    p1.add_argument("--refresh", action="store_true")
    p1.add_argument("--dry-run", action="store_true")

    p2 = sub.add_parser("crawl-arxiv", help="Discover and verify AI declarations and no-AI declarations on arXiv preprints.")
    p2.add_argument("--since", default="2026-01-01")
    p2.add_argument("--until", default="", help="Optional exclusive upper date bound YYYY-MM-DD.")
    p2.add_argument("--days", type=int, default=0)
    p2.add_argument("--arxiv", default="")
    p2.add_argument("--cohort", choices=("", "formalized", "discussed", "ai-authors"), default="", help="Optional local high-signal cohort instead of external search.")
    p2.add_argument("--division", default="", help="Optional arXiv division filter (e.g. math, physics, cs).")
    p2.add_argument("--mode", choices=("all", "positive", "no-ai"), default="all")
    p2.add_argument("--max-pages", type=int, default=8)
    p2.add_argument("--workers", type=int, default=8)
    p2.add_argument("--limit", type=int, default=0)
    p2.add_argument("--skip-existing", action="store_true")
    p2.add_argument("--refresh", action="store_true")
    p2.add_argument("--dry-run", action="store_true")

    p3 = sub.add_parser("resync-cached", help="Re-normalize existing records and re-classify cached arXiv files into 3-state disclosures.")
    p3.add_argument("--workers", type=int, default=8)
    p3.add_argument("--refresh", action="store_true")
    p3.add_argument("--allow-downgrade", action="store_true", help="Allow re-parsed none_found/explicit_none results to clear stale declared false positives.")
    p3.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="Show AI disclosure, provider, registry, and model version counts in Postgres.")

    p4 = sub.add_parser("audit-release-dates", help="Audit live Postgres AI attributions against model release dates and parser invariants.")
    p4.add_argument("--grace-days", type=int, default=3)

    p5 = sub.add_parser("verify-ambiguous", help="Triage and verify ambiguous AI disclosures via Stage-2 LLM review or JSONL import/export.")
    p5.add_argument("--reason", choices=("all", *REVIEW_REASONS), default="all")
    p5.add_argument("--sources", default="", help="Optional comma-separated source filter (e.g. arxiv,hexagon).")
    p5.add_argument("--grace-days", type=int, default=3)
    p5.add_argument("--limit", type=int, default=0)
    p5.add_argument("--batch-size", type=int, default=20)
    p5.add_argument("--export", default="", help="Export ambiguous review queue to JSONL without calling an LLM.")
    p5.add_argument("--apply-file", default="", help="Apply pre-computed LLM verification verdicts from a JSONL file.")
    p5.add_argument("--verifier", default="deepseek", help="Verifier tag stored in ai_acknowledgement.models_by (e.g. deepseek, helium).")
    p5.add_argument("--deepseek", action="store_true", help="Run live bounded DeepSeek verification over the triage queue.")
    p5.add_argument("--max-usd", type=float, default=0.50, help="Hard USD budget cap for --deepseek.")
    p5.add_argument("--dry-run", action="store_true")

    p6 = sub.add_parser("suggest-aliases", help="Inspect and optionally promote repeated Stage-2 alias candidates into learned-aliases.json.")
    p6.add_argument("--min-records", type=int, default=2)
    p6.add_argument("--promote", action="store_true", help="Merge safe promotable aliases into site/lib/records/learned-aliases.json.")

    return ap


def main(argv: Iterable[str] | None = None) -> int:
    options = vars(parser().parse_args(list(argv) if argv is not None else None))
    if cache_dir := options.pop("cache_dir"):
        set_cache_root(Path(cache_dir))
    return COMMANDS[options.pop("cmd")](**options)


if __name__ == "__main__":
    sys.exit(main())
