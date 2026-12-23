#!/usr/bin/env python3
"""Audit, export, and apply schema-validated LLM/editorial curation batches on Postgres.

Standard 4-step procedure (see `docs/batch-curation.md`):
    1. python3 indexer/batch_curate.py audit
    2. python3 indexer/batch_curate.py export <kind> -o <input.json>
    3. Classify <input.json> -> <output.json> (parallel LLM / Helium / human review)
    4. python3 indexer/batch_curate.py apply <kind> <output.json> [--apply]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import delphi.db.store as store
from delphi.batch.curate import (
    apply_ai_models,
    apply_ai_uses,
    apply_problem_prizes,
    apply_problem_statuses,
    apply_reception_drafts,
    apply_stances,
    apply_subjects,
    apply_summaries,
    apply_tags,
)
from delphi.batch.export import (
    CORE_TAG_SOURCES,
    PROBLEM_TAG_SOURCES,
    audit_gaps,
    export_missing_ai_models,
    export_missing_ai_uses,
    export_problem_prizes,
    export_problem_status,
    export_receptions,
    export_stances,
    export_subjects,
    export_summaries,
    export_tags,
)

EXPORTERS = {
    "subjects": export_subjects,
    "stances": export_stances,
    "receptions": export_receptions,
    "problem-status": export_problem_status,
    "problem-prizes": export_problem_prizes,
    "ai-models": export_missing_ai_models,
    "ai-uses": export_missing_ai_uses,
    "tags-core": lambda conn: export_tags(conn, sources=CORE_TAG_SOURCES),
    "tags-problems": lambda conn: export_tags(conn, sources=PROBLEM_TAG_SOURCES),
    "summaries": export_summaries,
}

APPLIERS = {
    "subjects": apply_subjects,
    "stances": apply_stances,
    "receptions": apply_reception_drafts,
    "problem-status": apply_problem_statuses,
    "problem-prizes": apply_problem_prizes,
    "ai-models": apply_ai_models,
    "ai-uses": apply_ai_uses,
    "tags": apply_tags,
    "summaries": apply_summaries,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Audit, export, and apply validated batch curation on Delphi.science.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("audit", help="Print live Postgres curation gap totals.")

    p_exp = sub.add_parser("export", help="Export deduplicated curation candidates to JSON.")
    p_exp.add_argument("kind", choices=sorted(EXPORTERS.keys()), help="Dataset to export.")
    p_exp.add_argument("-o", "--out", type=Path, required=True, help="Output JSON file path.")

    p_app = sub.add_parser("apply", help="Validate and apply a curation JSON payload (dry-run by default).")
    p_app.add_argument("kind", choices=sorted(APPLIERS.keys()), help="Curation batch type.")
    p_app.add_argument("input", type=Path, help="Input JSON file produced by the classifier/reviewer.")
    p_app.add_argument("--auto", action="store_true", help="For `receptions`: publish directly as AI-generated summaries (no `reviewed_by`).")
    p_app.add_argument("--apply", action="store_true", help="Commit updates (default is dry-run).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    conn = store.conn()

    if args.cmd == "audit":
        print(json.dumps(audit_gaps(conn), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "export":
        data: Any = EXPORTERS[args.kind](conn)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        count = len(data["items"]) if isinstance(data, dict) and "items" in data else len(data)
        print(json.dumps({"cmd": "export", "kind": args.kind, "count": count, "out": str(args.out)}, ensure_ascii=False))
        return 0

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    kwargs: dict[str, Any] = {"dry_run": not args.apply}
    if args.kind == "receptions":
        kwargs["auto"] = args.auto
    stats = APPLIERS[args.kind](conn, payload, **kwargs)
    if args.apply:
        conn.commit()
    print(json.dumps({"cmd": "apply", "kind": args.kind, "dry_run": not args.apply, **stats}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
