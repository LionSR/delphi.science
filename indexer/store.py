"""Postgres store for index entries (open_index.entries), at SUPABASE_DB_URL or DATABASE_URL.

Saves are checked against the row's version, so concurrent runs cannot overwrite each other, and against
the Entry schema. A database trigger archives replaced versions in open_index.entry_history.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Iterable, NamedTuple

import psycopg
from psycopg.types.json import Jsonb

import schema


class Ref(NamedTuple):
    """Where an entry is stored: its id (<source>/<key>) and the version it was read at; None if not stored yet."""

    id: str
    version: int | None = None


class Conflict(Exception):
    """The entry changed, or was added, after it was read."""


URL: str | None = None  # set by use(); else read from the environment on the first query
_conn: psycopg.Connection | None = None


def use(url: str) -> None:
    """Point the store at this database (tests, and building from a local copy)."""
    global URL, _conn
    if _conn:
        _conn.close()
    URL, _conn = url, None


def reset() -> None:
    """Drop the cached connection so the next query reconnects cleanly (e.g. after pooler failover)."""
    global _conn
    if _conn:
        try:
            _conn.close()
        except Exception:
            pass
    _conn = None


def conn() -> psycopg.Connection:
    global _conn
    if _conn is None or _conn.closed:
        url = URL or os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")
        if not url:
            raise SystemExit("set SUPABASE_DB_URL to the database that holds the entries (site/.env.local has it: "
                             "set -a; . site/.env.local; set +a)")
        # Supabase's pooler runs in transaction mode, which cannot keep prepared statements between queries.
        _conn = psycopg.connect(url, autocommit=True, prepare_threshold=None)
    return _conn


ID_ORDER = 'id COLLATE "C"'


def load(where: str = "true", params: Iterable[Any] = (), limit: int | None = None, order: str = ID_ORDER) -> list[tuple[Ref, dict[str, Any]]]:
    """Up to `limit` entries matching a condition on `entry` (jsonb) or `source`, in `order`.
    The default id order is bytewise, so a build gives the same result regardless of the database's locale."""
    rows = conn().execute(f"SELECT id, version, entry FROM open_index.entries WHERE {where} ORDER BY {order} LIMIT %s",
                          [*params, limit])
    return [(Ref(i, v), e) for i, v, e in rows]


def get(record: str) -> tuple[Ref, dict[str, Any]] | None:
    row = conn().execute("SELECT id, version, entry FROM open_index.entries WHERE id = %s", [record]).fetchone()
    return (Ref(row[0], row[1]), row[2]) if row else None


def ids() -> set[str]:
    return {i for (i,) in conn().execute("SELECT id FROM open_index.entries")}


def secret(name: str) -> str | None:
    """A secret in Supabase Vault (the DeepSeek key), or None; a copy without Vault (PGlite) has none."""
    try:
        row = conn().execute("SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = %s", [name]).fetchone()
    except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
        return None
    return row[0] if row else None


def checked(record: str, entry: dict[str, Any]) -> Jsonb:
    """The entry as Jsonb; ValueError if it does not fit the Entry schema or its id."""
    schema.check(entry, "Entry", record)
    if record != f"{entry['source']}/{entry['key']}":
        raise ValueError(f"{record} is stored as {entry['source']}/{entry['key']}: an entry's id is <source>/<key>")
    return Jsonb(entry)


def save(ref: Ref, entry: dict[str, Any]) -> Ref:
    """Stores an entry: a new one (ref.version None), or a new version of the one read at ref.version."""
    data = checked(ref.id, entry)
    if ref.version is None:
        row = conn().execute("INSERT INTO open_index.entries (id, entry) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING RETURNING version",
                             [ref.id, data]).fetchone()
    else:
        row = conn().execute("UPDATE open_index.entries SET entry = %s, version = version + 1, updated_at = now() "
                             "WHERE id = %s AND version = %s RETURNING version", [data, ref.id, ref.version]).fetchone()
    if not row:
        raise Conflict(f"{ref.id} was {'added' if ref.version is None else 'changed'} by another run after this one read it; run this again")
    return Ref(ref.id, row[0])


