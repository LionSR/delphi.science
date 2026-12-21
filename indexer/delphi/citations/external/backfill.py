"""Backfill and automatic indexing commands for formalized arXiv targets, citing arXiv papers, and cited targets."""

from __future__ import annotations

import argparse
import re
import sys
from typing import Any

from psycopg.types.json import Jsonb

import delphi.citations.software as SW
import delphi.common as CC
import delphi.db.store as store
import delphi.manifests as RP
import delphi.sources as S
from delphi.citations.external import facade_attr
from delphi.citations.external.arxiv_promote import (
    MONOREPO_ROOTS,
    _PROMOTABLE_AI_SOURCES,
    _append_formalized_by_entry,
    _collect_unlinked_formalizes,
    _resolve_arxiv_targets,
    _upsert_promoted_entry,
    citing_arxiv_id_from_key,
    fetch_arxiv_batch,
    promotable_ai_target,
    promote_arxiv_targets,
)


def _build_backfill_repro_row(
    *,
    target_id: str,
    src_id: str,
    src_source: str,
    src_title: str,
    src_url: str,
    src_verified: bool,
    rel: str,
) -> dict[str, Any]:
    """Builds a formal reproduction row emitted during `backfill-formalized-arxiv`."""
    is_direct = rel != "adapts"
    mark_ver = is_direct and src_source == "palomar" and src_verified
    if src_source == "palomar":
        plat, plat_label, art_label = "palomar", "Palomar", "Palomar entry"
        if not is_direct:
            outcome = "partial"
            cov = f"Palomar adaptation “{src_title[:110]}” (formalizes a variant rather than the statement as written)"
        elif src_verified:
            outcome = "reproduced"
            cov = f"Palomar entry “{src_title[:120]}”: Lean 4 proof kernel-checked at a pinned commit"
        else:
            outcome = "partial"
            cov = f"Palomar entry “{src_title[:120]}”"
    else:
        plat = "github"
        plat_label = src_id[7:].replace("__", "/", 1) if src_id.startswith("github/") else src_title[:60]
        art_label = "Lean source"
        outcome = "partial"
        cov = f"Lean 4 {'adaptation' if not is_direct else 'formalization'} in {plat_label}"
    return {
        "target_id": target_id,
        "source_record_id": src_id,
        "library_id": src_id if src_source in ("github", "lean") else None,
        "artifact_url": src_url,
        "coverage": cov[:240],
        "outcome": outcome,
        "metrics": {
            "kind": "formal",
            "platform": plat,
            "platform_label": plat_label,
            "artifact_label": art_label,
            "relationship": rel,
            "status": "checked" if mark_ver else ("adapted" if not is_direct else "linked"),
            "evidence": [src_source],
            "sync": "formalizes-backfill",
        },
        "source_kind": "manifest",
        "verified": bool(mark_ver),
    }


def _rewrite_formalizes_entries(
    form_list: list[dict[str, Any]],
    allowed_aids: set[str],
    resolved_targets: dict[str, tuple[str, str]],
    skip_targets: set[str] | frozenset[str],
) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]], bool]:
    """Links unlinked `arxiv:` items inside a `formalizes[]` list to resolved canonical records."""
    cc = facade_attr("CC", CC)
    changed = False
    new_form: list[dict[str, Any]] = []
    matched_targets: list[tuple[str, str, str]] = []
    for elem in form_list:
        if not isinstance(elem, dict):
            continue
        item_copy = dict(elem)
        if not item_copy.get("record"):
            m = re.match(r"^arxiv:(.+)$", str(item_copy.get("identifier") or "").strip(), re.IGNORECASE)
            if m:
                aid = cc.strip_arxiv_version(m.group(1))
                if aid in allowed_aids and f"arxiv/{aid}" in resolved_targets:
                    tgt_id, tgt_title = resolved_targets[f"arxiv/{aid}"]
                    if tgt_id in skip_targets:
                        new_form.append(item_copy)
                        continue
                    rel = str(item_copy.get("relationship") or "formalizes").strip().lower()
                    rel = rel if rel in ("formalizes", "adapts") else "formalizes"
                    item_copy["record"] = tgt_id
                    item_copy.setdefault("title", tgt_title)
                    matched_targets.append((tgt_id, tgt_title, rel))
                    changed = True
        new_form.append(item_copy)
    return new_form, matched_targets, changed


