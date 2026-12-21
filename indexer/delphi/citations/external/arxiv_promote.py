"""Bidirectional arXiv/AI target identification, arXiv API batch metadata fetching, and idempotent promotion."""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

import delphi.citations.software as SW
import delphi.common as CC
import delphi.db.store as store
import delphi.sources as S
from delphi.citations.external import facade_attr

AI_CITED_SOURCES = CC.AI_CITED_SOURCES
MONOREPO_ROOTS = CC.MONOREPO_ROOTS

_PROMOTABLE_AI_SOURCES = [
    "hexagon", "palomar", "openai-math", "cogentic",
    "yang-mills-group", "anthropic-science", "zenodo", "github",
]

ARXIV_ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$", re.IGNORECASE)
ARXIV_META_CACHE: Path = CC.ROOT / ".cache" / "arxiv_entries.json"


def citing_arxiv_id_from_key(citing_key: str) -> str | None:
    """Extracts a clean versionless arXiv identifier from a citing_key like `arxiv/2612.12345v2`."""
    if not citing_key or not citing_key.startswith("arxiv/"):
        return None
    aid = re.sub(r"v\d+$", "", citing_key[6:].strip())
    return aid if re.match(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})$", aid) else None


def promotable_ai_target(target_id: str) -> tuple[str, str] | None:
    """Returns (source, key) when an unresolved target_id is a fetchable AI/formal/software work worth auto-indexing."""
    if not target_id or "/" not in target_id:
        return None
    src, key = target_id.split("/", 1)
    if src not in _PROMOTABLE_AI_SOURCES:
        return None
    cc = facade_attr("CC", CC)
    sw = facade_attr("SW", SW)
    s_mod = facade_attr("S", S)
    monorepo_roots = facade_attr("MONOREPO_ROOTS", MONOREPO_ROOTS)
    if src == "github":
        repo = key.replace("__", "/", 1).lower()
        if not cc.norm_gh_repo(repo) or repo in sw.LEAN_STDLIB_REPOS or repo in monorepo_roots or cc.is_non_research_infra(repo):
            return None
    return (src, key) if src in s_mod.BY_NAME else None


def _upsert_promoted_entry(cur: Any, entry: dict[str, Any], item: dict[str, Any]) -> None:
    """Persists a promoted entry to open_index.entries and open_index.records in a single consistent shape."""
    store_mod = facade_attr("store", store)
    if not store_mod.get(item["id"]):
        try:
            store_mod.save(store_mod.Ref(item["id"]), entry)
        except store_mod.Conflict:
            pass
    store_mod.upsert_record(cur, item)


def _cache_path() -> Path:
    return facade_attr("ARXIV_META_CACHE", ARXIV_META_CACHE)


def _load_arxiv_meta_cache() -> dict[str, dict[str, Any]]:
    path = _cache_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_arxiv_meta_cache(cache: dict[str, dict[str, Any]]) -> None:
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _clean_arxiv_ids(arxiv_ids: list[str]) -> list[str]:
    """Deduplicates and normalizes arXiv IDs to versionless form while dropping invalid identifiers."""
    return list(dict.fromkeys(
        re.sub(r"v\d+$", "", a.strip(), flags=re.IGNORECASE)
        for a in arxiv_ids
        if a and ARXIV_ID_RE.match(a.strip())
    ))


