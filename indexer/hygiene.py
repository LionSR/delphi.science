#!/usr/bin/env python3
"""Graph-wide single-source-of-truth hygiene for citations, counts, and author identities.

Keeps Delphi's citation and author tables invariant across daily harvests:
  1. citations: normalize malformed https://openalex.org/W... keys, rewrite stale merged_into
     citing keys, backfill citing_id for newly indexed live records, and link unindexed
     external citations matching a live record by exact title + author.
  2. counts: detect and refresh any open_index.records row whose stored (citations_count,
     total_citations_count) drifts from open_index.work_citations.
  3. authors: resync record_authors rows affected by improved normalize_author_name/author_kind,
     compute high-precision canonical_id aliases (ORCID, software agents, middle-initial
     variants, East Asian order reversals), and prune orphaned open_index.authors rows.

Core modules live in `indexer/hygiene_passes/`:
  - `hygiene_passes.author_aliases` — pure author alias graph construction & canonical winner selection
  - `hygiene_passes.citations`      — citation-graph key/link hygiene & count drift refresh
  - `hygiene_passes.authors`        — DB-facing author resync, alias sync, and orphan pruning

Usage:
    python3 indexer/hygiene.py --dry-run
    python3 indexer/hygiene.py --apply
    python3 indexer/hygiene.py --apply --phase citations
    python3 indexer/hygiene.py --apply --phase counts,authors
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import store  # noqa: E402
from hygiene_passes.author_aliases import (  # noqa: E402
    AuthorAliasEdge,
    _NAME_PARTICLES,
    _TITLE_STOP,
    _UnionFind,
    _collect_author_alias_candidates,
    _extract_distinctive_title_tokens,
    _fold_ascii,
    _gh_owner_matches_name,
    _has_hyphenated_given,
    _index_author_profiles,
    _is_abbreviated_form,
    _merge_alias_components,
    _middles_compatible,
    _name_tokens,
    _select_canonical_winners,
    _strip_particles,
    build_author_aliases,
)
from hygiene_passes.authors import (  # noqa: E402
    AI_CITATIONS_SOURCES,
    _resync_dirty_record_authors,
    apply_author_aliases,
    fetch_author_alias_inputs,
    prune_orphan_authors,
    sync_author_hygiene,
)
from hygiene_passes.citations import (  # noqa: E402
    _backfill_live_citing_ids,
    _fix_openalex_url_keys,
    _follow_merged_into,
    _link_external_title_matches,
    _rewrite_citation_citing_key,
    _rewrite_merged_citing_keys,
    sync_citation_counts,
    sync_citation_hygiene,
)


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="audit and print proposed fixes without modifying DB")
    mode.add_argument("--apply", action="store_true", help="apply hygiene fixes in DB")
    ap.add_argument(
        "--phase",
        default="citations,counts,authors",
        help="comma-separated subset of phases to run: citations, counts, authors (default: all)",
    )
    args = ap.parse_args(list(argv) if argv is not None else None)
    phases = [p.strip() for p in args.phase.split(",") if p.strip()]
    valid = {"citations", "counts", "authors"}
    unknown = [p for p in phases if p not in valid]
    if unknown:
        raise SystemExit(f"unknown phase(s): {', '.join(unknown)}")

    conn = store.conn()
    summary: dict[str, Any] = {}
    if "citations" in phases:
        summary["citations"] = sync_citation_hygiene(conn, dry_run=args.dry_run)
    if "counts" in phases:
        summary["counts"] = sync_citation_counts(conn, dry_run=args.dry_run)
    if "authors" in phases:
        summary["authors"] = sync_author_hygiene(conn, dry_run=args.dry_run)

    prefix = "Dry-run" if args.dry_run else "Applied"
    print(f"{prefix} hygiene summary: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
