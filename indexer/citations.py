#!/usr/bin/env python3
"""Extracts bibliographic references and builds the citation graph in open_index.record_references and open_index.citations.

Core pipeline modules live in `indexer/citation_pipeline/`:
  - `citation_pipeline.extractors`  — per-source reference extractors and cached HTTP helpers
  - `citation_pipeline.resolver`    — `Resolver` in-memory matching index and `load_resolver`
  - `citation_pipeline.storage`     — shared-README guards, citation row builders, batch upserts
  - `citation_pipeline.llm_resolve` — unresolved inspection and DeepSeek Flash disambiguation

Usage:
    python3 indexer/citations.py extract [--sources hexagon,palomar,openai-math,zenodo] [--fraction 0.2 | --limit N] [--dry-run]
    python3 indexer/citations.py resolve [--dry-run]
    python3 indexer/citations.py inspect-unresolved [--limit 40] [--out path.json]
    python3 indexer/citations.py stats
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

from psycopg.types.json import Jsonb

import citation_common as CC
import citation_pipeline.extractors as _extractors
import software_citations as SW
import sources as S
import store

# Re-export canonical primitives and delegated helpers for callers and unit tests.
from citation_common import (
    APP_RE,
    ARXIV_RE,
    BARE_YYMM_RE,
    CACHE,
    COMMUNITY_GH_ORGS,
    DEFAULT_SOURCES,
    DOI_RE,
    FC_LEAN_RE,
    GENERIC_AUTHORS,
    GH_REPO_RE,
    GH_SUBPATH_RE,
    HERE,
    HEX_RE,
    HOST_CONCURRENCY,
    OAI_FAMILY_RE,
    OWNER_REPO_RE,
    PALOMAR_RE,
    PROBLEM_LIST_SOURCES,
    ROOT,
    STOP,
    TWO_LETTER_NON_SURNAMES,
    URL_RE,
    VALID_RELATIONS,
    YEAR_RE,
    canonical_target,
    clean_url,
    extract_urls,
    fold_latex_text,
    full_names,
    github_repo,
    github_token,
    norm_title,
    parse_bibtex,
    parse_tex_bibitems,
    strip_ver,
    surnames,
    title_words,
)
from citation_pipeline.extractors import (
    EXTRACTORS,
    GH_TOKEN,
    cached_bytes,
    cached_json,
    cached_text,
    extract_aixiv_online,
    extract_github_like,
    extract_hexagon,
    extract_openai_math,
    extract_palomar,
    extract_repo,
    extract_zenodo,
    openai_math_tree,
    parse_pdf_references,
    parse_reference_text,
)
from citation_pipeline.llm_resolve import (
    RESOLVE_PROMPT,
    cmd_inspect_unresolved,
    cmd_resolve_llm,
)
from citation_pipeline.resolver import (
    _BARE_URL_SKIP_HOSTS,
    _OAI_LEAN_MODULE_MAP,
    _OAI_LEAN_PATH_RE,
    Resolver,
    _bare_host_path,
    _split_camel,
    _url_lookup_keys,
    load_resolver,
)
from citation_pipeline.storage import (
    build_citation_row,
    is_shared_readme_ref,
    load_shared_github_repos,
    prune_shared_readme_citations,
    upsert_batch,
)
from external_citations import (
    AI_CITED_SOURCES,
    citing_arxiv_id_from_key,
    cmd_backfill_formalized_arxiv,
    cmd_index_cited_ai,
    cmd_index_cited_arxiv,
    cmd_index_citing_arxiv,
    cmd_sync_openalex,
    cmd_verify_proposals,
    openalex_doi_for_record,
    parse_openalex_citing_work,
    parse_openalex_work,
    promotable_ai_target,
    verify_proposal_evidence,
)
from software_citations import (
    GENERIC_REPO_NAMES,
    LEAN_STDLIB_NAMES,
    LEAN_STDLIB_REPOS,
    cmd_sync_reproductions,
    extract_lean_deps_from_repo,
    parse_citation_cff_refs,
    parse_git_manifest_urls,
    parse_lake_manifest,
    parse_lakefile_lean,
    parse_lakefile_toml,
    parse_pyproject_deps,
    parse_reproduction_manifest,
)


def cmd_extract(args: argparse.Namespace) -> int:
    global GH_TOKEN
    GH_TOKEN = github_token()
    _extractors.GH_TOKEN = GH_TOKEN
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    unknown = [s for s in sources if s not in EXTRACTORS]
    if unknown:
        raise SystemExit(f"unknown source(s): {', '.join(unknown)}; choose from {', '.join(EXTRACTORS)}")

    print("Loading record index for resolution...", flush=True)
    resolver = load_resolver()
    print(f"Loaded {len(resolver.by_id):,} records ({len(resolver.non_arxiv_index):,} core AI/formal records for title matching).", flush=True)

    already = set()
    if not args.force:
        already = {r[0] for r in store.conn().execute("SELECT DISTINCT citing_id FROM open_index.record_references").fetchall()}
        if already:
            print(f"Skipping {len(already):,} records already in record_references (use --force to re-extract).", flush=True)

    targets: list[dict[str, Any]] = []
    for src in sources:
        rows = store.conn().execute(
            """
            SELECT id, source, url, record
            FROM open_index.records
            WHERE source = %s AND NOT gone
            ORDER BY published DESC NULLS LAST, id
            """,
            [src],
        ).fetchall()
        total_src = len(rows)
        if args.limit is not None:
            want = min(args.limit, total_src)
        elif args.fraction is not None:
            want = max(1, math.ceil(total_src * args.fraction)) if total_src else 0
        else:
            want = total_src
        picked = []
        done_in_src = 0
        for rid, s, url, rec_json in rows:
            if rid in already:
                done_in_src += 1
                continue
            if done_in_src + len(picked) >= want:
                break
            picked.append({"id": rid, "source": s, "url": url, "record": rec_json})
        print(f"  {src}: {total_src} live, {done_in_src} already extracted, {len(picked)} queued (target {want})", flush=True)
        targets.extend(picked)

    if not targets:
        print("Nothing to extract.")
        return 0

    if any(t["source"] == "openai-math" for t in targets):
        print("Loading openai/math GitHub tree...", flush=True)
        openai_math_tree()

    shared_repos = load_shared_github_repos(args.dry_run)
    if shared_repos:
        print(f"Guarding {len(shared_repos):,} shared umbrella GitHub repos from readme_url fan-out.", flush=True)

    total_refs = total_cits = done = empty = 0
    batch_refs: list[dict[str, Any]] = []
    CHUNK = 100

    def extract_one(rec: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        return rec["id"], EXTRACTORS[rec["source"]](rec)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for rid, refs in pool.map(extract_one, targets):
            done += 1
            if not refs:
                empty += 1
            else:
                batch_refs.extend(refs)
            if done % CHUNK == 0 or done == len(targets):
                nr, nc = upsert_batch(batch_refs, resolver, args.dry_run, shared_repos=shared_repos)
                total_refs += nr
                total_cits += nc
                batch_refs.clear()
                print(
                    f"  progress {done}/{len(targets)} records "
                    f"(empty={empty}, refs={total_refs:,}, resolved_edges={total_cits:,})",
                    flush=True,
                )

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {done} records processed, {total_refs:,} references, {total_cits:,} resolved citation edges.")
    return 0


def sync_internal_links(resolver: Resolver, dry_run: bool) -> int:
    """Syncs curated record.discussion[] (indexed follow-up papers) and record.formalizes[] into open_index.citations."""
    c = store.conn()
    cit_rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    disc_rows = c.execute(
        """
        SELECT r.id AS cited_id, d->>'record' AS citing_id, coalesce(d->>'stance', '') AS stance,
               coalesce(d->>'date', '') AS d_date, left(coalesce(d->>'text', ''), 280) AS snippet
        FROM open_index.records r, jsonb_array_elements(r.record->'discussion') d
        WHERE r.discussed > 0 AND coalesce(d->>'record', '') <> ''
        """
    ).fetchall()
    stance_to_rel = {"extends": "extends", "simplifies": "extends", "confirms": "cites", "solves": "cites"}
    for cited_id, citing_id, stance, d_date, snippet in disc_rows:
        if citing_id == cited_id or citing_id not in resolver.by_id or cited_id not in resolver.by_id:
            continue
        rel = stance_to_rel.get(stance, "cites")
        key = (citing_id, cited_id, rel)
        if key in seen:
            continue
        seen.add(key)
        cited_at = d_date if re.match(r"^\d{4}-\d{2}-\d{2}$", d_date) else None
        cit_rows.append(
            build_citation_row(
                citing_id=citing_id,
                cited_id=cited_id,
                relation=rel,
                extractor="discussion",
                confidence=1.0,
                resolver=resolver,
                context=snippet,
                cited_at=cited_at,
            )
        )

    form_rows = c.execute(
        """
        SELECT r.id AS citing_id, f->>'record' AS cited_id, coalesce(f->>'relationship', 'formalizes') AS rel
        FROM open_index.records r, jsonb_array_elements(r.record->'formalizes') f
        WHERE r.source IN ('formal-conjectures', 'lean')
          AND jsonb_typeof(r.record->'formalizes') = 'array'
          AND coalesce(f->>'record', '') <> ''
        """
    ).fetchall()
    for citing_id, cited_id, rel in form_rows:
        if citing_id == cited_id or citing_id not in resolver.by_id or cited_id not in resolver.by_id:
            continue
        if rel not in VALID_RELATIONS:
            rel = "formalizes"
        key = (citing_id, cited_id, rel)
        if key in seen:
            continue
        seen.add(key)
        cit_rows.append(
            build_citation_row(
                citing_id=citing_id,
                cited_id=cited_id,
                relation=rel,
                extractor="formalizes",
                confidence=1.0,
                resolver=resolver,
            )
        )

    if cit_rows and not dry_run:
        CC.upsert_citations(cit_rows, mode="ignore")
    return len(cit_rows)


def cmd_resolve(args: argparse.Namespace) -> int:
    print("Loading record index...", flush=True)
    resolver = load_resolver()
    internal_n = sync_internal_links(resolver, args.dry_run)
    print(f"Synced {internal_n} curated discussion/formalizes citation edges.", flush=True)

    # Paginate unresolved references by primary key (citing_id, ref_index) to avoid pooler SSL timeouts.
    rows: list[tuple[Any, ...]] = []
    last_key: tuple[str, int] | None = None
    batch_size = 25000
    while True:
        batch = None
        for attempt in range(3):
            try:
                c = store.conn()
                if last_key is None:
                    batch = c.execute(
                        """
                        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
                               target_id, target_url, relation, extractor
                        FROM open_index.record_references
                        WHERE resolved_id IS NULL
                        ORDER BY citing_id, ref_index
                        LIMIT %s
                        """,
                        [batch_size],
                    ).fetchall()
                else:
                    batch = c.execute(
                        """
                        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
                               target_id, target_url, relation, extractor
                        FROM open_index.record_references
                        WHERE resolved_id IS NULL AND (citing_id, ref_index) > (%s, %s)
                        ORDER BY citing_id, ref_index
                        LIMIT %s
                        """,
                        [last_key[0], last_key[1], batch_size],
                    ).fetchall()
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < batch_size:
            break
        last_key = (batch[-1][0], batch[-1][1])

    print(f"Checking {len(rows):,} unresolved references...", flush=True)
    updates = []
    cit_rows = []
    seen: set[tuple[str, str, str]] = set()
    by_method: Counter[str] = Counter()
    for citing_id, ref_index, raw_text, p_title, p_doi, target_id, target_url, relation, extractor in rows:
        parsed = {k: v for k, v in (("title", p_title), ("doi", p_doi)) if v}
        ref = {"citing_id": citing_id, "raw_text": raw_text, "parsed": parsed, "target_id": target_id, "target_url": target_url}
        targets = resolver.resolve_all(ref)
        if not targets:
            continue
        resolved_id, method, conf = targets[0]
        by_method[method or "unknown"] += 1
        updates.append({"resolved_id": resolved_id, "match_method": method, "confidence": conf, "citing_id": citing_id, "ref_index": ref_index})
        for target_rid, _t_method, t_conf in targets:
            key = (citing_id, target_rid, relation)
            if key not in seen:
                seen.add(key)
                cit_rows.append(
                    build_citation_row(
                        citing_id=citing_id,
                        cited_id=target_rid,
                        relation=relation,
                        extractor=extractor,
                        confidence=t_conf,
                        resolver=resolver,
                    )
                )

    multi_url_rows: list[tuple[Any, ...]] = []
    for attempt in range(3):
        try:
            multi_url_rows = store.conn().execute(
                """
                SELECT citing_id, raw_text, target_url, resolved_id, relation, extractor
                FROM open_index.record_references
                WHERE resolved_id IS NOT NULL
                  AND raw_text LIKE '%http%http%'
                """
            ).fetchall()
            break
        except Exception:
            store.reset()
            if attempt == 2:
                raise
    extra_multi = 0
    for citing_id, raw_text, target_url, primary_resolved, relation, extractor in multi_url_rows:
        for target_rid, _t_method, t_conf in resolver.resolve_all({
            "citing_id": citing_id,
            "raw_text": raw_text,
            "target_url": target_url,
            "target_id": primary_resolved,
            "parsed": {},
        }):
            if target_rid == primary_resolved:
                continue
            key = (citing_id, target_rid, relation)
            if key not in seen:
                seen.add(key)
                extra_multi += 1
                cit_rows.append(
                    build_citation_row(
                        citing_id=citing_id,
                        cited_id=target_rid,
                        relation=relation,
                        extractor=extractor,
                        confidence=t_conf,
                        resolver=resolver,
                    )
                )

    print(
        f"Newly resolved: {len(updates):,} refs (+{extra_multi:,} secondary multi-URL targets) "
        f"-> {len(cit_rows):,} citation edges ({dict(by_method)})",
        flush=True,
    )
    if args.dry_run:
        pruned = prune_shared_readme_citations(True)
        if pruned:
            print(f"[dry-run] Would prune {pruned:,} shared umbrella readme_url citation edges.", flush=True)
        return 0
    if not updates and not cit_rows:
        pruned = prune_shared_readme_citations(False)
        if pruned:
            print(f"Pruned {pruned:,} shared umbrella readme_url citation edges.", flush=True)
        return 0
    for i in range(0, len(updates), 1000):
        chunk = updates[i : i + 1000]
        for attempt in range(3):
            try:
                with store.conn().cursor() as cur:
                    cur.execute(
                        """
                        UPDATE open_index.record_references r
                        SET resolved_id = x.resolved_id, match_method = x.match_method, confidence = x.confidence
                        FROM jsonb_to_recordset(%s::jsonb) AS x(
                          citing_id text, ref_index integer, resolved_id text, match_method text, confidence real
                        )
                        WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index
                        """,
                        [Jsonb(chunk)],
                    )
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
    for i in range(0, len(cit_rows), 1000):
        CC.upsert_citations(cit_rows[i : i + 1000], mode="ignore")
    print("Applied updates to database.", flush=True)
    pruned = prune_shared_readme_citations(args.dry_run)
    if pruned:
        print(f"Pruned {pruned:,} shared umbrella readme_url citation edges.", flush=True)
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    c = store.conn()
    ref_tot, ref_res = c.execute("SELECT count(*), count(resolved_id) FROM open_index.record_references").fetchone()
    cit_tot, cit_indep = c.execute("SELECT count(*), count(*) FILTER (WHERE NOT same_group) FROM open_index.citations").fetchone()
    cited_recs = c.execute("SELECT count(*) FROM open_index.records WHERE citations_count > 0").fetchone()[0]
    print(f"record_references: {ref_tot:,} total, {ref_res:,} resolved ({(100 * ref_res / ref_tot) if ref_tot else 0:.1f}%)")
    print(f"citations:         {cit_tot:,} total edges, {cit_indep:,} independent edges across {cited_recs:,} cited records")

    print("\nBy citing source:")
    for src, n_rec, n_ref, n_res in c.execute(
        """
        SELECT split_part(citing_id, '/', 1) AS src, count(distinct citing_id), count(*), count(resolved_id)
        FROM open_index.record_references GROUP BY 1 ORDER BY 2 DESC
        """
    ).fetchall():
        print(f"  {src:18s} {n_rec:5d} records  {n_ref:6d} refs  {n_res:5d} resolved")

    print("\nBy match method:")
    for m, n in c.execute("SELECT coalesce(match_method, '(unresolved)'), count(*) FROM open_index.record_references GROUP BY 1 ORDER BY 2 DESC").fetchall():
        print(f"  {m:16s} {n:6d}")

    print("\nTop 15 cited non-arXiv records (independent citations_count):")
    for rid, cit, tot, title in c.execute(
        """
        SELECT id, citations_count, total_citations_count, title
        FROM open_index.records
        WHERE citations_count > 0 AND source NOT IN ('arxiv', 'doi')
        ORDER BY citations_count DESC, total_citations_count DESC, published DESC NULLS LAST
        LIMIT 15
        """
    ).fetchall():
        print(f"  [{cit:3d} indep / {tot:3d} tot] {rid} — {title[:75]}")

    print("\nTop 10 cited arXiv records (cited by core AI/formal works):")
    for rid, cit, title in c.execute(
        """
        SELECT id, citations_count, title
        FROM open_index.records
        WHERE citations_count > 0 AND source = 'arxiv'
        ORDER BY citations_count DESC, published DESC NULLS LAST
        LIMIT 10
        """
    ).fetchall():
        print(f"  [{cit:3d}] {rid} — {title[:80]}")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract", help="extract references from core records and resolve into citations")
    ex.add_argument("--sources", default=",".join(DEFAULT_SOURCES))
    ex.add_argument("--fraction", type=float, help="fraction of each source to extract (e.g. 0.2 for 20%%)")
    ex.add_argument("--limit", type=int, help="max records per source to extract")
    ex.add_argument("--workers", type=int, default=12)
    ex.add_argument("--force", action="store_true")
    ex.add_argument("--dry-run", action="store_true")

    rs = sub.add_parser("resolve", help="re-run resolution on unresolved record_references")
    rs.add_argument("--dry-run", action="store_true")

    iu = sub.add_parser("inspect-unresolved", help="inspect unresolved references and DeepSeek candidates")
    iu.add_argument("--limit", type=int, default=25)
    iu.add_argument("--out", help="optional JSON output path")

    rl = sub.add_parser("resolve-llm", help="resolve pre-filtered ambiguous references with DeepSeek Flash")
    rl.add_argument("--limit", type=int, default=50)
    rl.add_argument("--batch-size", type=int, default=25)
    rl.add_argument("--min-confidence", type=float, default=0.80)
    rl.add_argument("--allow-paid-deepseek", action="store_true")
    rl.add_argument("--max-cost-usd", type=float)
    rl.add_argument("--dry-run", action="store_true")
    rl.add_argument("--verbose", action="store_true")

    oa = sub.add_parser("sync-openalex", help="sync external scholarly citations from OpenAlex for human-indexable papers")
    oa.add_argument("--sources", default="arxiv,doi,zenodo,github,app")
    oa.add_argument("--limit", type=int, default=500)
    oa.add_argument("--ingest-citing", action="store_true", help="also pull citing papers from OpenAlex into open_index.citations")
    oa.add_argument("--max-citing-per-work", type=int, default=25)
    oa.add_argument("--dry-run", action="store_true")

    vp = sub.add_parser("verify-proposals", help="verify pending community citation proposals against upstream evidence")
    vp.add_argument("--limit", type=int, default=50)
    vp.add_argument("--dry-run", action="store_true")

    sr = sub.add_parser("sync-reproductions", help="harvest missions and structured reproductions (mission.yaml, gaussianx, CertifiedGaps)")
    sr.add_argument("--sources", default="github,app,lean")
    sr.add_argument("--ids", help="comma-separated record IDs to sync specifically (e.g. github/LionSR__gaussianx,app/APP-261217-0000)")
    sr.add_argument("--limit", type=int, default=200)
    sr.add_argument("--index-targets", action="store_true", help="also promote unindexed arXiv target papers referenced by reproductions")
    sr.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("sync-prove2me", help="sync public Prove2Me Lean 4 formal-verification missions into open_index.reproductions")
    sp.add_argument("--mode", choices=("auto", "public", "api"), default="auto", help="sync source: public web catalog, authenticated API, or both (default: auto)")
    sp.add_argument("--types", default="ResearchPaper,OpenProblem", help="comma-separated public Prove2Me mission types to scan")
    sp.add_argument("--workers", type=int, default=6, help="concurrent HTTP workers for public catalog sync")
    sp.add_argument("--limit-pages", type=int, default=0, help="max catalog pages per mission type (0 = all)")
    sp.add_argument("--refresh", action="store_true", help="bypass local Prove2Me HTML cache")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--with-history", action="store_true", help="also fetch milestone edit histories for statement-mismatch notes")
    sp.add_argument("--index-targets", action="store_true", help="also promote verified unindexed arXiv target papers referenced by Prove2Me missions")
    sp.add_argument("--backfill-limit", type=int, default=0, help="max unmatched Prove2Me ResearchPaper missions to scan for arXiv backfilling (0 = all)")
    sp.add_argument("--dry-run", action="store_true")

    bf = sub.add_parser("backfill-formalized-arxiv", help="promote unindexed arXiv papers named in formalizes[] (Palomar, Lean repos, Formal Conjectures) and cross-link both directions")
    bf.add_argument("--limit", type=int, default=500)
    bf.add_argument("--dry-run", action="store_true")

    ic = sub.add_parser("index-citing-arxiv", help="auto-index human arXiv papers (any category) that cite indexed AI/formal/code works")
    ic.add_argument("--sources", default=",".join(AI_CITED_SOURCES))
    ic.add_argument("--limit", type=int, default=100)
    ic.add_argument("--dry-run", action="store_true")

    ia = sub.add_parser("index-cited-ai", help="auto-index unindexed AI/formal/software works cited by normal or indexed papers")
    ia.add_argument("--min-citations", type=int, default=1)
    ia.add_argument("--limit", type=int, default=100)
    ia.add_argument("--dry-run", action="store_true")

    iar = sub.add_parser("index-cited-arxiv", help="auto-index unindexed arXiv papers heavily cited by indexed works")
    iar.add_argument("--min-citations", type=int, default=5)
    iar.add_argument("--limit", type=int, default=500)
    iar.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="summarize citation graph and top cited records")
    return ap


def _cmd_sync_prove2me(args: argparse.Namespace) -> int:
    import prove2me as P

    return P.cmd_sync_prove2me(args)


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    dispatch = {
        "extract": cmd_extract,
        "resolve": cmd_resolve,
        "inspect-unresolved": cmd_inspect_unresolved,
        "resolve-llm": cmd_resolve_llm,
        "sync-openalex": cmd_sync_openalex,
        "verify-proposals": cmd_verify_proposals,
        "sync-reproductions": cmd_sync_reproductions,
        "sync-prove2me": _cmd_sync_prove2me,
        "backfill-formalized-arxiv": cmd_backfill_formalized_arxiv,
        "index-citing-arxiv": cmd_index_citing_arxiv,
        "index-cited-ai": cmd_index_cited_ai,
        "index-cited-arxiv": cmd_index_cited_arxiv,
        "stats": cmd_stats,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.modules.setdefault("citations", sys.modules[__name__])
    sys.exit(main())
