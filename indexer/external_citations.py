"""External scholarly citations (OpenAlex), community proposal verification, and bidirectional arXiv<->AI record promotion.

Separated from indexer/citations.py so core citation extraction and resolution stay compact and maintainable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date as dt_date
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

import citation_common as CC
import repo_parsers as RP
import software_citations as SW
import sources as S
import store

AI_CITED_SOURCES = CC.AI_CITED_SOURCES
MONOREPO_ROOTS = CC.MONOREPO_ROOTS

# Re-export canonical OpenAlex parsers from citation_common.
openalex_doi_for_record = CC.openalex_doi_for_record
parse_openalex_work = CC.parse_openalex_work
parse_openalex_citing_work = CC.parse_openalex_citing_work


# ---- OpenAlex human-indexable scholarly citations ----


def cmd_sync_openalex(args: argparse.Namespace) -> int:
    """Syncs OpenAlex scholarly citation counts (and optionally citing edges) for human-indexable records."""
    import citations as C

    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    resolver = C.load_resolver()
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, coalesce(record->>'doi', '')
        FROM open_index.records
        WHERE NOT gone AND source = ANY(%s)
        ORDER BY published DESC NULLS LAST, id
        """,
        [sources],
    ).fetchall()
    doi_to_rids: dict[str, list[str]] = defaultdict(list)
    for rid, src, doi in rows:
        if d := openalex_doi_for_record(rid, src, doi):
            doi_to_rids[d].append(rid)
    all_dois = list(doi_to_rids.keys())[: args.limit] if args.limit else list(doi_to_rids.keys())
    print(f"Querying OpenAlex for {len(all_dois):,} DOI-addressable records ({', '.join(sources)})...", flush=True)
    if not all_dois:
        return 0

    mailto = os.environ.get("OPENALEX_MAILTO", "admin@delphi.science")
    updated = edges_added = 0
    for i in range(0, len(all_dois), 50):
        chunk = all_dois[i : i + 50]
        url = CC.openalex_works_url({
            "filter": "doi:" + "|".join(f"https://doi.org/{d}" for d in chunk),
            "per-page": "50", "select": "id,doi,cited_by_count,ids", "mailto": mailto,
        })
        data = C.cached_json(url, "openalex", timeout=20)
        if not isinstance(data, dict):
            continue
        updates: list[tuple[Any, str]] = []
        citing_payload: list[dict[str, Any]] = []
        for work in data.get("results") or []:
            summary = parse_openalex_work(work)
            w_doi = CC.normalize_doi(str(work.get("doi") or ""))
            if not summary or w_doi not in doi_to_rids:
                continue
            for rid in doi_to_rids[w_doi]:
                updates.append((Jsonb(summary), rid))
                if not (args.ingest_citing and summary["count"] > 0):
                    continue
                curl = CC.openalex_works_url({
                    "filter": f"cites:{summary['id']}",
                    "per-page": str(min(50, args.max_citing_per_work)),
                    "sort": "publication_date:desc",
                    "select": "id,doi,ids,display_name,publication_date,publication_year,authorships",
                    "mailto": mailto,
                })
                cdata = C.cached_json(curl, "openalex-cites", timeout=20)
                for cw in (cdata or {}).get("results") or []:
                    parsed_c = parse_openalex_citing_work(cw)
                    if not parsed_c or parsed_c["citing_key"] == rid:
                        continue
                    cid = parsed_c["citing_key"] if parsed_c["citing_key"] in resolver.by_id else None
                    tinfo = resolver.by_id.get(rid) or {}
                    same_grp = resolver.same_group(cid, rid) if cid else CC.authors_overlap(
                        parsed_c["citing_authors"], b_surnames=tinfo.get("surnames") or set(), b_full=tinfo.get("full_names") or set(),
                    )
                    citing_payload.append({
                        **parsed_c, "citing_id": cid, "cited_id": rid, "relation": "cites",
                        "same_group": same_grp, "eligible": True, "evidence_url": summary["url"],
                        "extractor": "openalex", "confidence": 1.0, "context": "",
                    })
        updated += len(updates)
        edges_added += len(citing_payload)
        if not args.dry_run and updates:
            with c.cursor() as cur:
                cur.executemany("UPDATE open_index.records SET external_citations = %s WHERE id = %s", updates)
                if citing_payload:
                    CC.upsert_citations(citing_payload, mode="ignore", cursor=cur)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}OpenAlex sync complete: {updated:,} records updated, {edges_added:,} citing edges synced.")
    return 0


