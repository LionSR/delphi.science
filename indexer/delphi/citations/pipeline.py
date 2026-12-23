"""Extracts bibliographies from indexed records into `record_references` and `citations`, and reports on the graph."""

from __future__ import annotations

import itertools
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg

import delphi.core as CC
import delphi.db.store as store
from delphi.citations.extractors import EXTRACTORS, openai_math_tree
from delphi.citations.resolver import load_resolver
from delphi.citations.storage import load_shared_github_repos, upsert_batch


def extract_references(
    *,
    sources: str = "hexagon,aixiv-online,palomar,openai-math,app,cogentic,yang-mills-group,anthropic-science,zenodo,github,lean",
    fraction: float | None = None,
    limit: int | None = None,
    workers: int = 12,
    force: bool = False,
    dry_run: bool = False,
) -> int:
    CC.set_github_token(CC.github_token())
    sources = [s.strip() for s in sources.split(",") if s.strip()]
    unknown = [s for s in sources if s not in EXTRACTORS]
    if unknown:
        raise SystemExit(f"unknown source(s): {', '.join(unknown)}; choose from {', '.join(EXTRACTORS)}")

    print("Loading record index for resolution...", flush=True)
    resolver = load_resolver()
    print(f"Loaded {len(resolver.by_id):,} records ({len(resolver.non_arxiv_index):,} core AI/formal records for title matching).", flush=True)

    already = set()
    if not force:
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
        if limit is not None:
            want = min(limit, total_src)
        elif fraction is not None:
            want = max(1, math.ceil(total_src * fraction)) if total_src else 0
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

    shared_repos = load_shared_github_repos(dry_run)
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
        """Stores the references and returns how many, their edges, and how many records failed."""
        try:
            return *upsert_batch(refs, resolver, dry_run, shared_repos=shared_repos), 0
        except (psycopg.DataError, psycopg.IntegrityError):
            pass
        nr = nc = bad = 0
        for rid, own in itertools.groupby(refs, key=lambda r: r["citing_id"]):
            try:
                r, c = upsert_batch(list(own), resolver, dry_run, shared_repos=shared_repos)
            except (psycopg.DataError, psycopg.IntegrityError) as err:
                print(f"  failed {rid}: {type(err).__name__}: {err}", file=sys.stderr, flush=True)
                bad += 1
            else:
                nr, nc = nr + r, nc + c
        return nr, nc, bad

    with ThreadPoolExecutor(max_workers=workers) as pool:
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

    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}Done: {done} records processed, {total_refs:,} references, {total_cits:,} resolved citation edges, {failed} failed.")
    return 1 if failed else 0


def print_stats() -> int:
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
