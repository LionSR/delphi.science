"""Record text normalization and problem arXiv-subject backfill hygiene (Phase 4).

Cleans already-stored rows in `open_index.records` (and `open_index.entries`) whose title,
summary, or problem statement still carries raw Markdown (`**...**`, `` `...` ``, `## `,
```` ```math ````) or LaTeX text-mode commands (`\\textbf{}`, `\\emph{}`, `\\textit{}`,
`\\texttt{}`, accents, quotes), and backfills canonical arXiv `subject`/`division` codes for
uncategorized problem records whose `domain` now resolves through `delphi.core.taxonomy`.
"""

from __future__ import annotations

from typing import Any

import delphi.core.taxonomy as TX
import delphi.sources as S
from delphi.ai_ack.uses import sync_ai_uses
from delphi.code_languages import sync_code_languages_rules
from delphi.sources.problems_physics import PhysicsOpenProblems


def _resolve_problem_subject(source: str, domain: str, *, title: str = "", tags: list[str] | None = None) -> str:
    code = TX.subject_of(domain)
    if code:
        return code
    if source == PhysicsOpenProblems.name and domain:
        return PhysicsOpenProblems._area_code(domain)
    if source == S.OpenQuantumProblems.name:
        return "quant-ph"
    if source == S.TNLeanProblems.name:
        return "quant-ph"
    if source == S.UnsolvedMath.name and domain.strip().lower() in ("", "miscellaneous"):
        return "math.GM"
    blob = " ".join([title, *(tags or [])]).lower()
    if source in (S.FormalConjectures.name, S.OpenProblemGarden.name):
        for needle, arxiv_code in (
            ("complexity", "cs.CC"),
            ("p vs", "cs.CC"),
            ("pspace", "cs.CC"),
            ("bpp", "cs.CC"),
            ("3sat", "cs.CC"),
            ("arthur-merlin", "cs.CC"),
            ("derandomization", "cs.CC"),
            ("circuit", "cs.CC"),
            ("knapsack", "cs.CC"),
            ("discrete logarithm", "cs.CC"),
            ("factoring", "cs.CC"),
            ("square root", "cs.CC"),
            ("square-root", "cs.CC"),
            ("shub–smale", "cs.CC"),
            ("shub-smale", "cs.CC"),
            ("security games", "cs.GT"),
            ("bayes–nash", "cs.GT"),
            ("game theory", "cs.GT"),
            ("locally testable", "cs.IT"),
            ("coding", "cs.IT"),
            ("random variables", "math.PR"),
            ("probability theory", "math.PR"),
            ("equational theories", "math.LO"),
            ("hilbert's 17th", "math.AG"),
            ("relative equilibria", "math.DS"),
            ("černý", "math.CO"),
            ("cerny", "math.CO"),
            ("subword complexity", "math.CO"),
            ("conjecture", "math.GM"),
            ("maxwell", "math.CA"),
            ("mean value", "math.CA"),
        ):
            if needle in blob:
                return arxiv_code
        return "math.GM"
    return ""


def _clean_record_payload(
    source: str,
    subject: str,
    domain: str,
    record: dict[str, Any],
) -> tuple[dict[str, Any], str, str, str] | None:
    """Returns `(updated_record, title, subject, division)` if any field changed, else None."""
    changed = False
    out = dict(record)

    old_title = str(out.get("title") or "")
    new_title = S.normalize_title(old_title) or old_title
    if new_title != old_title:
        out["title"] = new_title
        changed = True

    old_summary = out.get("summary")
    if isinstance(old_summary, str) and old_summary:
        new_summary = S.normalize_summary(old_summary)
        if new_summary != old_summary:
            out["summary"] = new_summary
            changed = True

    prob = out.get("problem")
    if isinstance(prob, dict) and isinstance(prob.get("statement"), str) and prob["statement"]:
        new_stmt = S.normalize_paragraphs(prob["statement"])
        if new_stmt != prob["statement"]:
            out["problem"] = {**prob, "statement": new_stmt}
            changed = True

    new_subject = subject
    new_division = str(out.get("division") or (TX.division_of(subject) if subject else ""))
    if isinstance(prob, dict) and not new_subject:
        raw_tags = out.get("tags") if isinstance(out.get("tags"), list) else []
        resolved = _resolve_problem_subject(
            source,
            domain or str(out.get("domain") or ""),
            title=new_title,
            tags=[str(t) for t in raw_tags],
        )
        if resolved:
            new_subject = resolved
            new_division = TX.division_of(resolved)
            out["subject"] = new_subject
            out["division"] = new_division
            changed = True

    if not changed:
        return None
    return out, new_title, new_subject, new_division


