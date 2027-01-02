#!/usr/bin/env python3
"""Audit, export, and apply schema-validated LLM/editorial curation batches on Postgres.

`run` does all of it with DeepSeek, within a spending cap; the daily workflow `deepseek.yml` calls it.

By hand, in 4 steps (see `docs/batch-curation.md`):
    1. python3 indexer/batch_curate.py audit
    2. python3 indexer/batch_curate.py export <kind> -o <input.json>
    3. Classify <input.json> -> <output.json> (parallel LLM / Helium / human review)
    4. python3 indexer/batch_curate.py apply <kind> <output.json> [--apply]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import delphi.core as CC
import delphi.db.store as store
import delphi.index.deepseek as deepseek
from delphi.batch import daily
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
from delphi.cli import run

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


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Audit, export, and apply validated batch curation on Delphi.science.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("audit", help="Print live Postgres curation gap totals.")

    p_exp = sub.add_parser("export", help="Export deduplicated curation candidates to JSON.")
    p_exp.add_argument("kind", choices=sorted(EXPORTERS.keys()), help="Dataset to export.")
    p_exp.add_argument("-o", "--out", type=Path, required=True, help="Output JSON file path.")

    p_app = sub.add_parser("apply", help="Validate and apply a curation JSON payload (dry-run by default).")
    p_app.add_argument("kind", choices=sorted(APPLIERS.keys()), help="Curation batch type.")
    p_app.add_argument("input", type=Path, help="Input JSON file produced by the classifier/reviewer.")
    p_app.add_argument("--auto", action="store_true", help="For `receptions`: publish directly as AI-generated summaries (no `reviewed_by`).")
    p_app.add_argument("--apply", action="store_true", help="Commit updates (default is dry-run).")

    p_run = sub.add_parser("run", help="Put every open question to DeepSeek and store the checked answers.")
    p_run.add_argument("--only", nargs="+", choices=[q.name for q in daily.questions()], default=[], help="Ask these questions only.")
    p_run.add_argument("--limit", type=int, help="At most this many items for each question.")
    p_run.add_argument("--allow-paid-deepseek", action="store_true", help="Authorize DeepSeek for this run; needs a positive cap.")
    p_run.add_argument("--max-cost-usd", help="Spending cap of the run (default: ORI_DEEPSEEK_MAX_RUN_USD).")

    p_set = sub.add_parser("settle", help="List the answers that wait for a person, or approve and dismiss some by name.")
    p_set.add_argument("--approve", nargs="+", default=[], metavar="NAME")
    p_set.add_argument("--dismiss", nargs="+", default=[], metavar="NAME")
    return p


def publish(text: str) -> None:
    """Prints a report, and adds it to the summary of a workflow run."""
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def audit() -> int:
    print(json.dumps(audit_gaps(store.conn()), indent=2, ensure_ascii=False))
    return 0


def export(*, kind: str, out: Path) -> int:
    data: Any = EXPORTERS[kind](store.conn())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    count = len(data["items"]) if isinstance(data, dict) and "items" in data else len(data)
    print(json.dumps({"cmd": "export", "kind": kind, "count": count, "out": str(out)}, ensure_ascii=False))
    return 0


def apply_batch(*, kind: str, input: Path, auto: bool, apply: bool) -> int:
    payload = json.loads(input.read_text(encoding="utf-8"))
    conn = store.conn()
    only_receptions = {"auto": auto} if kind == "receptions" else {}
    stats = APPLIERS[kind](conn, payload, dry_run=not apply, **only_receptions)
    if apply:
        conn.commit()
    print(json.dumps({"cmd": "apply", "kind": kind, "dry_run": not apply, **stats}, ensure_ascii=False))
    return 0


def run_daily(*, only: list[str], limit: int | None, allow_paid_deepseek: bool, max_cost_usd: str | None) -> int:
    enabled, cap = deepseek.generation_settings()
    if max_cost_usd is not None:
        cap = deepseek.parse_usd(max_cost_usd, "--max-cost-usd must be a finite nonnegative number")
    deepseek.GENERATION_BUDGET = deepseek.GenerationBudget(enabled or allow_paid_deepseek, cap)
    deepseek.GENERATION_BUDGET.require_enabled()
    CC.set_github_token(CC.github_token())  # evidence of citation proposals is read from GitHub
    results, failed = daily.run(only, limit=limit)
    publish(daily.report(results, daily.waiting(store.conn())))
    for r in results:
        if r.error:
            print(f"::error::DeepSeek review, {r.name}: {r.error}")
    return 1 if failed else 0


def settle(*, approve: list[str], dismiss: list[str]) -> int:
    unknown = daily.settle(approve, dismiss)
    publish(daily.report([], daily.waiting(store.conn())) if not unknown else f"Not waiting: {', '.join(unknown)}\n")
    return 1 if unknown else 0


COMMANDS = {
    "audit": audit,
    "export": export,
    "apply": apply_batch,
    "run": run_daily,
    "settle": settle,
}


def main(argv: list[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main())
