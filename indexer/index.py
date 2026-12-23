#!/usr/bin/env python3
"""Delphi.science harvester, classifier, and static build CLI.

Entries are stored in Postgres (open_index.entries, via store.py) keyed by <source>/<key>.
APP papers are read from the published APP registry index at build time.

Core pipeline modules live in `delphi.index`:
  - `delphi.index.common`      — shared paths, constants, stances, and entry persistence helpers
  - `delphi.index.deepseek`    — bounded DeepSeek client, run budget, and JSON validators
  - `delphi.index.discuss`     — linked-response management, stances, and reception summaries
  - `delphi.index.consolidate` — problem deduplication, cross-linking, and repo/paper consolidation
  - `delphi.index.build`       — record projection (`to_item`), `items()`, and static `dist/index.json` build

    python3 indexer/index.py add <url or id> --dry-run  # inspect only; submit through authenticated API
    python3 indexer/index.py harvest [--source NAME] [--limit N] [--all-windows] [--max-minutes M] [--dry-run]
    python3 indexer/index.py label [--all] [--labeler deepseek|none|canned:<file.json>]
    python3 indexer/index.py refresh [--older-than DAYS] [--limit N] [--arxiv-limit N] [--dry-run]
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
import os
import sys
import time
from typing import Any, Iterable

import delphi.core as CC
import delphi.index.deepseek as deepseek
import delphi.sources as S
from delphi.sources.discussion import RESPONSE_TYPES
import delphi.db.store as store
import delphi.core.taxonomy as TX

from delphi.core.constants import HERE
from delphi.index.build import (
    app_repos,
    build,
    listed_as,
)
from delphi.index.common import (
    BATCH,
    MAX_ADDS_PER_DAY,
    STANCES,
    _drop_empty,
    load,
    pick,
    rid,
    saved,
)
from delphi.index.deepseek import (
    LABELER_ERRORS,
    MODEL,
    GenerationBudget,
    _arg_type,
    ask,
    canned_replies,
    generation_settings,
    parse_usd,
    validate_labeler,
)
from delphi.index.discuss import (
    audit_media_whitelist,
    discuss,
    propose_stances,
    reception,
    recheck,
    recheck_all,
)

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


LISTING_LAG = 4  # days within which arXiv lists a submission, weekends and holidays included
ROTATION = 7


def windows(job: dict[str, Any], today: dt.date, every: bool = False) -> list[dict[str, Any]]:
    """A job with `since` and `window_days` as one job per range of submission dates, newest first; any other job as it is.
    A range that can still gain papers is read on every run. An older one only gains papers cross-listed into the
    category later, so it is read once in ROTATION days (on every run with `every`). A job with `every_days` is read
    once in that many days."""
    if "since" not in job:
        return [job] if every or today.toordinal() % job.get("every_days", 1) == 0 else []
    since, days = dt.date.fromisoformat(job["since"]), job["window_days"]
    out = []
    for n in range((today - since).days // days + 1):
        start, end = since + dt.timedelta(days=n * days), since + dt.timedelta(days=(n + 1) * days - 1)
        if every or end >= today - dt.timedelta(days=LISTING_LAG) or n % ROTATION == today.toordinal() % ROTATION:
            if job["source"] == "iacr":
                q = f"from={start.isoformat()} until={end.isoformat()} since={since.isoformat()}"
            else:
                q = f"{job['query']} AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
            out.append({**job, "name": f"{job['name']}-{start}", "window": start.isoformat(), "query": q})
    return out[::-1]


def _warn(message: str) -> None:
    """A line on stderr, and in GitHub Actions a warning on the run's page: a source left unread does not fail the job."""
    print(f"{'::warning::' if os.environ.get('GITHUB_ACTIONS') else ''}{message}", file=sys.stderr)


