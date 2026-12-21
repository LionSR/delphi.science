#!/usr/bin/env python3
"""Prove2me (https://prove2.me) Lean 4 formal-verification sync adapter & CLI for Delphi.

Core modules live in `delphi.prove2me`:
  - `prove2me_sync.urls`     — canonical URL/slug helpers, constants, regexes, formalization-list dedupe
  - `prove2me_sync.parse`    — Next.js RSC/HTML catalog & detail-page parsers, title/author normalization
  - `prove2me_sync.client`   — authenticated REST `Prove2meClient` and cached public HTML fetchers
  - `prove2me_sync.matching` — record index, candidate discovery, strict verification, rotating backfill batching
  - `prove2me_sync.reports`  — structured formal-verification reproduction report builders
  - `prove2me_sync.persist`  — bulk Postgres persistence, record-linked lookup, and stale mission pruning
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import urllib.error
from typing import Any

import citation_common as CC
import store

from delphi.prove2me.client import (
    Prove2meClient,
    _cached_fetch_json,
    _mission_detail_cache_path,
    fetch_html,
    fetch_mission_detail_cached,
    fetch_public_catalog,
    fetch_theorem_detail_cached,
    is_catalog_incomplete,
)
from delphi.prove2me.matching import (
    _eligible_for_mission_type,
    _record_arxiv_ids,
    _record_doi,
    _record_hexagon_ids,
    build_record_index,
    extract_target_ids,
    find_candidates,
    resolve_mission_toolchain,
    select_backfill_batch,
    verify_match,
)
from delphi.prove2me.parse import (
    _extract_identifiers,
    author_surnames,
    decode_next_f,
    extract_rsc_text_chunks,
    norm_title,
    parse_catalog_page,
    parse_mission_detail,
    parse_theorem_detail,
    strip_mission_qualifier,
    title_tokens,
)
from delphi.prove2me.persist import (
    _patch_record_formalization,
    _persist_reports,
    _prune_stale_prove2me_missions,
    _record_linked_prove2me_missions,
)
from delphi.prove2me.reports import (
    mission_to_reproduction_reports,
    public_match_to_reproduction_report,
    theorem_detail_to_reproduction_report,
)
from delphi.prove2me.urls import (
    API_BASE,
    ARXIV_RE,
    CACHE_DIR,
    DOI_RE,
    GITHUB_REPO_RE,
    GOAL_TITLE_RE,
    GREEK_MAP,
    HERE,
    HEXAGON_RE,
    HTML_TITLE_RE,
    MISSION_HREF_RE,
    MISSION_STATUS_RE,
    MISSION_URL_RE,
    NEXT_F_RE,
    OPENAI_MATH_RE,
    PAGER_RE,
    PAPER_SOURCES,
    PROBLEM_SOURCES,
    PROVE2ME_PAPER_ARXIV,
    REF_HEADING_RE,
    RETRYABLE_STATUSES,
    ROOT,
    RSC_TEXT_CHUNK_RE,
    SITE_BASE,
    STOPWORDS,
    THEOREM_STATUS_RE,
    USER_AGENT,
    _clean,
    _mission_url,
    _theorem_url,
    canonical_prove2me_url,
    decode_mission_slug,
    encode_mission_slug,
    merge_formalizations_list,
    mission_id_from_url,
    prove2me_path_key,
    stale_prove2me_keys,
)


def collect_public_reports(
    records: list[dict[str, Any]],
    *,
    mission_types: list[str],
    workers: int = 6,
    limit_pages: int = 0,
    catalog_ttl: int = 12 * 3600,
    detail_ttl: int = 24 * 3600,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Scans the public Prove2Me catalog and returns `(reports, stats, missions, idx)` for matching Delphi records."""
    idx = build_record_index(records)
    missions = fetch_public_catalog(
        mission_types, workers=workers, limit_pages=limit_pages, max_age_s=catalog_ttl,
    )
    candidates = find_candidates(missions, idx)
    unique_urls = sorted({str(m["url"]) for m, _, _ in candidates if m.get("url")})
    print(f"[prove2me] {len(missions)} completed missions -> {len(candidates)} candidate pairs ({len(unique_urls)} unique pages).", flush=True)

    details: dict[str, dict[str, Any]] = {}
    detail_errors = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_mission_detail_cached, u, detail_ttl): u for u in unique_urls}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            u = futs[fut]
            done += 1
            if res := fut.result():
                details[u] = res
            else:
                detail_errors += 1
            if done % 100 == 0 or done == len(unique_urls):
                print(f"[prove2me] Verified {done}/{len(unique_urls)} mission pages...", flush=True)

    raw_confirmed: list[tuple[dict[str, Any], str, dict[str, Any], str]] = []
    for m, rid, signal in candidates:
        det = details.get(str(m.get("url") or ""))
        if not det:
            continue
        ok, reason = verify_match(m, det, idx["by_id"][rid], signal)
        if ok:
            raw_confirmed.append((m, rid, det, reason))

    reason_rank = {
        "existing_link": 0, "openai_math_match": 1, "title+id": 2, "goal_id": 3,
        "title+author": 4, "specific_exact_title": 5, "sole_primary_id+author": 6, "primary_id+title": 7,
    }
    best_rank_by_mission_src: dict[tuple[str, str], int] = {}
    for m, rid, _det, reason in raw_confirmed:
        rkey = (str(m["id"]), str(idx["by_id"][rid].get("source") or ""))
        rk = reason_rank.get(reason.split("(")[0], 9)
        if rk < best_rank_by_mission_src.get(rkey, 99):
            best_rank_by_mission_src[rkey] = rk

    reports: list[dict[str, Any]] = []
    seen_rep: set[tuple[str, str]] = set()
    by_source: dict[str, int] = {}
    by_reason: dict[str, int] = {}

    for m, rid, det, reason in raw_confirmed:
        rec = idx["by_id"][rid]
        rkey = (str(m["id"]), str(rec.get("source") or ""))
        base_reason = reason.split("(")[0]
        if base_reason == "primary_id+title" and best_rank_by_mission_src.get(rkey, 99) < 7:
            continue
        if base_reason == "primary_id+title":
            t_mis = title_tokens(str(m.get("name") or ""))
            peers = [
                (rid2, len(title_tokens(str(idx["by_id"][rid2].get("title") or "")) & t_mis) / max(1, len(title_tokens(str(idx["by_id"][rid2].get("title") or "")))))
                for m2, rid2, _d2, rs2 in raw_confirmed
                if m2["id"] == m["id"] and idx["by_id"][rid2].get("source") == rec.get("source") and rs2.split("(")[0] == "primary_id+title"
            ]
            if len(peers) > 1:
                best_ov = max(ov for _, ov in peers)
                my_ov = next(ov for r2, ov in peers if r2 == rid)
                if my_ov + 0.12 < best_ov:
                    continue
        rep = public_match_to_reproduction_report(rid, m, det)
        rk_pair = (rid, rep["artifact_url"])
        if rk_pair in seen_rep:
            continue
        seen_rep.add(rk_pair)
        reports.append(rep)
        src = str(rec.get("source") or "")
        by_source[src] = by_source.get(src, 0) + 1
        by_reason[base_reason] = by_reason.get(base_reason, 0) + 1

    # Also verify existing direct `prove2.me/theorems/<uuid>` links on Delphi records.
    theorem_pairs: list[tuple[str, str]] = []
    for rid, rec in idx["by_id"].items():
        for u in rec.get("formalizations") or []:
            canon = canonical_prove2me_url(str(u))
            if canon and "/theorems/" in canon:
                theorem_pairs.append((rid, canon))
    if theorem_pairs:
        uniq_thms = sorted({u for _, u in theorem_pairs})
        thm_details: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(fetch_theorem_detail_cached, u, detail_ttl): u for u in uniq_thms}
            for fut in concurrent.futures.as_completed(futs):
                u = futs[fut]
                if res := fut.result():
                    thm_details[u] = res
        for rid, canon in theorem_pairs:
            td = thm_details.get(canon)
            if td and td.get("outcome") in ("proved", "disproved"):
                rep = theorem_detail_to_reproduction_report(rid, td)
                rk_pair = (rid, rep["artifact_url"])
                if rk_pair not in seen_rep:
                    seen_rep.add(rk_pair)
                    reports.append(rep)
                    src = str(idx["by_id"][rid].get("source") or "")
                    by_source[src] = by_source.get(src, 0) + 1
                    by_reason["existing_theorem"] = by_reason.get("existing_theorem", 0) + 1

    stats = {
        "missions_scanned": len(missions),
        "candidates": len(candidates),
        "reports": len(reports),
        "records": len({r["target_id"] for r in reports}),
        "by_source": by_source,
        "by_reason": by_reason,
        "promoted_arxiv": 0,
        "complete": (
            limit_pages == 0
            and {"ResearchPaper", "OpenProblem"}.issubset(set(mission_types))
            and not is_catalog_incomplete()
            and detail_errors == 0
            and len(missions) > 0
        ),
    }
    return reports, stats, missions, idx


