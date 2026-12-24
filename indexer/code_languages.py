#!/usr/bin/env python3
"""CLI for programming language, proof assistant, and scientific framework/tool syncing and Helium backfill.

Usage:
    python3 indexer/code_languages.py sync-github [--limit N] [--dry-run]
    python3 indexer/code_languages.py sync-rules [--dry-run]
    python3 indexer/code_languages.py export-helium [--out /tmp/helium_code.jsonl] [--limit 2000] [--all]
    python3 indexer/code_languages.py import-helium <results.jsonl> [--dry-run]
    python3 indexer/code_languages.py stats
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

import delphi.core as CC
import delphi.db.store as store
from delphi.cli import run
from delphi.code_languages import (
    coverage,
    export_helium_candidates,
    import_helium_results,
    sync_code_languages_rules,
    sync_github_languages,
)


def _report(cmd: str, result: dict[str, Any], dry_run: bool) -> int:
    print(f"{'[dry-run] ' if dry_run else ''}{cmd}: {json.dumps(result)}", flush=True)
    return 0


def sync_github(*, limit: int, dry_run: bool) -> int:
    token = CC.github_token()
    if not token:
        print("Error: GITHUB_TOKEN / GH_TOKEN / gh auth required for GraphQL language sync.", file=sys.stderr)
        return 1
    return _report("sync-github", sync_github_languages(store.conn(), token, dry_run=dry_run, limit=limit), dry_run)


def sync_rules(*, dry_run: bool) -> int:
    return _report("sync-rules", sync_code_languages_rules(store.conn(), dry_run=dry_run), dry_run)


def export_helium(*, out: Path | None, limit: int, only_unclassified: bool) -> int:
    rows = export_helium_candidates(store.conn(), limit=limit, only_unclassified=only_unclassified)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    if out is None:
        sys.stdout.write(text)
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"Exported {len(rows):,} Helium candidates to {out}", flush=True)
    return 0


def import_helium(*, file: Path, dry_run: bool) -> int:
    if not file.exists():
        print(f"Error: file not found: {file}", file=sys.stderr)
        return 1
    items = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line.strip()]
    return _report("import-helium", import_helium_results(store.conn(), items, dry_run=dry_run), dry_run)


def stats() -> int:
    found = coverage(store.conn())
    print("Provenance (languages_by):", found["languages_by"])
    print("Top languages:", found["languages"])
    print("Top frameworks/tools:", found["code_tools"])
    return 0


COMMANDS = {
    "sync-github": sync_github,
    "sync-rules": sync_rules,
    "export-helium": export_helium,
    "import-helium": import_helium,
    "stats": stats,
}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Sync programming languages, proof assistants, and scientific tools.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sg = sub.add_parser("sync-github", help="batch-sync GitHub Linguist languages & topics via GraphQL")
    sg.add_argument("--limit", type=int, default=0)
    sg.add_argument("--dry-run", action="store_true")

    sr = sub.add_parser("sync-rules", help="deterministic extraction from AI declaration quotes & formalizations")
    sr.add_argument("--dry-run", action="store_true")

    eh = sub.add_parser("export-helium", help="export JSONL candidates for Helium classification")
    eh.add_argument("--out", type=Path, help="output JSONL path (defaults to stdout)")
    eh.add_argument("--limit", type=int, default=2000)
    eh.add_argument("--all", dest="only_unclassified", action="store_false", help="include rows already classified by helium")

    ih = sub.add_parser("import-helium", help="validate and import Helium JSONL classifications")
    ih.add_argument("file", type=Path, help="input JSONL path")
    ih.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="show language and framework coverage")
    return p


def main(argv: Iterable[str] | None = None) -> int:
    return run(parser(), COMMANDS, argv)


if __name__ == "__main__":
    raise SystemExit(main())
