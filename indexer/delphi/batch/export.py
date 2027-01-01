"""Live Postgres gap audit and deduplicated batch exporters for LLM/editorial curation."""

from __future__ import annotations

from typing import Any

from delphi.ai_ack.catalog import MODELS
from delphi.index.discuss import basis

CORE_TAG_SOURCES = (
    "github",
    "anthropic-crypto-notes",
    "zenodo",
    "openai-math",
    "doi",
    "cogentic",
    "anthropic-science",
    "yang-mills-group",
    "app",
    "lean",
    "web",
)

PROBLEM_TAG_SOURCES = (
    "formal-conjectures",
    "physics-commons",
    "open-problem-garden",
    "iamp",
    "qiqc",
    "erdos-problems",
    "kourovka",
    "open-quantum-problems",
)


def audit_gaps(conn: Any) -> dict[str, Any]:
    """Returns a concise dashboard of live curation gaps across `open_index`."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                count(*) AS total_live,
                count(*) FILTER (WHERE division IS NULL OR division = '') AS missing_division,
                count(*) FILTER (WHERE coalesce(record->>'summary', '') = '' OR length(trim(record->>'summary')) < 20) AS missing_summary,
                count(*) FILTER (WHERE tags IS NULL OR trim(tags) = '') AS missing_tags,
                count(*) FILTER (WHERE (record->'reception') IS NULL AND jsonb_array_length(coalesce(record->'discussion', '[]'::jsonb)) >= 2) AS discussed2_no_reception
            FROM open_index.records
            WHERE NOT gone
            """
        )
        total, miss_div, miss_sum, miss_tags, disc2_no_rec = cur.fetchone()

        cur.execute(
            """
            SELECT count(*)
            FROM open_index.records r, jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d
            WHERE NOT r.gone AND coalesce(d->>'stance', '') = ''
            """
        )
        unlabelled_stances = cur.fetchone()[0]

        cur.execute(
            """
            SELECT
                count(*) FILTER (WHERE coalesce(u.quote, '') <> '' AND coalesce(array_length(u.ai_model_ids, 1), 0) = 0) AS declared_no_models,
                count(*) FILTER (WHERE coalesce(u.quote, '') <> '' AND coalesce(array_length(u.ai_uses, 1), 0) = 0) AS declared_no_uses
            FROM open_index.record_ai_usage u
            JOIN open_index.records r ON r.id = u.id
            WHERE NOT r.gone AND r.ai_disclosure = 'declared'
            """
        )
        no_models, no_uses = cur.fetchone()

        cur.execute("SELECT count(*) FROM open_index.entries WHERE entry ? 'reception'")
        reception_drafts = cur.fetchone()[0]

    return {
        "total_live": total,
        "missing_division": miss_div,
        "missing_summary": miss_sum,
        "missing_tags": miss_tags,
        "unlabelled_stances": unlabelled_stances,
        "discussed2_no_reception": disc2_no_rec,
        "reception_drafts_in_entries": reception_drafts,
        "declared_quote_no_models": no_models,
        "declared_quote_no_uses": no_uses,
    }


def export_subjects(conn: Any) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, source, title, coalesce(record->>'summary', ''), coalesce(tags, ''), coalesce(domain, '')
            FROM open_index.records
            WHERE NOT gone AND (division IS NULL OR division = '')
            ORDER BY id
            """
        )
        return [
            {"id": r[0], "source": r[1], "title": (r[2] or "")[:220], "summary": (r[3] or "")[:400], "tags": r[4][:150], "domain": r[5]}
            for r in cur.fetchall()
        ]


def export_stances(conn: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id, r.title, coalesce(r.record->>'summary', ''), r.record->'discussion', r.record ? 'problem'
            FROM open_index.records r
            WHERE NOT r.gone
              AND jsonb_typeof(r.record->'discussion') = 'array'
              AND EXISTS (
                  SELECT 1 FROM jsonb_array_elements(r.record->'discussion') d
                  WHERE coalesce(d->>'stance', '') = ''
              )
            ORDER BY r.id
            """
        )
        for rec_id, title, summary, disc, is_problem in cur.fetchall():
            for d in disc or []:
                if not d.get("stance"):
                    out.append(
                        {
                            "rec_id": rec_id,
                            "url": d.get("url", ""),
                            "rec_title": (title or "")[:200],
                            "rec_summary": (summary or "")[:300],
                            "is_problem": is_problem,
                            "kind": d.get("kind", ""),
                            "author": d.get("author", ""),
                            "site": d.get("site", ""),
                            "title": (d.get("title") or "")[:200],
                            "text": (d.get("text") or "")[:500],
                        }
                    )
    return out


