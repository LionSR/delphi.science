"""DB-facing author normalization resync, alias input fetching/application, and orphan pruning (Phase 3)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from delphi.hygiene.author_aliases import (
    AuthorAliasEdge,
    _extract_distinctive_title_tokens,
    _name_tokens,
    _strip_particles,
    build_author_aliases,
)
from delphi.works.matching import record_gh_slug_and_owner

AI_CITATIONS_SOURCES = [
    "openai-math", "hexagon", "palomar", "app", "cogentic",
    "yang-mills-group", "anthropic-science", "anthropic-crypto-notes", "lean", "github",
]

_ORPHAN_AUTHORS_WHERE = """
WHERE NOT EXISTS (SELECT 1 FROM open_index.record_authors ra WHERE ra.author_id = a.id)
  AND NOT EXISTS (SELECT 1 FROM open_index.authors alias WHERE alias.canonical_id = a.id)
  AND NOT EXISTS (SELECT 1 FROM open_index.author_identifiers ai WHERE ai.author_id = a.id)
"""


def _find_dirty_record_ids(conn: Any) -> list[str]:
    """Finds records whose `record_authors` rows diverge from the current SQL normalization functions."""
    # Filter the smaller open_index.authors table first and probe record_authors via its (author_id, record_id) index.
    return [
        r[0]
        for r in conn.execute(
            """
            WITH candidate_authors AS (
              SELECT id, key, kind
              FROM open_index.authors
              WHERE name ~ '[(){};:$]'
                 OR name ~ '[,;:]\\s*$'
                 OR name ~* '(ph\\.?\\s*d|m\\.?\\s*d|sc\\.?\\s*d|d\\.?\\s*phil|dr\\.|prof\\.|^(?:jr|sr|ii|iii|iv)\\.?\\s+|with\\s+|claude|codex|aristotle|gemini|gpt|opus|sonnet|grok|aletheia|alphaproof|alphaevolve|axiomprover)'
            )
            SELECT DISTINCT ra.record_id
            FROM candidate_authors ca
            JOIN open_index.record_authors ra ON ra.author_id = ca.id
            WHERE ra.evidence_source = ''
              AND (
                open_index.normalize_author_name(ra.raw_byline) IS DISTINCT FROM ra.byline
                OR open_index.author_key(ra.raw_byline) IS DISTINCT FROM ca.key
                OR (ca.kind <> 'software-agent' AND open_index.author_kind(ra.raw_byline) IS DISTINCT FROM ca.kind)
              )
            ORDER BY ra.record_id
            """
        ).fetchall()
    ]


def _find_author_kind_upgrades(conn: Any) -> list[tuple[Any, ...]]:
    """Finds `open_index.authors` rows eligible for `software-agent` or `organization` kind upgrades."""
    return conn.execute(
        """
        SELECT id, key, name, kind, open_index.author_kind(name) AS new_kind
        FROM open_index.authors
        WHERE (
          kind <> 'software-agent'
          AND name ~* '(claude|codex|aristotle|gemini|gpt|opus|sonnet|grok|aletheia|alphaproof|alphaevolve|axiomprover|^o[134](?:[^a-z]|$))'
          AND open_index.author_kind(name) = 'software-agent'
        ) OR (
          kind = 'person'
          AND name ~* '(^|[[:space:]-])(community|research|labs?|initiative|project|collective|epoch ai|axiomatic ai)($|[[:space:]-])'
          AND open_index.author_kind(name) = 'organization'
        )
        ORDER BY id
        """
    ).fetchall()


def _rebuild_record_authors(conn: Any, dirty_records: list[str]) -> None:
    """Deletes and re-parses `record_authors` and upserts `open_index.authors` for `dirty_records`."""
    conn.execute("DELETE FROM open_index.record_authors WHERE record_id = ANY(%s) AND evidence_source = ''", [dirty_records])
    conn.execute(
        """
        WITH parsed AS (
          SELECT r.id AS record_id, s.ordinality::integer AS position,
                 trim(s.name) AS raw_byline,
                 open_index.normalize_author_name(s.name) AS byline,
                 open_index.author_key(s.name) AS key,
                 open_index.author_kind(s.name) AS kind
          FROM open_index.records r
          CROSS JOIN LATERAL regexp_split_to_table(coalesce(r.authors, ''), ';') WITH ORDINALITY AS s(name, ordinality)
          WHERE r.id = ANY(%s)
        ), cleaned AS (
          SELECT record_id, min(position) AS position, max(raw_byline) AS raw_byline,
                 max(byline) AS byline, key, max(kind) AS kind
          FROM parsed
          WHERE byline <> '' AND key IS NOT NULL AND kind <> 'unknown'
          GROUP BY record_id, key
        ), entities AS (
          SELECT key, max(byline) AS byline, max(kind) AS kind FROM cleaned GROUP BY key
        ), upserted AS (
          INSERT INTO open_index.authors (key, name, kind)
          SELECT key, byline, kind FROM entities
          ON CONFLICT (key) DO UPDATE SET
            name = excluded.name,
            kind = CASE WHEN open_index.authors.kind = 'software-agent' THEN open_index.authors.kind ELSE excluded.kind END
          RETURNING id, key
        )
        INSERT INTO open_index.record_authors (record_id, author_id, position, byline, raw_byline)
        SELECT c.record_id, u.id, c.position, c.byline, c.raw_byline
        FROM cleaned c JOIN upserted u ON u.key = c.key
        ON CONFLICT (record_id, author_id) DO NOTHING
        """,
        [dirty_records],
    )


def _apply_author_kind_upgrades(conn: Any, agent_upgrades: list[tuple[Any, ...]]) -> None:
    """Batch-updates `open_index.authors.kind` for upgraded software-agent / organization rows."""
    conn.execute(
        """
        UPDATE open_index.authors a
        SET kind = u.new_kind
        FROM unnest(%s::bigint[], %s::text[]) AS u(id, new_kind)
        WHERE a.id = u.id
        """,
        [[r[0] for r in agent_upgrades], [r[4] for r in agent_upgrades]],
    )


def _resync_dirty_record_authors(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Re-runs record_authors parsing for records whose byline/key/kind changes under the current SQL functions."""
    dirty_records = _find_dirty_record_ids(conn)
    agent_upgrades = _find_author_kind_upgrades(conn)

    if dry_run:
        print(f"  [authors:dirty-records] {len(dirty_records)} records need record_authors resync")
        for aid, key, name, kind, new_kind in agent_upgrades:
            print(f"  [authors:kind] {key} ({name!r}): {kind} -> {new_kind}")
        return {"dirty_records": len(dirty_records), "kind_upgrades": len(agent_upgrades)}

    if dirty_records:
        _rebuild_record_authors(conn, dirty_records)
    if agent_upgrades:
        _apply_author_kind_upgrades(conn, agent_upgrades)

    return {"dirty_records": len(dirty_records), "kind_upgrades": len(agent_upgrades)}


