"""GitHub GraphQL star sync and idempotent record/citation graph consolidation."""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from collections import Counter
from typing import Any

import delphi.core as CC
import delphi.db.store as store
from delphi.citations.repo_extract import is_notice_path


def _gh_graphql(query: str, token: str) -> dict[str, Any]:
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "delphi-citations/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


# The files in which a repository lists its tasks and its reports.
MANIFESTS = ("mission.yaml", "reproduction.yaml")
MANIFEST_FIELDS = " ".join(f'm{i}: object(expression: "HEAD:{name}") {{ __typename }}' for i, name in enumerate(MANIFESTS))


def new_manifest(node: dict[str, Any]) -> str:
    """The manifest a repository has at its root, in an answer that asked for MANIFEST_FIELDS."""
    return next((name for i, name in enumerate(MANIFESTS) if node.get(f"m{i}")), "")


def cmd_sync_stars(args: argparse.Namespace) -> int:
    """Batch-syncs GitHub star counts via GraphQL for github, standalone lean, app, and single-repo palomar records.

    It also notes a mission.yaml or reproduction.yaml that a listed repository has added since it was read. Without
    that, sync-reproductions would not look at the repository until its weekly refresh.
    """
    token = CC.github_token()
    if not token:
        print("Error: GITHUB_TOKEN / GH_TOKEN / gh auth required for GraphQL star sync.", file=sys.stderr)
        return 1
    c = store.conn()
    has_col = store.has_column(c, "records", "stars")
    if has_col:
        rows = c.execute(
            """
            SELECT id, source, url, coalesce(record->>'repo', ''), coalesce((record->>'stars')::int, 0), stars
            FROM open_index.records
            WHERE NOT gone AND source IN ('github', 'lean', 'app', 'palomar')
            """
        ).fetchall()
    else:
        rows = [
            (*r, r[4]) for r in c.execute(
                """
                SELECT id, source, url, coalesce(record->>'repo', ''), coalesce((record->>'stars')::int, 0)
                FROM open_index.records
                WHERE NOT gone AND source IN ('github', 'lean', 'app', 'palomar')
                """
            ).fetchall()
        ]

    pal_counts: Counter[str] = Counter()
    parsed_rows: list[tuple[str, str, str, str, int, int, bool]] = []
    clear_ids: list[str] = []
    for rid, src, url, repo, cur_stars, col_stars in rows:
        slug = CC.norm_gh_repo(repo) or CC.norm_gh_repo(url)
        if not slug:
            continue
        is_subpath = bool(src == "lean" and CC.GH_SUBPATH_RE.search(url or ""))
        if src == "palomar":
            pal_counts[slug.lower()] += 1
        parsed_rows.append((rid, src, slug, url, cur_stars, col_stars, is_subpath))

    targets: list[tuple[str, str, int, int]] = []
    for rid, src, slug, _url, cur_stars, col_stars, is_subpath in parsed_rows:
        low = slug.lower()
        # Never stamp a monorepo's star count onto individual Palomar theorems or subpath Lean entries.
        if src == "palomar" and (low in CC.DEDICATED_MONOREPOS or pal_counts[low] > 1):
            if cur_stars > 0 or col_stars > 0:
                clear_ids.append(rid)
            continue
        if is_subpath:
            if cur_stars > 0 or col_stars > 0:
                clear_ids.append(rid)
            continue
        targets.append((rid, slug, cur_stars, col_stars))

    print(f"Syncing GitHub stars via GraphQL for {len(targets):,} repo-backed records ({len(clear_ids)} monorepo clears)...", flush=True)
    unread = {
        r[0] for r in c.execute(
            """
            SELECT id FROM open_index.records
            WHERE NOT gone AND source IN ('github', 'app') AND NOT record ? 'mission' AND coalesce(record->>'reproduction_manifest', '') = ''
            """
        ).fetchall()
    }
    updates: list[tuple[str, int]] = []
    manifests: list[tuple[str, str]] = []
    for start in range(0, len(targets), 50):
        chunk = targets[start:start + 50]
        fields = []
        for i, (rid, slug, _cur, _col) in enumerate(chunk):
            owner, name = slug.split("/", 1)
            fields.append(f'r{i}: repository(owner: "{owner.replace(chr(34), "")}", name: "{name.replace(chr(34), "")}") {{ stargazerCount {MANIFEST_FIELDS if rid in unread else ""} }}')
        try:
            payload = _gh_graphql("query { " + " ".join(fields) + " }", token)
        except Exception as err:
            print(f"  batch {start}: GraphQL error ({err})", file=sys.stderr)
            continue
        data = payload.get("data") or {}
        for i, (rid, _slug, cur_stars, col_stars) in enumerate(chunk):
            node = data.get(f"r{i}")
            if isinstance(node, dict) and (manifest := new_manifest(node)):
                manifests.append((rid, manifest))
            if isinstance(node, dict) and isinstance(node.get("stargazerCount"), int):
                st = max(0, int(node["stargazerCount"]))
                if st != cur_stars or st != col_stars:
                    updates.append((rid, st))

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Star changes: {len(updates):,} updated, {len(clear_ids):,} monorepo stars cleared.", flush=True)
    for rid, manifest in manifests:
        print(f"{mode}New manifest: {rid} has {manifest}", flush=True)
    if args.dry_run:
        return 0
    with c.cursor() as cur:
        for rid, manifest in manifests:
            store.patch_record_json(cur, rid, {"reproduction_manifest": manifest})
    if clear_ids:
        if has_col:
            c.execute("UPDATE open_index.records SET stars = 0, record = record - 'stars' WHERE id = ANY(%s)", [clear_ids])
        else:
            c.execute("UPDATE open_index.records SET record = record - 'stars' WHERE id = ANY(%s)", [clear_ids])
        c.execute("UPDATE open_index.entries SET entry = entry - 'stars', version = version + 1, updated_at = now() WHERE id = ANY(%s) AND entry ? 'stars'", [clear_ids])
    for i in range(0, len(updates), 200):
        chunk = updates[i:i + 200]
        ids = [x[0] for x in chunk]
        st_arr = [x[1] for x in chunk]
        if has_col:
            c.execute(
                """
                WITH u AS (SELECT * FROM unnest(%s::text[], %s::integer[]) AS x(id, stars))
                UPDATE open_index.records r
                SET stars = u.stars, record = r.record || jsonb_build_object('stars', u.stars)
                FROM u WHERE r.id = u.id
                """,
                [ids, st_arr],
            )
        else:
            c.execute(
                """
                WITH u AS (SELECT * FROM unnest(%s::text[], %s::integer[]) AS x(id, stars))
                UPDATE open_index.records r
                SET record = r.record || jsonb_build_object('stars', u.stars)
                FROM u WHERE r.id = u.id
                """,
                [ids, st_arr],
            )
        c.execute(
            """
            WITH u AS (SELECT * FROM unnest(%s::text[], %s::integer[]) AS x(id, stars))
            UPDATE open_index.entries e
            SET entry = e.entry || jsonb_build_object('stars', u.stars), version = e.version + 1, updated_at = now()
            FROM u WHERE e.id = u.id
            """,
            [ids, st_arr],
        )
    return 0


