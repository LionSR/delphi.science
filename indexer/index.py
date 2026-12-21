#!/usr/bin/env python3
"""Delphi.science harvester, classifier, and static build CLI.

Entries are stored in Postgres (open_index.entries, via store.py) keyed by <source>/<key>.
APP papers are read from the published APP registry index at build time.

Core pipeline modules live in `indexer/index_pipeline/`:
  - `index_pipeline.common`      — shared paths, constants, stances, and entry persistence helpers
  - `index_pipeline.deepseek`    — bounded DeepSeek client, run budget, and JSON validators
  - `index_pipeline.discuss`     — linked-response management, stances, and reception summaries
  - `index_pipeline.consolidate` — problem deduplication, cross-linking, and repo/paper consolidation
  - `index_pipeline.build`       — record projection (`to_item`), `items()`, and static `dist/index.json` build

    python3 indexer/index.py add <url or id> --dry-run  # inspect only; submit through authenticated API
    python3 indexer/index.py harvest [--source NAME] [--limit N] [--dry-run]
    python3 indexer/index.py label [--all] [--labeler deepseek|none|canned:<file.json>]
    python3 indexer/index.py refresh [--older-than DAYS] [--limit N] [--dry-run]
    python3 indexer/index.py discuss <record id> <url>... [--stance STANCE] [--drop] [--dry-run]
    python3 indexer/index.py discuss --recheck [<record id>...] [--dry-run]
    python3 indexer/index.py discuss --propose-stances [<record id>...] [--labeler deepseek|canned:<file.json>]
    python3 indexer/index.py reception [<record id>] [--draft [--labeler ...] | --text TEXT] [--reviewed-by LOGIN] [--links URL...]
    python3 indexer/index.py build
"""

from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import subprocess  # noqa: F401 — kept for test monkeypatching via index.subprocess.run
import sys
import urllib.request  # noqa: F401 — kept for test monkeypatching via index.urllib.request.urlopen
from typing import Any, Iterable

import index_pipeline.deepseek as _deepseek
import schema  # noqa: F401
import sources as S
import store
import taxonomy as TX
from store import Conflict, Ref  # noqa: F401

from index_pipeline.build import (
    PASSTHROUGH,
    PREFIXES,
    X_FIELDS,
    app_entry,
    app_repos,
    build,
    build_listing,
    dumps,
    items,
    listed_as,
    load_entries,
    repo_key,
    served_link,
    to_item,
)
from index_pipeline.common import (
    APP_INDEX,
    BATCH,
    CATEGORIES,
    DIST,
    DISPUTING,
    HERE,
    MAX_ADDS_PER_DAY,
    RECEPTION_CHARS,
    ROOT,
    SITE,
    STANCE_FILE,
    STANCES,
    UPVOTING,
    _drop_empty,
    load,
    pick,
    read_entry,
    rid,
    save,
    saved,
)
from index_pipeline.consolidate import (
    PAPER_CONSOLIDATION_PRIORITY,
    PROBLEM_LINKS,
    REVIEWED_DUPLICATES,
    REVIEWED_RELATED,
    _CONSOLIDATE_SKIP_MONOREPOS,
    _DISCLOSURE_RANK,
    _GH_REPO_RE,
    _OWNER_REPO_TITLE_RE,
    _effective_disclosure,
    _gh_repo_slug,
    _item_author_tokens,
    _merge_ai_disclosure_and_ack,
    _norm_repo_title,
    consolidate_papers,
    consolidate_repos,
    crosslink,
    merge_palomar_into_github,
    merge_paper_duplicates,
    one_per_problem,
    plan_paper_consolidation,
    plan_repo_consolidation,
    statement_identity,
)
from index_pipeline.deepseek import (
    DEEPSEEK,
    DISABLED,
    GENERATION_BUDGET,
    INPUT_USD_PER_MILLION,
    LABELER_ERRORS,
    MAX_OUTPUT_TOKENS,
    MAX_REQUEST_BYTES,
    MODEL,
    OUTPUT_USD_PER_MILLION,
    GenerationBudget,
    _arg_type,
    _check_label,
    _check_reception,
    _check_stance,
    _text,
    ask,
    canned_replies,
    chat,
    deepseek_key,
    generation_settings,
    parse_usd,
    validate_labeler,
)
from index_pipeline.discuss import (
    DESCRIBED,
    DISCUSSED,
    KEPT,
    LOGIN,
    basis,
    discuss,
    disputed,
    draft_reception,
    list_receptions,
    propose_stances,
    published_reception,
    reception,
    reception_state,
    recheck,
    recheck_all,
    reread,
    unlabelled,
    upvoting,
    with_stance,
)


def github_token() -> str | None:
    """GITHUB_TOKEN, GH_TOKEN, or `gh auth token`, for GitHub's API rate limit."""
    import citation_common as CC
    return CC.github_token()


# ---- add ----


def check(entry: dict[str, Any]) -> list[str]:
    problems = []
    known = {rid(entry)} if store.get(rid(entry)) else set()
    if listed := listed_as(entry, known, app_repos()):
        problems.append(f"already listed: {listed}")
    if not entry.get("title"):
        problems.append("the record has no title")
    return problems