INSERT_BATCH = 200


def add_all(entries: list[tuple[str, dict[str, Any]]]) -> int:
    """Stores new entries in bounded batches, leaving any id already stored as it is. Returns how many were new."""
    added = 0
    for start in range(0, len(entries), INSERT_BATCH):
        batch = entries[start:start + INSERT_BATCH]
        data = [checked(i, e) for i, e in batch]
        with conn().cursor() as cur:
            cur.execute("INSERT INTO open_index.entries (id, entry) SELECT * FROM unnest(%s::text[], %s::jsonb[]) ON CONFLICT (id) DO NOTHING",
                        [[i for i, _ in batch], data])
            added += cur.rowcount
    return added


def added_today(login: str, day: str) -> int:
    """How many entries a person added on a day (YYYY-MM-DD)."""
    return conn().execute("SELECT count(*) FROM open_index.entries WHERE entry->>'added_by' = %s AND entry->>'added' = %s",
                          [login, day]).fetchone()[0]


def has_column(cur: Any, table: str, column: str) -> bool:
    """True when `open_index.<table>.<column>` exists in the current database schema."""
    return bool(cur.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'open_index' AND table_name = %s AND column_name = %s",
        [table, column],
    ).fetchone())


def _record_row(
    item: dict[str, Any],
    include_stars: bool,
    include_ai_providers: bool = False,
    include_ai_model_ids: bool = False,
    include_ai_disclosure: bool = False,
) -> list[Any]:
    rec_json = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
    content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
    pub = item.get("published") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(item.get("published") or "")) else None
    stars = max(0, int(item.get("stars") or 0))
    providers = [str(p) for p in (item.get("ai_providers") or []) if p]
    model_ids = [str(m) for m in (item.get("ai_model_ids") or []) if m]
    raw_discl = str(item.get("ai_disclosure") or "").strip()
    ai_disclosure = raw_discl if raw_discl in ("declared", "explicit_none", "none_found") else ("declared" if providers else "")
    return [
        item["id"], item["source"], item["url"], item["title"],
        "; ".join(str(a) for a in (item.get("authors") or [])), str(item.get("summary") or ""),
        " ".join(str(t) for t in (item.get("tags") or [])), str(item.get("subject") or ""),
        str(item.get("division") or ""), str(item.get("domain") or ""), pub,
        item.get("category") or "research", item.get("origin") or "", item.get("family") or "",
        bool(item.get("agent_ready")), bool(item.get("formalized")), bool(item.get("verified")),
        bool(item.get("withdrawn")), bool(item.get("gone")),
        *([stars] if include_stars else []),
        *([providers] if include_ai_providers else []),
        *([model_ids] if include_ai_model_ids else []),
        *([ai_disclosure] if include_ai_disclosure else []),
        Jsonb(item), content_hash,
    ]


def upsert_records(cur: Any, items: list[dict[str, Any]], *, update: bool = False) -> None:
    """Batch-inserts (or updates when `update=True`) records in open_index.records with column parity to load.ts."""
    if not items:
        return
    include_stars = has_column(cur, "records", "stars")
    include_ai_providers = has_column(cur, "records", "ai_providers")
    include_ai_model_ids = has_column(cur, "records", "ai_model_ids")
    include_ai_disclosure = has_column(cur, "records", "ai_disclosure")
    cols = [
        "id", "source", "url", "title", "authors", "abstract", "tags", "subject", "division", "domain", "published",
        "category", "origin", "family", "agent_ready", "formalized", "verified", "withdrawn", "gone",
        *(["stars"] if include_stars else []),
        *(["ai_providers"] if include_ai_providers else []),
        *(["ai_model_ids"] if include_ai_model_ids else []),
        *(["ai_disclosure"] if include_ai_disclosure else []),
        "record", "content_hash",
    ]
    conflict = (
        "DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in cols if c != "id")
        if update else "DO NOTHING"
    )
    placeholders = ", ".join(["%s"] * len(cols))
    sql = f"INSERT INTO open_index.records ({', '.join(cols)}) VALUES ({placeholders}) ON CONFLICT (id) {conflict}"
    rows = [_record_row(item, include_stars, include_ai_providers, include_ai_model_ids, include_ai_disclosure) for item in items]
    if hasattr(cur, "executemany"):
        cur.executemany(sql, rows)
    elif hasattr(cur, "cursor"):
        with cur.cursor() as c:
            c.executemany(sql, rows)
    else:
        for row in rows:
            cur.execute(sql, row)