def _migrate_record_edges(conn: Any, src_id: str, dst_id: str, dst_source: str) -> None:
    """Migrates citations, references, reproductions, proposals, votes, comments, mentions, and submissions onto dst_id."""
    conn.execute(
        """
        INSERT INTO open_index.citations
          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
           extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at)
        SELECT citing_key, citing_id, citing_source, %s, relation, same_group, eligible, evidence_url,
               extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at
        FROM open_index.citations
        WHERE cited_id = %s AND citing_key <> %s
        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
        """,
        [dst_id, src_id, dst_id],
    )
    conn.execute(
        """
        INSERT INTO open_index.citations
          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
           extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at)
        SELECT %s, %s, %s, cited_id, relation, same_group, eligible, evidence_url,
               extractor, confidence, context, '', '', '', cited_at
        FROM open_index.citations
        WHERE citing_id = %s AND cited_id <> %s
        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
        """,
        [dst_id, dst_id, dst_source, src_id, dst_id],
    )
    # Remove old outgoing rows before deleting src_id (citing_id FK is ON DELETE SET NULL, which would leave ghosts).
    conn.execute("DELETE FROM open_index.citations WHERE citing_id = %s OR citing_key = %s", [src_id, src_id])
    conn.execute("DELETE FROM open_index.citations WHERE citing_id = %s AND cited_id = %s", [dst_id, dst_id])
    conn.execute("UPDATE open_index.record_references SET resolved_id = %s WHERE resolved_id = %s", [dst_id, src_id])
    conn.execute(
        "UPDATE open_index.reproductions SET target_id = %s WHERE target_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.reproductions r2 WHERE r2.target_id = %s AND coalesce(r2.source_record_id, '') = coalesce(open_index.reproductions.source_record_id, '') AND r2.artifact_url = open_index.reproductions.artifact_url)",
        [dst_id, src_id, dst_id],
    )
    conn.execute(
        "UPDATE open_index.reproductions SET source_record_id = %s WHERE source_record_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.reproductions r2 WHERE r2.target_id = open_index.reproductions.target_id AND r2.source_record_id = %s AND r2.artifact_url = open_index.reproductions.artifact_url)",
        [dst_id, src_id, dst_id],
    )
    conn.execute("UPDATE open_index.reproductions SET library_id = %s WHERE library_id = %s", [dst_id, src_id])
    conn.execute("UPDATE open_index.citation_proposals SET cited_id = %s WHERE cited_id = %s", [dst_id, src_id])
    conn.execute("UPDATE open_index.citation_proposals SET citing_id = %s WHERE citing_id = %s", [dst_id, src_id])
    conn.execute(
        "UPDATE open_index.votes SET record_id = %s WHERE record_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.votes v2 WHERE v2.record_id = %s AND v2.voter = open_index.votes.voter)",
        [dst_id, src_id, dst_id],
    )
    conn.execute("UPDATE open_index.comments SET record_id = %s WHERE record_id = %s", [dst_id, src_id])
    conn.execute(
        "UPDATE open_index.mentions SET record_id = %s WHERE record_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.mentions m2 WHERE m2.record_id = %s AND m2.comment_id = open_index.mentions.comment_id)",
        [dst_id, src_id, dst_id],
    )
    conn.execute("UPDATE open_index.submissions SET record_id = %s WHERE record_id = %s", [dst_id, src_id])
    conn.execute("DELETE FROM open_index.records WHERE id = %s", [src_id])