def harvest(only: str | None, limit: int | None, dry_run: bool, query: str | None = None, every_window: bool = False,
            max_minutes: float | None = None) -> int:
    """Adds each source's records that are not yet indexed. After max_minutes it keeps what it has read and stops."""
    config = json.loads((HERE / "harvest.json").read_text())
    jobs = [job for job in config["jobs"] if (not only or job["source"] == only) and job.get("enabled", True)]
    if query is not None and not jobs and only:
        if only not in S.BY_NAME:
            raise SystemExit(f"unknown source {only!r}")
        jobs = [{"name": f"{only}-query", "source": only}]
    if query is not None and len(jobs) != 1:
        raise SystemExit("--query requires one source with at most one enabled harvest job")
    if query is None:
        # A source asked for by name is read whether or not its every_days has come round.
        jobs = [w for job in jobs for w in windows(job, dt.date.fromisoformat(S.today()), every_window or bool(only and "since" not in job))]
        jobs.sort(key=lambda j: j.get("window", "9999"), reverse=True)  # the long arXiv reads last, newest dates first
    deadline = time.monotonic() + 60 * max_minutes if max_minutes else float("inf")
    unanswered: set[str] = set()
    known = store.ids()
    repos = app_repos()
    total = 0
    prev_deadline = S.DEADLINE
    S.DEADLINE = deadline if max_minutes else None
    try:
        # Curated seed URLs (zero HTTP cost once already in `known`).
        seeds = config.get("seeds") or []
        if seeds and not only and query is None:
            seed_new: list[tuple[str, dict[str, Any]]] = []
            for url in seeds:
                if time.monotonic() > deadline:
                    _warn("seeds: stopped: out of time")
                    break
                try:
                    src, key = S.detect(url)
                except ValueError as e:
                    _warn(f"seeds: skipped {url}: {e}")
                    continue
                if f"{src.name}/{key}" in known:
                    continue
                try:
                    entry = src.fetch_url(url) if src.name == "web" else src.fetch(key)
                except S.HarvestDeadline:
                    _warn("seeds: stopped: out of time")
                    break
                except (S.SourceError, S.NotFound) as e:
                    _warn(f"seeds: skipped {url}: {e}")
                    continue
                if listed_as(entry, known, repos):
                    continue
                known.add(rid(entry))
                entry.update(added=S.today(), added_by="harvest:seeds", refreshed=S.today())
                seed_new.append((rid(entry), _drop_empty(entry)))
                if dry_run:
                    print(f"  + {rid(entry)}  {entry['title'][:80]}")
            if seed_new:
                n_seed = len(seed_new) if dry_run else store.add_all(seed_new)
                print(f"seeds: {n_seed} new")
                total += n_seed
        for job in jobs:
            name, src = job["name"], S.BY_NAME[job["source"]]
            if (late := time.monotonic() > deadline) or ("window" in job and job["source"] in unanswered):
                _warn(f"{name}: not read, {'out of time' if late else job['source'] + ' is not answering'}")
                continue
            began = time.monotonic()
            src.stored = known  # for a source that pays one request per record
            new: list[tuple[str, dict[str, Any]]] = []
            n_seen = 0
            try:
                n = limit or job.get("limit", 50)
                for entry in itertools.islice(src.harvest(query if query is not None else job.get("query"), n), n):
                    if time.monotonic() > deadline:
                        _warn(f"{name}: stopped: out of time")
                        break
                    n_seen += 1
                    if listed_as(entry, known, repos):
                        continue
                    known.add(rid(entry))
                    entry.update(added=S.today(), added_by=f"harvest:{name}", refreshed=S.today())
                    new.append((rid(entry), _drop_empty(entry)))
                    if dry_run:
                        print(f"  + {rid(entry)}  {entry['title'][:80]}")
            except S.HarvestDeadline:
                _warn(f"{name}: stopped: out of time")
            except (S.SourceError, S.NotFound) as e:
                _warn(f"{name}: stopped: {e}")
                if not n_seen:
                    unanswered.add(job["source"])
            n_new = len(new) if dry_run else store.add_all(new)  # keeps what was read before a failure
            print(f"{name}: {n_seen} seen, {n_new} new, {time.monotonic() - began:.0f} s")
            total += n_new
    finally:
        S.DEADLINE = prev_deadline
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
        # Bulk-harvested arXiv and IACR ePrint papers are shown as research without a label.
        todo = load(
            "NOT entry ? 'review' AND NOT entry ? 'problem' "
            "AND coalesce(entry->>'added_by', '') NOT LIKE 'harvest:arxiv-%%' "
            "AND coalesce(entry->>'added_by', '') NOT LIKE 'harvest:iacr-%%'",
            limit=limit,
        )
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
    # A new edition of an OpenAI manuscript has a new folder, so a new URL. Within one edition the text differs only
    # where a person described the claim or CONTENTS.md lost a formula's markup.
    if existing.get("source") == "openai-math" and all(existing.get(k) == fresh.get(k) for k in ("url", "withdrawn")):
        keep_fields.extend(["title", "summary"])
    return keep_fields


