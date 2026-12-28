"""Crawls records for AI declarations: other registries, arXiv papers, and what is already cached."""

from __future__ import annotations

import datetime as dt
import functools
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

import delphi.core as CC
import delphi.db.store as store
from delphi.ai_ack.arxiv import (
    CURATED_ARXIV_AI_DISCLOSURES,
    discover_arxiv_comment_candidates,
    discover_cohort_arxiv_candidates,
    discover_inspire_arxiv_candidates,
    discover_local_arxiv_candidates,
    filter_candidates_by_date,
    inspect_arxiv_paper,
)
from delphi.ai_ack.cache import ai_cache, arxiv_cit_cache, cache_root, effective_disclosure, set_cache_root
from delphi.ai_ack.catalog import (
    ids_to_providers_and_labels,
    is_prerelease_model,
    match_free_text_models,
    model_release_date,
    normalize_declared_models,
    sort_providers,
)
from delphi.ai_ack.persist import persist_updates
from delphi.ai_ack.registries import extract_for_non_arxiv_record
from delphi.ai_ack.registry_common import extract_hexagon_cached_map, extract_palomar_cached_map
from delphi.ai_ack.verify import (
    apply_verifications,
    build_review_item,
    check_verdict,
    parse_verification_items,
    promote_learned_aliases,
    review_reasons,
    summarize_candidates,
    system_prompt,
)

DEFAULT_NON_ARXIV_SOURCES = [
    "hexagon", "aixiv-online", "openai-math", "anthropic-science", "anthropic-crypto-notes", "cogentic",
    "yang-mills-group", "palomar", "app", "lean", "github", "zenodo",
]


