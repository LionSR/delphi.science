#!/usr/bin/env python3
"""Command line for the Delphi.science index."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Iterable

import delphi.core as CC
import delphi.index.deepseek as deepseek
from delphi.index.build import build
from delphi.index.common import STANCES
from delphi.index.deepseek import GenerationBudget, generation_settings, parse_usd, validate_labeler
from delphi.index.discuss import audit_media_whitelist, discuss, propose_stances, reception, recheck_all
from delphi.index.ingest import add, harvest, refresh
from delphi.index.labeling import label
from delphi.sources.discussion import RESPONSE_TYPES


def _arg_type(fn, message: str = ""):
    def check(value: str):
        try:
            return fn(value)
        except ValueError as err:
            raise argparse.ArgumentTypeError(message or str(err)) from None
    return check


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="inspect with --dry-run; writes use authenticated POST /api/v1/submit")
    a.add_argument("url")
    a.add_argument("--by", default="")
    a.add_argument("--dry-run", action="store_true")

    h = sub.add_parser("harvest")
    h.add_argument("--source")
    h.add_argument("--query", help="override the query for one selected source job")
    h.add_argument("--limit", type=int)
    h.add_argument("--all-windows", action="store_true", help="read every submission-date window of the arXiv jobs, not only today's share")
    h.add_argument("--max-minutes", type=float, help="stop reading after this long and keep what was read")
    h.add_argument("--dry-run", action="store_true")

    lb = sub.add_parser("label")
    lb.add_argument("--all", action="store_true")
    lb.add_argument("--labeler", default="deepseek", type=_arg_type(validate_labeler, True))
    lb.add_argument("--limit", type=int)
    lb.add_argument("--missing-subject", action="store_true")

    r = sub.add_parser("refresh")
    r.add_argument("--source", help="limit refresh to a single source adapter")
    r.add_argument("--older-than", type=int, default=7)
    r.add_argument("--limit", type=int, default=200)
    r.add_argument("--arxiv-limit", type=int, default=0, help="read this many arXiv entries as well, and none within --limit")
    r.add_argument("--dry-run", action="store_true")

    d = sub.add_parser("discuss")
    d.add_argument("record", nargs="?")
    d.add_argument("urls", nargs="*")
    d.add_argument("--drop", action="store_true")
    d.add_argument("--dry-run", action="store_true")
    d.add_argument("--recheck", action="store_true", help="read every link again (or the named records' links); deleted posts are removed")
    d.add_argument("--stance", choices=[*STANCES, "none"], help="what the links say about the record (see site/lib/records/stances.json); set on links already attached without reading them again")
    d.add_argument("--title", help="the link's title, for a page that does not give one (a PDF note on a home page)")
    d.add_argument("--author", help="who wrote it, for a page that does not say (a PDF)")
    d.add_argument("--date", type=lambda s: dt.date.fromisoformat(s).isoformat(), help="YYYY-MM-DD, for a page that does not say")
    d.add_argument("--type", choices=list(RESPONSE_TYPES), help="response format (talk, workshop, blog, paper, forum, post)")
    d.add_argument("--site", help="override site/venue name (e.g. IAS, KITP, Simons Institute)")
    d.add_argument("--allow-unlisted", action="store_true", help="allow a vetted one-off YouTube/podcast/conference URL not listed in indexer/media_whitelist.json")
    d.add_argument("--audit-media", action="store_true", help="audit stored media/talk/workshop links against indexer/media_whitelist.json; writes nothing")
    d.add_argument("--propose-stances", action="store_true", help="the labelling agent proposes stances for unlabelled links (or the named records'); prints them as commands, writes nothing")
    d.add_argument("--labeler", default="deepseek", type=_arg_type(validate_labeler), help="for --propose-stances: deepseek, or canned:<file.json>")

    rc = sub.add_parser("reception")
    rc.add_argument("record", nargs="?")
    rc.add_argument("--draft", action="store_true")
    rc.add_argument("--text")
    rc.add_argument("--reviewed-by", help="the GitHub login of the person who checked the text against its links; publishes it")
    rc.add_argument("--links", nargs="+", help="the links the text is based on (default: all of the record's links)")
    rc.add_argument("--labeler", default="deepseek", type=_arg_type(validate_labeler))
    rc.add_argument("--dry-run", action="store_true")

    for p in (lb, d, rc):
        p.add_argument("--allow-paid-deepseek", action="store_true", help="explicitly authorize DeepSeek generation for this run; requires a positive USD cap")
        p.add_argument("--max-cost-usd", type=_arg_type(parse_usd, "budget must be a finite nonnegative USD amount"),
                       help="total run cap; absent ORI_DEEPSEEK_MAX_RUN_USD defaults to 0 (disabled)")

    sub.add_parser("build")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    ap = parser()
    args = ap.parse_args(list(argv) if argv is not None else None)
    uses_generation = args.cmd == "label" or (args.cmd == "discuss" and args.propose_stances) or (args.cmd == "reception" and args.draft)
    if uses_generation:
        try:
            enabled, limit = generation_settings()
        except ValueError as err:
            print(err, file=sys.stderr)
            return 2
        deepseek.GENERATION_BUDGET = GenerationBudget(enabled or args.allow_paid_deepseek,
                                                      limit if args.max_cost_usd is None else args.max_cost_usd)
    CC.set_github_token(CC.github_token())
    try:
        if args.cmd == "add":
            return add(args.url, args.by, args.dry_run)
        if args.cmd == "harvest":
            return harvest(args.source, args.limit, args.dry_run, args.query, args.all_windows, args.max_minutes)
        if args.cmd == "label":
            try:
                return label(args.all, args.labeler, args.limit, args.missing_subject)
            except deepseek.Refused as err:
                print(f"::error::Labelling stopped: {err}")
                return 1
        if args.cmd == "refresh":
            return refresh(args.older_than, args.limit, args.dry_run, args.arxiv_limit, args.source)
        if args.cmd == "discuss":
            named = [x for x in [args.record, *args.urls] if x]
            if args.recheck:
                return recheck_all(named, args.dry_run)
            if args.audit_media:
                return audit_media_whitelist(named)
            if args.propose_stances:
                return propose_stances(named, args.labeler)
            if not args.record:
                ap.error("discuss needs a record id, or --recheck, --audit-media, or --propose-stances")
            return discuss(args.record, args.urls, args.drop, args.dry_run, args.stance,
                           {"title": args.title, "author": args.author, "date": args.date, "type": args.type, "site": args.site},
                           allow_unlisted=args.allow_unlisted)
        if args.cmd == "reception":
            return reception(args.record, args.draft, args.text, args.reviewed_by, args.links, args.labeler, args.dry_run)
        return build()
    finally:
        if uses_generation and deepseek.GENERATION_BUDGET.calls:
            print(f"DeepSeek run budget: {deepseek.GENERATION_BUDGET} (unknown usage retains reservation)", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