# ---- Agent verification of community citation proposals ----


def verify_proposal_evidence(
    proposal: dict[str, Any],
    citing_rec: dict[str, Any],
    cited_rec: dict[str, Any],
    *,
    evidence_text: str | None = None,
    github_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically verifies whether upstream evidence backs a proposed (citing -> cited) edge."""
    today = dt_date.today().isoformat()
    cited_id = cited_rec["id"]
    cited_url = (cited_rec.get("url") or "").strip().lower()
    cited_repo = SW._gh_repo(cited_rec.get("repo") or cited_rec.get("url"))
    cited_doi = (cited_rec.get("doi") or "").strip().lower()
    cited_suffix = cited_id.split("/", 1)[1].lower() if "/" in cited_id else cited_id.lower()

    if isinstance(github_meta, dict) and cited_repo:
        parent_obj = github_meta.get("parent") or github_meta.get("template_repository")
        parent_full = ((parent_obj or {}).get("full_name") or "").lower() if isinstance(parent_obj, dict) else ""
        if parent_full == cited_repo:
            diverged = SW.is_diverged_fork(github_meta)
            return {
                "verified": True, "deterministic": True, "method": "github_fork",
                "eligible": diverged,
                "evidence_snippet": f"GitHub parent repository matches {parent_full} (diverged={diverged}).",
                "checked_at": today,
            }

    if evidence_text:
        low = evidence_text.lower()
        needles = (
            ("doi", cited_doi),
            ("github_repo", f"github.com/{cited_repo}" if cited_repo else ""),
            ("url", cited_url),
            ("record_id", cited_id.lower()),
            ("arxiv_or_id", cited_suffix if cited_rec.get("source") in ("arxiv", "hexagon", "palomar", "app") and len(cited_suffix) >= 8 else ""),
        )
        for kind, needle in needles:
            if needle and needle in low:
                pos = low.find(needle)
                snippet = re.sub(r"\s+", " ", evidence_text[max(0, pos - 60) : pos + len(needle) + 120]).strip()[:280]
                return {
                    "verified": True, "deterministic": True, "method": f"evidence_{kind}",
                    "eligible": True, "evidence_snippet": snippet, "checked_at": today,
                }
        if cited_repo:
            for dep in (*RP.parse_lakefile_toml(evidence_text), *RP.parse_lakefile_lean(evidence_text), *RP.parse_lake_manifest(evidence_text)):
                if CC.github_repo(dep["url"]) == cited_repo:
                    return {
                        "verified": True, "deterministic": True, "method": "lean_deps",
                        "eligible": True, "evidence_snippet": f"Direct Lean dependency {dep['name']} -> {dep['url']}", "checked_at": today,
                    }
    return {
        "verified": False, "deterministic": False, "method": "needs_human_review",
        "eligible": True,
        "evidence_snippet": "No deterministic upstream identifier match found automatically; awaiting reviewer confirmation.",
        "checked_at": today,
    }


def cmd_verify_proposals(args: argparse.Namespace) -> int:
    """Runs automated upstream evidence checks on pending open_index.citation_proposals."""
    import citations as C

    C.GH_TOKEN = C.github_token()
    resolver = C.load_resolver()
    c = store.conn()
    rows = c.execute(
        "SELECT id, citing_id, cited_id, relation, evidence_url, note FROM open_index.citation_proposals WHERE status = 'pending' ORDER BY created_at ASC LIMIT %s",
        [args.limit],
    ).fetchall()
    print(f"Checking {len(rows)} pending citation proposals...", flush=True)
    promoted = held = 0
    for pid, citing_id, cited_id, relation, ev_url, note in rows:
        citing_info, cited_info = resolver.by_id.get(citing_id), resolver.by_id.get(cited_id)
        if not citing_info or not cited_info:
            continue
        ev_text: str | None = None
        if ev_url:
            fetch_u = ev_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
            ev_text = C.cached_text(fetch_u, "proposal-evidence", timeout=15)
        gh_meta = None
        if citing_gh := citing_info.get("gh_repo"):
            gh_meta = C.cached_json(f"https://api.github.com/repos/{citing_gh}", "github-meta")
            if not ev_text and isinstance(gh_meta, dict):
                branch = gh_meta.get("default_branch") or "main"
                for probe in ("CITATION.cff", "lakefile.toml", "lakefile.lean", "lake-manifest.json", "pyproject.toml", "reproduction.yaml", "mission.yaml"):
                    if txt := C.cached_text(f"https://raw.githubusercontent.com/{citing_gh}/{branch}/{probe}", "github-files"):
                        ev_text = (ev_text or "") + "\n" + txt
        cited_rec = {
            **cited_info,
            "repo": f"https://github.com/{cited_info['gh_repo']}" if cited_info.get("gh_repo") else "",
            "doi": next((d for d, r in resolver.by_doi.items() if r == cited_id), ""),
        }
        verdict = verify_proposal_evidence(
            {"id": pid, "citing_id": citing_id, "cited_id": cited_id, "relation": relation, "evidence_url": ev_url, "note": note},
            citing_info, cited_rec, evidence_text=ev_text, github_meta=gh_meta,
        )
        if verdict["verified"] and verdict["deterministic"]:
            promoted += 1
            print(f"  + proposal #{pid}: {citing_id} -[{relation}]-> {cited_id} ({verdict['method']})")
            if not args.dry_run:
                pub = citing_info.get("published")
                with c.cursor() as cur:
                    cur.execute(
                        "UPDATE open_index.citation_proposals SET status = 'verified', verification = %s, reviewed_by = 'delphi-agent', reviewed_at = now() WHERE id = %s",
                        [Jsonb(verdict), pid],
                    )
                    CC.upsert_citations([{
                        "citing_key": citing_id, "citing_id": citing_id, "citing_source": citing_info["source"],
                        "cited_id": cited_id, "relation": relation,
                        "same_group": resolver.same_group(citing_id, cited_id),
                        "eligible": bool(verdict.get("eligible", True)),
                        "evidence_url": ev_url or "", "extractor": "proposal+agent", "confidence": 1.0,
                        "context": (note or verdict.get("evidence_snippet") or "")[:280],
                        "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                    }], mode="ignore", cursor=cur)
        else:
            held += 1
            print(f"  ? proposal #{pid}: {citing_id} -> {cited_id} held for human review")
            if not args.dry_run:
                c.execute("UPDATE open_index.citation_proposals SET verification = %s WHERE id = %s", [Jsonb(verdict), pid])
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {promoted} auto-verified, {held} awaiting human review.")
    return 0


# ---- Bidirectional arXiv <-> AI record promotion ----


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
    if src not in ("hexagon", "palomar", "openai-math", "cogentic", "yang-mills-group", "anthropic-science", "zenodo", "github"):
        return None
    if src == "github":
        repo = key.replace("__", "/", 1).lower()
        if not CC.norm_gh_repo(repo) or repo in SW.LEAN_STDLIB_REPOS or repo in MONOREPO_ROOTS or CC.is_non_research_infra(repo):
            return None
    return (src, key) if src in S.BY_NAME else None


def _upsert_promoted_entry(cur: Any, entry: dict[str, Any], item: dict[str, Any]) -> None:
    """Persists a promoted entry to open_index.entries and open_index.records in a single consistent shape."""
    if not store.get(item["id"]):
        try:
            store.save(store.Ref(item["id"]), entry)
        except store.Conflict:
            pass
    store.upsert_record(cur, item)


ARXIV_ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$", re.IGNORECASE)
ARXIV_META_CACHE = Path(__file__).resolve().parent.parent / ".cache" / "arxiv_entries.json"


def _load_arxiv_meta_cache() -> dict[str, dict[str, Any]]:
    try:
        if ARXIV_META_CACHE.exists():
            data = json.loads(ARXIV_META_CACHE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_arxiv_meta_cache(cache: dict[str, dict[str, Any]]) -> None:
    try:
        ARXIV_META_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ARXIV_META_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def fetch_arxiv_metadata_batch(
    arxiv_ids: list[str],
    *,
    batch: int = 25,
    retries: int = 3,
    sleep_s: float = 1.5,
) -> dict[str, dict[str, Any]]:
    """Resiliently fetches arXiv metadata in batches with per-ID disk caching, returning {versionless_id: raw_entry}."""
    clean = list(dict.fromkeys(
        re.sub(r"v\d+$", "", a.strip(), flags=re.IGNORECASE)
        for a in arxiv_ids
        if a and ARXIV_ID_RE.match(a.strip())
    ))
    if not clean:
        return {}
    disk_cache = _load_arxiv_meta_cache()
    out: dict[str, dict[str, Any]] = {}
    to_fetch: list[str] = []
    for aid in clean:
        if aid in disk_cache:
            out[aid] = disk_cache[aid]
        else:
            to_fetch.append(aid)
    if not to_fetch:
        return out

    arxiv = S.ArXiv()
    added = 0
    for start in range(0, len(to_fetch), batch):
        chunk = to_fetch[start : start + batch]
        fetched: dict[str, dict[str, Any]] = {}
        for attempt in range(retries):
            try:
                fetched = arxiv.fetch_many(chunk, batch=len(chunk))
                break
            except S.SourceError as err:
                if attempt + 1 < retries:
                    time.sleep(sleep_s * (attempt + 1))
                else:
                    print(f"  arXiv batch {start}..{start + len(chunk)} failed ({err}); skipping chunk", file=sys.stderr)
        out.update(fetched)
        disk_cache.update(fetched)
        added += len(fetched)
        if start + batch < len(to_fetch) and (start // batch + 1) % 20 == 0:
            _save_arxiv_meta_cache(disk_cache)
            print(f"  fetched {min(start + batch, len(to_fetch))}/{len(to_fetch)} arXiv metadata entries...", flush=True)
    if added:
        _save_arxiv_meta_cache(disk_cache)
    return out


def fetch_arxiv_batch(aids: list[str]) -> dict[str, dict[str, Any]]:
    """Compatibility alias for batch-fetching arXiv metadata."""
    return fetch_arxiv_metadata_batch(aids)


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
    import index as I

    clean_ids = list(dict.fromkeys(
        re.sub(r"v\d+$", "", a.strip(), flags=re.IGNORECASE)
        for a in arxiv_ids
        if a and ARXIV_ID_RE.match(a.strip())
    ))
    if not clean_ids:
        return []
    candidate_rids = [f"arxiv/{a}" for a in clean_ids]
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
            WHERE NOT r.gone AND elem = ANY(%s)
            """,
            [candidate_rids],
        ).fetchall()
    }
    missing = [a for a in clean_ids if f"arxiv/{a}" not in existing_ids and f"arxiv/{a}" not in existing_same]
    if not missing:
        return []

    fetched: dict[str, dict[str, Any]] = {}
    if prefetched:
        for aid in missing:
            if aid in prefetched:
                fetched[aid] = prefetched[aid]
    to_fetch = [aid for aid in missing if aid not in fetched]
    if to_fetch:
        fetched.update(fetch_arxiv_metadata_batch(to_fetch))

    day = S.today()
    entry_pairs: list[tuple[str, dict[str, Any]]] = []
    items: list[dict[str, Any]] = []
    for aid in missing:
        raw = fetched.get(aid)
        if not raw:
            continue
        entry = {**raw, "added": day, "added_by": added_by, "refreshed": day}
        item = I.to_item(entry)
        if not item:
            continue
        entry_pairs.append((item["id"], entry))
        items.append(item)

    if not dry_run and items:
        store.add_all(entry_pairs)
        with conn.cursor() as cur:
            store.upsert_records(cur, items)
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
    return len(promote_arxiv_targets(conn, missing_aids, added_by=added_by, dry_run=dry_run))


