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

import delphi.core as CC
import delphi.db.store as store
from delphi.code_languages import (
    export_helium_candidates,
    import_helium_results,
    sync_code_languages_rules,
    sync_github_languages,
)


def cmd_sync_github(args: argparse.Namespace) -> int:
    token = CC.github_token()
    if not token:
        print("Error: GITHUB_TOKEN / GH_TOKEN / gh auth required for GraphQL language sync.", file=sys.stderr)
        return 1
    res = sync_github_languages(store.conn(), token, dry_run=args.dry_run, limit=args.limit)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}sync-github: {json.dumps(res)}", flush=True)
    return 0


def cmd_sync_rules(args: argparse.Namespace) -> int:
    res = sync_code_languages_rules(store.conn(), dry_run=args.dry_run)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}sync-rules: {json.dumps(res)}", flush=True)
    return 0


def cmd_export_helium(args: argparse.Namespace) -> int:
    rows = export_helium_candidates(
        store.conn(),
        limit=args.limit,
        only_unclassified=not args.all,
    )
    out = Path(args.out) if args.out else None
    lines = [json.dumps(r, ensure_ascii=False) for r in rows]
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        print(f"Exported {len(rows):,} Helium candidates to {out}", flush=True)
    else:
        for line in lines:
            print(line)
    return 0


def cmd_import_helium(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if not path.exists():
        print(f"Error: file not found: {path}", file=sys.stderr)
        return 1
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    res = import_helium_results(store.conn(), items, dry_run=args.dry_run)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}import-helium: {json.dumps(res)}", flush=True)
    return 0


def cmd_stats(_args: argparse.Namespace) -> int:
    c = store.conn()
    by_prov = c.execute(
        """
        SELECT coalesce(record->>'languages_by', ''), count(*)
        FROM open_index.records
        WHERE NOT gone AND (record ? 'languages' OR record ? 'code_tools' OR record ? 'languages_by')
        GROUP BY 1 ORDER BY 2 DESC
        """
    ).fetchall()
    top_langs = c.execute(
        """
        SELECT l, count(*)
        FROM open_index.records, unnest(languages) AS l
        WHERE NOT gone AND cardinality(languages) > 0
        GROUP BY 1 ORDER BY 2 DESC LIMIT 20
        """
    ).fetchall()
    top_tools = c.execute(
        """
        SELECT t, count(*)
        FROM open_index.records, unnest(code_tools) AS t
        WHERE NOT gone AND cardinality(code_tools) > 0
        GROUP BY 1 ORDER BY 2 DESC LIMIT 20
        """
    ).fetchall()
    print("Provenance (languages_by):", by_prov)
    print("Top languages:", top_langs)
    print("Top frameworks/tools:", top_tools)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Sync programming languages, proof assistants, and scientific tools.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sg = sub.add_parser("sync-github", help="batch-sync GitHub Linguist languages & topics via GraphQL")
    sg.add_argument("--limit", type=int, default=0)
    sg.add_argument("--dry-run", action="store_true")
    sg.set_defaults(fn=cmd_sync_github)

    sr = sub.add_parser("sync-rules", help="deterministic extraction from AI declaration quotes & formalizations")
    sr.add_argument("--dry-run", action="store_true")
    sr.set_defaults(fn=cmd_sync_rules)

    eh = sub.add_parser("export-helium", help="export JSONL candidates for Helium classification")
    eh.add_argument("--out", default="", help="output JSONL path (defaults to stdout)")
    eh.add_argument("--limit", type=int, default=2000)
    eh.add_argument("--all", action="store_true", help="include rows already classified by helium")
    eh.set_defaults(fn=cmd_export_helium)

    ih = sub.add_parser("import-helium", help="validate and import Helium JSONL classifications")
    ih.add_argument("file", help="input JSONL path")
    ih.add_argument("--dry-run", action="store_true")
    ih.set_defaults(fn=cmd_import_helium)

    st = sub.add_parser("stats", help="show language and framework coverage")
    st.set_defaults(fn=cmd_stats)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