_DERIVED_RECORD_FIELDS = frozenset({
    "score", "reactions", "comments", "reviews", "citations", "mentions", "discussed", "disputed", "external_citations",
})


def _patch_entry(c: Any, record_id: str, patch: dict[str, Any]) -> None:
    """Patches top-level keys on an open_index.entries row without crashing on legacy extra fields."""
    import delphi.core.schema as schema
    from psycopg.types.json import Jsonb

    if not patch:
        return
    probe = {"key": "k", "source": "s", "url": "https://example.org", "title": "t", **patch}
    if schema.problems(probe, {"$ref": "#/components/schemas/Entry"}, record_id):
        return
    if hit := store.get(record_id):
        ref, old = hit
        merged = {**old, **patch}
        if merged == old:
            return
        if not schema.problems(merged, {"$ref": "#/components/schemas/Entry"}, record_id):
            store.save(ref, merged)
            return
    payload = Jsonb(patch)
    c.execute(
        """
        UPDATE open_index.entries
        SET entry = entry || %s::jsonb, version = version + 1, updated_at = now()
        WHERE id = %s AND NOT (entry @> %s::jsonb)
        """,
        [payload, record_id, payload],
    )


def _consolidate_repo_records(c: Any, dry_run: bool) -> tuple[int, int, int]:
    """Consolidates 1-to-1 GitHub+Palomar pairs, duplicate Palomar revisions, and multi-theorem cross-links."""
    import delphi.core.schema as schema
    import delphi.index.consolidate as IDX
    from psycopg.types.json import Jsonb

    rows = c.execute(
        """
        SELECT id, source, record
        FROM open_index.records
        WHERE NOT gone AND source IN ('github', 'palomar', 'lean')
        ORDER BY id
        """
    ).fetchall()
    all_items = [{**rec, "id": rid, "source": src} for rid, src, rec in rows if isinstance(rec, dict)]
    plan = IDX.plan_repo_consolidation(all_items)

    merged_gh_pal = merged_pal_dups = crosslinked = 0
    for host_i, child_is in plan["crosslinks"]:
        host = dict(all_items[host_i])
        host_id = host["id"]
        by = list(host.get("formalized_by") or [])
        seen = {b.get("id") for b in by}
        added = 0
        for ci in child_is:
            child = all_items[ci]
            if child["id"] not in seen:
                by.append({"id": child["id"], "title": child.get("title") or child["id"]})
                seen.add(child["id"])
                added += 1
        if added:
            crosslinked += 1
            host["formalized_by"] = by
            all_items[host_i] = host
            if not dry_run:
                c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(host), host_id])

    for gh_i, pal_is in plan["gh_pal_merges"]:
        gh_rec = all_items[gh_i]
        gh_id = gh_rec["id"]
        pal_recs = [all_items[i] for i in pal_is]
        merged_rec = IDX.merge_palomar_into_github(gh_rec, pal_recs)
        rec_clean = {k: v for k, v in merged_rec.items() if k not in _DERIVED_RECORD_FIELDS}
        if schema.problems(rec_clean, {"$ref": "#/components/schemas/Record"}, gh_id):
            continue
        merged_gh_pal += len(pal_is)
        if not dry_run:
            patch = {
                k: rec_clean[k]
                for k in ("title", "authors", "summary", "tags", "formalized", "verified", "trust",
                          "ai_models", "ai_providers", "ai_model_ids", "ai_disclosure", "ai_acknowledgement", "formalizes", "formalizations", "authorship", "human_understanding", "same_as")
                if k in rec_clean and rec_clean[k]
            }
            if rec_clean.get("discussion"):
                disc = [{k: v for k, v in d.items() if k != "record"} for d in rec_clean["discussion"] if isinstance(d, dict) and d.get("kind")]
                if disc:
                    patch["discussion"] = disc
            _patch_entry(c, gh_id, patch)
            for prec in pal_recs:
                pid = prec["id"]
                _patch_entry(c, pid, {"merged_into": gh_id})
                _migrate_record_edges(c, pid, gh_id, "github")
            store.upsert_record(c, rec_clean, update=True)
            c.execute("SELECT open_index.refresh_citation_counts(%s)", [gh_id])

    for keep_i, dup_is in plan["pal_dedups"]:
        keep_rec = all_items[keep_i]
        keep_id = keep_rec["id"]
        dups = [all_items[i] for i in dup_is]
        merged_pal_dups += len(dups)
        if not dry_run:
            same_as = list(dict.fromkeys([*(keep_rec.get("same_as") or []), *(d["id"] for d in dups)]))
            keep_clean = {k: v for k, v in {**keep_rec, "same_as": same_as}.items() if k not in _DERIVED_RECORD_FIELDS}
            _patch_entry(c, keep_id, {"same_as": same_as})
            for d in dups:
                dup_id = d["id"]
                _patch_entry(c, dup_id, {"merged_into": keep_id})
                _migrate_record_edges(c, dup_id, keep_id, "palomar")
            c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(keep_clean), keep_id])
            c.execute("SELECT open_index.refresh_citation_counts(%s)", [keep_id])

    return merged_gh_pal, merged_pal_dups, crosslinked