def _apply_formalize_crosslink(
    cur: Any,
    *,
    src_id: str,
    src_source: str,
    src_title: str,
    src_url: str,
    src_verified: bool,
    src_pub: Any,
    new_form: list[dict[str, Any]],
    matched_targets: list[tuple[str, str, str]],
    existing_rich: set[tuple[str, str]],
    resolver: Any,
) -> tuple[int, int, list[dict[str, Any]]]:
    """Writes bidirectional formalization cross-links and returns (targets_updated, repros_upserted, cit_rows)."""
    cc = facade_attr("CC", CC)
    store_mod = facade_attr("store", store)
    append_fn = facade_attr("_append_formalized_by_entry", _append_formalized_by_entry)
    build_repro = facade_attr("_build_backfill_repro_row", _build_backfill_repro_row)

    cur.execute(
        "UPDATE open_index.records SET record = jsonb_set(record, '{formalizes}', %s::jsonb) WHERE id = %s",
        [Jsonb(new_form), src_id],
    )
    is_formal_proof = src_source in ("palomar", "github", "lean")
    targets_updated = repros_upserted = 0
    cit_rows: list[dict[str, Any]] = []
    for tgt_id, _, rel in matched_targets:
        is_direct = rel != "adapts"
        mark_formal = is_formal_proof and is_direct
        mark_ver = mark_formal and src_source == "palomar" and src_verified
        targets_updated += append_fn(
            cur,
            target_id=tgt_id,
            src_id=src_id,
            src_title=src_title,
            mark_formal=mark_formal,
            mark_ver=mark_ver,
        )
        if not (is_formal_proof and src_url):
            continue
        if mark_formal:
            store_mod.add_record_formalization(cur, tgt_id, src_url, mark_verified=bool(mark_ver))
        if (tgt_id, src_id) not in existing_rich:
            repros_upserted += cc.upsert_reproductions(
                [build_repro(
                    target_id=tgt_id,
                    src_id=src_id,
                    src_source=src_source,
                    src_title=src_title,
                    src_url=src_url,
                    src_verified=src_verified,
                    rel=rel,
                )],
                cursor=cur,
                only_overwrite_sync="formalizes-backfill",
            )
        cit_rows.append({
            "citing_key": src_id,
            "citing_id": src_id,
            "citing_source": src_source,
            "cited_id": tgt_id,
            "relation": rel,
            "same_group": resolver.same_group(src_id, tgt_id),
            "eligible": True,
            "evidence_url": src_url,
            "extractor": "formalizes_backfill",
            "confidence": 1.0,
            "context": "",
            "cited_at": src_pub.isoformat() if hasattr(src_pub, "isoformat") else (src_pub or None),
        })
    return targets_updated, repros_upserted, cit_rows


