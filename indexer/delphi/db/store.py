"""Postgres store for index entries (open_index.entries), at SUPABASE_DB_URL or DATABASE_URL.

Saves are checked against the row's version, so concurrent runs cannot overwrite each other, and against
the Entry schema. A database trigger archives replaced versions in open_index.entry_history.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator, NamedTuple, TypeVar

import psycopg
from psycopg.types.json import Jsonb

from delphi.core import schema


T = TypeVar("T")


class Ref(NamedTuple):
    """Where an entry is stored: its id (<source>/<key>) and the version it was read at; None if not stored yet."""

    id: str
    version: int | None = None


class Conflict(Exception):
    """The entry changed, or was added, after it was read."""


# Text read from a PDF, or written by a model, can hold NUL characters and halves of surrogate pairs, which Postgres refuses.
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def storable(value: Any) -> Any:
    """The value with every character Postgres refuses replaced by a space, in keys as well."""
    if isinstance(value, str):
        return _UNSTORABLE.sub(" ", value)
    if isinstance(value, dict):
        return {storable(k): storable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [storable(v) for v in value]
    return value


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
        except psycopg.Error:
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


@contextmanager
def transaction(statement_timeout: str, lock_timeout: str) -> Iterator[psycopg.Connection]:
    """A transaction whose statements stop after these times, such as '60s'.

    The limits end with the transaction. A plain SET would stay on the pooler's connection and stop the queries of
    whoever is given it next, the site included."""
    c = conn()
    with c.transaction():
        c.execute("SELECT set_config('statement_timeout', %s, true), set_config('lock_timeout', %s, true)",
                  [statement_timeout, lock_timeout])
        yield c


def retrying(run: Callable[[psycopg.Connection], T]) -> T:
    """run(connection), tried up to three times with a new connection after the pooler drops or refuses one."""
    for attempt in range(3):
        try:
            return run(conn())
        except (psycopg.OperationalError, psycopg.InterfaceError, psycopg.errors.ReadOnlySqlTransaction):
            reset()
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise AssertionError("unreachable")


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
        for attempt in (1, 2):
            try:
                with conn().cursor() as cur:
                    cur.execute("INSERT INTO open_index.entries (id, entry) SELECT * FROM unnest(%s::text[], %s::jsonb[]) ON CONFLICT (id) DO NOTHING",
                                [[i for i, _ in batch], data])
                    added += cur.rowcount
                break
            except psycopg.OperationalError:  # the pooler can close a connection left idle while a source is read
                if attempt == 2:
                    raise
                reset()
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
    include_languages: bool = False,
    include_code_tools: bool = False,
) -> list[Any]:
    rec_json = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
    content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
    pub = item.get("published") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(item.get("published") or "")) else None
    stars = max(0, int(item.get("stars") or 0))
    providers = [str(p) for p in (item.get("ai_providers") or []) if p]
    model_ids = [str(m) for m in (item.get("ai_model_ids") or []) if m]
    raw_discl = str(item.get("ai_disclosure") or "").strip()
    ai_disclosure = raw_discl if raw_discl in ("declared", "explicit_none", "none_found") else ("declared" if providers else "")
    languages = [str(x) for x in (item.get("languages") or []) if x]
    code_tools = [str(x) for x in (item.get("code_tools") or []) if x]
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
        *([languages] if include_languages else []),
        *([code_tools] if include_code_tools else []),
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
    include_languages = has_column(cur, "records", "languages")
    include_code_tools = has_column(cur, "records", "code_tools")
    cols = [
        "id", "source", "url", "title", "authors", "abstract", "tags", "subject", "division", "domain", "published",
        "category", "origin", "family", "agent_ready", "formalized", "verified", "withdrawn", "gone",
        *(["stars"] if include_stars else []),
        *(["ai_providers"] if include_ai_providers else []),
        *(["ai_model_ids"] if include_ai_model_ids else []),
        *(["ai_disclosure"] if include_ai_disclosure else []),
        *(["languages"] if include_languages else []),
        *(["code_tools"] if include_code_tools else []),
        "record", "content_hash",
    ]
    conflict = (
        "DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in cols if c != "id")
        if update else "DO NOTHING"
    )
    placeholders = ", ".join(["%s"] * len(cols))
    sql = f"INSERT INTO open_index.records ({', '.join(cols)}) VALUES ({placeholders}) ON CONFLICT (id) {conflict}"
    rows = [
        _record_row(
            item,
            include_stars,
            include_ai_providers,
            include_ai_model_ids,
            include_ai_disclosure,
            include_languages,
            include_code_tools,
        )
        for item in items
    ]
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


_FORMALIZATION_BATCH = """
WITH batch AS (
  SELECT rid, bool_or(ver) AS any_ver, array_agg(DISTINCT url) AS new_urls
  FROM unnest(%s::text[], %s::text[], %s::boolean[]) AS t(rid, url, ver)
  GROUP BY rid
)"""


def _merged_formalizations(document: str) -> str:
    """SQL for a jsonb column marked formalized (and verified, if any proof is) with the batch's URLs added."""
    return f"""jsonb_set(
      {document} || jsonb_build_object('formalized', true)
        || CASE WHEN b.any_ver THEN jsonb_build_object('verified', true) ELSE '{{}}'::jsonb END,
      '{{formalizations}}',
      (
        SELECT coalesce(jsonb_agg(DISTINCT u), '[]'::jsonb)
        FROM (
          SELECT jsonb_array_elements_text(
            CASE WHEN jsonb_typeof({document}->'formalizations') = 'array' THEN {document}->'formalizations' ELSE '[]'::jsonb END
          ) AS u
          UNION ALL
          SELECT unnest(b.new_urls) AS u
        ) s
      )
    )"""