def crawl_non_arxiv(
    *,
    sources: str = "",
    days: int = 0,
    limit: int = 0,
    workers: int = 6,
    skip_checked: bool = False,
    fetch_readmes: bool = False,
    offline: bool = False,
    refresh: bool = False,
    dry_run: bool = False,
) -> int:
    c = store.conn()
    sources = [s.strip() for s in sources.split(",") if s.strip()] if sources else DEFAULT_NON_ARXIV_SOURCES
    print("Loading local caches (hexagon, palomar)...", flush=True)
    hex_cache = extract_hexagon_cached_map() if "hexagon" in sources else {}
    pal_cache = extract_palomar_cached_map() if "palomar" in sources else {}
    print(f"  cached hexagon={len(hex_cache)}, palomar={len(pal_cache)}", flush=True)

    has_discl = store.has_column(c, "records", "ai_disclosure")
    skip_clause = (
        " AND (ai_disclosure = '' OR (source = 'anthropic-science' AND ai_model_ids = ARRAY['claude']))"
        if (skip_checked and has_discl)
        else ""
    )
    params: list[Any] = [sources]
    days_clause = ""
    if days > 0:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
        days_clause = " AND (added_at >= %s OR updated_at >= %s)"
        params.extend([cutoff, cutoff])
    rows = c.execute(
        f"""
        SELECT id, source, record
        FROM open_index.records
        WHERE source = ANY(%s) AND NOT gone AND NOT (record ? 'problem'){skip_clause}{days_clause}
        ORDER BY added_at DESC NULLS LAST, updated_at DESC NULLS LAST, source, id
        """ + (f" LIMIT {int(limit)}" if limit else ""),
        params,
    ).fetchall()
    workers = max(1, workers or 1)
    print(f"Scanning {len(rows)} non-arXiv records across {sources} (workers={workers})...", flush=True)

    updates: dict[str, dict[str, Any]] = {}
    pending_flush: dict[str, dict[str, Any]] = {}
    by_source: dict[str, int] = {}
    by_state: dict[str, int] = {}
    by_provider: dict[str, int] = {}
    by_model: dict[str, int] = {}
    done = total_ew = total_rw = total_mw = 0
    allow_net = not offline
    fetch_rm = fetch_readmes

    def _work_one(row: tuple[Any, Any, Any]) -> tuple[str, str, dict[str, Any] | None]:
        rid, src, rec = row
        if not isinstance(rec, dict):
            return str(rid), str(src), None
        return str(rid), str(src), extract_for_non_arxiv_record(
            {**rec, "id": rid, "source": src},
            hex_cache=hex_cache,
            pal_cache=pal_cache,
            allow_network=allow_net,
            fetch_readmes=fetch_rm,
        )

    def _record_result(rid: str, src: str, payload: dict[str, Any] | None) -> None:
        nonlocal done, total_ew, total_rw, total_mw
        done += 1
        if payload:
            updates[rid] = payload
            pending_flush[rid] = payload
            state = effective_disclosure(payload)
            by_state[state] = by_state.get(state, 0) + 1
            if state == "declared":
                by_source[src] = by_source.get(src, 0) + 1
            for p in payload.get("ai_providers") or []:
                by_provider[p] = by_provider.get(p, 0) + 1
            for mid in payload.get("ai_model_ids") or []:
                by_model[mid] = by_model.get(mid, 0) + 1
        if not dry_run and len(pending_flush) >= 200:
            ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=refresh, replace_models=True)
            total_ew, total_rw, total_mw = total_ew + ew, total_rw + rw, total_mw + mw
            pending_flush.clear()
            print(f"  [checkpoint] scanned {done}/{len(rows)}, states={by_state}, persisted_records={total_rw}, model_rows={total_mw}", flush=True)
        elif done % 250 == 0 or done == len(rows):
            print(f"  scanned {done}/{len(rows)} -> states={by_state}", flush=True)

    if workers > 1 and len(rows) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for fut in as_completed([pool.submit(_work_one, row) for row in rows]):
                _record_result(*fut.result())
    else:
        for row in rows:
            _record_result(*_work_one(row))

    print(f"\nClassified {len(updates)} / {len(rows)} non-arXiv records:")
    print("  by disclosure:", dict(sorted(by_state.items(), key=lambda kv: -kv[1])))
    print("  declared by source:", dict(sorted(by_source.items(), key=lambda kv: -kv[1])))
    print("  by provider:", dict(sorted(by_provider.items(), key=lambda kv: -kv[1])))
    print("  top 15 model_ids:", dict(sorted(by_model.items(), key=lambda kv: -kv[1])[:15]))

    if dry_run:
        print("(dry-run: no DB writes)")
        return 0

    if pending_flush:
        ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=refresh, replace_models=True)
        total_ew, total_rw, total_mw = total_ew + ew, total_rw + rw, total_mw + mw
    print(f"Persisted: entries={total_ew}, records={total_rw}, record_ai_models={total_mw}")
    return 0


def _resync_one_arxiv(args: tuple[str, str, str, bool]) -> tuple[str, dict[str, Any] | None]:
    aid, subj, cache_root_str, force_refresh = args
    if cache_root_str:
        set_cache_root(Path(cache_root_str))
    return aid, inspect_arxiv_paper(aid, subject=subj, refresh=force_refresh, offline=True)


