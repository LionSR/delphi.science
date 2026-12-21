"""Pure work-group component assembly and Postgres persistence for canonical works."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable

import citation_common as CC
from delphi.works.edges import (
    PAPER_SOURCES,
    _detect_umbrellas_and_citations,
    _edges_companion_repos,
    _edges_declared_links,
    _edges_exact_and_same_source,
    _edges_lab_announcements,
    _normalize_live_records,
)
from delphi.works.matching import LinkEvidence, WorkGroup, norm_summary_prefix

# Deterministic priority for choosing the canonical primary record_id (= work_id) of a work.
WORK_PRIMARY_PRIORITY: dict[str, int] = {
    "app": 0,
    "openai-math": 1,
    "anthropic-science": 2,
    "yang-mills-group": 3,
    "web": 4,
    "arxiv": 5,
    "cogentic": 6,
    "hexagon": 7,
    "aixiv-online": 8,
    "palomar": 9,
    "zenodo": 10,
    "lean": 11,
    "github": 12,
}

_RULE_ORDER: dict[str, int] = {
    "exact_title": 0,
    "same_source_duplicate": 0,
    "citation_cff": 1,
    "repo_1to1": 2,
    "lab_announcement_pair": 3,
    "declared_formalization": 4,
    "companion_repo_title": 5,
}

_UnionFind = CC.UnionFind


def _relation_for_member(rec: dict[str, Any], is_primary: bool) -> str:
    if is_primary:
        return "primary"
    src = str(rec.get("source") or "")
    if src == "github":
        return "code"
    if src in ("lean", "palomar"):
        return "formalization"
    if src in ("anthropic-science", "web", "cogentic"):
        return "announcement"
    return "version"


def _primary_sort_key(rec: dict[str, Any]) -> tuple[int, str, str]:
    src = str(rec.get("source") or "")
    return (
        WORK_PRIMARY_PRIORITY.get(src, 99),
        str(rec.get("published") or "9999-99-99"),
        str(rec.get("id") or ""),
    )


def _assemble_work_groups(
    by_id: dict[str, dict[str, Any]],
    raw_edges: list[LinkEvidence],
) -> tuple[list[WorkGroup], list[LinkEvidence]]:
    """Merges candidate edges under the different-title paper guardrail and builds WorkGroups."""
    uf = _UnionFind(by_id.keys())
    accepted: list[LinkEvidence] = []
    seen_pairs: set[tuple[str, str]] = set()
    ordered_edges = sorted(raw_edges, key=lambda e: (_RULE_ORDER.get(e.rule, 99), e.a, e.b))
    comp_members: dict[str, set[str]] = {rid: {rid} for rid in by_id}

    for ev in ordered_edges:
        if (ev.a, ev.b) in seen_pairs:
            continue
        seen_pairs.add((ev.a, ev.b))
        ra, rb = uf.find(ev.a), uf.find(ev.b)
        if ra == rb:
            continue
        papers_a = [m for m in comp_members[ra] if by_id[m]["source"] in PAPER_SOURCES]
        papers_b = [m for m in comp_members[rb] if by_id[m]["source"] in PAPER_SOURCES]
        if papers_a and papers_b:
            if not ({by_id[m]["nt"] for m in papers_a} & {by_id[m]["nt"] for m in papers_b}):
                continue
        uf.union(ra, rb)
        new_root = uf.find(ra)
        other_root = rb if new_root == ra else ra
        comp_members[new_root] |= comp_members.pop(other_root)
        accepted.append(ev)

    comp_rules: dict[str, set[str]] = defaultdict(set)
    for ev in accepted:
        comp_rules[uf.find(ev.a)].add(ev.rule)

    groups: list[WorkGroup] = []
    for root, members in sorted(comp_members.items()):
        if len(members) < 2:
            continue
        ordered = sorted(members, key=lambda rid: _primary_sort_key(by_id[rid]))
        wid = ordered[0]
        rel_members = tuple((rid, _relation_for_member(by_id[rid], rid == wid)) for rid in ordered)
        groups.append(WorkGroup(
            work_id=wid,
            title=by_id[wid]["title"] or wid,
            members=rel_members,
            rules=tuple(sorted(comp_rules.get(root, set()))),
        ))
    groups.sort(key=lambda g: g.work_id)
    return groups, accepted


def build_work_groups(
    records: list[dict[str, Any]],
    citations: list[dict[str, Any]],
) -> tuple[list[WorkGroup], list[LinkEvidence]]:
    """Groups live non-problem records into canonical multi-representation works.

    Returns only multi-record works (len(members) >= 2); singleton records resolve via
    coalesce(wr.work_id, r.id) without needing rows in open_index.works/work_records.
    """
    return _group_normalized(_normalize_live_records(records), citations)


def _group_normalized(by_id: dict[str, dict[str, Any]], citations: list[dict[str, Any]]) -> tuple[list[WorkGroup], list[LinkEvidence]]:
    non_gh_by_slug, gh_by_slug, umbrella_slugs, umbrella_gh_ids, cits_by_citing, cff_companions = _detect_umbrellas_and_citations(
        by_id, citations
    )
    raw_edges: list[LinkEvidence] = []

    def add_edge(a: str, b: str, rule: str, detail: str = "") -> None:
        if a == b or a not in by_id or b not in by_id:
            return
        lo, hi = (a, b) if a < b else (b, a)
        raw_edges.append(LinkEvidence(lo, hi, rule, detail))

    _edges_exact_and_same_source(by_id, umbrella_slugs, add_edge)
    _edges_declared_links(by_id, cff_companions, non_gh_by_slug, gh_by_slug, umbrella_slugs, umbrella_gh_ids, add_edge)
    _edges_companion_repos(by_id, cits_by_citing, umbrella_slugs, umbrella_gh_ids, add_edge)
    _edges_lab_announcements(by_id, add_edge)
    return _assemble_work_groups(by_id, raw_edges)


def fetch_inputs(conn: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return full candidate metadata and eligible citation edges for library callers."""
    return list(_candidate_records(conn, full=True)), _citation_rows(conn)


