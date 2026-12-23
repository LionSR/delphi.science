"""Reads records from their sources: inspect one, harvest new ones, and refresh stored ones."""

from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import sys
import time
from typing import Any

import delphi.db.store as store
import delphi.sources as S
import delphi.sources.base as SB
from delphi.core.constants import DATA
from delphi.index.build import app_repos, listed_as
from delphi.index.common import MAX_ADDS_PER_DAY, _drop_empty, load, pick, rid, saved
from delphi.index.discuss import recheck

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
    config = json.loads((DATA / "harvest.json").read_text())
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
    prev_deadline = SB.DEADLINE
    SB.DEADLINE = deadline if max_minutes else None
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
        SB.DEADLINE = prev_deadline
    print(f"{'would add' if dry_run else 'added'} {total} entries")
    return 0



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


