#!/usr/bin/env python3
"""Canonical work identity grouping (open_index.works and open_index.work_records).

Builds deterministic connected components of live records that are different representations
of the same underlying research work (preprint + companion GitHub repository / Lean
formalization / lab announcement / cross-venue mirror / talk) while preserving multi-work
umbrella repositories and third-party formalizations as distinct works.

Core modules live in `delphi.works`:
  - `delphi.works.matching` — pure title, slug, and person-level author matching
  - `delphi.works.edges`    — live-record normalization, umbrella detection, and edge passes
  - `delphi.works.graph`    — component assembly (`build_work_groups`), curation helpers, and Postgres I/O

Usage:
    python3 indexer/works.py --dry-run
    python3 indexer/works.py --apply
    python3 indexer/works.py link <master_id> <member_id> --relation talk|version|code|formalization|announcement [--apply]
    python3 indexer/works.py unlink <member_id> [--apply]
    python3 indexer/works.py promote-merged [--apply]
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from typing import Iterable

import delphi.db.store as store
from delphi.works.graph import (
    VALID_WORK_RELATIONS,
    _group_normalized,
    _grouping_inputs,
    apply_work_groups,
    link_work_member,
    promote_cross_source_merged,
    unlink_work_member,
)


def _main_subcommand(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_link = sub.add_parser("link", help="link a co-existing record (talk, version, code, formalization, announcement) to a master entry")
    p_link.add_argument("master_id")
    p_link.add_argument("member_id")
    p_link.add_argument("--relation", choices=sorted(VALID_WORK_RELATIONS), default=None, help="relation role within the work")
    p_link.add_argument("--apply", action="store_true", help="persist changes to DB (default: dry-run)")

    p_unlink = sub.add_parser("unlink", help="remove a curated work link from a member record")
    p_unlink.add_argument("member_id")
    p_unlink.add_argument("--apply", action="store_true", help="persist changes to DB (default: dry-run)")

    p_promote = sub.add_parser("promote-merged", help="convert cross-source non-problem merged_into entries into co-existing work members")
    p_promote.add_argument("--apply", action="store_true", help="persist changes to DB (default: dry-run)")

    args = ap.parse_args(argv)
    conn = store.conn()
    dry_run = not args.apply

    if args.cmd == "link":
        res = link_work_member(conn, args.master_id, args.member_id, relation=args.relation, dry_run=dry_run)
        mode = "[dry-run] " if dry_run else ""
        print(f"{mode}Link {res['member_id']} [{res['relation']}] -> master {res['master_id']}")
        return 0

    if args.cmd == "unlink":
        res = unlink_work_member(conn, args.member_id, dry_run=dry_run)
        mode = "[dry-run] " if dry_run else ""
        print(f"{mode}Unlink {res['member_id']} (was {res['previous_work_id']} [{res['previous_relation']}])")
        return 0

    res = promote_cross_source_merged(conn, dry_run=dry_run)
    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}Cross-source merged_into promotion: {res['candidates']} candidates, {res['promoted']} promoted, {res['skipped']} skipped, {res['failed']} failed.")
    if dry_run:
        for rid, master_id, rel in res["pairs"][:40]:
            print(f"  {rid} [{rel}] -> {master_id}")
        if len(res["pairs"]) > 40:
            print(f"  ... and {len(res['pairs']) - 40} more")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    args_list = list(argv) if argv is not None else sys.argv[1:]
    if args_list and args_list[0] in {"link", "unlink", "promote-merged"}:
        return _main_subcommand(args_list)

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print all detected work groups without modifying DB")
    mode.add_argument("--apply", action="store_true", help="sync open_index.works and open_index.work_records in DB")
    ap.add_argument("--rule", help="filter dry-run output to groups containing a given rule")
    args = ap.parse_args(args_list)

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