def resync_cached(
    *,
    workers: int = 8,
    refresh: bool = False,
    allow_downgrade: bool = False,
    dry_run: bool = False,
) -> int:
    """Re-normalizes existing AI-tagged records AND re-classifies all cached arXiv HTML/TeX files into 3-state disclosures."""
    c = store.conn()
    arxiv_rows = c.execute(
        "SELECT id, subject FROM open_index.records WHERE source = 'arxiv' AND NOT gone"
    ).fetchall()
    subj_by_aid = {rid.split("/", 1)[1]: (subj or "") for rid, subj in arxiv_rows if "/" in rid}

    cached_aids: set[str] = set()
    for pdir in (ai_cache() / "parsed", arxiv_cit_cache() / "parsed"):
        if not pdir.exists():
            continue
        for p in pdir.iterdir():
            if p.name.endswith(".json"):
                aid = p.stem.replace("_", "/")
                if aid in subj_by_aid:
                    cached_aids.add(aid)

    updates: dict[str, dict[str, Any]] = {}
    by_state: dict[str, int] = {}
    cache_root_str = str(cache_root())
    tasks = [(aid, subj_by_aid[aid], cache_root_str, refresh) for aid in sorted(cached_aids)]
    workers = max(1, workers or min(8, os.cpu_count() or 4))

    if workers > 1 and len(tasks) >= 50:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_resync_one_arxiv, tasks, chunksize=32))
    else:
        results = [_resync_one_arxiv(task) for task in tasks]

    for aid, res in results:
        if res:
            updates[f"arxiv/{aid}"] = res
            st = effective_disclosure(res)
            by_state[st] = by_state.get(st, 0) + 1
    print(f"Re-parsed {len(updates)} / {len(cached_aids)} cached arXiv papers -> {by_state}", flush=True)

    existing_rows = c.execute(
        """
        SELECT id, record
        FROM open_index.records
        WHERE NOT gone AND (cardinality(ai_providers) > 0 OR jsonb_array_length(coalesce(record->'ai_models', '[]'::jsonb)) > 0)
        """
    ).fetchall()
    re_norm = 0
    for rid, rec in existing_rows:
        if rid in updates or not isinstance(rec, dict):
            continue
        provs, mids, labels = normalize_declared_models(rec.get("ai_models") or [])
        ack = rec.get("ai_acknowledgement") if isinstance(rec.get("ai_acknowledgement"), dict) else None
        if ack and ack.get("quote"):
            _, q_mids, _ = match_free_text_models(str(ack["quote"]))
            provs, mids, labels = ids_to_providers_and_labels([*mids, *q_mids])
        provs = sort_providers([*provs, *(rec.get("ai_providers") or [])])
        if provs:
            updates[rid] = {
                "ai_disclosure": "declared",
                "ai_providers": provs,
                "ai_model_ids": mids[:16],
                "ai_models": labels[:16],
                **({"ai_acknowledgement": ack} if ack else {}),
            }
            re_norm += 1
    print(f"Re-normalized {re_norm} existing DB records (total updates={len(updates)})", flush=True)

    if dry_run:
        print("(dry-run: no DB writes)")
        return 0

    ew, rw, mw = persist_updates(
        updates,
        prefer_new_ack=refresh,
        replace_models=True,
        allow_downgrade=allow_downgrade,
    )
    print(f"Resynced: entries={ew}, records={rw}, record_ai_models={mw}")
    return 0


