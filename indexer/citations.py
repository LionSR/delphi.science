#!/usr/bin/env python3
"""Extracts bibliographic references and builds the citation graph in open_index.record_references and open_index.citations.

Core pipeline modules live in `delphi.citations`:
  - `delphi.citations.extractors`  — per-source reference extractors and cached HTTP helpers
  - `delphi.citations.resolver`    — `Resolver` in-memory matching index and `load_resolver`
  - `delphi.citations.storage`     — shared-README guards, citation row builders, batch upserts
  - `delphi.citations.llm_resolve` — unresolved inspection and DeepSeek Flash disambiguation

Usage:
    python3 indexer/citations.py extract [--sources hexagon,palomar,openai-math,zenodo] [--fraction 0.2 | --limit N] [--dry-run]
    python3 indexer/citations.py resolve [--dry-run]
    python3 indexer/citations.py inspect-unresolved [--limit 40] [--out path.json]
    python3 indexer/citations.py stats
"""

from __future__ import annotations

import argparse
import itertools
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

import psycopg

import delphi.core as CC
import delphi.db.store as store
from delphi.citations.extractors import (
    EXTRACTORS,
    openai_math_tree,
)
from delphi.citations.llm_resolve import (
    cmd_inspect_unresolved,
    cmd_resolve_llm,
)
from delphi.citations.resolver import (
    load_resolver,
)
from delphi.citations.storage import (
    cmd_resolve,
    load_shared_github_repos,
    upsert_batch,
)
from delphi.citations.external.backfill import (
    cmd_backfill_formalized_arxiv,
    cmd_index_cited_ai,
    cmd_index_cited_arxiv,
    cmd_index_citing_arxiv,
)
from delphi.citations.external.openalex import cmd_sync_openalex
from delphi.citations.external.proposals import cmd_verify_proposals
from delphi.citations.software import (
    cmd_sync_reproductions,
)
from delphi.prove2me.sync import cmd_sync_prove2me


def cmd_extract(args: argparse.Namespace) -> int:
    CC.set_github_token(CC.github_token())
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

    total_refs = total_cits = done = empty = failed = 0
    batch_refs: list[dict[str, Any]] = []
    CHUNK = 100

    def extract_one(rec: dict[str, Any]) -> tuple[str, list[dict[str, Any]] | None]:
        try:
            return rec["id"], EXTRACTORS[rec["source"]](rec)
        except Exception as err:  # one unreadable record must not stop the records queued after it
            print(f"  failed {rec['id']}: {type(err).__name__}: {err}", file=sys.stderr, flush=True)
            return rec["id"], None

    def store_batch(refs: list[dict[str, Any]]) -> tuple[int, int, int]:
        """Stores the references and returns how many, their edges, and how many records failed. If the database refuses
        the batch, each record is stored on its own, so that one does not hold back the others."""
        try:
            return *upsert_batch(refs, resolver, args.dry_run, shared_repos=shared_repos), 0
        except (psycopg.DataError, psycopg.IntegrityError):
            pass
        nr = nc = bad = 0
        for rid, own in itertools.groupby(refs, key=lambda r: r["citing_id"]):
            try:
                r, c = upsert_batch(list(own), resolver, args.dry_run, shared_repos=shared_repos)
            except (psycopg.DataError, psycopg.IntegrityError) as err:
                print(f"  failed {rid}: {type(err).__name__}: {err}", file=sys.stderr, flush=True)
                bad += 1
            else:
                nr, nc = nr + r, nc + c
        return nr, nc, bad

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for rid, refs in pool.map(extract_one, targets):
            done += 1
            if refs is None:  # nothing is stored, so the next run reads it again
                failed += 1
            elif not refs:
                empty += 1
            else:
                batch_refs.extend(refs)
            if done % CHUNK == 0 or done == len(targets):
                nr, nc, bad = store_batch(batch_refs)
                total_refs += nr
                total_cits += nc
                failed += bad
                batch_refs.clear()
                print(
                    f"  progress {done}/{len(targets)} records "
                    f"(empty={empty}, refs={total_refs:,}, resolved_edges={total_cits:,})",
                    flush=True,
                )

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {done} records processed, {total_refs:,} references, {total_cits:,} resolved citation edges, {failed} failed.")
    return 1 if failed else 0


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
    ex.add_argument("--sources", default=",".join(CC.DEFAULT_SOURCES))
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
    ic.add_argument("--sources", default=",".join(CC.AI_CITED_SOURCES))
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
        "sync-prove2me": cmd_sync_prove2me,
        "backfill-formalized-arxiv": cmd_backfill_formalized_arxiv,
        "index-citing-arxiv": cmd_index_citing_arxiv,
        "index-cited-ai": cmd_index_cited_ai,
        "index-cited-arxiv": cmd_index_cited_arxiv,
        "stats": cmd_stats,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
