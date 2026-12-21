"""Citation graph hygiene (Phase 1) and citation count drift refresh (Phase 2)."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

import citation_common as CC
from delphi.works.matching import norm_title, person_author_match, record_gh_slug_and_owner

_OPENALEX_URL_RE = re.compile(r"^https?://openalex\.org/W", re.I)


def _follow_merged_into(start_id: str, merged_map: dict[str, str]) -> str:
    cur = start_id
    seen = {cur}
    for _ in range(8):
        nxt = merged_map.get(cur)
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        cur = nxt
    return cur


def _rewrite_citation_citing_key(
    conn: Any,
    old_key: str,
    cited_id: str,
    relation: str,
    new_key: str,
    new_citing_id: str | None,
    new_source: str,
) -> str:
    """Safely moves or merges one citation edge to new_key, dropping self-loops and resolving PK conflicts."""
    if new_key == cited_id:
        conn.execute(
            "DELETE FROM open_index.citations WHERE citing_key = %s AND cited_id = %s AND relation = %s",
            [old_key, cited_id, relation],
        )
        return "deleted_self"
    exists = conn.execute(
        "SELECT 1 FROM open_index.citations WHERE citing_key = %s AND cited_id = %s AND relation = %s",
        [new_key, cited_id, relation],
    ).fetchone()
    if exists:
        conn.execute(
            """
            UPDATE open_index.citations dst
            SET citing_id = coalesce(dst.citing_id, %s),
                same_group = dst.same_group OR src.same_group,
                confidence = greatest(dst.confidence, src.confidence)
            FROM open_index.citations src
            WHERE dst.citing_key = %s AND dst.cited_id = %s AND dst.relation = %s
              AND src.citing_key = %s AND src.cited_id = %s AND src.relation = %s
            """,
            [new_citing_id, new_key, cited_id, relation, old_key, cited_id, relation],
        )
        conn.execute(
            "DELETE FROM open_index.citations WHERE citing_key = %s AND cited_id = %s AND relation = %s",
            [old_key, cited_id, relation],
        )
        return "merged_dup"
    conn.execute(
        """
        UPDATE open_index.citations
        SET citing_key = %s,
            citing_id = coalesce(%s, citing_id),
            citing_source = %s
        WHERE citing_key = %s AND cited_id = %s AND relation = %s
        """,
        [new_key, new_citing_id, new_source, old_key, cited_id, relation],
    )
    return "rewritten"


def _fix_openalex_url_keys(conn: Any, touched: set[str], *, dry_run: bool) -> int:
    oa_rows = conn.execute(
        "SELECT citing_key, cited_id, relation, citing_source FROM open_index.citations WHERE citing_key ~* '^https?://openalex\\.org/W'"
    ).fetchall()
    for ck, cid, rel, csrc in oa_rows:
        new_key = f"openalex/{CC.oa_short(ck)}"
        touched.add(cid)
        if dry_run:
            print(f"  [cit:openalex-url] {ck} -> {new_key} (cited={cid}, rel={rel})")
        else:
            _rewrite_citation_citing_key(conn, ck, cid, rel, new_key, None, csrc or "doi")
    return len(oa_rows)


def _rewrite_merged_citing_keys(
    conn: Any,
    live_meta: dict[str, tuple[str, str, str, str]],
    touched: set[str],
    *,
    dry_run: bool,
) -> int:
    merged_map = {
        rid: target
        for rid, target in conn.execute(
            "SELECT id, entry->>'merged_into' FROM open_index.entries WHERE entry ? 'merged_into'"
        ).fetchall()
        if target
    }
    stale_rows = conn.execute(
        """
        SELECT c.citing_key, c.cited_id, c.relation
        FROM open_index.citations c
        JOIN open_index.entries e ON e.id = c.citing_key AND e.entry ? 'merged_into'
        """
    ).fetchall()
    fixed = 0
    for ck, cid, rel in stale_rows:
        dest = _follow_merged_into(ck, merged_map)
        if dest == ck:
            continue
        live = live_meta.get(dest)
        new_cid = dest if live else None
        new_src = live[0] if live else dest.split("/", 1)[0]
        fixed += 1
        touched.add(cid)
        if dry_run:
            print(f"  [cit:merged-into] {ck} -> {dest} (cited={cid}, rel={rel})")
        else:
            _rewrite_citation_citing_key(conn, ck, cid, rel, dest, new_cid, new_src)
    return fixed


def _backfill_live_citing_ids(conn: Any, touched: set[str], *, dry_run: bool) -> int:
    unlinked_rows = conn.execute(
        """
        SELECT c.citing_key, c.cited_id, c.relation, r.source
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.citing_key AND NOT r.gone
        WHERE c.citing_id IS NULL
        """
    ).fetchall()
    for ck, cid, rel, rsrc in unlinked_rows:
        touched.add(cid)
        if dry_run:
            print(f"  [cit:backfill-id] {ck} ({rsrc}) -> {cid} [{rel}]")
    if not dry_run and unlinked_rows:
        conn.execute(
            """
            UPDATE open_index.citations c
            SET citing_id = r.id, citing_source = r.source
            FROM open_index.records r
            WHERE c.citing_id IS NULL AND r.id = c.citing_key AND NOT r.gone
            """
        )
    return len(unlinked_rows)


def _index_live_titles(
    live_meta: dict[str, tuple[str, str, str, str]],
) -> dict[str, list[tuple[str, str, str, str]]]:
    """Indexes live records with long normalized titles (>=25 chars, >=3 words) for exact-title lookup."""
    by_nt: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    for rid, (src, title, authors, repo) in live_meta.items():
        nt = norm_title(title)
        if len(nt) >= 25 and len(nt.split()) >= 3:
            _, gh_owner = record_gh_slug_and_owner(rid, repo)
            by_nt[nt].append((rid, src, authors, gh_owner))
    return by_nt


def _match_external_title_work(
    ctitle: str,
    cauthors: str,
    cid: str,
    by_nt: dict[str, list[tuple[str, str, str, str]]],
    work_of: dict[str, str],
) -> str | None:
    """Returns the unique live `work_id` matching an unindexed external citation by title + author."""
    cands = by_nt.get(norm_title(ctitle or ""))
    if not cands:
        return None
    cited_wid = work_of.get(cid, cid)
    matched = [
        m for m in cands
        if work_of.get(m[0], m[0]) != cited_wid
        and person_author_match(cauthors or "", m[2], gh_owner_b=m[3])
    ]
    matched_works = sorted({work_of.get(m[0], m[0]) for m in matched})
    return matched_works[0] if len(matched_works) == 1 else None


def _link_external_title_matches(
    conn: Any,
    live_meta: dict[str, tuple[str, str, str, str]],
    touched: set[str],
    *,
    dry_run: bool,
) -> int:
    work_of = {rid: wid for wid, rid in conn.execute("SELECT work_id, record_id FROM open_index.work_records").fetchall()}
    by_nt = _index_live_titles(live_meta)

    ext_rows = conn.execute(
        """
        SELECT citing_key, citing_source, cited_id, relation, citing_title, citing_authors
        FROM open_index.citations
        WHERE citing_id IS NULL AND eligible AND length(coalesce(citing_title, '')) >= 25
        """
    ).fetchall()
    linked = 0
    for ck, _, cid, rel, ctitle, cauthors in ext_rows:
        if ck in live_meta or _OPENALEX_URL_RE.match(ck):
            continue
        live_id = _match_external_title_work(ctitle or "", cauthors or "", cid, by_nt, work_of)
        if not live_id or live_id not in live_meta:
            continue
        live_src = live_meta[live_id][0]
        linked += 1
        touched.add(cid)
        if ck.startswith("openalex/"):
            if dry_run:
                print(f"  [cit:openalex-live] {ck} -> {live_id} (cited={cid}, title={ctitle[:55]!r})")
            else:
                _rewrite_citation_citing_key(conn, ck, cid, rel, live_id, live_id, live_src)
        elif dry_run:
            print(f"  [cit:ext-live-id] {ck} citing_id -> {live_id} (cited={cid}, title={ctitle[:55]!r})")
        else:
            conn.execute(
                "UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND cited_id = %s AND relation = %s",
                [live_id, ck, cid, rel],
            )
    return linked


def sync_citation_hygiene(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Fixes malformed OpenAlex keys, stale merged_into citing keys, unlinked live citers, and external title matches."""
    touched_targets: set[str] = set()
    live_meta = {
        rid: (src, title, authors, repo)
        for rid, src, title, authors, repo in conn.execute(
            """
            SELECT r.id, r.source, r.title, coalesce(r.authors, ''), coalesce(f.repo, '')
            FROM open_index.records r
            LEFT JOIN open_index.record_resources f ON f.id = r.id
            WHERE NOT r.gone
            """
        ).fetchall()
    }
    stats = {
        "openalex_url_fixed": _fix_openalex_url_keys(conn, touched_targets, dry_run=dry_run),
        "merged_into_fixed": _rewrite_merged_citing_keys(conn, live_meta, touched_targets, dry_run=dry_run),
        "citing_id_backfilled": _backfill_live_citing_ids(conn, touched_targets, dry_run=dry_run),
        "external_title_linked": _link_external_title_matches(conn, live_meta, touched_targets, dry_run=dry_run),
        "targets_refreshed": 0,
    }
    if not dry_run and touched_targets:
        for tid in sorted(touched_targets):
            conn.execute("SELECT open_index.refresh_citation_counts(%s)", [tid])
        stats["targets_refreshed"] = len(touched_targets)
    return stats