def cmd_backfill_formalized_arxiv(args: argparse.Namespace) -> int:
    """Promotes unindexed arXiv papers named in `formalizes[]` (Palomar, GitHub Lean, Formal Conjectures) and cross-links both directions."""
    store_mod = facade_attr("store", store)
    cc = facade_attr("CC", CC)
    collect_fn = facade_attr("_collect_unlinked_formalizes", _collect_unlinked_formalizes)
    promote_fn = facade_attr("promote_arxiv_targets", promote_arxiv_targets)
    resolve_fn = facade_attr("_resolve_arxiv_targets", _resolve_arxiv_targets)

    conn = store_mod.conn()
    limit = int(getattr(args, "limit", 500) or 500)
    dry_run = bool(getattr(args, "dry_run", False))

    links, aids_ordered = collect_fn(conn, limit=limit)
    allowed_aids = set(aids_ordered)
    promoted = promote_fn(conn, aids_ordered, added_by="harvest:formalized-target", dry_run=dry_run)
    resolved_targets = resolve_fn(conn, aids_ordered, promoted)

    if dry_run:
        print(
            f"[dry-run] backfill-formalized-arxiv: {len(aids_ordered)} unlinked arXiv targets across {len(links)} records; "
            f"would promote {len(promoted)} new arXiv papers."
        )
        for it in promoted[:15]:
            print(f"  [dry-run] + {it['id']} — {it['title'][:75]}")
        return 0

    from delphi.citations.resolver import load_resolver

    rp = facade_attr("RP", RP)
    resolver = CC.facade_attr("citations", "load_resolver", load_resolver)()
    existing_rich = cc.existing_rich_formal_pairs(conn, fallback_syncs=("lean-links", "formalizes-backfill"))
    crosslinked_src = crosslinked_tgt = repro_upserted = cit_upserted = 0
    cit_rows: list[dict[str, Any]] = []

    for src_id, src_source, src_title, src_url, src_verified, src_pub, form_list, _ in links:
        new_form, matched_targets, changed = _rewrite_formalizes_entries(
            form_list, allowed_aids, resolved_targets, rp.SKIP_FORMALIZE_TARGETS,
        )
        if not changed:
            continue
        with conn.cursor() as cur:
            crosslinked_src += 1
            tgts, repros, row_cits = _apply_formalize_crosslink(
                cur,
                src_id=src_id,
                src_source=src_source,
                src_title=src_title,
                src_url=src_url,
                src_verified=src_verified,
                src_pub=src_pub,
                new_form=new_form,
                matched_targets=matched_targets,
                existing_rich=existing_rich,
                resolver=resolver,
            )
            crosslinked_tgt += tgts
            repro_upserted += repros
            cit_rows.extend(row_cits)

    if cit_rows:
        cit_upserted = cc.upsert_citations(cit_rows, mode="enrich", dry_run=dry_run)

    print(
        f"backfill-formalized-arxiv: promoted {len(promoted)} new arXiv papers; "
        f"cross-linked {crosslinked_src} formalizing records -> {crosslinked_tgt} targets "
        f"({repro_upserted} formal reproduction rows, {cit_upserted} citation edges).",
        flush=True,
    )
    return 0


def _query_unindexed_citing_arxiv_keys(conn: Any, target_sources: list[str], limit: int) -> list[str]:
    """Queries unindexed citing `arxiv/<id>` keys that cite AI/formal/code works."""
    store_mod = facade_attr("store", store)
    elig_sql = "AND c.eligible" if store_mod.has_column(conn, "citations", "eligible") else ""
    rows = conn.execute(
        f"""
        SELECT DISTINCT c.citing_key
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE c.citing_source = 'arxiv'
          AND c.citing_id IS NULL
          {elig_sql}
          AND (r.source = ANY(%s) OR r.origin = 'ai-generated')
        ORDER BY c.citing_key DESC
        LIMIT %s
        """,
        [target_sources, limit],
    ).fetchall()
    return [r[0] for r in rows if citing_arxiv_id_from_key(r[0])]


def _partition_existing_citing_keys(conn: Any, keys: list[str], *, dry_run: bool) -> tuple[list[str], int]:
    """Backfills `citations.citing_id` for already-indexed keys and returns (keys_to_fetch, backfilled_count)."""
    existing = {r[0] for r in conn.execute("SELECT id FROM open_index.records WHERE id = ANY(%s)", [keys]).fetchall()}
    to_fetch_keys: list[str] = []
    backfilled = 0
    for key in keys:
        if key in existing:
            if not dry_run:
                conn.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [key, key])
            backfilled += 1
        else:
            to_fetch_keys.append(key)
    return to_fetch_keys, backfilled


