"""Pure work-group component assembly and Postgres persistence for canonical works."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable

import delphi.core as CC
from delphi.works.edges import (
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
    "anthropic-crypto-notes": 2,
    "yang-mills-group": 3,
    "web": 4,
    "arxiv": 5,
    "iacr": 6,
    "cogentic": 6,
    "hexagon": 7,
    "aixiv-online": 8,
    "palomar": 9,
    "zenodo": 10,
    "lean": 11,
    "github": 12,
}

VALID_WORK_RELATIONS: frozenset[str] = frozenset({
    "version",
    "code",
    "formalization",
    "announcement",
    "talk",
})

_RULE_ORDER: dict[str, int] = {
    "curated_work_link": -1,
    "exact_title": 0,
    "same_source_duplicate": 0,
    "citation_cff": 1,
    "repo_1to1": 2,
    "lab_announcement_pair": 3,
    "declared_formalization": 4,
    "companion_repo_title": 5,
}


def _is_talk(rec: dict[str, Any]) -> bool:
    return rec.get("category") == "talk" or rec.get("work_relation") == "talk"


def default_work_relation(source: str, *, category: str | None = None, explicit: str | None = None) -> str:
    """Returns the canonical non-primary relation name for a co-existing work member."""
    exp = str(explicit or "").strip().lower()
    if exp in VALID_WORK_RELATIONS:
        return exp
    if str(category or "").strip().lower() == "talk":
        return "talk"
    src = str(source or "")
    if src == "github":
        return "code"
    if src in ("lean", "palomar"):
        return "formalization"
    if src in ("anthropic-science", "web", "cogentic"):
        return "announcement"
    return "version"


def _relation_for_member(rec: dict[str, Any], is_primary: bool) -> str:
    if is_primary:
        return "primary"
    return default_work_relation(
        str(rec.get("source") or ""),
        category=str(rec.get("category") or ""),
        explicit=str(rec.get("work_relation") or ""),
    )


def _primary_sort_key(rec: dict[str, Any], explicit_targets: set[str] | None = None) -> tuple[int, int, int, str, str]:
    rid = str(rec.get("id") or "")
    src = str(rec.get("source") or "")
    is_talk = _is_talk(rec)
    is_target = 0 if (explicit_targets and rid in explicit_targets and not is_talk) else 1
    return (
        1 if is_talk else 0,
        is_target,
        WORK_PRIMARY_PRIORITY.get(src, 99),
        str(rec.get("published") or "9999-99-99"),
        rid,
    )


def _assemble_work_groups(
    by_id: dict[str, dict[str, Any]],
    raw_edges: list[LinkEvidence],
) -> tuple[list[WorkGroup], list[LinkEvidence]]:
    """Merges candidate edges under the different-title paper guardrail and builds WorkGroups.

    Explicit `curated_work_link` edges (from `entry.work_of`) bypass the different-title paper
    guardrail so manually linked talks and differently titled editions stay with their master entry.
    """
    uf = CC.UnionFind(by_id.keys())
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
        if ev.rule != "curated_work_link":
            papers_a = [
                m for m in comp_members[ra]
                if by_id[m]["source"] in CC.ALL_PAPER_SOURCES and not _is_talk(by_id[m])
            ]
            papers_b = [
                m for m in comp_members[rb]
                if by_id[m]["source"] in CC.ALL_PAPER_SOURCES and not _is_talk(by_id[m])
            ]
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
        explicit_targets = {
            str(by_id[rid].get("work_of") or "")
            for rid in members
            if str(by_id[rid].get("work_of") or "") in members
            and not _is_talk(by_id[str(by_id[rid]["work_of"])])
        }
        ordered = sorted(members, key=lambda rid: _primary_sort_key(by_id[rid], explicit_targets))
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


def _edges_curated_work_links(by_id: dict[str, dict[str, Any]], add_edge: Any) -> None:
    """Emits high-priority curated edges from explicit `entry.work_of` links."""
    for rid, rec in sorted(by_id.items()):
        target = str(rec.get("work_of") or "").strip()
        if target and target in by_id and target != rid:
            rel = str(rec.get("work_relation") or "").strip()
            detail = f"work_of {target} ({rel})" if rel else f"work_of {target}"
            add_edge(rid, target, "curated_work_link", detail)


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

    _edges_curated_work_links(by_id, add_edge)
    _edges_exact_and_same_source(by_id, umbrella_slugs, add_edge)
    _edges_declared_links(by_id, cff_companions, non_gh_by_slug, gh_by_slug, umbrella_slugs, umbrella_gh_ids, add_edge)
    _edges_companion_repos(by_id, cits_by_citing, umbrella_slugs, umbrella_gh_ids, add_edge)
    _edges_lab_announcements(by_id, add_edge)
    return _assemble_work_groups(by_id, raw_edges)


def fetch_inputs(conn: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return full candidate metadata and eligible citation edges for library callers."""
    return list(_candidate_records(conn, full=True)), _citation_rows(conn)


