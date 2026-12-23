"""Schema-validated, dry-run-first batch appliers for LLM/editorial curation outputs.

Every applier validates inputs against canonical vocabularies (`TX.NAMES`, `STANCES`, `TAG_RE`,
`RECEPTION_CHARS`) and writes both `open_index.records` and `open_index.entries` via chunked
`jsonb_to_recordset` updates (incrementing `entries.version` for optimistic concurrency) so
future `index.py build` runs preserve curated metadata cleanly.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from typing import Any

import delphi.core.taxonomy as TX
from delphi.ai_ack.catalog import MODEL_BY_ID, ids_to_providers_and_labels
from delphi.ai_ack.persist import persist_updates
from delphi.ai_ack.uses import apply_ai_uses_batch, normalize_ai_uses
from delphi.index.common import RECEPTION_CHARS, STANCES
from delphi.index.discuss import basis

TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
PROBLEM_STATUS_TARGETS = frozenset({"partial", "claimed-solved", "solved"})

# Matches `delphi.index.build.to_item()` default category derivation so creating an
# `Entry.review` object always satisfies the required `review.category` schema field.
_DEFAULT_ENTRY_CATEGORY_SQL = """
    CASE
        WHEN coalesce(e.entry->>'source', '') IN ('github', 'lean')
          OR (coalesce(e.entry->>'source', '') = 'zenodo' AND coalesce(e.entry->>'domain', '') = 'software')
            THEN 'library'
        WHEN coalesce(e.entry->>'source', '') = 'zenodo' AND coalesce(e.entry->>'domain', '') = 'dataset'
            THEN 'dataset'
        ELSE 'research'
    END