def _compute_global_name_stats(
    person_names: Iterable[str],
) -> tuple[dict[str, int], dict[tuple[str, str], set[str]]]:
    """Computes global surname frequencies and per-(first, last) middle initials across all person authors."""
    surname_freq: dict[str, int] = defaultdict(int)
    all_fl_middles: dict[tuple[str, str], set[str]] = defaultdict(set)
    for name in person_names:
        toks = _name_tokens(name)
        if len(toks) < 2:
            continue
        surname_freq[toks[-1]] += 1
        if len(toks) >= 3:
            mids = _strip_particles(toks[1:-1])
            if mids:
                all_fl_middles[(toks[0], toks[-1])].add(mids[0][0])
            if len(toks[0]) == 1 and len(toks[1]) >= 2:
                all_fl_middles[(toks[1], toks[-1])].add(toks[0][0])
    return dict(surname_freq), dict(all_fl_middles)


def _fetch_ai_citation_counts(conn: Any) -> dict[int, int]:
    """Fetches per-author citation counts from AI works, by the site's rule (isAiWorkSql in citations.ts)."""
    cited_rows = conn.execute(
        """
        WITH ai_cites AS (
          SELECT DISTINCT wc.cited_work_id AS work_id, wc.citing_work_id
          FROM open_index.work_citations wc
          WHERE wc.eligible AND (wc.citing_source = ANY(%s) OR EXISTS (
            SELECT 1 FROM open_index.records ai
            WHERE ai.id = wc.citing_id
              AND (ai.origin = 'ai-generated' OR ai.ai_disclosure = 'declared' OR cardinality(ai.ai_providers) > 0)))
        ),
        work_members AS (
          SELECT c.work_id, c.work_id AS record_id FROM (SELECT DISTINCT work_id FROM ai_cites) c
          UNION
          SELECT c.work_id, wr.record_id FROM (SELECT DISTINCT work_id FROM ai_cites) c
          JOIN open_index.work_records wr ON wr.work_id = c.work_id
        ),
        author_works AS (
          SELECT DISTINCT ra.author_id, wm.work_id
          FROM work_members wm
          JOIN open_index.records r ON r.id = wm.record_id AND NOT r.gone
          JOIN open_index.record_authors ra ON ra.record_id = r.id
        ),
        work_cite_cnt AS (
          SELECT work_id, count(*)::int AS c FROM ai_cites GROUP BY work_id
        )
        SELECT aw.author_id, sum(wcc.c)::int AS cites
        FROM author_works aw
        JOIN work_cite_cnt wcc ON wcc.work_id = aw.work_id
        GROUP BY aw.author_id
        """,
        [AI_CITATIONS_SOURCES],
    ).fetchall()
    return {int(aid): int(c) for aid, c in cited_rows}