def _consolidate_paper_records(c: Any, dry_run: bool) -> int:
    """Cross-source exact-same-paper consolidation (app > arxiv > hexagon > palomar > zenodo)."""
    import delphi.core.schema as schema
    import delphi.index.consolidate as IDX

    # Pre-filter candidate duplicate titles in Postgres so we only fetch full JSONB records for ~1k candidates instead of 100k+ arXiv rows.
    paper_rows = c.execute(
        """
        WITH cand AS (
          SELECT id, source, lower(regexp_replace(trim(title), '[^[:alnum:]]+', ' ', 'g')) AS nt
          FROM open_index.records
          WHERE NOT gone AND NOT (record ? 'problem')
            AND source IN ('app', 'arxiv', 'hexagon', 'aixiv-online', 'palomar', 'zenodo')
            AND char_length(trim(title)) >= 15
        ),
        dup_titles AS (
          SELECT nt FROM cand GROUP BY nt HAVING count(DISTINCT source) > 1
        )
        SELECT r.id, r.source, r.record
        FROM open_index.records r
        JOIN cand ca ON ca.id = r.id
        JOIN dup_titles dt ON dt.nt = ca.nt
        ORDER BY r.id
        """
    ).fetchall()
    paper_items = [{**rec, "id": rid, "source": src} for rid, src, rec in paper_rows if isinstance(rec, dict)]
    paper_plan = IDX.plan_paper_consolidation(paper_items)
    merged_papers = 0
    for keep_i, dup_is in paper_plan:
        keep_rec = paper_items[keep_i]
        keep_id = keep_rec["id"]
        keep_src = keep_rec["source"]
        dup_recs = [paper_items[i] for i in dup_is]
        merged_rec = IDX.merge_paper_duplicates(keep_rec, dup_recs)
        rec_clean = {k: v for k, v in merged_rec.items() if k not in _DERIVED_RECORD_FIELDS}
        if schema.problems(rec_clean, {"$ref": "#/components/schemas/Record"}, keep_id):
            continue
        merged_papers += len(dup_is)
        if not dry_run:
            patch = {
                k: rec_clean[k]
                for k in ("domain", "pdf", "doi", "journal_ref", "repo", "origin",
                          "formalized", "verified", "agent_ready", "trust", "authorship", "human_understanding",
                          "mission", "tags", "ai_models", "ai_providers", "ai_model_ids", "ai_disclosure", "ai_acknowledgement", "repositories", "formalizes", "formalizations", "same_as", "summary")
                if k in rec_clean and rec_clean[k]
            }
            if rec_clean.get("discussion"):
                disc = [{k: v for k, v in d.items() if k != "record"} for d in rec_clean["discussion"] if isinstance(d, dict) and d.get("kind")]
                if disc:
                    patch["discussion"] = disc
            _patch_entry(c, keep_id, patch)
            for drec in dup_recs:
                did = drec["id"]
                _patch_entry(c, did, {"merged_into": keep_id})
                _migrate_record_edges(c, did, keep_id, keep_src)
            store.upsert_record(c, rec_clean, update=True)
            c.execute("SELECT open_index.refresh_citation_counts(%s)", [keep_id])
    return merged_papers


