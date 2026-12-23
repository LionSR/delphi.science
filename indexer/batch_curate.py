#!/usr/bin/env python3
"""Apply schema-validated JSON curation batches to Supabase Postgres (`records` and `entries`).

Dry-run by default; pass `--apply` to commit changes.

Examples:
    python3 indexer/batch_curate.py subjects path/to/subjects.json
    python3 indexer/batch_curate.py stances path/to/stances.json --apply
    python3 indexer/batch_curate.py receptions path/to/receptions.json --apply
    python3 indexer/batch_curate.py problem-status path/to/status.json --apply
    python3 indexer/batch_curate.py problem-prizes path/to/prizes.json --apply
    python3 indexer/batch_curate.py tags path/to/tags.json --apply
    python3 indexer/batch_curate.py summaries path/to/summaries.json --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import delphi.db.store as store
from delphi.batch.curate import (
    apply_problem_prizes,
    apply_problem_statuses,
    apply_reception_drafts,
    apply_stances,
    apply_subjects,
    apply_summaries,
    apply_tags,
)

HANDLERS = {
    "subjects": apply_subjects,
    "stances": apply_stances,
    "receptions": apply_reception_drafts,
    "problem-status": apply_problem_statuses,
    "problem-prizes": apply_problem_prizes,
    "tags": apply_tags,
    "summaries": apply_summaries,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply validated batch curation JSON to Delphi.science Postgres.")
    parser.add_argument("kind", choices=sorted(HANDLERS.keys()), help="Curation batch type.")
    parser.add_argument("input", type=Path, help="Path to JSON payload produced by an LLM/editorial batch.")
    parser.add_argument("--apply", action="store_true", help="Commit updates (default is dry-run).")
    args = parser.parse_args(argv)

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    conn = store.conn()
    stats = HANDLERS[args.kind](conn, payload, dry_run=not args.apply)
    if args.apply:
        conn.commit()
    print(json.dumps({"kind": args.kind, "dry_run": not args.apply, **stats}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