def _fetch_active_author_rows(conn: Any, cited_ids: list[int]) -> list[tuple[Any, ...]]:
    """Fetches active person/software-agent authors (cited, non-arXiv author, or software-agent)."""
    return conn.execute(
        """
        WITH non_arxiv_authors AS (
          SELECT DISTINCT ra.author_id
          FROM open_index.record_authors ra
          JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
          WHERE r.source <> 'arxiv'
        ),
        active_ids AS (
          SELECT unnest(%s::bigint[]) AS id
          UNION
          SELECT author_id AS id FROM non_arxiv_authors
          UNION
          SELECT id FROM open_index.authors WHERE kind = 'software-agent'
        )
        SELECT a.id, a.key, a.name, a.kind
        FROM open_index.authors a
        JOIN active_ids act ON act.id = a.id
        WHERE a.kind IN ('person', 'software-agent')
        ORDER BY a.id
        """,
        [cited_ids],
    ).fetchall()


def _collect_author_record_context(
    rec_rows: Iterable[tuple[Any, ...]],
) -> tuple[dict[int, set[str]], dict[int, set[str]], dict[int, list[str]], set[str]]:
    """Aggregates works, GitHub owners, bounded title lists, and needed record IDs per author."""
    works_by_aid: dict[int, set[str]] = defaultdict(set)
    gh_owners_by_aid: dict[int, set[str]] = defaultdict(set)
    titles_by_aid: dict[int, list[str]] = defaultdict(list)
    rec_ids_needed: set[str] = set()
    for aid, wid, rid, title, repo in rec_rows:
        aid_i = int(aid)
        works_by_aid[aid_i].add(wid)
        rec_ids_needed.add(rid)
        if title and len(titles_by_aid[aid_i]) < 40:
            titles_by_aid[aid_i].append(title)
        _, gh_owner = record_gh_slug_and_owner(rid, repo)
        if gh_owner:
            gh_owners_by_aid[aid_i].add(gh_owner)
    return works_by_aid, gh_owners_by_aid, titles_by_aid, rec_ids_needed


def _build_coauthor_map(
    rec_author_rows: Iterable[tuple[str, int]],
    active_ids: set[int],
    *,
    max_authors_per_record: int = 40,
) -> dict[int, set[int]]:
    """Builds co-author adjacency for active authors, skipping giant consortium papers."""
    rec_to_authors: dict[str, list[int]] = defaultdict(list)
    for rid, aid in rec_author_rows:
        rec_to_authors[rid].append(int(aid))
    coauthors_by_aid: dict[int, set[int]] = defaultdict(set)
    for aids in rec_to_authors.values():
        if len(aids) > max_authors_per_record:
            continue
        for a in aids:
            if a in active_ids:
                for b in aids:
                    if b != a:
                        coauthors_by_aid[a].add(b)
    return coauthors_by_aid


def _fetch_author_context(
    conn: Any,
    active_ids: list[int],
) -> tuple[dict[int, set[str]], dict[int, set[int]], dict[int, set[str]], dict[int, list[str]]]:
    """Loads works, co-authors, GitHub owners, and titles for `active_ids`."""
    if not active_ids:
        return {}, {}, {}, {}
    rec_rows = conn.execute(
        """
        SELECT ra.author_id,
               coalesce(wr.work_id, r.id) AS work_id,
               r.id AS record_id,
               r.title,
               coalesce(f.repo, '') AS repo
        FROM open_index.record_authors ra
        JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
        LEFT JOIN open_index.record_resources f ON f.id = r.id
        LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
        WHERE ra.author_id = ANY(%s)
        """,
        [active_ids],
    ).fetchall()
    works_by_aid, gh_owners_by_aid, titles_by_aid, rec_ids_needed = _collect_author_record_context(rec_rows)

    coauthors_by_aid: dict[int, set[int]] = {}
    if rec_ids_needed:
        # Load co-authors across ALL records authored by active authors (catches shared coauthors on uncited arXiv papers too!)
        rec_author_rows = conn.execute(
            "SELECT record_id, author_id FROM open_index.record_authors WHERE record_id = ANY(%s)",
            [list(rec_ids_needed)],
        ).fetchall()
        coauthors_by_aid = _build_coauthor_map(rec_author_rows, set(active_ids))

    return works_by_aid, coauthors_by_aid, gh_owners_by_aid, titles_by_aid


