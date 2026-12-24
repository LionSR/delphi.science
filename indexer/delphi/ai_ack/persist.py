"""Transactional Postgres persistence for AI disclosures, providers, and normalized model rows."""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

import psycopg
import delphi.db.store as store
from delphi.core.constants import MODEL_LABELERS

from .cache import DISCLOSURE_RANK, effective_disclosure
from .uses import classify_ai_uses
from .catalog import (
    MODEL_BY_ID,
    PROVIDERS,
    expand_index_model_ids,
    ids_to_providers_and_labels,
    normalize_declared_models,
    sort_providers,
)

_PROVIDER_NAMES: dict[str, str] = {p["id"]: p["name"] for p in PROVIDERS}


def ack_source_hash(section: str | None, quote: str | None) -> str:
    """Short stable fingerprint of an acknowledgement's (section, quote) text."""
    sec = " ".join(str(section or "").split()).strip()
    q = " ".join(str(quote or "").split()).strip()
    if not sec and not q:
        return ""
    return hashlib.sha256(f"{sec} || {q}".encode("utf-8")).hexdigest()[:16]


def _is_llm_verified(models_by: str | None) -> bool:
    val = str(models_by or "").strip().lower()
    return bool(val and val != "rules")


def merge_ai_payload(
    existing: dict[str, Any],
    payload: dict[str, Any],
    *,
    prefer_new_ack: bool = False,
    replace_models: bool = False,
    allow_downgrade: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Merges an extracted AI disclosure into an existing entry/record with monotonic precedence:
    declared > explicit_none > none_found > '' (unless `allow_downgrade=True` for explicit resync cleanup).
    Preserves LLM-verified verdicts (`ai_acknowledgement.models_by` != 'rules') across rule re-crawls
    whenever the underlying disclosure text (`source_hash`) is unchanged."""
    old_discl = effective_disclosure(existing)
    cand_discl = effective_disclosure(payload)
    old_rank = DISCLOSURE_RANK.get(old_discl, 0)
    cand_rank = DISCLOSURE_RANK.get(cand_discl, 0)

    old_ack = existing.get("ai_acknowledgement") if isinstance(existing.get("ai_acknowledgement"), dict) else None
    cand_ack = payload.get("ai_acknowledgement") if isinstance(payload.get("ai_acknowledgement"), dict) else None
    old_models_by = str((old_ack or {}).get("models_by") or "")
    cand_models_by = str((cand_ack or {}).get("models_by") or "")

    # Preserve an existing LLM-verified verdict when a deterministic rule crawl produces the exact same excerpt.
    if old_ack and _is_llm_verified(old_models_by) and not _is_llm_verified(cand_models_by) and not allow_downgrade:
        old_hash = str(old_ack.get("source_hash") or "") or ack_source_hash(old_ack.get("section"), old_ack.get("quote"))
        cand_hash = str((cand_ack or {}).get("source_hash") or "") or ack_source_hash(
            (cand_ack or {}).get("section"), (cand_ack or {}).get("quote")
        )
        if old_hash and (not cand_hash or cand_hash == old_hash):
            return dict(existing), False

    if cand_rank < old_rank and not allow_downgrade:
        out = dict(existing)
        if old_discl and out.get("ai_disclosure") != old_discl:
            out["ai_disclosure"] = old_discl
            return out, True
        return out, False

    if cand_discl in ("none_found", ""):
        out = dict(existing)
        if cand_discl == "none_found":
            out["ai_disclosure"] = "none_found"
        else:
            out.pop("ai_disclosure", None)
        if allow_downgrade:
            for k in ("ai_providers", "ai_model_ids", "ai_models", "ai_acknowledgement"):
                out.pop(k, None)
            # Keep minimal tombstone metadata for LLM-verified none_found verdicts (no quote, so UI ignores it).
            if cand_discl == "none_found" and cand_ack and _is_llm_verified(cand_models_by):
                tombstone = {
                    k: v
                    for k, v in {
                        "source": str(cand_ack.get("source") or (old_ack or {}).get("source") or "verified"),
                        "models_by": cand_models_by,
                        "source_hash": str(cand_ack.get("source_hash") or ""),
                        "extracted_at": str(cand_ack.get("extracted_at") or ""),
                    }.items()
                    if v
                }
                if tombstone.get("source"):
                    out["ai_acknowledgement"] = tombstone
        changed = any(
            out.get(k) != existing.get(k)
            for k in ("ai_disclosure", "ai_providers", "ai_model_ids", "ai_models", "ai_acknowledgement")
        )
        return out, changed

    if cand_discl == "explicit_none":
        out = dict(existing)
        out["ai_disclosure"] = "explicit_none"
        if allow_downgrade:
            for k in ("ai_providers", "ai_model_ids", "ai_models"):
                out.pop(k, None)
        new_ack = cand_ack if (cand_ack and (not old_ack or prefer_new_ack or allow_downgrade or not old_ack.get("quote"))) else old_ack
        if new_ack:
            out["ai_acknowledgement"] = new_ack
        elif allow_downgrade:
            out.pop("ai_acknowledgement", None)
        changed = any(
            out.get(k) != existing.get(k)
            for k in ("ai_disclosure", "ai_providers", "ai_model_ids", "ai_models", "ai_acknowledgement")
        )
        return out, changed

    # cand_discl == "declared"
    cand_ids = [str(x) for x in (payload.get("ai_model_ids") or []) if x in MODEL_BY_ID]
    if not cand_ids and payload.get("ai_models"):
        _, cand_ids, _ = normalize_declared_models(payload.get("ai_models") or [])

    if replace_models and (cand_ids or payload.get("ai_providers")):
        provs, mids, labels = ids_to_providers_and_labels(cand_ids)
        provs = sort_providers([*provs, *(payload.get("ai_providers") or [])])
    else:
        _, old_mids, _ = normalize_declared_models(existing.get("ai_models") or [])
        prev_ids = [str(x) for x in (existing.get("ai_model_ids") or []) if x in MODEL_BY_ID]
        provs, mids, labels = ids_to_providers_and_labels([*cand_ids, *prev_ids, *old_mids])
        provs = sort_providers([*provs, *(payload.get("ai_providers") or []), *(existing.get("ai_providers") or [])])

    new_ack = old_ack
    if cand_ack:
        if _is_llm_verified(cand_models_by):
            merged_ack = dict(old_ack or {})
            merged_ack.update({k: v for k, v in cand_ack.items() if v not in (None, "")})
            if not merged_ack.get("source_hash"):
                if sh := ack_source_hash(merged_ack.get("section"), merged_ack.get("quote")):
                    merged_ack["source_hash"] = sh
            new_ack = merged_ack
        elif not old_ack or prefer_new_ack or old_discl == "explicit_none":
            new_ack = cand_ack
        elif not old_ack.get("quote") and cand_ack.get("quote"):
            new_ack = cand_ack
        elif old_ack.get("source") in ("hexagon_tools", "metadata", "github_contributors") and cand_ack.get("source") in (
            "arxiv_html", "arxiv_tex", "hexagon_provenance", "readme", "github_commits", "formalization_yaml"
        ):
            new_ack = cand_ack
        elif old_ack.get("source") == "formalization_yaml" and cand_ack.get("source") in (
            "arxiv_html", "arxiv_tex", "readme", "github_commits"
        ):
            new_ack = cand_ack

    out = dict(existing)
    if cand_discl:
        out["ai_disclosure"] = cand_discl
    if provs:
        out["ai_providers"] = provs
    if mids:
        out["ai_model_ids"] = mids[:16]
    elif replace_models:
        out.pop("ai_model_ids", None)
    if labels:
        out["ai_models"] = labels[:16]
    elif replace_models:
        out.pop("ai_models", None)
    if new_ack:
        new_ack = dict(new_ack)
        quote = str(new_ack.get("quote") or "")
        old_quote = str((old_ack or {}).get("quote") or "")
        # Preserve an existing LLM classification when the quote did not change.
        if (
            old_ack
            and old_ack.get("uses_by") in MODEL_LABELERS
            and quote == old_quote
            and isinstance(old_ack.get("uses"), list)
        ):
            new_ack["uses"] = old_ack["uses"]
            new_ack["uses_by"] = old_ack["uses_by"]
        elif quote and not new_ack.get("uses"):
            uses = classify_ai_uses(quote)
            if uses:
                new_ack["uses"] = uses
                new_ack["uses_by"] = "rules"
        out["ai_acknowledgement"] = new_ack

    changed = any(
        out.get(k) != existing.get(k)
        for k in ("ai_disclosure", "ai_providers", "ai_model_ids", "ai_models", "ai_acknowledgement")
    )
    return out, changed


def normalized_model_rows(rid: str, provs: list[str], mids: list[str]) -> list[tuple[str, str, str, str, str, str, str]]:
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    for mid in mids:
        m = MODEL_BY_ID.get(mid)
        if m:
            rows.append((rid, mid, m["provider"], m.get("family") or "", m.get("version") or "", m["label"], m["kind"]))
    if not rows:
        for p in provs:
            rows.append((rid, p, p, p, "", _PROVIDER_NAMES.get(p, p), "model"))
    return rows


def _prepare_entry_batch(
    c: Any,
    batch_ids: list[str],
    updates: dict[str, dict[str, Any]],
    *,
    prefer_new_ack: bool,
    replace_models: bool,
    allow_downgrade: bool = False,
) -> tuple[list[str], list[int], list[str]]:
    entry_rows = c.execute(
        "SELECT id, version, entry FROM open_index.entries WHERE id = ANY(%s)",
        [batch_ids],
    ).fetchall()
    e_ids: list[str] = []
    e_vers: list[int] = []
    e_jsons: list[str] = []
    for rid, ver, entry in entry_rows:
        if not isinstance(entry, dict):
            continue
        merged, changed = merge_ai_payload(
            entry,
            updates[rid],
            prefer_new_ack=prefer_new_ack,
            replace_models=replace_models,
            allow_downgrade=allow_downgrade,
        )
        if not changed:
            continue
        try:
            data = store.checked(rid, merged)
        except ValueError as err:
            print(f"  [skip entry {rid}] {err}", file=sys.stderr)
            continue
        e_ids.append(rid)
        e_vers.append(int(ver))
        e_jsons.append(json.dumps(data.obj, ensure_ascii=False))
    return e_ids, e_vers, e_jsons


def _prepare_record_batch(
    c: Any,
    batch_ids: list[str],
    updates: dict[str, dict[str, Any]],
    *,
    has_model_ids_col: bool,
    has_disclosure_col: bool,
    has_rel_table: bool,
    prefer_new_ack: bool,
    replace_models: bool,
    allow_downgrade: bool = False,
) -> tuple[list[list[str]], list[str], list[list[str]]]:
    sel_mids = "ai_model_ids" if has_model_ids_col else "'{}'::text[]"
    sel_discl = "ai_disclosure" if has_disclosure_col else "''::text"
    rec_rows = c.execute(
        f"SELECT id, record, ai_providers, {sel_mids}, {sel_discl} FROM open_index.records WHERE id = ANY(%s)",
        [batch_ids],
    ).fetchall()

    r_cols: list[list[str]] = [[] for _ in range(6)]  # ids, provs_json, mids_json, discls, recs, hashes
    rel_ids_to_sync: list[str] = []
    rel_cols: list[list[str]] = [[] for _ in range(7)]

    for rid, rec, cur_provs, cur_mids, cur_discl in rec_rows:
        if not isinstance(rec, dict):
            continue
        merged, changed = merge_ai_payload(
            rec,
            updates[rid],
            prefer_new_ack=prefer_new_ack,
            replace_models=replace_models,
            allow_downgrade=allow_downgrade,
        )
        col_provs = sort_providers(merged.get("ai_providers") or [])
        canon_mids = [m for m in (merged.get("ai_model_ids") or []) if m in MODEL_BY_ID]
        idx_mids = expand_index_model_ids(canon_mids)
        col_discl = effective_disclosure(merged)

        if has_rel_table and (col_provs or list(cur_provs or [])):
            rel_ids_to_sync.append(rid)
            for row in normalized_model_rows(rid, col_provs, canon_mids):
                for i, val in enumerate(row):
                    rel_cols[i].append(val)

        if (
            not changed
            and list(cur_provs or []) == col_provs
            and list(cur_mids or []) == idx_mids
            and (not has_disclosure_col or str(cur_discl or "") == col_discl)
        ):
            continue
        rec_json = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
        content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
        for col, val in zip(
            r_cols,
            (rid, json.dumps(col_provs), json.dumps(idx_mids), col_discl, rec_json, content_hash),
        ):
            col.append(val)

    return r_cols, rel_ids_to_sync, rel_cols


def persist_updates(
    updates: dict[str, dict[str, Any]],
    *,
    prefer_new_ack: bool = False,
    replace_models: bool = False,
    allow_downgrade: bool = False,
    batch_size: int = 400,
) -> tuple[int, int, int]:
    """Bulk-writes extracted AI metadata and 3-state disclosures to entries, records, and record_ai_models via unnest()."""
    if not updates:
        return 0, 0, 0
    ids = sorted(updates.keys())
    for attempt in range(2):
        try:
            c = store.conn()
            has_model_ids_col = store.has_column(c, "records", "ai_model_ids")
            has_disclosure_col = store.has_column(c, "records", "ai_disclosure")
            has_rel_table = bool(c.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = 'open_index' AND table_name = 'record_ai_models'"
            ).fetchone())
            break
        except psycopg.OperationalError:
            store.reset()
            if attempt == 1:
                raise

    entries_written = records_written = model_rows_written = 0

    for start in range(0, len(ids), batch_size):
        batch_ids = ids[start : start + batch_size]
        for attempt in range(2):
            try:
                c = store.conn()
                e_ids, e_vers, e_jsons = _prepare_entry_batch(
                    c,
                    batch_ids,
                    updates,
                    prefer_new_ack=prefer_new_ack,
                    replace_models=replace_models,
                    allow_downgrade=allow_downgrade,
                )
                r_cols, rel_ids_to_sync, rel_cols = _prepare_record_batch(
                    c,
                    batch_ids,
                    updates,
                    has_model_ids_col=has_model_ids_col,
                    has_disclosure_col=has_disclosure_col,
                    has_rel_table=has_rel_table,
                    prefer_new_ack=prefer_new_ack,
                    replace_models=replace_models,
                    allow_downgrade=allow_downgrade,
                )
                r_ids, r_provs_json, r_mids_json, r_discls, r_recs, r_hashes = r_cols

                ew_batch = rw_batch = mw_batch = 0
                with c.transaction(), c.cursor() as cur:
                    if e_ids:
                        cur.execute(
                            """
                            UPDATE open_index.entries AS e
                            SET entry = u.entry::jsonb, version = e.version + 1, updated_at = now()
                            FROM unnest(%s::text[], %s::int[], %s::text[]) AS u(id, ver, entry)
                            WHERE e.id = u.id AND e.version = u.ver
                            """,
                            [e_ids, e_vers, e_jsons],
                        )
                        ew_batch += cur.rowcount

                    if r_ids:
                        set_clauses = [
                            "ai_providers = ARRAY(SELECT jsonb_array_elements_text(u.provs::jsonb))",
                            "record = u.rec::jsonb",
                            "content_hash = u.chash",
                        ]
                        col_names = ["id", "provs", "rec", "chash"]
                        col_types = ["%s::text[]"] * 4
                        params: list[Any] = [r_ids, r_provs_json, r_recs, r_hashes]
                        if has_model_ids_col:
                            set_clauses.append("ai_model_ids = ARRAY(SELECT jsonb_array_elements_text(u.mids::jsonb))")
                            col_names.append("mids")
                            col_types.append("%s::text[]")
                            params.append(r_mids_json)
                        if has_disclosure_col:
                            set_clauses.append("ai_disclosure = u.discl")
                            col_names.append("discl")
                            col_types.append("%s::text[]")
                            params.append(r_discls)
                        cur.execute(
                            f"""
                            UPDATE open_index.records AS r
                            SET {', '.join(set_clauses)}
                            FROM unnest({', '.join(col_types)}) AS u({', '.join(col_names)})
                            WHERE r.id = u.id
                            """,
                            params,
                        )
                        rw_batch += cur.rowcount

                    if has_rel_table and rel_ids_to_sync:
                        cur.execute(
                            "DELETE FROM open_index.record_ai_models WHERE record_id = ANY(%s)",
                            [rel_ids_to_sync],
                        )
                        if rel_cols[0]:
                            cur.execute(
                                """
                                INSERT INTO open_index.record_ai_models (record_id, model_id, provider, family, version, label, kind)
                                SELECT * FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[])
                                ON CONFLICT (record_id, model_id) DO NOTHING
                                """,
                                rel_cols,
                            )
                            mw_batch += len(rel_cols[0])
                entries_written += ew_batch
                records_written += rw_batch
                model_rows_written += mw_batch
                break
            except psycopg.OperationalError:
                store.reset()
                if attempt == 1:
                    raise

    return entries_written, records_written, model_rows_written
