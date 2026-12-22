"""Reads records from their sources: inspect one, harvest new ones, and refresh stored ones."""

from __future__ import annotations

import datetime as dt
import itertools
import json
import sys
from typing import Any

import delphi.db.store as store
import delphi.sources as S
import delphi.sources.base as SB
from delphi.core.constants import DATA
from delphi.index.build import app_repos, listed_as
from delphi.index.common import MAX_ADDS_PER_DAY, _drop_empty, load, pick, rid, saved
from delphi.index.discuss import recheck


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
    except SB.NotFound as e:
        print(f"rejected: the record was not found or is not public ({e})")
        return 2
    except (ValueError, SB.SourceError) as e:
        print(f"rejected: {e}")
        return 2
    problems = check(entry)
    if by and not by.startswith("harvest:") and store.added_today(by, SB.today()) >= MAX_ADDS_PER_DAY:
        problems.append(f"@{by} has added {MAX_ADDS_PER_DAY} links today; try again tomorrow")
    if problems:
        print("rejected: " + "; ".join(problems))
        return 2
    entry.update(added=SB.today(), added_by=by, refreshed=SB.today())
    print(json.dumps(_drop_empty(entry), indent=2, ensure_ascii=False))
    return 0


def harvest(only: str | None, limit: int | None, dry_run: bool, query: str | None = None) -> int:
    config = json.loads((DATA / "harvest.json").read_text())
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
                entry.update(added=SB.today(), added_by=f"harvest:{name}", refreshed=SB.today())
                new.append((rid(entry), _drop_empty(entry)))
                if dry_run:
                    print(f"  + {rid(entry)}  {entry['title'][:80]}")
        except (SB.SourceError, SB.NotFound) as e:
            print(f"{name}: stopped: {e}", file=sys.stderr)
        n_new = len(new) if dry_run else store.add_all(new)  # keeps what was read before a failure
        print(f"{name}: {n_seen} seen, {n_new} new")
        total += n_new
    print(f"{'would add' if dry_run else 'added'} {total} entries")
    return 0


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
        except SB.NotFound:
            gone += 1
            print(f"gone     {rid(e)}")
            if not dry_run:
                saved(ref, {**e, "gone": True, "refreshed": SB.today()})
            continue
        except SB.SourceError as err:
            print(f"skipped  {rid(e)}: {err}", file=sys.stderr)
            continue
        keep = pick(e, _refresh_keep_fields(e, fresh))
        updated = {**e, **_drop_empty(fresh), **keep, "refreshed": SB.today()}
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