def sync_citation_counts(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Detects and refreshes any record whose stored citation counts drift from open_index.work_citations."""
    drifted = conn.execute(
        """
        WITH per_work AS (
          SELECT cited_work_id AS work_id, citing_work_id, bool_or(same_group) AS same_group
          FROM open_index.work_citations
          WHERE eligible
          GROUP BY cited_work_id, citing_work_id
        ),
        expected AS (
          SELECT work_id,
                 count(*) FILTER (WHERE NOT same_group)::int AS indep_cnt,
                 count(*)::int AS total_cnt
          FROM per_work
          GROUP BY work_id
        ),
        scoped_records AS (
          SELECT r.id,
                 coalesce(wr.work_id, r.id) AS work_id,
                 r.citations_count,
                 r.total_citations_count
          FROM open_index.records r
          LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
          WHERE NOT r.gone
            AND (
              r.citations_count > 0
              OR r.total_citations_count > 0
              OR wr.work_id IS NOT NULL
              OR EXISTS (SELECT 1 FROM open_index.citations c WHERE c.cited_id = r.id AND c.eligible)
            )
        )
        SELECT sr.id, sr.citations_count, sr.total_citations_count,
               coalesce(e.indep_cnt, 0) AS exp_indep,
               coalesce(e.total_cnt, 0) AS exp_total
        FROM scoped_records sr
        LEFT JOIN expected e ON e.work_id = sr.work_id
        WHERE sr.citations_count <> coalesce(e.indep_cnt, 0)
           OR sr.total_citations_count <> coalesce(e.total_cnt, 0)
        ORDER BY sr.id
        """
    ).fetchall()
    for rid, c1, t1, c2, t2 in drifted:
        if dry_run:
            print(f"  [counts:drift] {rid}: stored=({c1}, {t1}) -> expected=({c2}, {t2})")
        else:
            conn.execute("SELECT open_index.refresh_citation_counts(%s)", [rid])
    return {"drifted": len(drifted), "refreshed": 0 if dry_run else len(drifted)}