def _candidate_records(conn: Any, *, full: bool) -> Iterable[dict[str, Any]]:
    # Read records and entries once each, in table order. Walking records in id order instead goes through every page of
    # a table larger than the database's cache, and pushes out what searches and pages read.
    live_metadata = ", r.url, left(r.abstract, 240) AS summary" if full else ""
    metadata = ", r.url, r.summary" if full else ""
    rec_rows = conn.execute(
        f"""
        WITH work_links AS MATERIALIZED (
          SELECT e.id, e.entry->>'work_of' AS work_of, e.entry->>'work_relation' AS work_relation
          FROM open_index.entries e
          WHERE coalesce(e.entry->>'work_of', '') <> '' OR coalesce(e.entry->>'work_relation', '') <> ''
        ),
        curated_targets AS (
          SELECT DISTINCT work_of AS id FROM work_links WHERE coalesce(work_of, '') <> ''
        ),
        live AS MATERIALIZED (
          SELECT r.id, r.source, r.title, r.authors, r.published, r.category,
                 r.citations_count, r.total_citations_count{live_metadata},
                 CASE WHEN char_length(trim(r.title)) >= 15 THEN lower(trim(r.title)) END AS lt
          FROM open_index.records r
          WHERE NOT r.gone AND NOT EXISTS (SELECT FROM open_index.record_problems p WHERE p.id = r.id)
        )
        SELECT r.id, r.source, r.title, r.authors, to_char(r.published, 'YYYY-MM-DD'),
               f.repo, coalesce(f.formalizations, '[]'::jsonb), coalesce(f.formalizes, '[]'::jsonb),
               coalesce(f.formalized_by, '[]'::jsonb),
               r.category, w.work_of, w.work_relation{metadata}
        FROM live r
        LEFT JOIN open_index.record_resources f ON f.id = r.id
        LEFT JOIN work_links w ON w.id = r.id
        LEFT JOIN curated_targets ct ON ct.id = r.id
        WHERE r.source <> 'arxiv'
          OR r.citations_count > 0
          OR r.total_citations_count > 0
          OR coalesce(f.repo, '') <> ''
          OR f.formalized_by IS NOT NULL
          OR f.formalizations IS NOT NULL
          OR r.published >= '2026-06-01'
          OR coalesce(w.work_of, '') <> ''
          OR ct.id IS NOT NULL
          OR r.lt IN (SELECT lt FROM live WHERE source <> 'arxiv' AND lt IS NOT NULL)
        ORDER BY r.id
        """
    ).fetchall()
    for r in rec_rows:
        record: dict[str, Any] = {
            "id": r[0],
            "source": r[1],
            "title": r[2],
            "authors": r[3] or "",
            "published": r[4] or "",
            "repo": r[5] or "",
            "formalizations": r[6],
            "formalizes": r[7],
            "formalized_by": r[8],
            "category": r[9] or "",
            "work_of": r[10] or "",
            "work_relation": r[11] or "",
        }
        if full:
            record.update(url=r[12], summary=r[13])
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