def cmd_backfill_formalized_arxiv(args: argparse.Namespace) -> int:
    """Promotes unindexed arXiv papers named in `formalizes[]` (Palomar, GitHub Lean, Formal Conjectures) and cross-links both directions."""
    c = store.conn()
    limit = int(getattr(args, "limit", 500) or 500)
    dry_run = bool(getattr(args, "dry_run", False))

    # Find records whose formalizes[] points to an arXiv identifier lacking a linked record ID.
    rows = c.execute(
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
            aid = re.sub(r"v\d+$", "", m.group(1).strip(), flags=re.IGNORECASE)
            if not ARXIV_ID_RE.match(aid):
                continue
            rec_aids.append(aid)
            if aid not in seen_aids and (limit <= 0 or len(aids_ordered) < limit):
                seen_aids.add(aid)
                aids_ordered.append(aid)
        if rec_aids:
            links.append((src_id, src_source, src_title, src_url, bool(src_verified), src_pub, form_list, rec_aids))

    allowed_aids = set(aids_ordered)
    promoted = promote_arxiv_targets(c, aids_ordered, added_by="harvest:formalized-target", dry_run=dry_run)
    promoted_by_id = {it["id"]: it["title"] for it in promoted}

    # Resolve all target arXiv titles (both previously indexed and newly promoted, including same_as aliases).
    target_rids = [f"arxiv/{a}" for a in aids_ordered]
    resolved_targets: dict[str, tuple[str, str]] = {}  # arxiv/<aid> -> (actual_record_id, title)
    if target_rids:
        for rid, title in c.execute("SELECT id, title FROM open_index.records WHERE id = ANY(%s)", [target_rids]).fetchall():
            resolved_targets[rid] = (rid, title)
        for rid, title, elem in c.execute(
            """
            SELECT r.id, r.title, elem
            FROM open_index.records r,
                 LATERAL jsonb_array_elements_text(
                   CASE WHEN jsonb_typeof(r.record->'same_as') = 'array'
                     THEN r.record->'same_as' ELSE '[]'::jsonb END
                 ) AS elem
            WHERE NOT r.gone AND elem = ANY(%s)
            """,
            [target_rids],
        ).fetchall():
            resolved_targets.setdefault(elem, (rid, title))
    for rid, title in promoted_by_id.items():
        resolved_targets.setdefault(rid, (rid, title))

    crosslinked_src = crosslinked_tgt = repro_upserted = cit_upserted = 0
    cit_rows: list[dict[str, Any]] = []
    if dry_run:
        print(
            f"[dry-run] backfill-formalized-arxiv: {len(aids_ordered)} unlinked arXiv targets across {len(links)} records; "
            f"would promote {len(promoted)} new arXiv papers."
        )
        for it in promoted[:15]:
            print(f"  [dry-run] + {it['id']} — {it['title'][:75]}")
        return 0

    import citations as C

    resolver = C.load_resolver()

    for src_id, src_source, src_title, src_url, src_verified, src_pub, form_list, _rec_aids in links:
        changed = False
        new_form: list[dict[str, Any]] = []
        matched_targets: list[tuple[str, str, str]] = []
        for elem in form_list:
            if not isinstance(elem, dict):
                continue
            item_copy = dict(elem)
            if not item_copy.get("record"):
                ident = str(item_copy.get("identifier") or "").strip()
                m = re.match(r"^arxiv:(.+)$", ident, re.IGNORECASE)
                if m:
                    aid = re.sub(r"v\d+$", "", m.group(1).strip(), flags=re.IGNORECASE)
                    if aid in allowed_aids and f"arxiv/{aid}" in resolved_targets:
                        tgt_id, tgt_title = resolved_targets[f"arxiv/{aid}"]
                        rel = str(item_copy.get("relationship") or "formalizes").strip().lower()
                        if rel not in ("formalizes", "adapts"):
                            rel = "formalizes"
                        item_copy["record"] = tgt_id
                        item_copy.setdefault("title", tgt_title)
                        matched_targets.append((tgt_id, tgt_title, rel))
                        changed = True
            new_form.append(item_copy)

        if not changed:
            continue
        with c.cursor() as cur:
            cur.execute(
                "UPDATE open_index.records SET record = jsonb_set(record, '{formalizes}', %s::jsonb) WHERE id = %s",
                [Jsonb(new_form), src_id],
            )
            crosslinked_src += 1

            is_formal_proof = src_source in ("palomar", "github", "lean")
            for tgt_id, _tgt_title, rel in matched_targets:
                is_direct_formalization = rel != "adapts"
                mark_formal = is_formal_proof and is_direct_formalization
                mark_ver = mark_formal and src_source == "palomar" and src_verified
                # 1. Append {id, title} to target's formalized_by[] (only asserting verified for direct formalizations, not adaptations).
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
                    [
                        mark_formal, mark_ver,
                        mark_formal, mark_ver,
                        src_id, fb_obj, fb_obj, tgt_id,
                    ],
                )
                crosslinked_tgt += cur.rowcount

                if is_formal_proof and src_url:
                    # Also append formalization URL and persist formalized/verified in open_index.entries (for direct formalizations).
                    if mark_formal:
                        cur.execute(
                            """
                            UPDATE open_index.records
                            SET record = jsonb_set(
                              record,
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
                            [src_url, src_url, src_url, tgt_id],
                        )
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
                            [mark_ver, src_url, src_url, src_url, tgt_id, mark_ver, src_url],
                        )

                    # 2. Upsert formal verification row into open_index.reproductions (preserving adaptation vs direct proof semantics).
                    if src_source == "palomar":
                        plat = "palomar"
                        plat_label = "Palomar"
                        art_label = "Palomar entry"
                        if not is_direct_formalization:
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
                        cov = f"Lean 4 {'adaptation' if not is_direct_formalization else 'formalization'} in {plat_label}"
                    metrics = {
                        "kind": "formal",
                        "platform": plat,
                        "platform_label": plat_label,
                        "artifact_label": art_label,
                        "relationship": rel,
                        "status": "checked" if mark_ver else ("adapted" if not is_direct_formalization else "linked"),
                        "evidence": [src_source],
                        "sync": "formalizes-backfill",
                    }
                    cur.execute(
                        """
                        INSERT INTO open_index.reproductions
                          (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                           compute, runtime, metrics, source_kind, verified)
                        VALUES (%s, %s, %s, %s, %s, %s, '', '', '', %s, 'manifest', %s)
                        ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
                        DO UPDATE SET coverage = excluded.coverage, outcome = excluded.outcome,
                          metrics = excluded.metrics, verified = excluded.verified, updated_at = now()
                        """,
                        [
                            tgt_id, src_id, src_id if src_source in ("github", "lean") else None,
                            src_url, cov[:240], outcome, Jsonb(metrics), bool(mark_ver),
                        ],
                    )
                    repro_upserted += cur.rowcount

                    # 3. Queue citation edge with resolved group membership and preserved relationship.
                    same_grp = resolver.same_group(src_id, tgt_id)
                    cit_rows.append({
                        "citing_key": src_id,
                        "citing_id": src_id,
                        "citing_source": src_source,
                        "cited_id": tgt_id,
                        "relation": rel,
                        "same_group": same_grp,
                        "eligible": True,
                        "evidence_url": src_url,
                        "extractor": "formalizes_backfill",
                        "confidence": 1.0,
                        "context": "",
                        "cited_at": src_pub.isoformat() if hasattr(src_pub, "isoformat") else (src_pub or None),
                    })

    if cit_rows:
        cit_upserted = CC.upsert_citations(cit_rows, mode="enrich", dry_run=dry_run)

    print(
        f"backfill-formalized-arxiv: promoted {len(promoted)} new arXiv papers; "
        f"cross-linked {crosslinked_src} formalizing records -> {crosslinked_tgt} targets "
        f"({repro_upserted} formal reproduction rows, {cit_upserted} citation edges).",
        flush=True,
    )
    return 0


def cmd_index_citing_arxiv(args: argparse.Namespace) -> int:
    """Promotes unindexed human arXiv papers that cite AI/formal/code works into open_index.entries + open_index.records."""
    import index as I

    target_sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    c = store.conn()
    elig_sql = "AND c.eligible" if store.has_column(c, "citations", "eligible") else ""
    rows = c.execute(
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
        [target_sources, args.limit],
    ).fetchall()
    keys = [r[0] for r in rows if citing_arxiv_id_from_key(r[0])]
    print(f"Found {len(keys)} unindexed arXiv papers citing AI/formal/code works.", flush=True)
    if not keys:
        return 0

    day = S.today()
    added = backfilled = failed = 0
    existing = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s)", [keys]).fetchall()}
    to_fetch_keys: list[str] = []
    for key in keys:
        if key in existing:
            if not args.dry_run:
                c.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [key, key])
            backfilled += 1
        else:
            to_fetch_keys.append(key)

    aids = [aid for k in to_fetch_keys if (aid := citing_arxiv_id_from_key(k))]
    fetched = fetch_arxiv_batch(aids)

    for key in to_fetch_keys:
        aid = citing_arxiv_id_from_key(key)
        raw = fetched.get(aid or "")
        if not raw:
            print(f"  skip {key}: not returned by arXiv API", file=sys.stderr)
            failed += 1
            continue
        entry = {**raw, "added": day, "added_by": "harvest:citing-ai", "refreshed": day}
        item = I.to_item(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} — {item['title'][:75]}")
            added += 1
            continue
        with c.cursor() as cur:
            _upsert_promoted_entry(cur, entry, item)
            cur.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [item["id"], key])
        added += 1
        print(f"  + indexed {item['id']} ({item.get('subject') or item.get('domain') or 'arxiv'}) — {item['title'][:70]}", flush=True)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} newly indexed, {backfilled} backfilled, {failed} failed.")
    return 0


_PROMOTABLE_AI_SOURCES = [
    "hexagon", "palomar", "openai-math", "cogentic",
    "yang-mills-group", "anthropic-science", "zenodo", "github",
]


def cmd_index_cited_ai(args: argparse.Namespace) -> int:
    """Auto-indexes unindexed AI/formal/software targets cited by records (including normal papers), then resolves those edges."""
    import citations as C
    import index as I

    c = store.conn()
    rows = c.execute(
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
        [_PROMOTABLE_AI_SOURCES, args.min_citations, args.limit * 2],
    ).fetchall()
    candidates = [(tid, n, pair) for tid, n in rows if (pair := promotable_ai_target(tid))][: args.limit]
    print(f"Found {len(candidates)} unindexed AI/formal/software targets cited >= {args.min_citations} time(s).", flush=True)
    if not candidates:
        return 0
    existing_same = {
        r[0]
        for r in c.execute(
            """
            SELECT elem
            FROM open_index.records r,
                 LATERAL jsonb_array_elements_text(
                   CASE WHEN jsonb_typeof(r.record->'same_as') = 'array'
                     THEN r.record->'same_as' ELSE '[]'::jsonb END
                 ) AS elem
            WHERE NOT r.gone
            """
        ).fetchall()
    }
    day = S.today()
    added = aliased = failed = skipped = 0
    for tid, n_citing, (src, key) in candidates:
        if tid in existing_same or c.execute("SELECT 1 FROM open_index.records WHERE id = %s", [tid]).fetchone():
            continue
        try:
            raw = S.BY_NAME[src].fetch(key)
        except (S.NotFound, S.SourceError) as err:
            print(f"  skip {tid}: {err}", file=sys.stderr)
            failed += 1
            continue
        if src == "github":
            repo_slug = raw["key"].replace("__", "/", 1)
            owner_part, repo_part = repo_slug.split("/", 1)
            if (
                repo_slug.lower() in MONOREPO_ROOTS
                or repo_slug.lower() in SW.LEAN_STDLIB_REPOS
                or owner_part.lower() == repo_part.lower()
                or CC.is_non_research_github_repo(
                    repo_slug,
                    title=str(raw.get("title") or ""),
                    description=str(raw.get("summary") or ""),
                    topics=raw.get("tags") or (),
                    has_citation_cff=bool(raw.get("citation_cff")),
                )
            ):
                skipped += 1
                print(f"  skip {tid} -> {repo_slug}: non-research/monorepo/profile GitHub repo", flush=True)
                continue
        canon_id = f"{src}/{raw['key']}"
        if canon_id != tid:
            raw["same_as"] = list(dict.fromkeys([*(raw.get("same_as") or []), tid]))
            # If the redirected canonical record is already indexed, just attach the old ID as a same_as alias.
            if existing_loaded := store.get(canon_id):
                if args.dry_run:
                    print(f"  [dry-run] would alias {tid} -> {canon_id} (cited by {n_citing})")
                    aliased += 1
                    continue
                ref, ex_entry = existing_loaded
                new_same = list(dict.fromkeys([*(ex_entry.get("same_as") or []), tid]))
                if ex_entry.get("same_as") != new_same:
                    import schema as S_
                    entry_props = set(S_.SPEC["components"]["schemas"]["Entry"]["properties"])
                    clean_ex = {k: v for k, v in {**ex_entry, "same_as": new_same}.items() if k in entry_props}
                    store.save(ref, clean_ex)
                    with c.cursor() as cur:
                        row_rec = cur.execute("SELECT record FROM open_index.records WHERE id = %s", [canon_id]).fetchone()
                        if row_rec:
                            rec_copy = {**dict(row_rec[0]), "same_as": new_same}
                            store.upsert_record(cur, rec_copy, update=True)
                    aliased += 1
                    print(f"  ~ aliased {tid} -> {canon_id} (cited by {n_citing})", flush=True)
                continue
        entry = {**raw, "added": day, "added_by": "harvest:cited-ai", "refreshed": day}
        item = I.to_item(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} (cited by {n_citing}) — {item['title'][:70]}")
            added += 1
            continue
        with c.cursor() as cur:
            _upsert_promoted_entry(cur, entry, item)
        added += 1
        print(f"  + indexed {item['id']} (cited by {n_citing}) — {item['title'][:70]}", flush=True)
    if (added or aliased) and not args.dry_run:
        C.cmd_resolve(argparse.Namespace(dry_run=False))
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} cited AI/formal targets indexed, {aliased} redirected aliases added, {skipped} filtered, {failed} failed.")
    return 0


def cmd_index_cited_arxiv(args: argparse.Namespace) -> int:
    """Auto-indexes unindexed arXiv papers heavily cited in open_index.record_references, then resolves those edges."""
    import citations as C

    c = store.conn()
    min_cites = max(1, int(getattr(args, "min_citations", 5) or 5))
    limit = max(1, int(getattr(args, "limit", 500) or 500))
    dry_run = bool(getattr(args, "dry_run", False))
    rows = c.execute(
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
    aids = [aid for tid, _ in rows if (aid := citing_arxiv_id_from_key(tid))]
    print(f"Found {len(aids)} unindexed arXiv targets cited >= {min_cites} time(s).", flush=True)
    if not aids:
        return 0
    promoted = promote_arxiv_targets(c, aids, added_by="harvest:cited-arxiv", dry_run=dry_run)
    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}Promoted {len(promoted)} cited arXiv papers.", flush=True)
    if promoted and not dry_run:
        C.cmd_resolve(argparse.Namespace(dry_run=False))
    return 0
