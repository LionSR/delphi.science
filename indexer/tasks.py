#!/usr/bin/env python3
"""Durable background tasks for metadata enrichment.

New arXiv entries are queued by a Postgres trigger. Workers use leases and FOR UPDATE SKIP LOCKED,
fetch outside database transactions, and commit each metadata patch with its task completion.

    python3 indexer/tasks.py work [--limit 1000]
    python3 indexer/tasks.py enqueue [--missing] [--retry-failed]
    python3 indexer/tasks.py stats
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import socket
import sys
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Iterable

import delphi.sources as S
import delphi.db.store as store

KIND = "arxiv_metadata"
FETCH_BATCH = 200
WRITE_BATCH = 50
MAX_ATTEMPTS = 8
LEASE_SECONDS = 900
WORKER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


@dataclass(frozen=True)
class Task:
    subject: str
    attempts: int
    locked_at: dt.datetime | None = None


def claim(limit: int = FETCH_BATCH, worker: str = WORKER, lease_seconds: int = LEASE_SECONDS) -> list[Task]:
    conn = store.conn()
    with conn.transaction():
        conn.execute(
            """
            UPDATE open_index.tasks
            SET status = 'failed', last_error = 'lease expired after the maximum attempts',
                locked_at = null, locked_by = null, completed_at = now(), updated_at = now()
            WHERE kind = %s AND status = 'running' AND attempts >= %s
              AND locked_at < now() - make_interval(secs => %s)
            """,
            [KIND, MAX_ATTEMPTS, lease_seconds],
        )
        rows = conn.execute(
            """
            WITH available AS (
                SELECT subject FROM open_index.tasks
                WHERE kind = %s AND attempts < %s AND (
                    (status = 'queued' AND run_after <= now()) OR
                    (status = 'running' AND locked_at < now() - make_interval(secs => %s))
                )
                ORDER BY created_at, subject
                FOR UPDATE SKIP LOCKED
                LIMIT %s
            )
            UPDATE open_index.tasks AS t
            SET status = 'running', attempts = t.attempts + 1, locked_at = now(), locked_by = %s,
                last_error = null, completed_at = null, updated_at = now()
            FROM available
            WHERE t.kind = %s AND t.subject = available.subject
            RETURNING t.subject, t.attempts, t.locked_at
            """,
            [KIND, MAX_ATTEMPTS, lease_seconds, limit, worker, KIND],
        ).fetchall()
    return [Task(subject, attempts, locked_at) for subject, attempts, locked_at in rows]


def _lock_owned(cur: Any, chunk: list[Task], worker: str, lease_seconds: int) -> list[Task]:
    """Locks task rows in primary-key order and returns only those still owned by this worker's active lease."""
    rows = cur.execute(
        """
        SELECT subject, attempts, locked_at
        FROM open_index.tasks
        WHERE kind = %s AND subject = ANY(%s)
          AND status = 'running' AND locked_by = %s
          AND locked_at >= now() - make_interval(secs => %s)
        ORDER BY subject
        FOR UPDATE
        """,
        [KIND, [task.subject for task in chunk], worker, lease_seconds],
    ).fetchall()
    active = {subject: (attempts, locked_at) for subject, attempts, locked_at in rows}
    owned: list[Task] = []
    for task in chunk:
        state = active.get(task.subject)
        if state is None:
            continue
        attempts, locked_at = state
        if attempts != task.attempts:
            continue
        if task.locked_at is not None and locked_at != task.locked_at:
            continue
        owned.append(task)
    return owned


def _complete(cur: Any, claimed: Iterable[Task], worker: str) -> None:
    cur.executemany(
        """
        UPDATE open_index.tasks
        SET status = 'done', locked_at = null, locked_by = null, last_error = null,
            completed_at = now(), updated_at = now()
        WHERE kind = %s AND subject = %s AND status = 'running' AND locked_by = %s AND attempts = %s
          AND (%s::timestamptz IS NULL OR locked_at = %s::timestamptz)
        """,
        [(KIND, task.subject, worker, task.attempts, task.locked_at, task.locked_at) for task in claimed],
    )


def _retry(claimed: list[Task], error: str, worker: str = WORKER) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    message = error[:4000] or "unknown worker error"
    rows = []
    for task in claimed:
        delay = min(3600, 30 * 2 ** max(0, task.attempts - 1))
        run_after = now + dt.timedelta(seconds=delay)
        rows.append((
            MAX_ATTEMPTS, MAX_ATTEMPTS, run_after, message, MAX_ATTEMPTS,
            KIND, task.subject, worker, task.attempts, task.locked_at, task.locked_at,
        ))
    conn = store.conn()
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """
            UPDATE open_index.tasks
            SET status = CASE WHEN attempts >= %s THEN 'failed' ELSE 'queued' END,
                run_after = CASE WHEN attempts >= %s THEN run_after ELSE %s END,
                locked_at = null, locked_by = null, last_error = %s,
                completed_at = CASE WHEN attempts >= %s THEN now() ELSE null END,
                updated_at = now()
            WHERE kind = %s AND subject = %s AND status = 'running' AND locked_by = %s AND attempts = %s
              AND (%s::timestamptz IS NULL OR locked_at = %s::timestamptz)
            """,
            rows,
        )