def _link_companion_repos_and_papers(c: Any, dry_run: bool) -> int:
    """Bidirectional companion repo <-> paper cross-linking (github/* <-> arxiv/* or app/*) and OpenAlex companion citation relocation."""
    from psycopg.types.json import Jsonb

    comp_pairs: set[tuple[str, str]] = set()
    # (a) Explicit same_group formalizes edges between a GitHub repo and an indexed paper
    for gh_id, paper_id in c.execute(
        """
        SELECT c.citing_id, c.cited_id
        FROM open_index.citations c
        JOIN open_index.records g ON g.id = c.citing_id AND NOT g.gone AND g.source = 'github'
        JOIN open_index.records p ON p.id = c.cited_id AND NOT p.gone AND p.source IN ('arxiv', 'app')
        WHERE c.eligible AND c.same_group AND c.relation = 'formalizes'
        """
    ).fetchall():
        comp_pairs.add((gh_id, paper_id))
    # (b) Companion paper arXiv IDs declared in CITATION.cff (recorded as OpenAlex companion citations).
    # Also relocate copied OpenAlex companion-paper citations from github/* onto the separate live paper record
    # so multiple repos sharing one CITATION.cff never duplicate the paper's citations.
    alias_map: dict[str, str] = {}
    for old_id, tgt_id in c.execute(
        "SELECT id, entry->>'merged_into' FROM open_index.entries WHERE entry ? 'merged_into'"
    ).fetchall():
        if tgt_id:
            alias_map[old_id] = tgt_id
    relocated_comp_cites: list[tuple[str, str, str]] = []
    for gh_id, ctx in c.execute(
        """
        SELECT DISTINCT c.cited_id, c.context
        FROM open_index.citations c
        JOIN open_index.records g ON g.id = c.cited_id AND NOT g.gone AND g.source = 'github'
        WHERE c.context LIKE 'Cites companion paper arXiv:%'
        """
    ).fetchall():
        m = re.search(r"arXiv:(\d{4}\.\d{4,5})", ctx or "")
        if m:
            raw_pid = f"arxiv/{m.group(1)}"
            pid = alias_map.get(raw_pid, raw_pid)
            comp_pairs.add((gh_id, pid))
            if pid != gh_id:
                relocated_comp_cites.append((gh_id, pid, f"arXiv:{m.group(1)}"))
    if relocated_comp_cites and not dry_run:
        live_targets = {
            r[0]
            for r in c.execute(
                "SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
                [sorted({pid for _, pid, _ in relocated_comp_cites})],
            ).fetchall()
        }
        for gh_id, pid, label in relocated_comp_cites:
            if pid not in live_targets:
                continue
            src_ctx = f"Cites companion paper {label} (OpenAlex)"
            dst_ctx = f"Cites {label} (OpenAlex)"
            c.execute(
                """
                INSERT INTO open_index.citations
                  (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
                   extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at)
                SELECT citing_key, citing_id, citing_source, %s, relation, same_group, eligible, evidence_url,
                       extractor, confidence, %s, citing_title, citing_authors, citing_url, cited_at
                FROM open_index.citations
                WHERE cited_id = %s AND context = %s AND citing_key <> %s
                ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                """,
                [pid, dst_ctx, gh_id, src_ctx, pid],
            )
            c.execute("DELETE FROM open_index.citations WHERE cited_id = %s AND context = %s", [gh_id, src_ctx])
    # (c) Bidirectional same_group citation between a GitHub repo and an indexed paper
    for gh_id, paper_id in c.execute(
        """
        SELECT DISTINCT c1.citing_id, c1.cited_id
        FROM open_index.citations c1
        JOIN open_index.citations c2 ON c2.citing_id = c1.cited_id AND c2.cited_id = c1.citing_id
        JOIN open_index.records g ON g.id = c1.citing_id AND NOT g.gone AND g.source = 'github'
        JOIN open_index.records p ON p.id = c1.cited_id AND NOT p.gone AND p.source IN ('arxiv', 'app')
        WHERE c1.eligible AND c1.same_group AND c2.eligible AND c2.same_group
        """
    ).fetchall():
        comp_pairs.add((gh_id, paper_id))

    linked_companions = 0
    if not comp_pairs:
        return linked_companions
    all_ids = sorted({x for pair in comp_pairs for x in pair})
    rec_map: dict[str, dict[str, Any]] = {}
    for rid, rec in c.execute("SELECT id, record FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [all_ids]).fetchall():
        if isinstance(rec, dict):
            rec_map[rid] = dict(rec)
    by_paper: dict[str, list[str]] = {}
    by_gh: dict[str, list[str]] = {}
    for gh_id, pid in sorted(comp_pairs):
        if gh_id in rec_map and pid in rec_map:
            by_paper.setdefault(pid, []).append(gh_id)
            by_gh.setdefault(gh_id, []).append(pid)
    for pid, gh_ids in by_paper.items():
        prec = rec_map[pid]
        fb = list(prec.get("formalized_by") or [])
        seen_fb = {b.get("id") for b in fb}
        changed = False
        for gid in gh_ids:
            if gid not in seen_fb:
                fb.append({"id": gid, "title": str(rec_map[gid].get("title") or gid)})
                seen_fb.add(gid)
                changed = True
        if not prec.get("repo") and len(gh_ids) == 1 and (rurl := rec_map[gh_ids[0]].get("repo") or rec_map[gh_ids[0]].get("url")):
            prec["repo"] = rurl
            changed = True
        if changed:
            prec["formalized_by"] = fb
            linked_companions += 1
            if not dry_run:
                pclean = {k: v for k, v in prec.items() if k not in _DERIVED_RECORD_FIELDS}
                c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(pclean), pid])
                if prec.get("repo"):
                    _patch_entry(c, pid, {"repo": prec["repo"]})
    for gid, pids in by_gh.items():
        grec = rec_map[gid]
        fms = list(grec.get("formalizes") or [])
        seen_fm = {str(f.get("record") or f.get("identifier") or "") for f in fms}
        changed = False
        for pid in pids:
            if pid not in seen_fm:
                ident = f"arXiv:{pid[6:]}" if pid.startswith("arxiv/") else pid
                fms.append({"identifier": ident, "record": pid, "title": str(rec_map[pid].get("title") or pid), "relationship": "formalizes"})
                seen_fm.add(pid)
                changed = True
        if changed:
            grec["formalizes"] = fms
            linked_companions += 1
            if not dry_run:
                gclean = {k: v for k, v in grec.items() if k not in _DERIVED_RECORD_FIELDS}
                c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(gclean), gid])
                _patch_entry(c, gid, {"formalizes": fms})
    return linked_companions