def export_receptions(conn: Any, *, min_discussions: int = 2) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id, r.title, coalesce(r.record->>'summary', ''),
                   coalesce(r.record->>'withdrawn_on', CASE WHEN (r.record->>'withdrawn')::boolean IS TRUE THEN 'true' ELSE '' END),
                   r.record->'discussion'
            FROM open_index.records r
            WHERE NOT r.gone
              AND (r.record->'reception') IS NULL
              AND jsonb_typeof(r.record->'discussion') = 'array'
              AND jsonb_array_length(r.record->'discussion') >= %s
            ORDER BY jsonb_array_length(r.record->'discussion') DESC, r.id
            """,
            [min_discussions],
        )
        for rec_id, title, summary, withdrawn, disc in cur.fetchall():
            disc_list = list(disc or [])
            out.append(
                {
                    "id": rec_id,
                    "title": (title or "")[:200],
                    "summary": (summary or "")[:300],
                    "withdrawn": withdrawn,
                    "basis": basis(disc_list),
                    "responses": [
                        {
                            "url": d.get("url", ""),
                            "kind": d.get("kind", ""),
                            "author": d.get("author", ""),
                            "site": d.get("site", ""),
                            "date": d.get("date", ""),
                            "stance": d.get("stance", ""),
                            "title": (d.get("title") or "")[:180],
                            "text": (d.get("text") or "")[:400],
                        }
                        for d in disc_list[:12]
                    ],
                }
            )
    return out


def export_problem_status(conn: Any) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id, r.source, r.title, coalesce(r.record->>'summary', ''),
                   coalesce(r.record->'problem'->>'statement', ''),
                   coalesce(r.record->'problem'->>'status', ''),
                   coalesce(r.record->'problem'->>'collection', '')
            FROM open_index.records r
            WHERE NOT r.gone AND r.record ? 'problem'
              AND coalesce(r.record->'problem'->>'status', '') = 'open'
              AND (
                  coalesce(r.record->>'summary','') ~* 'solved|resolved|proved|disproved|settled|counterexample'
                  OR coalesce(r.record->'problem'->>'statement','') ~* 'this problem was solved|has been solved|was proved|was disproved|settled by|counterexample'
              )
            ORDER BY r.id
            """
        )
        return [
            {
                "id": r[0],
                "source": r[1],
                "title": (r[2] or "")[:200],
                "summary": (r[3] or "")[:450],
                "statement": (r[4] or "")[:500],
                "status": r[5],
                "collection": r[6],
            }
            for r in cur.fetchall()
        ]


def export_problem_prizes(conn: Any) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            r"""
            SELECT r.id, r.source, r.title, coalesce(r.record->>'summary', ''),
                   coalesce(r.record->'problem'->>'statement', '')
            FROM open_index.records r
            WHERE NOT r.gone AND r.record ? 'problem'
              AND coalesce(r.record->'problem'->>'prize', '') = ''
              AND (
                  coalesce(r.record->>'title','') ~* 'prize|dollar|\$[0-9]|bounty|award'
                  OR coalesce(r.record->>'summary','') ~* 'prize|dollar|\$[0-9]|bounty|award'
                  OR coalesce(r.record->'problem'->>'statement','') ~* 'prize|dollar|\$[0-9]|bounty|offered \$'
              )
            ORDER BY r.id
            """
        )
        return [
            {
                "id": r[0],
                "source": r[1],
                "title": (r[2] or "")[:200],
                "summary": (r[3] or "")[:400],
                "statement": (r[4] or "")[:500],
            }
            for r in cur.fetchall()
        ]