def _candidate_records(conn: Any, *, full: bool) -> Iterable[dict[str, Any]]:
    metadata = ", r.url, left(r.abstract, 240)" if full else ""
    rec_rows = conn.execute(
        f"""
        SELECT r.id, r.source, r.title, r.authors, to_char(r.published, 'YYYY-MM-DD'),
               f.repo, coalesce(f.formalizations, '[]'::jsonb), coalesce(f.formalizes, '[]'::jsonb),
               coalesce(f.formalized_by, '[]'::jsonb){metadata}
        FROM open_index.records r
        LEFT JOIN open_index.record_resources f ON f.id = r.id
        WHERE NOT r.gone AND NOT EXISTS (SELECT FROM open_index.record_problems p WHERE p.id = r.id)
          AND (
            r.source <> 'arxiv'
            OR r.citations_count > 0
            OR r.total_citations_count > 0
            OR coalesce(f.repo, '') <> ''
            OR f.formalized_by IS NOT NULL
            OR f.formalizations IS NOT NULL
            OR r.published >= '2026-06-01'
          )
        ORDER BY r.id
        """
    ).fetchall()
    for r in rec_rows:
        record = {
            "id": r[0],
            "source": r[1],
            "title": r[2],
            "authors": r[3] or "",
            "published": r[4] or "",
            "repo": r[5] or "",
            "formalizations": r[6],
            "formalizes": r[7],
            "formalized_by": r[8],
        }
        if full:
            record.update(url=r[9], summary=r[10])
        yield record