def _prune_noisy_edges_and_records(c: Any, dry_run: bool) -> tuple[int, int, int]:
    """Prunes bogus NOTICE/formalization.yaml edges, non-research dev-tool repos, and suspicious uncited Zenodo deposits."""
    bad_notices = [
        (ck, cid, rel)
        for ck, cid, rel, ctx in c.execute(
            "SELECT citing_key, cited_id, relation, context FROM open_index.citations WHERE extractor = 'gh_notice'"
        ).fetchall()
        if not is_notice_path((ctx or "").removeprefix("Attributed in ").strip())
    ]
    bad_fyaml = [
        (ck, cid, rel)
        for ck, cid, rel, ctx in c.execute(
            "SELECT citing_key, cited_id, relation, context FROM open_index.citations WHERE extractor = 'gh_formalization_yaml'"
        ).fetchall()
        if (ctx or "").removeprefix("Referenced in ").strip().rsplit("/", 1)[-1].lower() != "formalization.yaml"
    ]
    pruned = bad_notices + bad_fyaml
    if pruned and not dry_run:
        for ck, cid, rel in pruned:
            c.execute("DELETE FROM open_index.citations WHERE citing_key=%s AND cited_id=%s AND relation=%s", [ck, cid, rel])

    # Prune non-research developer-tool / Lean-infra GitHub repos (never drops voted/commented or cited non-infra repos)
    pruned_dev_repos = 0
    for rid, rec_json, cites in c.execute(
        """
        SELECT r.id, r.record, r.citations_count
        FROM open_index.records r
        WHERE NOT r.gone AND r.source = 'github'
          AND r.comments_count = 0 AND r.reviews_count = 0
          AND NOT EXISTS (SELECT 1 FROM open_index.votes v WHERE v.record_id = r.id)
          AND NOT EXISTS (SELECT 1 FROM open_index.comments cm WHERE cm.record_id = r.id)
        """
    ).fetchall():
        if not isinstance(rec_json, dict) or not rid.startswith("github/"):
            continue
        slug = rid[7:].replace("__", "/", 1)
        if not CC.is_non_research_github_repo(
            slug,
            title=str(rec_json.get("title") or ""),
            description=str(rec_json.get("summary") or ""),
            topics=rec_json.get("tags") or (),
            has_citation_cff=bool(rec_json.get("citation_cff")),
        ):
            continue
        if int(cites or 0) > 0 and not CC.is_non_research_infra(slug):
            continue
        pruned_dev_repos += 1
        if not dry_run:
            c.execute("DELETE FROM open_index.citations WHERE citing_id = %s OR citing_key = %s", [rid, rid])
            c.execute("DELETE FROM open_index.record_references WHERE citing_id = %s OR target_id = %s OR resolved_id = %s", [rid, rid, rid])
            c.execute("DELETE FROM open_index.entries WHERE id = %s", [rid])
            c.execute("DELETE FROM open_index.records WHERE id = %s", [rid])

    # Prune suspicious / Russian / Cyrillic uncited Zenodo records (preserving any record with votes, comments, or citations)
    pruned_zenodo = 0
    for rid, rec_json in c.execute(
        """
        SELECT r.id, r.record
        FROM open_index.records r
        WHERE NOT r.gone AND r.source = 'zenodo'
          AND r.citations_count = 0 AND r.total_citations_count = 0
          AND r.discussed = 0 AND r.comments_count = 0 AND r.reviews_count = 0
          AND NOT EXISTS (SELECT 1 FROM open_index.votes v WHERE v.record_id = r.id)
          AND NOT EXISTS (SELECT 1 FROM open_index.comments cm WHERE cm.record_id = r.id)
        """
    ).fetchall():
        if not isinstance(rec_json, dict):
            continue
        if not CC.is_suspicious_zenodo_record(
            str(rec_json.get("title") or ""),
            authors=rec_json.get("authors") or (),
            summary=str(rec_json.get("summary") or ""),
            published=str(rec_json.get("published") or ""),
        ):
            continue
        pruned_zenodo += 1
        if not dry_run:
            c.execute("DELETE FROM open_index.citations WHERE citing_id = %s OR citing_key = %s", [rid, rid])
            c.execute("DELETE FROM open_index.record_references WHERE citing_id = %s OR target_id = %s OR resolved_id = %s", [rid, rid, rid])
            c.execute("DELETE FROM open_index.entries WHERE id = %s", [rid])
            c.execute("DELETE FROM open_index.records WHERE id = %s", [rid])

    return len(pruned), pruned_dev_repos, pruned_zenodo


def cmd_consolidate(args: argparse.Namespace) -> int:
    """Idempotently consolidates 1-to-1 GitHub+Palomar pairs, duplicate Palomar revisions, multi-theorem links, and bogus NOTICE edges."""
    c = store.conn()
    merged_gh_pal, merged_pal_dups, crosslinked = _consolidate_repo_records(c, args.dry_run)
    merged_papers = _consolidate_paper_records(c, args.dry_run)
    linked_companions = _link_companion_repos_and_papers(c, args.dry_run)
    pruned_edges, pruned_dev_repos, pruned_zenodo = _prune_noisy_edges_and_records(c, args.dry_run)

    mode = "[dry-run] " if args.dry_run else ""
    print(
        f"{mode}Consolidated {merged_gh_pal} GitHub+Palomar duplicates, {merged_pal_dups} Palomar revisions, "
        f"{merged_papers} cross-source paper duplicates, cross-linked {crosslinked} host repos + {linked_companions} companion records, "
        f"pruned {pruned_edges} noisy provenance edges, {pruned_dev_repos} non-research dev-tool repos, and {pruned_zenodo} suspicious Zenodo records.",
        flush=True,
    )
    return 0