"""


def clean_tags(tags: list[str] | tuple[str, ...], *, limit: int = 4) -> list[str]:
    """Normalizes lowercase hyphenated topic tags, deduplicating and capping at `limit`."""
    out: list[str] = []
    for raw in tags:
        if not isinstance(raw, str):
            continue
        norm = re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower()).strip("-")[:32]
        if TAG_RE.match(norm) and norm not in out:
            out.append(norm)
            if len(out) >= limit:
                break
    return out


def validate_subjects(mapping: dict[str, str]) -> tuple[list[dict[str, str]], list[tuple[str, str]]]:
    """Validates `{record_id: arxiv_code}` against `TX.NAMES` and derives canonical divisions."""
    valid: list[dict[str, str]] = []
    invalid: list[tuple[str, str]] = []
    for rec_id, raw_code in mapping.items():
        code = str(raw_code or "").strip()
        div = TX.division_of(code) if code in TX.NAMES else None
        if not div:
            invalid.append((rec_id, code))
            continue
        valid.append({"id": rec_id, "subject": code, "division": div})
    return valid, invalid


def validate_problem_statuses(
    items: dict[str, str | dict[str, Any]],
) -> tuple[list[dict[str, str]], list[tuple[str, str]]]:
    """Extracts valid non-open status targets (`partial`, `claimed-solved`, `solved`)."""
    valid: list[dict[str, str]] = []
    skipped: list[tuple[str, str]] = []
    for rec_id, val in items.items():
        status = str(val.get("status", "") if isinstance(val, dict) else val).strip().lower()
        if status in PROBLEM_STATUS_TARGETS:
            valid.append({"id": rec_id, "status": status})
        elif status and status != "open":
            skipped.append((rec_id, status))
    return valid, skipped


def problem_patch_for_target(target: str) -> dict[str, Any]:
    """Maps a curation target to canonical `Problem` fields (`claimed-solved` sets `claimed_solved: true`)."""
    if target == "claimed-solved":
        return {"claimed_solved": True}
    if target == "solved":
        return {"status": "solved"}
    if target == "partial":
        return {"status": "partial"}
    raise ValueError(f"unsupported problem status target: {target}")


def apply_subjects(
    conn: Any,
    mapping: dict[str, str],
    *,
    dry_run: bool = False,
    batch_size: int = 500,
) -> dict[str, int]:
    """Backfills canonical arXiv `subject` and `division` on records/entries lacking a division."""
    rows, invalid = validate_subjects(mapping)
    rec_updated = ent_updated = 0
    if not dry_run and rows:
        with conn.cursor() as cur:
            for i in range(0, len(rows), batch_size):
                chunk = json.dumps(rows[i : i + batch_size], ensure_ascii=False)
                cur.execute(
                    """
                    UPDATE open_index.records AS r
                    SET subject = v.subject,
                        division = v.division,
                        record = r.record || jsonb_build_object('subject', v.subject, 'division', v.division),
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, subject text, division text)
                    WHERE r.id = v.id AND (r.division IS NULL OR r.division = '')
                    """,
                    (chunk,),
                )
                rec_updated += cur.rowcount
                cur.execute(
                    f"""
                    UPDATE open_index.entries AS e
                    SET entry = jsonb_set(
                            e.entry,
                            '{{review}}',
                            jsonb_build_object(
                                'category', coalesce(nullif(e.entry->'review'->>'category', ''), {_DEFAULT_ENTRY_CATEGORY_SQL})
                            ) || coalesce(e.entry->'review', '{{}}'::jsonb) || jsonb_build_object('subject', v.subject),
                            true
                        ),
                        version = e.version + 1,
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, subject text, division text)
                    WHERE e.id = v.id AND coalesce(e.entry->'review'->>'subject', '') = ''
                    """,
                    (chunk,),
                )
                ent_updated += cur.rowcount
    return {"valid": len(rows), "invalid": len(invalid), "records": rec_updated, "entries": ent_updated}


def apply_stances(
    conn: Any,
    proposals: list[dict[str, Any]] | dict[str, dict[str, Any]],
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Writes validated stances onto unlabelled `discussion` links in both `records` and `entries`.

    Removes any cached `reception` from the served `records.record` when a record's discussion
    stances change so stale published summaries are withheld until re-reviewed.
    """
    items = list(proposals.values()) if isinstance(proposals, dict) else list(proposals)
    by_rec: dict[str, dict[str, str]] = defaultdict(dict)
    for item in items:
        st = str(item.get("stance") or "").strip().lower()
        rec_id = str(item.get("rec_id") or "").strip()
        url = str(item.get("url") or "").strip()
        if rec_id and url and st in STANCES:
            by_rec[rec_id][url] = st

    target_ids = sorted(by_rec.keys())
    if not target_ids:
        return {"records": 0, "entries": 0, "links": 0}

    rec_updates: list[dict[str, Any]] = []
    ent_updates: list[dict[str, Any]] = []
    links_updated = 0

    with conn.cursor() as cur:
        cur.execute("SELECT id, record FROM open_index.records WHERE id = ANY(%s)", [target_ids])
        for rec_id, rec in cur.fetchall():
            disc = list(rec.get("discussion") or [])
            url_map = by_rec[rec_id]
            changed = False
            new_disc = []
            for d in disc:
                if not d.get("stance") and d.get("url") in url_map:
                    d = {**d, "stance": url_map[d["url"]]}
                    changed = True
                    links_updated += 1
                new_disc.append(d)
            if changed:
                rec_updates.append({"id": rec_id, "discussion": new_disc})

        cur.execute("SELECT id, entry FROM open_index.entries WHERE id = ANY(%s)", [target_ids])
        for rec_id, ent in cur.fetchall():
            disc = list(ent.get("discussion") or [])
            url_map = by_rec[rec_id]
            changed = False
            new_disc = []
            for d in disc:
                if not d.get("stance") and d.get("url") in url_map:
                    d = {**d, "stance": url_map[d["url"]]}
                    changed = True
                new_disc.append(d)
            if changed:
                ent_updates.append({"id": rec_id, "discussion": new_disc})

        rec_written = ent_written = 0
        if not dry_run:
            if rec_updates:
                cur.execute(
                    """
                    UPDATE open_index.records AS r
                    SET record = jsonb_set(r.record, '{discussion}', v.discussion, true) - 'reception',
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, discussion jsonb)
                    WHERE r.id = v.id
                    """,
                    (json.dumps(rec_updates, ensure_ascii=False),),
                )
                rec_written = cur.rowcount
            if ent_updates:
                cur.execute(
                    """
                    UPDATE open_index.entries AS e
                    SET entry = jsonb_set(e.entry, '{discussion}', v.discussion, true),
                        version = e.version + 1,
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, discussion jsonb)
                    WHERE e.id = v.id
                    """,
                    (json.dumps(ent_updates, ensure_ascii=False),),
                )
                ent_written = cur.rowcount

    return {
        "candidates": len(rec_updates),
        "records": rec_written if not dry_run else len(rec_updates),
        "entries": ent_written if not dry_run else len(ent_updates),
        "links": links_updated,
    }