def crawl_arxiv(
    *,
    since: str = "2026-01-01",
    until: str = "",
    days: int = 0,
    arxiv: str = "",
    cohort: str = "",
    division: str = "",
    mode: str = "all",
    max_pages: int = 8,
    workers: int = 8,
    limit: int = 0,
    skip_existing: bool = False,
    refresh: bool = False,
    dry_run: bool = False,
) -> int:
    c = store.conn()
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat() if days else since
    sel_discl = "ai_disclosure" if store.has_column(c, "records", "ai_disclosure") else "''"
    rows = c.execute(
        f"SELECT id, subject, published, ai_model_ids, {sel_discl} FROM open_index.records WHERE source = 'arxiv' AND NOT gone"
    ).fetchall()

    subj_by_aid: dict[str, str] = {}
    pub_by_aid: dict[str, str] = {}
    already_checked: set[str] = set()
    already_resolved: set[str] = set()
    curated_needs_update: set[str] = set()
    for rid, subj, pub, cur_mids, cur_discl in rows:
        if "/" not in rid:
            continue
        aid = rid.split("/", 1)[1]
        subj_by_aid[aid] = subj or ""
        pub_by_aid[aid] = pub.isoformat()[:10] if hasattr(pub, "isoformat") else str(pub or "")[:10]
        if cur_mids or cur_discl:
            already_checked.add(aid)
        if cur_mids or cur_discl in ("declared", "explicit_none"):
            already_resolved.add(aid)
        if aid in CURATED_ARXIV_AI_DISCLOSURES:
            want = set(CURATED_ARXIV_AI_DISCLOSURES[aid]["model_ids"])
            have = set(cur_mids or ())
            if not want.issubset(have):
                curated_needs_update.add(aid)
    indexed_ids = set(subj_by_aid)
    print(f"Indexed arXiv corpus: {len(indexed_ids)} papers ({len(already_checked)} already checked)", flush=True)

    candidates: dict[str, set[str]] = {}
    arxiv_comments: dict[str, str] = {}
    if arxiv:
        for raw in arxiv.split(","):
            if aid := CC.strip_ver(raw):
                candidates[aid] = {"cli"}
    elif cohort:
        span_note = f"{since}..{until}" if until else f"since {since}"
        print(f"Stage 1: Local cohort discovery (cohort={cohort}, division={division or 'all'}, {span_note})...", flush=True)
        coh = discover_cohort_arxiv_candidates(
            cohort,
            since=since,
            until=until,
            division=division,
            skip_existing=bool(skip_existing and not refresh),
        )
        for aid, via in coh.items():
            candidates.setdefault(aid, set()).update(via)
        print(f"  Cohort candidates in index: {len(coh)}", flush=True)
    else:
        span_note = f"{since}..{until}" if until else f"since {since}"
        print(f"Stage 1a: INSPIRE-HEP fulltext candidate discovery ({span_note}, mode={mode})...", flush=True)
        for label, discovered in (
            ("INSPIRE", discover_inspire_arxiv_candidates(indexed_ids, since=since, until=until, max_pages=max_pages, refresh=refresh, mode=mode)),
            ("arXiv comments", discover_arxiv_comment_candidates(indexed_ids, since=since, until=until, refresh=refresh, mode=mode, comments_out=arxiv_comments)),
        ):
            for aid, via in discovered.items():
                candidates.setdefault(aid, set()).update(via)
            if discovered or label == "INSPIRE":
                extra = f" (with comment text: {len(arxiv_comments)})" if label == "arXiv comments" else ""
                print(f"  {label} candidates in index: {len(discovered)}{extra}", flush=True)

        # Reset idle Postgres connection after long Stage 1 HTTP discovery before querying local tables.
        store.reset()

        if mode in ("all", "positive"):
            loc = discover_local_arxiv_candidates(since=since, until=until)
            for aid, via in loc.items():
                candidates.setdefault(aid, set()).update(via)
            print(f"  Local abstract/title candidates: {len(loc)}", flush=True)

            if (arxiv_cit_cache() / "parsed").exists():
                cached_aids = 0
                for p in (arxiv_cit_cache() / "parsed").iterdir():
                    aid = p.stem.replace("_", "/")
                    if aid in indexed_ids:
                        candidates.setdefault(aid, set()).add("cached_html")
                        cached_aids += 1
                if cached_aids:
                    print(f"  Cached arXiv citation HTML candidates: {cached_aids}", flush=True)

        if division:
            div_rows = store.conn().execute(
                "SELECT id FROM open_index.records WHERE source = 'arxiv' AND NOT gone AND division = %s",
                [division],
            ).fetchall()
            div_ids = {rid.split("/", 1)[1] for (rid,) in div_rows if "/" in rid}
            candidates = {aid: via for aid, via in candidates.items() if aid in div_ids}

    cand_keys = (
        list(candidates.keys())
        if arxiv
        else filter_candidates_by_date(candidates.keys(), pub_by_aid, since=since, until=until)
    )
    if not arxiv and curated_needs_update:
        cand_keys = list(dict.fromkeys([*cand_keys, *sorted(curated_needs_update)]))
    cand_list = sorted(cand_keys, reverse=True)
    if skip_existing and not refresh:
        cand_list = [
            aid for aid in cand_list
            if aid not in already_checked or aid in curated_needs_update or (aid in arxiv_comments and aid not in already_resolved)
        ]
    if limit:
        cand_list = cand_list[: limit]
    print(f"Stage 2: Verifying {len(cand_list)} arXiv candidates (workers={workers})...", flush=True)

    updates: dict[str, dict[str, Any]] = {}
    pending_flush: dict[str, dict[str, Any]] = {}
    by_state: dict[str, int] = {}
    by_provider: dict[str, int] = {}
    by_model: dict[str, int] = {}
    done = total_ew = total_rw = total_mw = 0

    def _work(aid: str) -> tuple[str, dict[str, Any] | None]:
        return aid, inspect_arxiv_paper(aid, subject=subj_by_aid.get(aid, ""), comment=arxiv_comments.get(aid, ""), refresh=refresh)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = [pool.submit(_work, aid) for aid in cand_list]
        for fut in as_completed(futs):
            done += 1
            aid, res = fut.result()
            if res:
                rid = f"arxiv/{aid}"
                updates[rid] = res
                if aid in indexed_ids:
                    pending_flush[rid] = res
                st = effective_disclosure(res)
                by_state[st] = by_state.get(st, 0) + 1
                for p in res.get("ai_providers") or []:
                    by_provider[p] = by_provider.get(p, 0) + 1
                for mid in res.get("ai_model_ids") or []:
                    by_model[mid] = by_model.get(mid, 0) + 1
            if not dry_run and len(pending_flush) >= 200:
                ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=True)
                total_ew, total_rw, total_mw = total_ew + ew, total_rw + rw, total_mw + mw
                pending_flush.clear()
                print(f"  [checkpoint] verified {done}/{len(cand_list)}, states={by_state}, persisted_records={total_rw}, model_rows={total_mw}", flush=True)
            elif done % 100 == 0 or done == len(cand_list):
                print(f"  verified {done}/{len(cand_list)} -> states={by_state}", flush=True)

    print(f"\nVerified arXiv disclosures: {len(updates)} / {len(cand_list)} -> {by_state}")
    print("  by provider:", dict(sorted(by_provider.items(), key=lambda kv: -kv[1])))
    print("  top 15 model_ids:", dict(sorted(by_model.items(), key=lambda kv: -kv[1])[:15]))

    if dry_run:
        print("(dry-run: no DB writes)")
        return 0

    if pending_flush:
        ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=True)
        total_ew, total_rw, total_mw = total_ew + ew, total_rw + rw, total_mw + mw
    print(f"Persisted: entries={total_ew}, records={total_rw}, record_ai_models={total_mw}")
    return 0