def _index_citing_arxiv_keys(
    conn: Any,
    to_fetch_keys: list[str],
    fetched: dict[str, dict[str, Any]],
    *,
    day: str,
    dry_run: bool,
) -> tuple[int, int]:
    """Converts fetched arXiv entries into indexed records and links their citing edges."""
    from delphi.index import to_item as _to_item

    to_item_fn = CC.facade_attr("index", "to_item", _to_item)
    upsert_entry = facade_attr("_upsert_promoted_entry", _upsert_promoted_entry)
    added = failed = 0
    for key in to_fetch_keys:
        aid = citing_arxiv_id_from_key(key)
        raw = fetched.get(aid or "")
        if not raw:
            print(f"  skip {key}: not returned by arXiv API", file=sys.stderr)
            failed += 1
            continue
        entry = {**raw, "added": day, "added_by": "harvest:citing-ai", "refreshed": day}
        item = to_item_fn(entry)
        if not item:
            continue
        if dry_run:
            print(f"  [dry-run] would index {item['id']} — {item['title'][:75]}")
            added += 1
            continue
        with conn.cursor() as cur:
            upsert_entry(cur, entry, item)
            cur.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [item["id"], key])
        added += 1
        print(f"  + indexed {item['id']} ({item.get('subject') or item.get('domain') or 'arxiv'}) — {item['title'][:70]}", flush=True)
    return added, failed


def cmd_index_citing_arxiv(args: argparse.Namespace) -> int:
    """Promotes unindexed human arXiv papers that cite AI/formal/code works into open_index.entries + open_index.records."""
    store_mod = facade_attr("store", store)
    s_mod = facade_attr("S", S)
    fetch_batch_fn = facade_attr("fetch_arxiv_batch", fetch_arxiv_batch)

    target_sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    conn = store_mod.conn()
    keys = _query_unindexed_citing_arxiv_keys(conn, target_sources, args.limit)
    print(f"Found {len(keys)} unindexed arXiv papers citing AI/formal/code works.", flush=True)
    if not keys:
        return 0

    to_fetch_keys, backfilled = _partition_existing_citing_keys(conn, keys, dry_run=bool(args.dry_run))
    aids = [aid for k in to_fetch_keys if (aid := citing_arxiv_id_from_key(k))]
    fetched = fetch_batch_fn(aids)
    added, failed = _index_citing_arxiv_keys(conn, to_fetch_keys, fetched, day=s_mod.today(), dry_run=bool(args.dry_run))
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} newly indexed, {backfilled} backfilled, {failed} failed.")
    return 0


def _query_cited_ai_candidates(conn: Any, *, min_citations: int, limit: int) -> list[tuple[str, int, tuple[str, str]]]:
    """Queries unindexed AI/formal/software targets from `open_index.record_references`."""
    promotable_fn = facade_attr("promotable_ai_target", promotable_ai_target)
    rows = conn.execute(
        """
        SELECT target_id, count(DISTINCT citing_id)::int AS n_citing
        FROM open_index.record_references
        WHERE resolved_id IS NULL
          AND target_id IS NOT NULL
          AND split_part(target_id, '/', 1) = ANY(%s)
        GROUP BY target_id
        HAVING count(DISTINCT citing_id) >= %s
        ORDER BY n_citing DESC, target_id
        LIMIT %s
        """,
        [_PROMOTABLE_AI_SOURCES, min_citations, limit * 2],
    ).fetchall()
    return [(tid, n, pair) for tid, n in rows if (pair := promotable_fn(tid))][:limit]