def _fetch_orcid_map(conn: Any) -> dict[str, list[int]]:
    orcid_to_authors: dict[str, list[int]] = defaultdict(list)
    for aid, val in conn.execute(
        "SELECT author_id, value FROM open_index.author_identifiers WHERE scheme = 'orcid'"
    ).fetchall():
        orcid_to_authors[val].append(int(aid))
    return dict(orcid_to_authors)


def fetch_author_alias_inputs(
    conn: Any,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[tuple[str, str], set[str]], dict[str, list[int]]]:
    """Fetches active authors (cited or AI/formal-work authors), global surname frequencies, and ORCIDs."""
    person_names = (
        name for (name,) in conn.execute("SELECT name FROM open_index.authors WHERE kind = 'person'").fetchall()
    )
    surname_freq, all_fl_middles = _compute_global_name_stats(person_names)
    cites_by_aid = _fetch_ai_citation_counts(conn)
    active_rows = _fetch_active_author_rows(conn, list(cites_by_aid.keys()))
    active_ids = [int(r[0]) for r in active_rows]
    works_by_aid, coauthors_by_aid, gh_owners_by_aid, titles_by_aid = _fetch_author_context(conn, active_ids)
    orcid_to_authors = _fetch_orcid_map(conn)

    authors = [
        {
            "id": int(aid),
            "key": key,
            "name": name,
            "kind": kind,
            "cites": cites_by_aid.get(int(aid), 0),
            "works": works_by_aid.get(int(aid), set()),
            "coauthors": coauthors_by_aid.get(int(aid), set()),
            "gh_owners": gh_owners_by_aid.get(int(aid), set()),
            "title_tokens": _extract_distinctive_title_tokens(titles_by_aid.get(int(aid), ())),
        }
        for aid, key, name, kind in active_rows
    ]
    return authors, surname_freq, all_fl_middles, orcid_to_authors


def apply_author_aliases(conn: Any, edges: list[AuthorAliasEdge]) -> dict[str, int]:
    """Idempotently synchronizes open_index.authors.canonical_id to the exact desired alias set."""
    existing = {
        int(aid): int(cid)
        for aid, cid in conn.execute("SELECT id, canonical_id FROM open_index.authors WHERE canonical_id IS NOT NULL").fetchall()
    }
    desired = {e.alias_id: e.canonical_id for e in edges}
    to_clear = sorted(set(existing) - set(desired))
    to_set = [(aid, cid) for aid, cid in sorted(desired.items()) if existing.get(aid) != cid]

    if to_clear:
        conn.execute("UPDATE open_index.authors SET canonical_id = NULL WHERE id = ANY(%s)", [to_clear])
    if to_set:
        conn.execute(
            """
            UPDATE open_index.authors a
            SET canonical_id = u.canonical_id
            FROM unnest(%s::bigint[], %s::bigint[]) AS u(alias_id, canonical_id)
            WHERE a.id = u.alias_id
            """,
            [[a for a, _ in to_set], [c for _, c in to_set]],
        )
    return {"aliases": len(desired), "updated": len(to_set), "cleared": len(to_clear)}


def prune_orphan_authors(conn: Any, *, dry_run: bool = False) -> int:
    """Deletes open_index.authors rows with zero record_authors, zero incoming aliases, and zero identifiers."""
    if dry_run:
        return int(
            conn.execute(f"SELECT count(*)::int FROM open_index.authors a {_ORPHAN_AUTHORS_WHERE}").fetchone()[0]
        )
    cur = conn.execute(f"DELETE FROM open_index.authors a {_ORPHAN_AUTHORS_WHERE}")
    return int(cur.rowcount or 0)


def sync_author_hygiene(conn: Any, *, dry_run: bool = False) -> dict[str, Any]:
    resync_stats = _resync_dirty_record_authors(conn, dry_run=dry_run)
    authors, surname_freq, all_fl_middles, orcid_map = fetch_author_alias_inputs(conn)
    edges = build_author_aliases(
        authors,
        surname_freq=surname_freq,
        all_first_last_middles=all_fl_middles,
        orcid_to_authors=orcid_map,
    )
    if dry_run:
        print(f"  [authors:aliases] {len(edges)} canonical author aliases detected:")
        for e in edges:
            print(f"    ALIAS {e.alias_name!r} (#{e.alias_id}) -> {e.canonical_name!r} (#{e.canonical_id}) [{e.rule}: {e.detail}]")
        alias_stats = {"aliases": len(edges), "updated": 0, "cleared": 0}
    else:
        alias_stats = apply_author_aliases(conn, edges)
    orphans = prune_orphan_authors(conn, dry_run=dry_run)
    if dry_run:
        print(f"  [authors:orphans] {orphans} orphaned open_index.authors rows to prune")
    return {**resync_stats, **alias_stats, "orphans": orphans}