def upsert_record(cur: Any, item: dict[str, Any], *, update: bool = False) -> None:
    """Inserts (or updates when `update=True`) a record in open_index.records, keeping column parity with load.ts."""
    upsert_records(cur, [item], update=update)


def patch_record_json(cur: Any, record_id: str, patch: dict[str, Any]) -> bool:
    """Merges top-level JSONB keys into both open_index.records and open_index.entries (idempotent on entries)."""
    if not patch:
        return False
    payload = Jsonb(patch)
    cur.execute(
        "UPDATE open_index.records SET record = record || %s::jsonb WHERE id = %s",
        [payload, record_id],
    )
    updated = cur.rowcount > 0
    cur.execute(
        """
        UPDATE open_index.entries
        SET entry = entry || %s::jsonb, version = version + 1, updated_at = now()
        WHERE id = %s AND NOT (entry @> %s::jsonb)
        """,
        [payload, record_id, payload],
    )
    return updated


def add_record_formalization(cur: Any, record_id: str, artifact_url: str, *, mark_verified: bool = False) -> bool:
    """Monotonically sets formalized/verified and appends artifact_url to formalizations[] in records and entries."""
    cur.execute(
        """
        UPDATE open_index.records
        SET formalized = true,
            verified = verified OR %s,
            record = jsonb_set(
              record || jsonb_build_object('formalized', true)
                || CASE WHEN %s THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
              '{formalizations}',
              CASE
                WHEN jsonb_typeof(record->'formalizations') = 'array'
                     AND (record->'formalizations') @> to_jsonb(ARRAY[%s]::text[])
                  THEN record->'formalizations'
                WHEN jsonb_typeof(record->'formalizations') = 'array'
                  THEN (record->'formalizations') || to_jsonb(ARRAY[%s]::text[])
                ELSE to_jsonb(ARRAY[%s]::text[])
              END
            )
        WHERE id = %s
        """,
        [mark_verified, mark_verified, artifact_url, artifact_url, artifact_url, record_id],
    )
    updated = cur.rowcount > 0
    cur.execute(
        """
        UPDATE open_index.entries
        SET entry = jsonb_set(
              entry || jsonb_build_object('formalized', true)
                || CASE WHEN %s THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
              '{formalizations}',
              CASE
                WHEN jsonb_typeof(entry->'formalizations') = 'array'
                     AND (entry->'formalizations') @> to_jsonb(ARRAY[%s]::text[])
                  THEN entry->'formalizations'
                WHEN jsonb_typeof(entry->'formalizations') = 'array'
                  THEN (entry->'formalizations') || to_jsonb(ARRAY[%s]::text[])
                ELSE to_jsonb(ARRAY[%s]::text[])
              END
            ),
            version = version + 1,
            updated_at = now()
        WHERE id = %s
          AND (
            coalesce((entry->>'formalized')::boolean, false) IS NOT TRUE
            OR (%s AND coalesce((entry->>'verified')::boolean, false) IS NOT TRUE)
            OR NOT (
              jsonb_typeof(entry->'formalizations') = 'array'
              AND (entry->'formalizations') @> to_jsonb(ARRAY[%s]::text[])
            )
          )
        """,
        [mark_verified, artifact_url, artifact_url, artifact_url, record_id, mark_verified, artifact_url],
    )
    return updated