def sync_record_hygiene(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Cleans stored Markdown/LaTeX text and backfills missing problem arXiv subjects in `open_index.records`."""
    rows = conn.execute(
        """
        SELECT id, source, title, subject, domain, record
        FROM open_index.records
        WHERE title ~ '(\\*\\*|`|^#{1,6}\\s|\\\\(?:emph|textbf|textit|texttt|textrm|textsf|textsc|href|url)\\{|\\\\[`''^"~=]|~\\w)'
           OR (record->>'summary') ~ '(\\*\\*|```math|\\$`|##\\s|\\\\(?:emph|textbf|textit|texttt|href)\\{|``)'
           OR (record->'problem'->>'statement') ~ '(\\*\\*|```math|\\$`|##\\s|\\\\(?:emph|textbf|textit|texttt|href)\\{)'
           OR (record ? 'problem' AND (subject = '' OR division = '') AND NOT gone)
        ORDER BY id
        """
    ).fetchall()

    title_fixed = 0
    summary_fixed = 0
    statement_fixed = 0
    subject_filled = 0
    updated_rows: list[dict[str, Any]] = []

    for rid, source, title, subject, domain, record in rows:
        if not isinstance(record, dict):
            continue
        res = _clean_record_payload(source, subject or "", domain or "", record)
        if not res:
            continue
        new_record, new_title, new_subject, new_division = res
        if new_title != title:
            title_fixed += 1
        if new_record.get("summary") != record.get("summary"):
            summary_fixed += 1
        if (new_record.get("problem") or {}).get("statement") != (record.get("problem") or {}).get("statement"):
            statement_fixed += 1
        if new_subject and not subject:
            subject_filled += 1
        new_abstract = str((new_record.get("problem") or {}).get("statement") or new_record.get("summary") or "")
        updated_rows.append({
            "id": rid,
            "title": new_title,
            "abstract": new_abstract,
            "subject": new_subject,
            "division": new_division,
            "record": new_record,
        })

    if not dry_run and updated_rows:
        import json

        batch_size = 250
        with conn.cursor() as cur:
            for start in range(0, len(updated_rows), batch_size):
                chunk = updated_rows[start : start + batch_size]
                cur.execute(
                    """
                    UPDATE open_index.records AS r
                    SET title = v.title,
                        abstract = CASE WHEN v.abstract <> '' THEN v.abstract ELSE r.abstract END,
                        subject = v.subject,
                        division = v.division,
                        record = v.record,
                        updated_at = now()
                    FROM jsonb_to_recordset(%s::jsonb) AS v(
                        id text,
                        title text,
                        abstract text,
                        subject text,
                        division text,
                        record jsonb
                    )
                    WHERE r.id = v.id
                    """,
                    [json.dumps(chunk, ensure_ascii=False)],
                )

    ai_uses = sync_ai_uses(conn, dry_run=dry_run)
    code_langs = sync_code_languages_rules(conn, dry_run=dry_run)

    return {
        "candidates": len(rows),
        "updated": len(updated_rows),
        "title_fixed": title_fixed,
        "summary_fixed": summary_fixed,
        "statement_fixed": statement_fixed,
        "subject_filled": subject_filled,
        "ai_uses_updated": ai_uses["updated"],
        "code_languages_updated": code_langs["updated"],
    }
