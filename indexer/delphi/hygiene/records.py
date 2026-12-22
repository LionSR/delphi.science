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
from delphi.sources.problems_physics import PhysicsOpenProblems


def _resolve_problem_subject(source: str, domain: str) -> str:
    code = TX.subject_of(domain)
    if code:
        return code
    if source == PhysicsOpenProblems.name and domain:
        return PhysicsOpenProblems._area_code(domain)
    if source == S.OpenQuantumProblems.name:
        return "quant-ph"
    if source == S.TNLeanProblems.name:
        return "quant-ph"
    return ""


def _clean_record_payload(source: str, subject: str, domain: str, record: dict[str, Any]) -> tuple[dict[str, Any], str, str, str] | None:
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
        new_summary = S.trim(S.markdown_text(S.clean(old_summary)))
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
        resolved = _resolve_problem_subject(source, domain or str(out.get("domain") or ""))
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
    updated_rows: list[tuple[str, str, str, str, str, dict[str, Any]]] = []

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
        updated_rows.append((rid, new_title, new_abstract, new_subject, new_division, new_record))

    if not dry_run and updated_rows:
        from psycopg.types.json import Jsonb

        with conn.cursor() as cur:
            for rid, new_title, new_abstract, new_subject, new_division, new_record in updated_rows:
                cur.execute(
                    """
                    UPDATE open_index.records
                    SET title = %s,
                        abstract = CASE WHEN %s <> '' THEN %s ELSE abstract END,
                        subject = %s,
                        division = %s,
                        record = %s,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    [new_title, new_abstract, new_abstract, new_subject, new_division, Jsonb(new_record), rid],
                )

    return {
        "candidates": len(rows),
        "updated": len(updated_rows),
        "title_fixed": title_fixed,
        "summary_fixed": summary_fixed,
        "statement_fixed": statement_fixed,
        "subject_filled": subject_filled,
    }