def apply_reception_drafts(
    conn: Any,
    drafts: dict[str, dict[str, Any]],
    *,
    drafted_by: str = "helium",
    written: str | None = None,
    auto: bool = False,
    dry_run: bool = False,
) -> dict[str, int]:
    """Stores `reception` summaries in `open_index.entries` (and live `records` when `auto=True`).

    When `auto=True`, summaries are published as AI-generated (`auto: True`, `drafted_by` set,
    no `reviewed_by`) and automatically withheld if `discussion[]` later changes (`basis` mismatch).
    If a draft payload carries an exported `basis`, auto-publishing verifies it still matches the
    current `discussion[]` snapshot so summaries generated before new responses are skipped.
    In draft mode (`auto=False`), existing receptions (human-reviewed or auto-published) are never overwritten.
    """
    today = written or dt.date.today().isoformat()
    rec_ids = sorted(drafts.keys())
    if not rec_ids:
        return {"eligible": 0, "stale_skipped": 0, "entries": 0, "records": 0}

    entry_guard = (
        "(NOT (e.entry ? 'reception') OR coalesce(e.entry->'reception'->>'reviewed_by', '') = '')"
        if auto
        else "NOT (e.entry ? 'reception')"
    )
    draft_rows: list[dict[str, Any]] = []
    record_rows: list[dict[str, Any]] = []
    stale_skipped = 0
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT e.id, e.entry
            FROM open_index.entries e
            WHERE e.id = ANY(%s) AND {entry_guard}
            """,
            [rec_ids],
        )
        for rec_id, ent in cur.fetchall():
            disc = list(ent.get("discussion") or [])
            if not disc:
                continue
            current_basis = basis(disc)
            valid_urls = {d.get("url") for d in disc if d.get("url")}
            item = drafts[rec_id]
            expected_basis = str(item.get("basis") or "").strip()
            if expected_basis and expected_basis != current_basis:
                stale_skipped += 1
                continue
            text = str(item.get("text") or "").strip()[:RECEPTION_CHARS]
            if not text:
                continue
            links = [u for u in (item.get("links") or []) if u in valid_urls] or sorted(valid_urls)
            entry_recp: dict[str, Any] = {
                "text": text,
                "links": links,
                "drafted_by": drafted_by,
                "written": today,
                "basis": current_basis,
            }
            if auto:
                entry_recp["auto"] = True
                record_rows.append(
                    {
                        "id": rec_id,
                        "reception": {
                            "text": text,
                            "written": today,
                            "links": links,
                            "drafted_by": drafted_by,
                        },
                    }
                )
            draft_rows.append({"id": rec_id, "reception": entry_recp})
        ent_written = rec_written = 0
        if not dry_run and draft_rows:
            cur.execute(
                f"""
                UPDATE open_index.entries AS e
                SET entry = jsonb_set(e.entry, '{{reception}}', v.reception, true),
                    version = e.version + 1,
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, reception jsonb)
                WHERE e.id = v.id AND {entry_guard}
                """,
                (json.dumps(draft_rows, ensure_ascii=False),),
            )
            ent_written = cur.rowcount
            if auto and record_rows:
                cur.execute(
                    """
                    UPDATE open_index.records AS r
                    SET record = jsonb_set(r.record, '{reception}', v.reception, true),
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, reception jsonb)
                    WHERE r.id = v.id
                      AND coalesce(r.record->'reception'->>'reviewed_by', '') = ''
                    """,
                    (json.dumps(record_rows, ensure_ascii=False),),
                )
                rec_written = cur.rowcount

    return {"eligible": len(draft_rows), "stale_skipped": stale_skipped, "entries": ent_written, "records": rec_written}


def apply_problem_statuses(
    conn: Any,
    items: dict[str, str | dict[str, Any]],
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Transitions currently-`open` problems to `partial`/`solved`, or sets `claimed_solved: true` for `claimed-solved`."""
    rows, skipped = validate_problem_statuses(items)
    rec_updated = ent_updated = 0
    if not dry_run and rows:
        chunk = json.dumps(rows, ensure_ascii=False)
        problem_update_expr = """
            CASE
                WHEN v.status = 'claimed-solved'
                    THEN ({doc}->'problem') || jsonb_build_object('claimed_solved', true)
                WHEN v.status = 'solved'
                    THEN (({doc}->'problem') || jsonb_build_object('status', 'solved')) - 'claimed_solved'
                ELSE ({doc}->'problem') || jsonb_build_object('status', v.status)
            END
        """
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE open_index.records AS r
                SET record = jsonb_set(r.record, '{{problem}}', {problem_update_expr.format(doc='r.record')}, true),
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, status text)
                WHERE r.id = v.id AND coalesce(r.record->'problem'->>'status', '') = 'open'
                """,
                (chunk,),
            )
            rec_updated = cur.rowcount
            cur.execute(
                f"""
                UPDATE open_index.entries AS e
                SET entry = jsonb_set(e.entry, '{{problem}}', {problem_update_expr.format(doc='e.entry')}, true),
                    version = e.version + 1,
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, status text)
                WHERE e.id = v.id AND coalesce(e.entry->'problem'->>'status', '') = 'open'
                """,
                (chunk,),
            )
            ent_updated = cur.rowcount
    return {"valid": len(rows), "skipped": len(skipped), "records": rec_updated, "entries": ent_updated}


def apply_problem_prizes(
    conn: Any,
    prizes: dict[str, str],
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Backfills `problem.prize` on problems that currently have no listed prize."""
    rows = [{"id": k, "prize": v.strip()[:80]} for k, v in prizes.items() if isinstance(v, str) and v.strip()]
    rec_updated = ent_updated = 0
    if not dry_run and rows:
        chunk = json.dumps(rows, ensure_ascii=False)
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE open_index.records AS r
                SET record = jsonb_set(r.record, '{problem,prize}', to_jsonb(v.prize), true),
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, prize text)
                WHERE r.id = v.id AND coalesce(r.record->'problem'->>'prize', '') = ''
                """,
                (chunk,),
            )
            rec_updated = cur.rowcount
            cur.execute(
                """
                UPDATE open_index.entries AS e
                SET entry = jsonb_set(e.entry, '{problem,prize}', to_jsonb(v.prize), true),
                    version = e.version + 1,
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, prize text)
                WHERE e.id = v.id AND coalesce(e.entry->'problem'->>'prize', '') = ''
                """,
                (chunk,),
            )
            ent_updated = cur.rowcount
    return {"valid": len(rows), "records": rec_updated, "entries": ent_updated}


def apply_tags(
    conn: Any,
    mapping: dict[str, list[str]],
    *,
    dry_run: bool = False,
    batch_size: int = 400,
) -> dict[str, int]:
    """Backfills normalized topic tags on records/entries that currently have no tags."""
    rows = []
    for rec_id, raw_tags in mapping.items():
        cleaned = clean_tags(raw_tags)
        if cleaned:
            rows.append({"id": rec_id, "tags_str": " ".join(cleaned), "tags_json": cleaned})
    rec_updated = ent_updated = 0
    if not dry_run and rows:
        with conn.cursor() as cur:
            for i in range(0, len(rows), batch_size):
                chunk = json.dumps(rows[i : i + batch_size], ensure_ascii=False)
                cur.execute(
                    """
                    UPDATE open_index.records AS r
                    SET tags = v.tags_str,
                        record = r.record || jsonb_build_object('tags', v.tags_json),
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, tags_str text, tags_json jsonb)
                    WHERE r.id = v.id AND (r.tags IS NULL OR trim(r.tags) = '')
                    """,
                    (chunk,),
                )
                rec_updated += cur.rowcount
                cur.execute(
                    f"""
                    UPDATE open_index.entries AS e
                    SET entry = jsonb_set(
                            e.entry,
                            '{{review}}',
                            jsonb_build_object(
                                'category', coalesce(nullif(e.entry->'review'->>'category', ''), {_DEFAULT_ENTRY_CATEGORY_SQL})
                            ) || coalesce(e.entry->'review', '{{}}'::jsonb) || jsonb_build_object('tags', v.tags_json),
                            true
                        ),
                        version = e.version + 1,
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, tags_str text, tags_json jsonb)
                    WHERE e.id = v.id
                      AND coalesce(jsonb_array_length(e.entry->'tags'), 0) = 0
                      AND coalesce(jsonb_array_length(e.entry->'review'->'tags'), 0) = 0
                    """,
                    (chunk,),
                )
                ent_updated += cur.rowcount
    return {"valid": len(rows), "records": rec_updated, "entries": ent_updated}


def apply_summaries(
    conn: Any,
    mapping: dict[str, str],
    *,
    min_chars: int = 25,
    max_chars: int = 400,
    dry_run: bool = False,
    batch_size: int = 400,
) -> dict[str, int]:
    """Backfills missing summaries into `records.abstract`, `records.record.summary`, and `entries.entry.summary`."""
    rows = [
        {"id": rec_id, "summary": s.strip()[:max_chars]}
        for rec_id, s in mapping.items()
        if isinstance(s, str) and len(s.strip()) >= min_chars
    ]
    rec_updated = ent_updated = 0
    if not dry_run and rows:
        with conn.cursor() as cur:
            for i in range(0, len(rows), batch_size):
                chunk = json.dumps(rows[i : i + batch_size], ensure_ascii=False)
                cur.execute(
                    """
                    UPDATE open_index.records AS r
                    SET abstract = v.summary,
                        record = r.record || jsonb_build_object('summary', v.summary),
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, summary text)
                    WHERE r.id = v.id
                      AND (coalesce(r.record->>'summary', '') = '' OR length(trim(r.record->>'summary')) < 20)
                    """,
                    (chunk,),
                )
                rec_updated += cur.rowcount
                cur.execute(
                    """
                    UPDATE open_index.entries AS e
                    SET entry = e.entry || jsonb_build_object('summary', v.summary),
                        version = e.version + 1,
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(id text, summary text)
                    WHERE e.id = v.id
                      AND (coalesce(e.entry->>'summary', '') = '' OR length(trim(e.entry->>'summary')) < 20)
                    """,
                    (chunk,),
                )
                ent_updated += cur.rowcount
    return {"valid": len(rows), "records": rec_updated, "entries": ent_updated}


def apply_ai_models(
    conn: Any,
    mapping: dict[str, list[str]],
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Backfills canonical `ai_model_ids` ONLY on records that currently have zero model IDs.

    Never mutates existing model version mappings (`replace_models=False`, `prefer_new_ack=False`).
    """
    updates: dict[str, dict[str, Any]] = {}
    for rec_id, raw_mids in mapping.items():
        clean = [m for m in (raw_mids or []) if m in MODEL_BY_ID]
        if not clean:
            continue
        provs, mids, labels = ids_to_providers_and_labels(clean)
        if mids:
            updates[rec_id] = {
                "ai_disclosure": "declared",
                "ai_providers": provs,
                "ai_model_ids": mids,
                "ai_models": labels,
            }
    if dry_run or not updates:
        return {"valid": len(updates), "entries": 0, "records": 0, "model_rows": 0}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM open_index.records WHERE id = ANY(%s) AND coalesce(array_length(ai_model_ids, 1), 0) = 0",
            [list(updates.keys())],
        )
        safe_ids = {r[0] for r in cur.fetchall()}
    safe_updates = {k: v for k, v in updates.items() if k in safe_ids}
    ew, rw, mw = persist_updates(safe_updates, prefer_new_ack=False, replace_models=False)
    return {"valid": len(updates), "safe": len(safe_updates), "entries": ew, "records": rw, "model_rows": mw}


def apply_ai_uses(
    conn: Any,
    mapping: dict[str, list[str]],
    *,
    uses_by: str = "helium",
    dry_run: bool = False,
) -> dict[str, int]:
    """Batch-applies normalized multi-label `ai_uses` via `apply_ai_uses_batch`."""
    rows = [{"id": rec_id, "uses": normalize_ai_uses(uses or []), "uses_by": uses_by} for rec_id, uses in mapping.items()]
    nonempty = sum(1 for r in rows if r["uses"])
    if dry_run or not rows:
        return {"valid": len(rows), "nonempty": nonempty, "records": 0, "entries": 0}
    rec_updated, ent_updated = apply_ai_uses_batch(conn, rows)
    return {"valid": len(rows), "nonempty": nonempty, "records": rec_updated, "entries": ent_updated}