def _load_existing_same_as(conn: Any) -> set[str]:
    """Loads all live `same_as` alias IDs currently attached to indexed records."""
    return {
        r[0]
        for r in conn.execute(
            """
            SELECT elem
            FROM open_index.records r,
                 LATERAL jsonb_array_elements_text(
                   CASE WHEN jsonb_typeof(r.record->'same_as') = 'array'
                     THEN r.record->'same_as' ELSE '[]'::jsonb END
                 ) AS elem
            WHERE NOT r.gone AND r.record ? 'same_as'
            """
        ).fetchall()
    }


def _is_filtered_github_raw(raw: dict[str, Any]) -> tuple[bool, str]:
    """Returns `(should_skip, repo_slug)` for fetched GitHub metadata representing non-research/monorepo/profile repos."""
    cc = facade_attr("CC", CC)
    sw = facade_attr("SW", SW)
    monorepo_roots = facade_attr("MONOREPO_ROOTS", MONOREPO_ROOTS)
    repo_slug = raw["key"].replace("__", "/", 1)
    owner_part, repo_part = repo_slug.split("/", 1)
    filtered = (
        repo_slug.lower() in monorepo_roots
        or repo_slug.lower() in sw.LEAN_STDLIB_REPOS
        or owner_part.lower() == repo_part.lower()
        or cc.is_non_research_github_repo(
            repo_slug,
            title=str(raw.get("title") or ""),
            description=str(raw.get("summary") or ""),
            topics=raw.get("tags") or (),
            has_citation_cff=bool(raw.get("citation_cff")),
        )
    )
    return filtered, repo_slug


def _alias_existing_canonical_record(
    conn: Any,
    tid: str,
    canon_id: str,
    n_citing: int,
    *,
    dry_run: bool,
) -> tuple[bool, bool]:
    """If `canon_id` is already indexed, attaches `tid` to its `same_as` list. Returns `(handled, aliased)`."""
    store_mod = facade_attr("store", store)
    existing_loaded = store_mod.get(canon_id)
    if not existing_loaded:
        return False, False
    if dry_run:
        print(f"  [dry-run] would alias {tid} -> {canon_id} (cited by {n_citing})")
        return True, True
    ref, ex_entry = existing_loaded
    new_same = list(dict.fromkeys([*(ex_entry.get("same_as") or []), tid]))
    if ex_entry.get("same_as") != new_same:
        import delphi.core.schema as S_

        entry_props = set(S_.SPEC["components"]["schemas"]["Entry"]["properties"])
        clean_ex = {k: v for k, v in {**ex_entry, "same_as": new_same}.items() if k in entry_props}
        store_mod.save(ref, clean_ex)
        with conn.cursor() as cur:
            row_rec = cur.execute("SELECT record FROM open_index.records WHERE id = %s", [canon_id]).fetchone()
            if row_rec:
                rec_copy = {**dict(row_rec[0]), "same_as": new_same}
                store_mod.upsert_record(cur, rec_copy, update=True)
        print(f"  ~ aliased {tid} -> {canon_id} (cited by {n_citing})", flush=True)
        return True, True
    return True, False


