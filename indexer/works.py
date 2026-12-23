#!/usr/bin/env python3
"""Canonical work identity grouping (open_index.works and open_index.work_records).

Builds deterministic connected components of live records that are different representations
of the same underlying research work (preprint + companion GitHub repository / Lean
formalization / lab announcement / cross-venue mirror) while preserving multi-work umbrella
repositories and third-party formalizations as distinct works.

Core modules live in `delphi.works`:
  - `delphi.works.matching` — pure title, slug, and person-level author matching
  - `delphi.works.edges`    — live-record normalization, umbrella detection, and edge passes
  - `delphi.works.graph`    — component assembly (`build_work_groups`) and Postgres I/O

Usage:
    python3 indexer/works.py --dry-run
    python3 indexer/works.py --apply
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from typing import Iterable

import delphi.db.store as store
from delphi.works.graph import (
    _group_normalized,
    _grouping_inputs,
    apply_work_groups,
)


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print all detected work groups without modifying DB")
    mode.add_argument("--apply", action="store_true", help="sync open_index.works and open_index.work_records in DB")
    ap.add_argument("--rule", help="filter dry-run output to groups containing a given rule")
    args = ap.parse_args(list(argv) if argv is not None else None)

    conn = store.conn()
    # Read the titles, matching summaries and citation edges from the same import.
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        by_id, citations = _grouping_inputs(conn)
    groups, evidence = _group_normalized(by_id, citations)

    if args.dry_run:
        shown = [g for g in groups if not args.rule or args.rule in g.rules]
        by_rule: dict[str, int] = defaultdict(int)
        for ev in evidence:
            by_rule[ev.rule] += 1
        print(f"Detected {len(groups)} canonical multi-representation works covering {sum(len(g.members) for g in groups)} records.")
        print("Edges by rule:", dict(sorted(by_rule.items())))
        for g in shown:
            parts = ", ".join(f"{rid} [{rel}]" for rid, rel in g.members)
            print(f"  WORK {g.work_id} ({'+'.join(g.rules)}): {parts}")
        return 0

    stats = apply_work_groups(conn, groups)
    print(f"Synced canonical works: {stats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