def _grouping_inputs(conn: Any) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    by_id = _normalize_live_records(_candidate_records(conn, full=False))
    # The title and Palomar rules only read summaries on equal normalized
    # titles. Fetch their prefixes together instead of transferring every abstract.
    counts = Counter(rec["nt"] for rec in by_id.values() if rec["nt"])
    repeated = [rid for rid, rec in by_id.items() if counts[rec["nt"]] > 1]
    if repeated:
        for rid, summary in conn.execute(
            "SELECT id, left(abstract, 240) FROM open_index.records WHERE id = ANY(%s)",
            [repeated],
        ).fetchall():
            by_id[rid]["summary"] = summary or ""
            by_id[rid]["sum80"] = norm_summary_prefix(summary or "", 80)
    return by_id, _citation_rows(conn)


def _citation_rows(conn: Any) -> list[dict[str, Any]]:
    cit_rows = conn.execute(
        """
        SELECT citing_id, cited_id, relation, same_group, context
        FROM open_index.citations
        WHERE eligible AND citing_id IS NOT NULL
        """
    ).fetchall()
    return [
        {
            "citing_id": r[0],
            "cited_id": r[1],
            "relation": r[2],
            "same_group": bool(r[3]),
            "context": r[4] or "",
        }
        for r in cit_rows
    ]


def apply_work_groups(conn: Any, groups: list[WorkGroup]) -> dict[str, int]:
    """Idempotently synchronizes open_index.works and open_index.work_records in batched statements."""
    old_members = {
        (wid, rid): rel
        for wid, rid, rel in conn.execute("SELECT work_id, record_id, relation FROM open_index.work_records").fetchall()
    }
    old_works = {wid: title for wid, title in conn.execute("SELECT id, title FROM open_index.works").fetchall()}

    desired_works = {g.work_id: g.title for g in groups}
    desired_members = {(g.work_id, rid): rel for g in groups for rid, rel in g.members}

    removed_members = sorted(set(old_members) - set(desired_members))
    added_or_changed = [
        (wid, rid, rel)
        for (wid, rid), rel in sorted(desired_members.items())
        if old_members.get((wid, rid)) != rel
    ]
    removed_works = sorted(set(old_works) - set(desired_works))
    upsert_works = [
        (wid, title)
        for wid, title in sorted(desired_works.items())
        if old_works.get(wid) != title
    ]

    # Remove stale memberships first (so unique(record_id) never conflicts when a record moves between works)
    if removed_members:
        conn.execute(
            """
            DELETE FROM open_index.work_records wr
            USING unnest(%s::text[], %s::text[]) AS d(work_id, record_id)
            WHERE wr.work_id = d.work_id AND wr.record_id = d.record_id
            """,
            [[w for w, _ in removed_members], [r for _, r in removed_members]],
        )
    if removed_works:
        conn.execute("DELETE FROM open_index.works WHERE id = ANY(%s)", [removed_works])

    # Batch-upsert works
    if upsert_works:
        conn.execute(
            """
            INSERT INTO open_index.works (id, title)
            SELECT * FROM unnest(%s::text[], %s::text[])
            ON CONFLICT (id) DO UPDATE SET title = excluded.title
            """,
            [[w for w, _ in upsert_works], [t for _, t in upsert_works]],
        )

    # Batch-upsert work_records (primary rows first, then secondary rows; trigger refreshes citation counts automatically)
    if added_or_changed:
        primaries = [(w, r, rel) for w, r, rel in added_or_changed if r == w]
        secondaries = [(w, r, rel) for w, r, rel in added_or_changed if r != w]
        for batch in (primaries, secondaries):
            if not batch:
                continue
            conn.execute(
                """
                INSERT INTO open_index.work_records (work_id, record_id, relation)
                SELECT * FROM unnest(%s::text[], %s::text[], %s::text[])
                ON CONFLICT (record_id) DO UPDATE
                  SET work_id = excluded.work_id, relation = excluded.relation
                """,
                [[w for w, _, _ in batch], [r for _, r, _ in batch], [rel for _, _, rel in batch]],
            )

    return {
        "works": len(desired_works),
        "members": len(desired_members),
        "added_or_changed": len(added_or_changed),
        "removed_members": len(removed_members),
        "removed_works": len(removed_works),
    }