def add(url: str, by: str, dry_run: bool) -> int:
    """Inspects a record. Writes go through the site's API, which runs the quality gate."""
    if not dry_run:
        print("not stored: direct CLI submission is closed; use authenticated POST /api/v1/submit for the DeepSeek quality gate, or --dry-run to inspect metadata")
        return 2
    try:
        source, key = S.detect(url)
        print(f"{url} → {source.name}:{key}")
        entry = source.fetch_url(url.strip())
    except S.NotFound as e:
        print(f"rejected: the record was not found or is not public ({e})")
        return 2
    except (ValueError, S.SourceError) as e:
        print(f"rejected: {e}")
        return 2
    problems = check(entry)
    if by and not by.startswith("harvest:") and store.added_today(by, S.today()) >= MAX_ADDS_PER_DAY:
        problems.append(f"@{by} has added {MAX_ADDS_PER_DAY} links today; try again tomorrow")
    if problems:
        print("rejected: " + "; ".join(problems))
        return 2
    entry.update(added=S.today(), added_by=by, refreshed=S.today())
    print(json.dumps(_drop_empty(entry), indent=2, ensure_ascii=False))
    return 0


# ---- harvest ----


def harvest(only: str | None, limit: int | None, dry_run: bool, query: str | None = None) -> int:
    config = json.loads((HERE / "harvest.json").read_text())
    jobs = [job for job in config["jobs"] if (not only or job["source"] == only) and job.get("enabled", True)]
    if query is not None and not jobs and only:
        if only not in S.BY_NAME:
            raise SystemExit(f"unknown source {only!r}")
        jobs = [{"name": f"{only}-query", "source": only}]
    if query is not None and len(jobs) != 1:
        raise SystemExit("--query requires one source with at most one enabled harvest job")
    known = store.ids()
    repos = app_repos()
    total = 0
    for job in jobs:
        name, src = job["name"], S.BY_NAME[job["source"]]
        src.stored = known  # for a source that pays one request per record
        new: list[tuple[str, dict[str, Any]]] = []
        n_seen = 0
        try:
            n = limit or job.get("limit", 50)
            for entry in itertools.islice(src.harvest(query if query is not None else job.get("query"), n), n):
                n_seen += 1
                if listed_as(entry, known, repos):
                    continue
                known.add(rid(entry))
                entry.update(added=S.today(), added_by=f"harvest:{name}", refreshed=S.today())
                new.append((rid(entry), _drop_empty(entry)))
                if dry_run:
                    print(f"  + {rid(entry)}  {entry['title'][:80]}")
        except (S.SourceError, S.NotFound) as e:
            print(f"{name}: stopped: {e}", file=sys.stderr)
        n_new = len(new) if dry_run else store.add_all(new)  # keeps what was read before a failure
        print(f"{name}: {n_seen} seen, {n_new} new")
        total += n_new
    print(f"{'would add' if dry_run else 'added'} {total} entries")
    return 0


# ---- label ----


def label(relabel_all: bool, labeler: str, limit: int | None = None, missing_subject: bool = False) -> int:
    canned: dict[str, Any] | None = canned_replies(labeler, allow_none=True)
    if missing_subject:
        todo = [(p, e) for p, e in load() if not TX.subject_of(e.get("domain"), e.get("review", {}).get("subject"))][:limit]
    elif relabel_all:
        todo = load(limit=limit)
    else:
        # Bulk-harvested arXiv papers are shown as research without a label.
        todo = load("NOT entry ? 'review' AND NOT entry ? 'problem' AND coalesce(entry->>'added_by', '') NOT LIKE 'harvest:arxiv-%%'", limit=limit)
    done, failed = 0, False
    for i in range(0, len(todo), BATCH):
        chunk = todo[i : i + BATCH]
        try:
            if labeler == "none":
                replies: dict[str, Any] = {}
            elif canned is not None:
                replies = canned
            else:
                data = [{"key": e["key"], "source": e["source"], "title": e["title"], "authors": e.get("authors", [])[:6],
                         "summary": e.get("summary", ""), "tags": e.get("tags", [])[:8]} for _, e in chunk]
                replies = {r["key"]: r for r in ask("label.md", "ENTRIES", data)}
        except LABELER_ERRORS as err:
            print(f"batch {i // BATCH + 1}: {err}", file=sys.stderr)
            failed = True
            continue
        for ref, e in chunk:
            if not (r := replies.get(e["key"])):
                continue
            e["review"] = _drop_empty({
                "category": r["category"],
                "subject": str(r.get("subject", ""))[:24],
                "tags": [str(t) for t in r.get("tags", [])][:6],
                "reason": str(r.get("reason", ""))[:200],
                "by": "canned" if canned is not None else MODEL,
                "at": S.today(),
            })
            if saved(ref, e):
                done += 1
            else:
                failed = True
        print(f"labelled {done}/{len(todo)}")
    return 2 if failed else 0


# ---- refresh ----