def _process(claimed: list[Task], worker: str, lease_seconds: int = LEASE_SECONDS) -> int:
    keys = [task.subject.split("/", 1)[1] for task in claimed]
    fresh = S.BY_NAME["arxiv"].fetch_many(keys, batch=FETCH_BATCH, cache=False)
    present = [task for task in claimed if task.subject.split("/", 1)[1] in fresh]
    missing = [task for task in claimed if task.subject.split("/", 1)[1] not in fresh]
    if missing:
        _retry(missing, "arXiv returned no entry", worker)
    changed = 0
    for start in range(0, len(present), WRITE_BATCH):
        chunk = present[start:start + WRITE_BATCH]
        try:
            chunk_changed = 0
            conn = store.conn()
            with conn.transaction(), conn.cursor() as cur:
                owned = _lock_owned(cur, chunk, worker, lease_seconds)
                if owned:
                    ids = [task.subject for task in owned]
                    rows = cur.execute(
                        """
                        SELECT e.id, e.entry, r.record
                        FROM open_index.entries e LEFT JOIN open_index.records r ON r.id = e.id
                        WHERE e.id = ANY(%s)
                        """,
                        [ids],
                    ).fetchall()
                    current = {rid: (entry, record) for rid, entry, record in rows}
                    for task in owned:
                        if task.subject not in current:
                            continue
                        entry, record = current[task.subject]
                        item = fresh[task.subject.split("/", 1)[1]]
                        patch = {k: item[k] for k in ("doi", "journal_ref") if item.get(k)}
                        if record is not None and any(record.get(k) != v for k, v in patch.items()):
                            store.patch_record_json(cur, task.subject, patch)
                            chunk_changed += 1
                        elif any(entry.get(k) != v for k, v in patch.items()):
                            store.patch_record_json(cur, task.subject, patch)
                            chunk_changed += 1
                    _complete(cur, owned, worker)
            changed += chunk_changed
        except Exception as err:
            _retry(chunk, str(err), worker)
            print(f"task batch retry: {err}", file=sys.stderr)
    return changed


def work(limit: int = 1000, worker: str = WORKER, lease_seconds: int = LEASE_SECONDS) -> int:
    conn = store.conn()
    conn.execute("SET statement_timeout = '60s'")
    conn.execute("SET lock_timeout = '10s'")
    processed = changed = 0
    while processed < limit:
        claimed = claim(min(FETCH_BATCH, limit - processed), worker, lease_seconds=lease_seconds)
        if not claimed:
            break
        processed += len(claimed)
        try:
            changed += _process(claimed, worker, lease_seconds=lease_seconds)
        except (S.SourceError, TimeoutError, OSError, ET.ParseError) as err:
            _retry(claimed, str(err), worker)
            print(f"arXiv fetch retry: {err}", file=sys.stderr)
    print(f"tasks: {processed} processed, {changed} changed")
    return changed


def enqueue(*, missing: bool = False, retry_failed: bool = False) -> int:
    added = 0
    if missing:
        added = store.conn().execute(
            """
            INSERT INTO open_index.tasks (kind, subject)
            SELECT %s, id FROM open_index.entries
            WHERE source = 'arxiv' AND (coalesce(entry->>'doi', '') = '' OR coalesce(entry->>'journal_ref', '') = '')
            ON CONFLICT (kind, subject) DO NOTHING
            """,
            [KIND],
        ).rowcount
    retried = 0
    if retry_failed:
        retried = store.conn().execute(
            """
            UPDATE open_index.tasks
            SET status = 'queued', attempts = 0, run_after = now(), locked_at = null, locked_by = null,
                last_error = null, completed_at = null, updated_at = now()
            WHERE kind = %s AND status = 'failed'
            """,
            [KIND],
        ).rowcount
    print(f"tasks: {added} enqueued, {retried} failed tasks requeued")
    return added + retried


def stats() -> None:
    rows = store.conn().execute(
        "SELECT status, count(*) FROM open_index.tasks WHERE kind = %s GROUP BY status ORDER BY status", [KIND]
    ).fetchall()
    print(" ".join(f"{status}={count}" for status, count in rows) or "no tasks")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("work")
    w.add_argument("--limit", type=int, default=1000)
    e = sub.add_parser("enqueue")
    e.add_argument("--missing", action="store_true")
    e.add_argument("--retry-failed", action="store_true")
    sub.add_parser("stats")
    args = ap.parse_args()
    if args.cmd == "work":
        work(max(1, args.limit))
    elif args.cmd == "enqueue":
        enqueue(missing=args.missing, retry_failed=args.retry_failed)
    else:
        stats()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