def collect_public_backfill_reports(
    conn: Any,
    missions: list[dict[str, Any]],
    idx: dict[str, Any],
    matched_mission_urls: set[str],
    *,
    workers: int = 8,
    detail_ttl: int = 24 * 3600,
    backfill_limit: int = 0,
    dry_run: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Scans unmatched completed Prove2Me ResearchPaper missions, strictly verifies candidate arXiv IDs
    against live arXiv metadata via `verify_match`, promotes verified papers via `promote_arxiv_targets`,
    and returns their formal verification reports.
    """
    import external_citations as EXT

    unmatched: list[dict[str, Any]] = []
    for m in missions:
        if m.get("missionType") != "ResearchPaper":
            continue
        url = canonical_prove2me_url(str(m.get("url") or ""))
        if not url or url in matched_mission_urls:
            continue
        mname_low = str(m.get("name") or "").lower()
        if re.search(r"(?:\(\s*openai\s*\)|[—–-]\s*openai\b|\bopenai\b)", mname_low):
            continue
        if re.match(r"^(?:tcs500\s*#|erd[oő]s\s+problem\s*#|problem\s*#)", mname_low):
            continue
        unmatched.append(m)
    if backfill_limit > 0:
        unmatched = select_backfill_batch(unmatched, backfill_limit, detail_ttl=detail_ttl)
    if not unmatched:
        return [], 0

    print(f"[prove2me] Backfill: scanning {len(unmatched)} unmatched ResearchPaper mission pages...", flush=True)
    detail_by_url: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_mission_detail_cached, m["url"], detail_ttl): m["url"] for m in unmatched}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            u = futs[fut]
            if res := fut.result():
                detail_by_url[u] = res
            if done % 250 == 0 or done == len(unmatched):
                print(f"[prove2me] Backfill: scanned {done}/{len(unmatched)} mission pages...", flush=True)

    existing_arxivs = set(idx.get("by_arxiv", {}).keys())
    mission_candidates: list[tuple[dict[str, Any], dict[str, Any], list[str]]] = []
    all_candidate_aids: list[str] = []
    seen_aids: set[str] = set()
    for m in unmatched:
        det = detail_by_url.get(m["url"])
        if not det or det.get("outcome") not in ("proved", "disproved"):
            continue
        goal_aids = list((det.get("goal_ids") or {}).get("arxivs") or [])
        prim_aids = list((det.get("primary_ids") or {}).get("arxivs") or [])
        cand_aids = list(dict.fromkeys(goal_aids + prim_aids))
        missing_here = [a for a in cand_aids if a not in existing_arxivs]
        if not missing_here:
            continue
        mission_candidates.append((m, det, missing_here))
        for a in missing_here:
            if a not in seen_aids:
                seen_aids.add(a)
                all_candidate_aids.append(a)

    if not all_candidate_aids:
        return [], 0

    print(
        f"[prove2me] Backfill: fetching arXiv metadata for {len(all_candidate_aids)} candidate papers "
        f"across {len(mission_candidates)} missions...",
        flush=True,
    )
    fetched_arxiv = EXT.fetch_arxiv_metadata_batch(all_candidate_aids)

    verified_pairs: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    for m, det, cand_aids in mission_candidates:
        goal_set = set((det.get("goal_ids") or {}).get("arxivs") or [])
        m_title_toks = title_tokens(norm_title(m.get("name") or ""))
        scored: list[tuple[tuple[int, float], str]] = []
        for aid in cand_aids:
            raw = fetched_arxiv.get(aid)
            if not raw:
                continue
            cand_rec = {
                "id": f"arxiv/{aid}",
                "source": "arxiv",
                "url": raw.get("url") or f"https://arxiv.org/abs/{aid}",
                "title": raw.get("title") or "",
                "authors": list(raw.get("authors") or []),
                "published": raw.get("published") or "",
            }
            ok, _reason = verify_match(m, det, cand_rec, "detail_arxiv")
            if not ok:
                continue
            r_toks = title_tokens(norm_title(cand_rec["title"]))
            overlap = (2.0 * len(m_title_toks & r_toks)) / max(1, len(m_title_toks) + len(r_toks)) if (m_title_toks and r_toks) else 0.0
            scored.append(((1 if aid in goal_set else 0, overlap), aid))
        if not scored:
            continue
        scored.sort(reverse=True)
        if sum(1 for (in_goal, _), _ in scored if in_goal) > 1:
            chosen = [aid for (in_goal, _), aid in scored if in_goal]
        else:
            chosen = [scored[0][1]]
        for aid in chosen:
            verified_pairs.append((m, det, aid))

    if not verified_pairs:
        return [], 0

    verified_aids = list(dict.fromkeys(aid for _, _, aid in verified_pairs))
    promoted_items = EXT.promote_arxiv_targets(
        conn,
        verified_aids,
        added_by="harvest:prove2me-target",
        dry_run=dry_run,
        prefetched=fetched_arxiv,
    )
    valid_ids = {it["id"] for it in promoted_items}
    if not dry_run:
        existing_now = {
            r[0]
            for r in conn.execute(
                "SELECT id FROM open_index.records WHERE id = ANY(%s)",
                [[f"arxiv/{a}" for a in verified_aids]],
            ).fetchall()
        }
        valid_ids |= existing_now

    reports: list[dict[str, Any]] = []
    seen_rep: set[tuple[str, str]] = set()
    for m, det, aid in verified_pairs:
        tid = f"arxiv/{aid}"
        if tid not in valid_ids:
            continue
        rep = public_match_to_reproduction_report(tid, m, det)
        key = (tid, rep["artifact_url"])
        if key not in seen_rep:
            seen_rep.add(key)
            reports.append(rep)
    return reports, len(promoted_items)


def _sync_prove2me_api(args: argparse.Namespace, *, prune_stale: bool = True) -> tuple[set[tuple[str, str]], bool]:
    """Syncs public Prove2me formalization missions via the authenticated REST API; returns (emitted_keys, complete)."""
    api_key = (os.environ.get("PROVE2ME_API_KEY") or "").strip()
    if not api_key:
        print("sync-prove2me: PROVE2ME_API_KEY not set; skipping.")
        return set(), False

    import citations as C
    import external_citations as EXT

    client = Prove2meClient(api_key)
    limit = int(getattr(args, "limit", 200) or 200)
    with_history = bool(getattr(args, "with_history", False))
    index_targets = bool(getattr(args, "index_targets", False))
    dry_run = bool(getattr(args, "dry_run", False))

    try:
        envs = client.environments()
    except Exception:
        envs = {}
    missions = client.list_public_missions(limit=limit)
    truncated = client.last_list_truncated
    resolver = C.load_resolver()
    c = store.conn()

    linked_backrefs = _record_linked_prove2me_missions(c)
    seen_mids = {str(m.get("id") or "").strip() for m in missions if isinstance(m, dict)}
    fetch_errors = 0
    for mid in linked_backrefs:
        if mid in seen_mids:
            continue
        try:
            extra = client.get_mission(mid)
            if extra and str(extra.get("visibility") or "public").lower() == "public":
                missions.append(extra)
                seen_mids.add(mid)
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 404):
                fetch_errors += 1
        except Exception:
            fetch_errors += 1

    all_reports: list[dict[str, Any]] = []
    for mission in missions:
        mid = str(mission.get("id") or "").strip()
        if not mid:
            continue
        try:
            resources = client.mission_resources(mid)
            milestones = client.mission_milestones(mid)
            histories: dict[str, list[dict[str, Any]]] = {}
            if with_history:
                for ms in milestones[:12]:
                    ms_id = str(ms.get("id") or "").strip()
                    if ms_id:
                        try:
                            histories[ms_id] = client.milestone_history(ms_id)
                        except Exception:
                            pass
        except (urllib.error.HTTPError, urllib.error.URLError) as exc:
            fetch_errors += 1
            print(f"sync-prove2me: skipping mission {mid}: {exc}")
            continue

        all_reports.extend(
            mission_to_reproduction_reports(
                mission,
                resources,
                milestones,
                milestone_histories=histories,
                environments=envs,
                theorem_lookup=client.theorem,
                fallback_targets=linked_backrefs.get(mid),
            )
        )

    indexed_targets = 0
    if index_targets and all_reports:
        missing_aids = list(dict.fromkeys(
            rp["target_id"][6:] for rp in all_reports
            if rp["target_id"].startswith("arxiv/") and rp["target_id"] not in resolver.by_id
        ))
        if missing_aids:
            promoted = EXT.promote_arxiv_targets(
                c, missing_aids, added_by="harvest:prove2me-target", dry_run=dry_run,
            )
            indexed_targets = len(promoted)
            if not dry_run and promoted:
                resolver = C.load_resolver()

    valid_reports = [rep for rep in all_reports if rep["target_id"] in resolver.by_id]
    skipped_unindexed = len(all_reports) - len(valid_reports)
    synced = len(valid_reports)
    emitted_keys = {(rep["target_id"], rep["artifact_url"]) for rep in valid_reports}
    formal_patched = pruned = 0
    if dry_run:
        for rep in valid_reports:
            print(f"  [dry-run] Prove2me -> {rep['target_id']} ({rep['outcome']}, verified={rep['verified']}): {rep['coverage']}")
    else:
        with c.cursor() as cur:
            CC.upsert_reproductions(valid_reports, cursor=cur)
            formal_pairs = [
                (rep["target_id"], rep["artifact_url"], bool(rep["mark_verified"]))
                for rep in valid_reports
                if rep["mark_formalized"]
            ]
            formal_patched = store.add_record_formalizations(cur, formal_pairs)
            if prune_stale and missions and not truncated and fetch_errors == 0:
                pruned = _prune_stale_prove2me_missions(c, emitted_keys, dry_run=False)
        c.commit()

    api_complete = bool(missions and not truncated and fetch_errors == 0)
    print(
        f"sync-prove2me: scanned {len(missions)} public missions; "
        f"synced {synced} formal verification reports ({formal_patched} records marked formalized, "
        f"{indexed_targets} targets promoted, {pruned} stale rows pruned, "
        f"{skipped_unindexed} unindexed targets skipped)."
    )
    return emitted_keys, api_complete


def cmd_sync_prove2me(args: argparse.Namespace) -> int:
    """Syncs Prove2Me Lean 4 formal verifications (public catalog + optional authenticated API)."""
    mode = str(getattr(args, "mode", "auto") or "auto").lower()
    dry_run = bool(getattr(args, "dry_run", False))
    api_key = (os.environ.get("PROVE2ME_API_KEY") or "").strip()

    public_emitted: set[tuple[str, str]] = set()
    public_complete = False
    c: Any = None

    if mode in ("auto", "public"):
        c = store.conn()
        mission_types = [t.strip() for t in str(getattr(args, "types", "ResearchPaper,OpenProblem") or "ResearchPaper,OpenProblem").split(",") if t.strip()]
        workers = int(getattr(args, "workers", 6) or 6)
        limit_pages = int(getattr(args, "limit_pages", 0) or 0)
        refresh = bool(getattr(args, "refresh", False))
        catalog_ttl = 0 if refresh else 12 * 3600
        detail_ttl = 0 if refresh else 24 * 3600

        eligible_sources = sorted(PAPER_SOURCES | PROBLEM_SOURCES)
        rows = c.execute(
            """
            SELECT id, source, url, title, authors,
                   record->'same_as' AS same_as,
                   record->>'doi' AS doi,
                   record->'formalizations' AS formalizations
            FROM open_index.records
            WHERE NOT gone AND source = ANY(%s)
            ORDER BY id
            """,
            [eligible_sources],
        ).fetchall()
        records = [
            {
                "id": r[0],
                "source": r[1],
                "url": r[2],
                "title": r[3],
                "authors": [a.strip() for a in str(r[4] or "").split(";") if a.strip()],
                **({"same_as": r[5]} if isinstance(r[5], list) else {}),
                **({"doi": r[6]} if r[6] else {}),
                **({"formalizations": r[7]} if isinstance(r[7], list) else {}),
            }
            for r in rows
        ]
        reports, stats, missions, idx = collect_public_reports(
            records,
            mission_types=mission_types,
            workers=workers,
            limit_pages=limit_pages,
            catalog_ttl=catalog_ttl,
            detail_ttl=detail_ttl,
        )
        promoted_arxiv = 0
        if bool(getattr(args, "index_targets", False)):
            backfill_limit = int(getattr(args, "backfill_limit", 0) or 0)
            matched_urls = {canonical_prove2me_url(r["artifact_url"]) for r in reports if r.get("artifact_url")}
            bf_reports, promoted_arxiv = collect_public_backfill_reports(
                c,
                missions,
                idx,
                matched_urls,
                workers=workers,
                detail_ttl=detail_ttl,
                backfill_limit=backfill_limit,
                dry_run=dry_run,
            )
            if bf_reports:
                existing_keys = {(r["target_id"], r["artifact_url"]) for r in reports}
                for br in bf_reports:
                    k = (br["target_id"], br["artifact_url"])
                    if k not in existing_keys:
                        existing_keys.add(k)
                        reports.append(br)
                        stats["by_source"]["arxiv"] = stats["by_source"].get("arxiv", 0) + 1
                stats["reports"] = len(reports)
                stats["records"] = len({r["target_id"] for r in reports})
                stats["promoted_arxiv"] = promoted_arxiv
        synced, rec_p, ent_p = _persist_reports(c, reports, dry_run=dry_run)
        if not dry_run and (synced or rec_p or ent_p):
            c.commit()
        public_emitted = {(r["target_id"], r["artifact_url"]) for r in reports if r.get("artifact_url")}
        public_complete = bool(stats.get("complete"))
        pruned_public = 0
        if mode == "public" and public_complete and public_emitted:
            pruned_public = _prune_stale_prove2me_missions(c, public_emitted, dry_run=dry_run)
        prefix = "[dry-run] " if dry_run else ""
        print(
            f"{prefix}sync-prove2me (public): scanned {stats['missions_scanned']} completed missions; "
            f"synced {synced} formal verification reports across {stats['records']} records "
            f"({promoted_arxiv} arXiv targets promoted, {rec_p} records updated, {ent_p} entries persisted, {pruned_public} stale pruned). "
            f"Sources: {stats['by_source']}",
            flush=True,
        )
        if dry_run:
            for rep in reports[:20]:
                print(f"  [dry-run] {rep['target_id']} ({rep['outcome']}, aud={rep['metrics'].get('audited')}) {rep['artifact_url']}")

    if mode == "api":
        _sync_prove2me_api(args, prune_stale=True)
    elif mode == "auto":
        if api_key:
            api_emitted, api_complete = _sync_prove2me_api(args, prune_stale=False)
            combined = public_emitted | api_emitted
            if public_complete and api_complete and combined:
                pruned_auto = _prune_stale_prove2me_missions(c or store.conn(), combined, dry_run=dry_run)
                if pruned_auto:
                    print(f"sync-prove2me (auto): pruned {pruned_auto} stale mission reports.", flush=True)
        elif public_complete and public_emitted:
            pruned_auto = _prune_stale_prove2me_missions(c or store.conn(), public_emitted, dry_run=dry_run)
            if pruned_auto:
                print(f"sync-prove2me (auto/public): pruned {pruned_auto} stale mission reports.", flush=True)

    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sync Prove2Me Lean 4 formal verifications onto Delphi records.")
    ap.add_argument("--mode", choices=("auto", "public", "api"), default="auto")
    ap.add_argument("--types", default="ResearchPaper,OpenProblem")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit-pages", type=int, default=0)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--with-history", action="store_true")
    ap.add_argument("--index-targets", action="store_true")
    ap.add_argument("--backfill-limit", type=int, default=0)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return cmd_sync_prove2me(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