def print_stats() -> int:
    c = store.conn()
    if store.has_column(c, "records", "ai_disclosure"):
        print("AI disclosure status (all live records):")
        for state, n in c.execute(
            """
            SELECT CASE WHEN ai_disclosure <> '' THEN ai_disclosure
                        WHEN cardinality(ai_providers) > 0 THEN 'declared'
                        ELSE 'unchecked' END AS st,
                   count(*)::int
            FROM open_index.records
            WHERE NOT gone
            GROUP BY 1
            ORDER BY 2 DESC
            """
        ).fetchall():
            print(f"  {state:16s} {n:7d}")
    tot = c.execute("SELECT count(*)::int FROM open_index.records WHERE NOT gone AND cardinality(ai_providers) > 0").fetchone()[0]
    multi = c.execute("SELECT count(*)::int FROM open_index.records WHERE NOT gone AND cardinality(ai_providers) >= 2").fetchone()[0]
    print(f"Records with ai_providers: {tot} (multi-lab: {multi})")
    print("By provider:")
    for prov, n in c.execute(
        "SELECT p, count(*)::int FROM open_index.records r, unnest(r.ai_providers) p WHERE NOT r.gone GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall():
        print(f"  {prov:14s} {n:6d}")
    print("By source:")
    for src, n in c.execute(
        "SELECT source, count(*)::int FROM open_index.records WHERE NOT gone AND cardinality(ai_providers) > 0 GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall():
        print(f"  {src:20s} {n:6d}")
    print("Top 20 canonical model versions (record_ai_models):")
    for mid, label, kind, n in c.execute(
        "SELECT model_id, label, kind, count(*)::int FROM open_index.record_ai_models GROUP BY 1, 2, 3 ORDER BY 4 DESC LIMIT 20"
    ).fetchall():
        print(f"  {mid:24s} {label:24s} [{kind:7s}] {n:6d}")
    return 0


def audit_release_dates(*, grace_days: int = 3) -> int:
    """Reports Postgres AI model attributions whose publication date precedes the model's release date."""
    c = store.conn()
    grace = int(grace_days or 3)
    rows = c.execute(
        """
        SELECT m.model_id, r.source, r.published::text,
               coalesce(r.record->'ai_acknowledgement'->>'source', '') AS ack_src
        FROM open_index.record_ai_models m
        JOIN open_index.records r ON r.id = m.record_id
        WHERE NOT r.gone AND r.published IS NOT NULL
        """
    ).fetchall()

    by_src: Counter[str] = Counter()
    by_model: Counter[str] = Counter()
    for mid, src, pub, ack_src in rows:
        if is_prerelease_model(mid, pub, grace_days=grace):
            by_src[f"{src}/{ack_src or 'none'}"] += 1
            by_model[mid] += 1

    print(f"Pre-release pairs (published < release - {grace}d): {sum(by_src.values())}")
    for k, v in by_src.most_common():
        print(f"  {k:36s} {v:5d}")
    if by_model:
        print("Top pre-release models:")
        for mid, v in by_model.most_common(15):
            print(f"  {mid:24s} (rel={model_release_date(mid)}) : {v:4d}")
    return 0


def review_queue(c: Any, *, reason: str = "all", sources: Iterable[str] = (), grace_days: int = 3) -> list[dict[str, Any]]:
    """The declared records whose AI disclosure the rules leave open, each with its record under `_record`."""
    sql = "SELECT id, published::text, record FROM open_index.records WHERE NOT gone AND ai_disclosure = 'declared'"
    params: list[Any] = []
    if sources:
        sql += " AND source = ANY(%s)"
        params.append(list(sources))
    queue: list[dict[str, Any]] = []
    for _, pub, rec in c.execute(sql + ' ORDER BY id COLLATE "C"', params).fetchall():
        if not isinstance(rec, dict):
            continue
        if pub and not rec.get("published"):
            rec = {**rec, "published": pub}
        reasons = review_reasons(rec, grace_days=grace_days)
        if reasons and (reason == "all" or reason in reasons):
            queue.append({**build_review_item(rec, reasons), "_record": rec})
    return queue


def verify_ambiguous(
    *,
    reason: str = "all",
    sources: str = "",
    grace_days: int = 3,
    limit: int = 0,
    batch_size: int = 20,
    export: str = "",
    apply_file: str = "",
    verifier: str = "deepseek",
    deepseek: bool = False,
    max_usd: float = 0.50,
    dry_run: bool = False,
) -> int:
    """Stage-2 adaptive triage & verification for ambiguous AI disclosures."""
    c = store.conn()
    source_list = [s.strip() for s in sources.split(",") if s.strip()] if sources else []

    if apply_file:
        path = Path(apply_file)
        raw_rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        verdicts = parse_verification_items(raw_rows, verifier=verifier)
        rids = [v["id"] for v in verdicts]
        existing_by_id: dict[str, dict[str, Any]] = {}
        if rids:
            for rid, rec in c.execute(
                "SELECT id, record FROM open_index.records WHERE id = ANY(%s)",
                [rids],
            ).fetchall():
                if isinstance(rec, dict):
                    existing_by_id[rid] = rec
        stats = apply_verifications(verdicts, existing_by_id, dry_run=dry_run)
        print(f"Loaded {len(verdicts)} validated verdicts from {path} -> {stats}")
        return 0

    queue = review_queue(c, reason=reason, sources=source_list, grace_days=grace_days)[: limit or None]
    existing_by_id = {item["id"]: item["_record"] for item in queue}
    by_reason = Counter(r for item in queue for r in item["reasons"])
    by_source = Counter(item["source"] for item in queue)

    print(f"Ambiguous review queue: {len(queue)} records")
    for k, v in by_reason.most_common():
        print(f"  reason={k:22s} {v:5d}")
    for k, v in by_source.most_common(10):
        print(f"  source={k:22s} {v:5d}")

    if export:
        out_path = Path(export)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            for item in queue:
                fh.write(json.dumps({k: x for k, x in item.items() if k != "_record"}, ensure_ascii=False) + "\n")
        print(f"Exported {len(queue)} review items -> {out_path}")
        return 0

    if not deepseek:
        for item in queue[:8]:
            print(f"  [{','.join(item['reasons'])}] {item['id']} ({item['section']}): {item['quote'][:110]}")
        print("(preview only: pass --export <file.jsonl>, --apply-file <file.jsonl>, or --deepseek --max-usd <usd>)")
        return 0

    from delphi.index import deepseek as deepseek_mod

    budget_usd = Decimal(str(max_usd))
    if budget_usd <= 0:
        raise SystemExit("--max-usd must be > 0 when using --deepseek")
    deepseek_mod.GENERATION_BUDGET = deepseek_mod.GenerationBudget(enabled=True, limit=budget_usd)

    stats: Counter[str] = Counter()

    def use(answers: list[tuple[dict[str, Any], Any]], _failed: list[dict[str, Any]]) -> None:
        stats.update(apply_verifications([v for _, v in answers], existing_by_id, dry_run=dry_run))

    tally = deepseek_mod.ask_all(system_prompt(), queue, functools.partial(check_verdict, verifier=verifier or "deepseek"), use, size=max(1, int(batch_size)))
    print(f"Verification ({'dry-run' if dry_run else 'applied'}): {tally}; {dict(stats)}; {deepseek_mod.GENERATION_BUDGET}")
    return 0


def suggest_aliases(*, min_records: int = 2, promote: bool = False) -> int:
    """Summarizes Stage-2 alias and unlisted-model candidates and optionally promotes safe aliases."""
    summary = summarize_candidates(min_records=min_records)
    promotable = summary["promotable_aliases"]
    unlisted = summary["unlisted_models"]

    print(f"Promotable learned aliases (min_records={min_records}): {sum(len(v) for v in promotable.values())}")
    for mid, aliases in promotable.items():
        print(f"  {mid:24s} <- {aliases}")

    ambiguous = [a for a in summary["alias_counts"] if a["ambiguous"]]
    if ambiguous:
        print(f"Skipped ambiguous alias candidates: {len(ambiguous)}")
        for a in ambiguous[:10]:
            print(f"  {a['raw']!r} -> {a['model_id']} (n={a['count']})")

    if unlisted:
        print(f"Top unlisted model mentions ({len(unlisted)} distinct):")
        for u in unlisted[:15]:
            print(f"  {u['name']:30s} n={u['count']:3d}  sample={u['records'][:3]}")

    if promote and promotable:
        added, path = promote_learned_aliases(promotable)
        print(f"Promoted {added} new aliases -> {path}")
        print("Next step: run `node site/scripts/sync-llm-zoo.mjs <path to llm-zoo/dist/index.cjs>` to validate and rebuild ai-models.json.")
    return 0