def export_missing_ai_models(conn: Any) -> dict[str, Any]:
    """Exports unique `(quote, raw_models)` groups for declared records missing `ai_model_ids` plus canonical catalog."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.quote, u.raw_models
            FROM open_index.record_ai_usage u
            JOIN open_index.records r ON r.id = u.id
            WHERE NOT r.gone
              AND r.ai_disclosure = 'declared'
              AND coalesce(u.quote, '') <> ''
              AND coalesce(array_length(u.ai_model_ids, 1), 0) = 0
            ORDER BY u.id
            """
        )
        groups: dict[tuple[str, tuple[str, ...]], list[str]] = {}
        for rec_id, quote, raw_models in cur.fetchall():
            key = ((quote or "").strip(), tuple(raw_models or ()))
            groups.setdefault(key, []).append(rec_id)
    return {
        "items": [
            {"midx": i, "quote": q[:500], "raw_models": list(rm), "ids": ids}
            for i, ((q, rm), ids) in enumerate(groups.items())
        ],
        "catalog": [
            {
                "id": m["id"],
                "label": m["label"],
                "provider": m["provider"],
                "kind": m.get("kind", "model"),
                "aliases": list(m.get("aliases") or ()),
            }
            for m in MODELS
        ],
    }


def export_missing_ai_uses(conn: Any) -> list[dict[str, Any]]:
    """Exports unique declaration quotes lacking `ai_uses` and not yet classified by a model."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.quote
            FROM open_index.record_ai_usage u
            JOIN open_index.records r ON r.id = u.id
            WHERE NOT r.gone
              AND r.ai_disclosure = 'declared'
              AND coalesce(u.quote, '') <> ''
              AND coalesce(array_length(u.ai_uses, 1), 0) = 0
              AND coalesce(r.record->'ai_acknowledgement'->>'uses_by', '') IN ('', 'rules')
            ORDER BY u.id
            """
        )
        groups: dict[str, list[str]] = {}
        for rec_id, quote in cur.fetchall():
            q = (quote or "").strip()
            if q:
                groups.setdefault(q, []).append(rec_id)
    return [{"qidx": i, "quote": q[:600], "ids": ids} for i, (q, ids) in enumerate(groups.items())]


def export_tags(conn: Any, *, sources: tuple[str, ...] = CORE_TAG_SOURCES) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id, r.source, r.subject, r.title, coalesce(r.record->>'summary', '')
            FROM open_index.records r
            WHERE NOT r.gone
              AND (r.tags IS NULL OR trim(r.tags) = '')
              AND r.source = ANY(%s)
            ORDER BY r.id
            """,
            [list(sources)],
        )
        return [
            {"id": r[0], "source": r[1], "subject": r[2] or "", "title": (r[3] or "")[:220], "summary": (r[4] or "")[:400]}
            for r in cur.fetchall()
        ]


def export_summaries(conn: Any) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id, r.source, r.subject, r.title, coalesce(r.tags, ''),
                   coalesce(r.record->'problem'->>'statement', ''),
                   coalesce(r.record->>'url', '')
            FROM open_index.records r
            WHERE NOT r.gone
              AND (coalesce(r.record->>'summary', '') = '' OR length(trim(r.record->>'summary')) < 20)
            ORDER BY r.id
            """
        )
        return [
            {
                "id": r[0],
                "source": r[1],
                "subject": r[2] or "",
                "title": (r[3] or "")[:240],
                "tags": r[4][:150],
                "statement": (r[5] or "")[:800],
                "url": r[6][:200],
            }
            for r in cur.fetchall()
        ]
