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
import re
from pathlib import Path

from delphi.core.identity import strip_arxiv_version
from delphi.experiments import (
    AUTO_SYNC_TAG,
    CURATED_MANIFEST,
    CURATED_SYNC_TAG,
    EXPERIMENTAL_PLATFORMS,
    EXPERIMENTAL_SCOPES,
    EXPERIMENTAL_SUBJECTS,
    BibEntry,
    ExperimentSpec,
    HardwareSpec,
    ImplementationMatch,
    ScaleSpec,
    arxiv_experiment_query,
    build_auto_report,
    detect_hardware,
    discover_arxiv,
    expand_curated_manifest,
    extract_implementations,
    fetch_arxiv_experiments,
    fetch_arxiv_html,
    load_curated_reports,
    parse_bibitems,
    promote_doi_targets,
    sync_curated,
    sync_db_candidates,
)

__all__ = [
    "AUTO_SYNC_TAG",
    "BibEntry",
    "CURATED_MANIFEST",
    "CURATED_SYNC_TAG",
    "EXPERIMENTAL_PLATFORMS",
    "EXPERIMENTAL_SCOPES",
    "EXPERIMENTAL_SUBJECTS",
    "ExperimentSpec",
    "HardwareSpec",
    "ImplementationMatch",
    "ScaleSpec",
    "arxiv_experiment_query",
    "build_auto_report",
    "detect_hardware",
    "discover_arxiv",
    "expand_curated_manifest",
    "extract_implementations",
    "fetch_arxiv_experiments",
    "fetch_arxiv_html",
    "load_curated_reports",
    "main",
    "parse_bibitems",
    "promote_doi_targets",
    "sync_curated",
    "sync_db_candidates",
]


_build_auto_report = build_auto_report


def _arxiv_id(value: str) -> str:
    return strip_arxiv_version(re.sub(r"^arxiv/", "", value.strip()).removesuffix("/"))


def cmd_extract(args: argparse.Namespace) -> int:
    import sources as S

    for raw_id in args.ids:
        aid = _arxiv_id(raw_id)
        page = fetch_arxiv_html(aid, refresh=args.refresh, user_agent=S.USER_AGENT)
        if not page:
            print(f"arxiv/{aid}: no LaTeXML HTML available")
            continue
        hits = extract_implementations(page, source_arxiv_id=aid)
        print(f"arxiv/{aid}: {len(hits)} experimental implementation match(es)")
        for h in hits:
            target = h.target_id or (f"doi:{h.target_doi}" if h.target_doi else f"title:{h.target_title[:70]}")
            print(f"  -> {target} [score={h.score} mentions={h.mentions} {h.hardware.platform}: {h.hardware.summary}]")
            print(f"     {h.quote}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Index experimental realizations of theoretical proposals.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sc = sub.add_parser("sync-curated", help="sync primary-source-verified entries from curated_experiments.json")
    sc.add_argument("--manifest", type=Path, default=None, help="override manifest JSON path")
    sc.add_argument("--no-index-missing", action="store_true", help="skip auto-indexing missing arXiv/DOI targets/sources")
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

    args = ap.parse_args(argv)
    if args.cmd == "sync-curated":
        sync_curated(manifest_path=args.manifest, index_missing=not args.no_index_missing, dry_run=bool(args.dry_run))
        return 0
    if args.cmd == "extract":
        return cmd_extract(args)
    if args.cmd == "discover-arxiv":
        return discover_arxiv(
            since=args.since,
            until=args.until,
            days=args.days,
            max_results=args.max_results,
            workers=args.workers,
            index_targets=args.index_targets,
            index_limit=args.index_limit,
            min_score=args.min_score,
            refresh=args.refresh,
            dry_run=args.dry_run,
        )
    return sync_db_candidates(
        ids=args.ids,
        since=args.since,
        days=args.days,
        limit=args.limit,
        workers=args.workers,
        index_targets=args.index_targets,
        index_limit=args.index_limit,
        min_score=args.min_score,
        refresh=args.refresh,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