def _refresh_keep_fields(existing: dict[str, Any], fresh: dict[str, Any]) -> list[str]:
    """Fields preserved when refreshing an existing entry so curated titles and multi-author credits are not clobbered."""
    keep_fields = ["added", "added_by", "review"]
    if existing.get("source") == "github":
        if existing.get("title") and fresh.get("title") and existing["title"].lower() != fresh["title"].lower():
            keep_fields.extend(["title", "authors"])
        elif not fresh.get("citation_cff"):
            old_authors = [str(a).strip() for a in (existing.get("authors") or []) if str(a).strip()]
            new_authors = [str(a).strip() for a in (fresh.get("authors") or []) if str(a).strip()]
            # Preserve richer curated/co-authored credits over GitHub's single-owner fallback.
            if old_authors and (
                len(old_authors) > len(new_authors)
                or (len(new_authors) == 1 and " " not in new_authors[0] and any(" " in a for a in old_authors))
            ):
                keep_fields.append("authors")
    return keep_fields


def refresh(older_than: int, limit: int, dry_run: bool) -> int:
    cutoff = (dt.date.today() - dt.timedelta(days=older_than)).isoformat()
    # Stalest first, so an entry whose source keeps failing does not hold back the rest.
    stale = load("coalesce(entry->>'refreshed', '') <= %s", [cutoff], limit, f"coalesce(entry->>'refreshed', ''), {store.ID_ORDER}")
    changed = gone = 0
    for ref, e in stale:
        src = S.BY_NAME[e["source"]]
        try:
            fresh = src.refetch(e)
        except S.NotFound:
            gone += 1
            print(f"gone     {rid(e)}")
            if not dry_run:
                saved(ref, {**e, "gone": True, "refreshed": S.today()})
            continue
        except S.SourceError as err:
            print(f"skipped  {rid(e)}: {err}", file=sys.stderr)
            continue
        keep = pick(e, _refresh_keep_fields(e, fresh))
        updated = {**e, **_drop_empty(fresh), **keep, "refreshed": S.today()}
        updated.pop("gone", None)
        if e.get("discussion"):
            updated["discussion"] = recheck(e["discussion"])
        if any(updated.get(k) != e.get(k) for k in ("title", "summary")):
            updated.pop("review", None)  # the text changed: label it again
            changed += 1
            print(f"changed  {rid(e)}  {updated['title'][:70]}")
        if not dry_run:
            saved(ref, updated)
    print(f"checked {len(stale)}: {changed} changed, {gone} gone")
    return 0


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
    h.add_argument("--dry-run", action="store_true")

    lb = sub.add_parser("label")
    lb.add_argument("--all", action="store_true")
    lb.add_argument("--labeler", default="deepseek", type=_arg_type(validate_labeler, True))
    lb.add_argument("--limit", type=int)
    lb.add_argument("--missing-subject", action="store_true")

    r = sub.add_parser("refresh")
    r.add_argument("--older-than", type=int, default=7)
    r.add_argument("--limit", type=int, default=200)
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
    global GENERATION_BUDGET
    ap = parser()
    args = ap.parse_args(list(argv) if argv is not None else None)
    uses_generation = args.cmd == "label" or (args.cmd == "discuss" and args.propose_stances) or (args.cmd == "reception" and args.draft)
    if uses_generation:
        try:
            enabled, limit = generation_settings()
        except ValueError as err:
            print(err, file=sys.stderr)
            return 2
        GENERATION_BUDGET = GenerationBudget(enabled or args.allow_paid_deepseek,
                                             limit if args.max_cost_usd is None else args.max_cost_usd)
        _deepseek.GENERATION_BUDGET = GENERATION_BUDGET
    S.TOKEN = github_token()
    try:
        if args.cmd == "add":
            return add(args.url, args.by, args.dry_run)
        if args.cmd == "harvest":
            return harvest(args.source, args.limit, args.dry_run, args.query)
        if args.cmd == "label":
            return label(args.all, args.labeler, args.limit, args.missing_subject)
        if args.cmd == "refresh":
            return refresh(args.older_than, args.limit, args.dry_run)
        if args.cmd == "discuss":
            named = [x for x in [args.record, *args.urls] if x]
            if args.recheck:
                return recheck_all(named, args.dry_run)
            if args.propose_stances:
                return propose_stances(named, args.labeler)
            if not args.record:
                ap.error("discuss needs a record id, or --recheck or --propose-stances")
            return discuss(args.record, args.urls, args.drop, args.dry_run, args.stance,
                           {"title": args.title, "author": args.author, "date": args.date})
        if args.cmd == "reception":
            return reception(args.record, args.draft, args.text, args.reviewed_by, args.links, args.labeler, args.dry_run)
        return build()
    finally:
        if uses_generation and GENERATION_BUDGET.calls:
            print(f"DeepSeek run budget: ${GENERATION_BUDGET.used} of ${GENERATION_BUDGET.limit} "
                  f"used/reserved across {len(GENERATION_BUDGET.calls)} requests (unknown usage retains reservation)", file=sys.stderr)


if __name__ == "__main__":
    sys.modules.setdefault("index", sys.modules[__name__])
    sys.exit(main())