def cmd_index_cited_ai(args: argparse.Namespace) -> int:
    """Auto-indexes unindexed AI/formal/software targets cited by records (including normal papers), then resolves those edges."""
    from delphi.citations.storage import cmd_resolve
    from delphi.index import to_item as _to_item

    to_item_fn = CC.facade_attr("index", "to_item", _to_item)
    cmd_resolve_fn = CC.facade_attr("citations", "cmd_resolve", cmd_resolve)

    store_mod = facade_attr("store", store)
    s_mod = facade_attr("S", S)
    upsert_entry = facade_attr("_upsert_promoted_entry", _upsert_promoted_entry)

    conn = store_mod.conn()
    candidates = _query_cited_ai_candidates(conn, min_citations=args.min_citations, limit=args.limit)
    print(f"Found {len(candidates)} unindexed AI/formal/software targets cited >= {args.min_citations} time(s).", flush=True)
    if not candidates:
        return 0
    existing_same = _load_existing_same_as(conn)
    day = s_mod.today()
    added = aliased = failed = skipped = 0
    for tid, n_citing, (src, key) in candidates:
        if tid in existing_same or conn.execute("SELECT 1 FROM open_index.records WHERE id = %s", [tid]).fetchone():
            continue
        try:
            raw = s_mod.BY_NAME[src].fetch(key)
        except (s_mod.NotFound, s_mod.SourceError) as err:
            print(f"  skip {tid}: {err}", file=sys.stderr)
            failed += 1
            continue
        if src == "github":
            should_skip, repo_slug = _is_filtered_github_raw(raw)
            if should_skip:
                skipped += 1
                print(f"  skip {tid} -> {repo_slug}: non-research/monorepo/profile GitHub repo", flush=True)
                continue
        canon_id = f"{src}/{raw['key']}"
        if canon_id != tid:
            raw["same_as"] = list(dict.fromkeys([*(raw.get("same_as") or []), tid]))
            handled, did_alias = _alias_existing_canonical_record(
                conn, tid, canon_id, n_citing, dry_run=bool(args.dry_run),
            )
            if handled:
                if did_alias:
                    aliased += 1
                continue
        entry = {**raw, "added": day, "added_by": "harvest:cited-ai", "refreshed": day}
        item = to_item_fn(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} (cited by {n_citing}) — {item['title'][:70]}")
            added += 1
            continue
        with conn.cursor() as cur:
            upsert_entry(cur, entry, item)
        added += 1
        print(f"  + indexed {item['id']} (cited by {n_citing}) — {item['title'][:70]}", flush=True)
    if (added or aliased) and not args.dry_run:
        cmd_resolve_fn(argparse.Namespace(dry_run=False))
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} cited AI/formal targets indexed, {aliased} redirected aliases added, {skipped} filtered, {failed} failed.")
    return 0


def _query_cited_arxiv_ids(conn: Any, *, min_cites: int, limit: int) -> list[str]:
    """Queries heavily cited, unresolved `arxiv/<id>` targets from `open_index.record_references`."""
    rows = conn.execute(
        """
        SELECT target_id, count(DISTINCT citing_id)::int AS n_citing
        FROM open_index.record_references
        WHERE resolved_id IS NULL AND target_id LIKE 'arxiv/%%'
        GROUP BY target_id
        HAVING count(DISTINCT citing_id) >= %s
        ORDER BY n_citing DESC, target_id
        LIMIT %s
        """,
        [min_cites, limit],
    ).fetchall()
    return [aid for tid, _ in rows if (aid := citing_arxiv_id_from_key(tid))]


def cmd_index_cited_arxiv(args: argparse.Namespace) -> int:
    """Auto-indexes unindexed arXiv papers heavily cited in open_index.record_references, then resolves those edges."""
    from delphi.citations.storage import cmd_resolve

    cmd_resolve_fn = CC.facade_attr("citations", "cmd_resolve", cmd_resolve)

    store_mod = facade_attr("store", store)
    promote_fn = facade_attr("promote_arxiv_targets", promote_arxiv_targets)
    conn = store_mod.conn()
    min_cites = max(1, int(getattr(args, "min_citations", 5) or 5))
    limit = max(1, int(getattr(args, "limit", 500) or 500))
    dry_run = bool(getattr(args, "dry_run", False))
    aids = _query_cited_arxiv_ids(conn, min_cites=min_cites, limit=limit)
    print(f"Found {len(aids)} unindexed arXiv targets cited >= {min_cites} time(s).", flush=True)
    if not aids:
        return 0
    promoted = promote_fn(conn, aids, added_by="harvest:cited-arxiv", dry_run=dry_run)
    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}Promoted {len(promoted)} cited arXiv papers.", flush=True)
    if promoted and not dry_run:
        cmd_resolve_fn(argparse.Namespace(dry_run=False))
    return 0