def fetch_arxiv_metadata_batch(
    arxiv_ids: list[str],
    *,
    batch: int = 25,
    retries: int = 3,
    sleep_s: float = 1.5,
) -> dict[str, dict[str, Any]]:
    """Resiliently fetches arXiv metadata in batches with per-ID disk caching, returning {versionless_id: raw_entry}."""
    clean = _clean_arxiv_ids(arxiv_ids)
    if not clean:
        return {}
    load_cache = facade_attr("_load_arxiv_meta_cache", _load_arxiv_meta_cache)
    save_cache = facade_attr("_save_arxiv_meta_cache", _save_arxiv_meta_cache)
    disk_cache = load_cache()
    out: dict[str, dict[str, Any]] = {}
    to_fetch: list[str] = []
    for aid in clean:
        if aid in disk_cache:
            out[aid] = disk_cache[aid]
        else:
            to_fetch.append(aid)
    if not to_fetch:
        return out

    s_mod = facade_attr("S", S)
    arxiv = s_mod.ArXiv()
    added = 0
    for start in range(0, len(to_fetch), batch):
        chunk = to_fetch[start : start + batch]
        fetched: dict[str, dict[str, Any]] = {}
        for attempt in range(retries):
            try:
                fetched = arxiv.fetch_many(chunk, batch=len(chunk))
                break
            except s_mod.SourceError as err:
                if attempt + 1 < retries:
                    time.sleep(sleep_s * (attempt + 1))
                else:
                    print(f"  arXiv batch {start}..{start + len(chunk)} failed ({err}); skipping chunk", file=sys.stderr)
        out.update(fetched)
        disk_cache.update(fetched)
        added += len(fetched)
        if start + batch < len(to_fetch) and (start // batch + 1) % 20 == 0:
            save_cache(disk_cache)
            print(f"  fetched {min(start + batch, len(to_fetch))}/{len(to_fetch)} arXiv metadata entries...", flush=True)
    if added:
        save_cache(disk_cache)
    return out


def fetch_arxiv_batch(aids: list[str]) -> dict[str, dict[str, Any]]:
    """Compatibility alias for batch-fetching arXiv metadata."""
    fetch_fn = facade_attr("fetch_arxiv_metadata_batch", fetch_arxiv_metadata_batch)
    return fetch_fn(aids)


def _existing_arxiv_record_ids(conn: Any, candidate_rids: list[str]) -> set[str]:
    """Returns candidate `arxiv/<id>` values already present directly or via `record->'same_as'`."""
    existing_ids = {
        r[0]
        for r in conn.execute(
            "SELECT id FROM open_index.records WHERE id = ANY(%s)",
            [candidate_rids],
        ).fetchall()
    }
    existing_same = {
        r[0]
        for r in conn.execute(
            """
            SELECT elem
            FROM open_index.records r,
                 LATERAL jsonb_array_elements_text(
                   CASE WHEN jsonb_typeof(r.record->'same_as') = 'array'
                     THEN r.record->'same_as' ELSE '[]'::jsonb END
                 ) AS elem
            WHERE NOT r.gone AND r.record ? 'same_as' AND elem = ANY(%s)
            """,
            [candidate_rids],
        ).fetchall()
    }
    return existing_ids | existing_same


def promote_arxiv_targets(
    conn: Any,
    arxiv_ids: list[str],
    *,
    added_by: str,
    dry_run: bool = False,
    prefetched: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Promotes unindexed arXiv target papers into open_index.entries and open_index.records.

    Shared across numerical reproductions (`sync-reproductions`), Prove2Me formal verifications
    (`sync-prove2me`), and `formalizes[]` backlinking (`backfill-formalized-arxiv`).
    Skips IDs already present in `records.id` or consolidated via `record->'same_as'`.
    """
    from delphi.index import to_item as _to_item

    to_item_fn = CC.facade_attr("index", "to_item", _to_item)

    clean_ids = _clean_arxiv_ids(arxiv_ids)
    if not clean_ids:
        return []
    existing = _existing_arxiv_record_ids(conn, [f"arxiv/{a}" for a in clean_ids])
    missing = [a for a in clean_ids if f"arxiv/{a}" not in existing]
    if not missing:
        return []

    fetched: dict[str, dict[str, Any]] = {}
    if prefetched:
        for aid in missing:
            if aid in prefetched:
                fetched[aid] = prefetched[aid]
    to_fetch = [aid for aid in missing if aid not in fetched]
    if to_fetch:
        fetch_fn = facade_attr("fetch_arxiv_metadata_batch", fetch_arxiv_metadata_batch)
        fetched.update(fetch_fn(to_fetch))

    s_mod = facade_attr("S", S)
    store_mod = facade_attr("store", store)
    day = s_mod.today()
    entry_pairs: list[tuple[str, dict[str, Any]]] = []
    items: list[dict[str, Any]] = []
    for aid in missing:
        raw = fetched.get(aid)
        if not raw:
            continue
        entry = {**raw, "added": day, "added_by": added_by, "refreshed": day}
        item = to_item_fn(entry)
        if not item:
            continue
        entry_pairs.append((item["id"], entry))
        items.append(item)

    if not dry_run and items:
        store_mod.add_all(entry_pairs)
        with conn.cursor() as cur:
            store_mod.upsert_records(cur, items)
        conn.commit()
    return items


def promote_missing_arxiv_targets(
    target_ids: list[str],
    existing_ids: set[str],
    *,
    added_by: str,
    conn: Any,
    dry_run: bool = False,
) -> int:
    """Compatibility wrapper returning the count of promoted missing `arxiv/<id>` targets."""
    missing_aids = list(dict.fromkeys(
        tid[6:] for tid in target_ids
        if tid.startswith("arxiv/") and tid not in existing_ids
    ))
    if not missing_aids:
        return 0
    promote_fn = facade_attr("promote_arxiv_targets", promote_arxiv_targets)
    return len(promote_fn(conn, missing_aids, added_by=added_by, dry_run=dry_run))


def _collect_unlinked_formalizes(
    conn: Any,
    *,
    limit: int,
) -> tuple[list[tuple[str, str, str, str, bool, Any, list[dict[str, Any]], list[str]]], list[str]]:
    """Queries records whose `formalizes[]` has unlinked `arxiv:` identifiers."""
    cc = facade_attr("CC", CC)
    rows = conn.execute(
        """
        SELECT r.id, r.source, r.title, r.url, r.verified, r.published, r.record->'formalizes'
        FROM open_index.records r
        WHERE NOT r.gone
          AND jsonb_typeof(r.record->'formalizes') = 'array'
          AND EXISTS (
            SELECT 1 FROM jsonb_array_elements(r.record->'formalizes') elem
            WHERE elem->>'record' IS NULL AND elem->>'identifier' ILIKE 'arxiv:%'
          )
        ORDER BY (r.source = 'palomar') DESC, (r.source IN ('github', 'lean')) DESC, r.id
        """
    ).fetchall()

    links: list[tuple[str, str, str, str, bool, Any, list[dict[str, Any]], list[str]]] = []
    aids_ordered: list[str] = []
    seen_aids: set[str] = set()
    for src_id, src_source, src_title, src_url, src_verified, src_pub, form_list in rows:
        if not isinstance(form_list, list):
            continue
        rec_aids: list[str] = []
        for elem in form_list:
            if not isinstance(elem, dict) or elem.get("record"):
                continue
            ident = str(elem.get("identifier") or "").strip()
            m = re.match(r"^arxiv:(.+)$", ident, re.IGNORECASE)
            if not m:
                continue
            aid = cc.strip_arxiv_version(m.group(1))
            if not ARXIV_ID_RE.match(aid):
                continue
            rec_aids.append(aid)
            if aid not in seen_aids and (limit <= 0 or len(aids_ordered) < limit):
                seen_aids.add(aid)
                aids_ordered.append(aid)
        if rec_aids:
            links.append((src_id, src_source, src_title, src_url, bool(src_verified), src_pub, form_list, rec_aids))
    return links, aids_ordered


def _resolve_arxiv_targets(
    conn: Any,
    aids_ordered: list[str],
    promoted: list[dict[str, Any]],
) -> dict[str, tuple[str, str]]:
    """Resolves `arxiv/<aid>` -> `(canonical_record_id, title)` across direct IDs, `same_as`, and promoted rows."""
    target_rids = [f"arxiv/{a}" for a in aids_ordered]
    resolved: dict[str, tuple[str, str]] = {}
    if target_rids:
        for rid, title in conn.execute("SELECT id, title FROM open_index.records WHERE id = ANY(%s)", [target_rids]).fetchall():
            resolved[rid] = (rid, title)
        for rid, title, elem in conn.execute(
            """
            SELECT r.id, r.title, elem
            FROM open_index.records r,
                 LATERAL jsonb_array_elements_text(
                   CASE WHEN jsonb_typeof(r.record->'same_as') = 'array'
                     THEN r.record->'same_as' ELSE '[]'::jsonb END
                 ) AS elem
            WHERE NOT r.gone AND r.record ? 'same_as' AND elem = ANY(%s)
            """,
            [target_rids],
        ).fetchall():
            resolved.setdefault(elem, (rid, title))
    for it in promoted:
        resolved.setdefault(it["id"], (it["id"], it["title"]))
    return resolved


def _append_formalized_by_entry(
    cur: Any,
    *,
    target_id: str,
    src_id: str,
    src_title: str,
    mark_formal: bool,
    mark_ver: bool,
) -> int:
    """Appends `src_id` to `target_id`'s `formalized_by` array and updates formalized/verified flags."""
    fb_obj = Jsonb([{"id": src_id, "title": src_title}])
    cur.execute(
        """
        UPDATE open_index.records
        SET formalized = formalized OR %s,
            verified = verified OR %s,
            record = jsonb_set(
              record
                || CASE WHEN %s THEN jsonb_build_object('formalized', true) ELSE '{}'::jsonb END
                || CASE WHEN %s THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
              '{formalized_by}',
              CASE
                WHEN jsonb_typeof(record->'formalized_by') = 'array'
                     AND EXISTS (
                       SELECT 1 FROM jsonb_array_elements(record->'formalized_by') e
                       WHERE e->>'id' = %s
                     )
                  THEN record->'formalized_by'
                WHEN jsonb_typeof(record->'formalized_by') = 'array'
                  THEN (record->'formalized_by') || %s
                ELSE %s
              END
            )
        WHERE id = %s
        """,
        [mark_formal, mark_ver, mark_formal, mark_ver, src_id, fb_obj, fb_obj, target_id],
    )
    return cur.rowcount or 0