def _execute(cur: Any, sql: str, params: list[Any]) -> None:
    """Runs one statement again if it deadlocks with another job's: Postgres undid it, and the other one went on."""
    for attempt in range(3):
        try:
            cur.execute(sql, params)
            return
        except psycopg.errors.DeadlockDetected:
            if attempt == 2 or cur.connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                raise  # inside a transaction only the caller can start over
            time.sleep(1 + attempt)


def add_record_formalizations(
    cur: Any,
    pairs: Iterable[tuple[str, str, bool]],
    *,
    batch_size: int = 500,
) -> int:
    """Batch-updates formalized/verified/formalizations[] monotonically across records and entries, where they change.
    Returns how many records changed."""
    dedup: dict[tuple[str, str], bool] = {}
    for rid, url, ver in pairs:
        if not rid or not url:
            continue
        key = (rid, url)
        dedup[key] = dedup.get(key, False) or bool(ver)
    if not dedup:
        return 0

    rids = [k[0] for k in dedup]
    urls = [k[1] for k in dedup]
    vers = list(dedup.values())

    updated = 0
    for i in range(0, len(rids), batch_size):
        b_rids = rids[i : i + batch_size]
        b_urls = urls[i : i + batch_size]
        b_vers = vers[i : i + batch_size]
        _execute(
            cur,
            f"""
            {_FORMALIZATION_BATCH}
            UPDATE open_index.records r
            SET formalized = true,
                verified = r.verified OR b.any_ver,
                record = {_merged_formalizations('r.record')}
            FROM batch b
            WHERE r.id = b.rid
              AND (
                NOT (r.formalized AND r.record @> '{{"formalized": true}}')
                OR (b.any_ver AND NOT (r.verified AND r.record @> '{{"verified": true}}'))
                OR NOT (
                  jsonb_typeof(r.record->'formalizations') = 'array'
                  AND (r.record->'formalizations') @> to_jsonb(b.new_urls)
                ) IS TRUE
              )
            """,
            [b_rids, b_urls, b_vers],
        )
        updated += cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
        _execute(
            cur,
            f"""
            {_FORMALIZATION_BATCH}
            UPDATE open_index.entries e
            SET entry = {_merged_formalizations('e.entry')},
                version = e.version + 1,
                updated_at = now()
            FROM batch b
            WHERE e.id = b.rid
              AND (
                coalesce((e.entry->>'formalized')::boolean, false) IS NOT TRUE
                OR (b.any_ver AND coalesce((e.entry->>'verified')::boolean, false) IS NOT TRUE)
                OR NOT (
                  jsonb_typeof(e.entry->'formalizations') = 'array'
                  AND (e.entry->'formalizations') @> to_jsonb(b.new_urls)
                ) IS TRUE
              )
            """,
            [b_rids, b_urls, b_vers],
        )
    return updated


def add_record_formalization(cur: Any, record_id: str, artifact_url: str, *, mark_verified: bool = False) -> bool:
    """Monotonically sets formalized/verified and appends artifact_url to formalizations[] in records and entries."""
    return add_record_formalizations(cur, [(record_id, artifact_url, mark_verified)]) > 0