def _update_entry_fields(
    conn: Any,
    record_id: str,
    *,
    set_fields: dict[str, Any] | None = None,
    remove_keys: Iterable[str] = (),
) -> bool:
    """Safely updates/removes top-level keys on open_index.entries if the row exists."""
    import delphi.core.schema as schema
    import delphi.db.store as store
    from psycopg.types.json import Jsonb

    hit = conn.execute("SELECT id, version, entry FROM open_index.entries WHERE id = %s", [record_id]).fetchone()
    if not hit:
        return False
    _, version, old = hit
    new_entry = dict(old) if isinstance(old, dict) else {}
    for k in remove_keys:
        new_entry.pop(k, None)
    if set_fields:
        new_entry.update(set_fields)
    if new_entry == old:
        return False
    if not schema.problems(new_entry, {"$ref": "#/components/schemas/Entry"}, record_id):
        store.save(store.Ref(record_id, version), new_entry)
        return True
    keys_to_remove = list(remove_keys)
    conn.execute(
        """
        UPDATE open_index.entries
        SET entry = (entry - %s::text[]) || %s::jsonb,
            version = version + 1,
            updated_at = now()
        WHERE id = %s
        """,
        [keys_to_remove, Jsonb(set_fields or {}), record_id],
    )
    return True


def upsert_work_link(conn: Any, master_id: str, master_title: str, member_id: str, relation: str) -> None:
    """Ensures `master_id` exists in open_index.works and links both master and member in work_records."""
    conn.execute(
        """
        INSERT INTO open_index.works (id, title) VALUES (%s, %s)
        ON CONFLICT (id) DO UPDATE SET title = excluded.title
        """,
        [master_id, master_title or master_id],
    )
    conn.execute(
        """
        INSERT INTO open_index.work_records (work_id, record_id, relation)
        VALUES (%s, %s, 'primary')
        ON CONFLICT (record_id) DO UPDATE SET work_id = excluded.work_id, relation = 'primary'
        """,
        [master_id, master_id],
    )
    conn.execute(
        """
        INSERT INTO open_index.work_records (work_id, record_id, relation)
        VALUES (%s, %s, %s)
        ON CONFLICT (record_id) DO UPDATE SET work_id = excluded.work_id, relation = excluded.relation
        """,
        [master_id, member_id, relation],
    )


