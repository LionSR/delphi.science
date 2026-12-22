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
    *,
    disputed_col: bool = False,
) -> tuple[dict[str, Any], str, str, str, bool] | None:
    """Returns `(updated_record, title, subject, division, disputed)` if any field changed, else None."""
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

    new_disputed = bool(disputed_col or out.get("disputed") or (isinstance(prob, dict) and prob.get("disputed")))
    if new_disputed and (not disputed_col or not out.get("disputed")):
        out["disputed"] = True
        changed = True

    if not changed:
        return None
    return out, new_title, new_subject, new_division, new_disputed


def sync_record_hygiene(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Cleans stored Markdown/LaTeX text and backfills missing problem arXiv subjects in `open_index.records`."""
    rows = conn.execute(
        """
        SELECT id, source, title, subject, domain, disputed, record
        FROM open_index.records
        WHERE title ~ '(\\*\\*|`|^#{1,6}\\s|\\\\(?:emph|textbf|textit|texttt|textrm|textsf|textsc|href|url)\\{|\\\\[`''^"~=]|~\\w)'
           OR (record->>'summary') ~ '(\\*\\*|```math|\\$`|##\\s|\\\\(?:emph|textbf|textit|texttt|href)\\{|``)'
           OR (record->'problem'->>'statement') ~ '(\\*\\*|```math|\\$`|##\\s|\\\\(?:emph|textbf|textit|texttt|href)\\{)'
           OR (record ? 'problem' AND (subject = '' OR division = '') AND NOT gone)
           OR (record ? 'problem' AND (record->'problem'->>'disputed')::boolean IS TRUE AND NOT disputed)
        ORDER BY id
        """
    ).fetchall()

    title_fixed = 0
    summary_fixed = 0
    statement_fixed = 0
    subject_filled = 0
    disputed_synced = 0
    updated_rows: list[tuple[str, str, str, str, str, bool, dict[str, Any]]] = []

    for rid, source, title, subject, domain, disputed_col, record in rows:
        if not isinstance(record, dict):
            continue
        res = _clean_record_payload(source, subject or "", domain or "", record, disputed_col=bool(disputed_col))
        if not res:
            continue
        new_record, new_title, new_subject, new_division, new_disputed = res
        if new_title != title:
            title_fixed += 1
        if new_record.get("summary") != record.get("summary"):
            summary_fixed += 1
        if (new_record.get("problem") or {}).get("statement") != (record.get("problem") or {}).get("statement"):
            statement_fixed += 1
        if new_subject and not subject:
            subject_filled += 1
        if new_disputed and not disputed_col:
            disputed_synced += 1
        new_abstract = str((new_record.get("problem") or {}).get("statement") or new_record.get("summary") or "")
        updated_rows.append((rid, new_title, new_abstract, new_subject, new_division, new_disputed, new_record))

    if not dry_run and updated_rows:
        from psycopg.types.json import Jsonb

        with conn.cursor() as cur:
            for rid, new_title, new_abstract, new_subject, new_division, new_disputed, new_record in updated_rows:
                cur.execute(
                    """
                    UPDATE open_index.records
                    SET title = %s,
                        abstract = CASE WHEN %s <> '' THEN %s ELSE abstract END,
                        subject = %s,
                        division = %s,
                        disputed = %s,
                        record = %s,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    [new_title, new_abstract, new_abstract, new_subject, new_division, new_disputed, Jsonb(new_record), rid],
                )

    return {
        "candidates": len(rows),
        "updated": len(updated_rows),
        "title_fixed": title_fixed,
        "summary_fixed": summary_fixed,
        "statement_fixed": statement_fixed,
        "subject_filled": subject_filled,
        "disputed_synced": disputed_synced,
    }