ARXIV_BATCH = 100


def refresh(older_than: int, limit: int, dry_run: bool, arxiv_limit: int = 0, source: str | None = None) -> int:
    """Rereads the `limit` stalest entries, and `arxiv_limit` more from arXiv, which answers ARXIV_BATCH ids per request."""
    cutoff = (dt.date.today() - dt.timedelta(days=older_than)).isoformat()
    # Stalest first, so an entry whose source keeps failing does not hold back the rest.
    old, order = "coalesce(entry->>'refreshed', '') <= %s", f"coalesce(entry->>'refreshed', ''), {store.ID_ORDER}"
    if source:
        stale = load(f"{old} AND source = %s", [cutoff, source], limit, order)
    elif arxiv_limit:
        stale = load(f"{old} AND source <> 'arxiv'", [cutoff], limit, order) + load(f"{old} AND source = 'arxiv'", [cutoff], arxiv_limit, order)
    else:
        stale = load(old, [cutoff], limit, order)
    changed = gone = 0
    keys = [e["key"] for _, e in stale if e["source"] == "arxiv"]
    arxiv: dict[str, dict[str, Any]] = {}
    for i in range(0, len(keys), ARXIV_BATCH):
        try:
            found = S.BY_NAME["arxiv"].fetch_many(keys[i:i + ARXIV_BATCH], batch=ARXIV_BATCH, cache=False)
            if not found and len(keys[i:i + ARXIV_BATCH]) > 1:  # it never removes papers, so this says nothing about them
                raise S.SourceError("arXiv returned an empty page")
            arxiv.update(found)
        except S.SourceError as err:  # arXiv is refusing requests: keep what it answered, leave the rest for the next run
            print(f"skipped  {len(keys) - i} arXiv entries: {err}", file=sys.stderr)
            unread = set(keys[i:])
            stale = [(ref, e) for ref, e in stale if e["source"] != "arxiv" or e["key"] not in unread]
            break
    for ref, e in stale:
        src = S.BY_NAME[e["source"]]
        try:
            fresh = (arxiv.get(e["key"]) if e["source"] == "arxiv" else None) or src.refetch(e)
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
    S.TOKEN = CC.github_token()
    try:
        if args.cmd == "add":
            return add(args.url, args.by, args.dry_run)
        if args.cmd == "harvest":
            return harvest(args.source, args.limit, args.dry_run, args.query, args.all_windows, args.max_minutes)
        if args.cmd == "label":
            return label(args.all, args.labeler, args.limit, args.missing_subject)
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
            print(f"DeepSeek run budget: ${deepseek.GENERATION_BUDGET.used} of ${deepseek.GENERATION_BUDGET.limit} "
                  f"used/reserved across {len(deepseek.GENERATION_BUDGET.calls)} requests (unknown usage retains reservation)", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