def link_work_member(
    conn: Any,
    master_id: str,
    member_id: str,
    *,
    relation: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Curates a co-existing work link: patches work_of/work_relation on entry and upserts work_records."""
    if master_id == member_id:
        raise ValueError("master_id and member_id must be different records")
    master_row = conn.execute(
        "SELECT id, title, source, category, gone FROM open_index.records WHERE id = %s",
        [master_id],
    ).fetchone()
    if not master_row or master_row[4]:
        raise ValueError(f"master record {master_id!r} not found or gone")
    member_row = conn.execute(
        "SELECT id, title, source, category, gone FROM open_index.records WHERE id = %s",
        [member_id],
    ).fetchone()
    if not member_row or member_row[4]:
        raise ValueError(f"member record {member_id!r} not found or gone")
    rel = default_work_relation(str(member_row[2]), category=str(member_row[3] or ""), explicit=relation)
    if relation and relation.strip().lower() not in VALID_WORK_RELATIONS:
        raise ValueError(f"invalid relation {relation!r}; use one of {sorted(VALID_WORK_RELATIONS)}")
    result = {"master_id": master_id, "member_id": member_id, "relation": rel, "applied": not dry_run}
    if dry_run:
        return result
    _update_entry_fields(conn, member_id, set_fields={"work_of": master_id, "work_relation": rel})
    upsert_work_link(conn, master_id, str(master_row[1] or master_id), member_id, rel)
    return result


def unlink_work_member(conn: Any, member_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    """Removes a curated work_of/work_relation link and deletes the member's work_records row."""
    row = conn.execute(
        "SELECT work_id, relation FROM open_index.work_records WHERE record_id = %s",
        [member_id],
    ).fetchone()
    result = {"member_id": member_id, "previous_work_id": row[0] if row else None, "previous_relation": row[1] if row else None, "applied": not dry_run}
    if dry_run:
        return result
    _update_entry_fields(conn, member_id, remove_keys=("work_of", "work_relation"))
    if row:
        work_id = row[0]
        conn.execute("DELETE FROM open_index.work_records WHERE record_id = %s", [member_id])
        remaining = conn.execute(
            "SELECT count(*) FROM open_index.work_records WHERE work_id = %s",
            [work_id],
        ).fetchone()[0]
        if remaining < 2:
            conn.execute("DELETE FROM open_index.work_records WHERE work_id = %s", [work_id])
            conn.execute("DELETE FROM open_index.works WHERE id = %s", [work_id])
    return result


def _follow_merged_chain(start: str, target_map: dict[str, str]) -> str:
    cur = start
    seen: set[str] = set()
    while cur in target_map and cur not in seen:
        seen.add(cur)
        nxt = target_map[cur]
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur


def promote_cross_source_merged(conn: Any, *, dry_run: bool = False) -> dict[str, Any]:
    """Promotes cross-source non-problem `merged_into` entries into co-existing work members.

    Same-source duplicates (e.g. palomar -> palomar, web -> web) and problem-list duplicates
    keep `merged_into` unchanged.
    """
    import delphi.db.store as store
    from delphi.index.build import build_listing

    merged_rows = conn.execute(
        """
        SELECT id, entry
        FROM open_index.entries
        WHERE coalesce(entry->>'merged_into', '') <> ''
        ORDER BY id
        """
    ).fetchall()
    target_map = {
        rid: str(entry.get("merged_into") or "")
        for rid, entry in merged_rows
        if isinstance(entry, dict)
    }

    candidates: list[tuple[str, dict[str, Any], str, str]] = []
    skipped = 0
    for rid, entry in merged_rows:
        if not isinstance(entry, dict):
            continue
        raw_target = str(entry.get("merged_into") or "")
        member_src = str(entry.get("source") or rid.split("/", 1)[0])
        raw_target_src = raw_target.split("/", 1)[0]
        if member_src == raw_target_src:
            continue
        master_id = _follow_merged_chain(raw_target, target_map)
        if not master_id or master_id == rid:
            skipped += 1
            continue
        master_src = master_id.split("/", 1)[0]
        if member_src == master_src:
            continue
        if member_src in CC.PROBLEM_LIST_SOURCES or master_src in CC.PROBLEM_LIST_SOURCES:
            continue
        if entry.get("problem"):
            continue
        rel = default_work_relation(
            member_src,
            category=str((entry.get("review") or {}).get("category") or ""),
            explicit=str(entry.get("work_relation") or ""),
        )
        candidates.append((rid, entry, master_id, rel))

    master_ids = sorted({m for _, _, m, _ in candidates})
    live_masters: dict[str, str] = {}
    if master_ids:
        for mid, title in conn.execute(
            "SELECT id, title FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
            [master_ids],
        ).fetchall():
            live_masters[mid] = title

    planned: list[tuple[str, dict[str, Any], str, str, str]] = []
    for rid, entry, master_id, rel in candidates:
        if master_id not in live_masters:
            skipped += 1
            continue
        planned.append((rid, entry, master_id, live_masters[master_id], rel))

    promoted = 0
    failed = 0
    if not dry_run:
        for rid, entry, master_id, master_title, rel in planned:
            cleaned = {k: v for k, v in entry.items() if k != "merged_into"}
            cleaned["work_of"] = master_id
            cleaned["work_relation"] = rel
            item = build_listing(cleaned)
            if not item:
                failed += 1
                continue
            _update_entry_fields(
                conn,
                rid,
                set_fields={"work_of": master_id, "work_relation": rel},
                remove_keys=("merged_into",),
            )
            with conn.cursor() as cur:
                store.upsert_record(cur, item, update=True)
            upsert_work_link(conn, master_id, master_title, rid, rel)
            promoted += 1

    return {
        "candidates": len(planned),
        "promoted": promoted if not dry_run else 0,
        "skipped": skipped,
        "failed": failed,
        "pairs": [(rid, master_id, rel) for rid, _, master_id, _, rel in planned],
        "applied": not dry_run,
    }
