"""What a model was already asked, so that no run pays for the same question twice.

A row of open_index.tasks for each question: kind `llm:<question>`, subject `<item>#<hash of what was asked>`. A record
that changes gives a new hash and is asked about again. Status `done` is settled and `failed` had no usable answer
(`attempts` counts the tries). `queued` waits for a person: its proposed answer is JSON in `last_error`, the table's only
free text; a `done` row may keep a note there too. Workers of the table select their own kind, so they never take these rows."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

MAX_TRIES = 3
PREFIX = "llm:"


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def subject(ident: str, asked: Any) -> str:
    return f"{ident}#{digest(asked)}"


def ticket(kind: str, subject_: str) -> str:
    """The short name under which a person settles a waiting answer."""
    return digest([kind, subject_])[:8]


def settled(conn: Any, kind: str) -> set[str]:
    """The questions of a kind not to ask again."""
    return {s for (s,) in conn.execute(
        "SELECT subject FROM open_index.tasks WHERE kind = %s AND (status <> 'failed' OR attempts >= %s)", [PREFIX + kind, MAX_TRIES])}


def remember(conn: Any, kind: str, done: Iterable[str], failed: Iterable[str] = (), waiting: Iterable[tuple[str, dict[str, Any]]] = (),
             noted: Iterable[tuple[str, dict[str, Any]]] = ()) -> None:
    """`noted` is done as well, and keeps a note for `notes`."""
    rows = [{"subject": s, "status": "done"} for s in done]
    rows += [{"subject": s, "status": "done", "note": json.dumps(note, ensure_ascii=False)} for s, note in noted]
    rows += [{"subject": s, "status": "failed"} for s in failed]
    rows += [{"subject": s, "status": "queued", "note": json.dumps(answer, ensure_ascii=False)} for s, answer in waiting]
    rows = list({r["subject"]: r for r in rows}.values())  # one statement cannot write a row twice
    if rows:
        conn.execute(
            """
            INSERT INTO open_index.tasks (kind, subject, status, attempts, last_error, completed_at)
            SELECT %s, v.subject, v.status, 1, v.note, CASE WHEN v.status = 'queued' THEN NULL ELSE now() END
            FROM jsonb_to_recordset(%s::jsonb) AS v(subject text, status text, note text)
            ON CONFLICT (kind, subject) DO UPDATE SET status = excluded.status, attempts = open_index.tasks.attempts + 1,
              last_error = excluded.last_error, completed_at = excluded.completed_at, updated_at = now()
            """,
            [PREFIX + kind, json.dumps(rows, ensure_ascii=False)],
        )


def notes(conn: Any, kind: str, days: int) -> list[dict[str, Any]]:
    """The notes of a kind first made in the last `days` days, the newest first."""
    rows = conn.execute(
        """
        SELECT last_error FROM open_index.tasks WHERE kind = %s AND status = 'done' AND last_error IS NOT NULL
          AND created_at > now() - make_interval(days => %s) ORDER BY created_at DESC, subject
        """, [PREFIX + kind, days])
    return [json.loads(note) for (note,) in rows]


def waiting(conn: Any) -> list[tuple[str, str, dict[str, Any]]]:
    """(kind, subject, proposed answer) of everything that waits for a person, the oldest first."""
    rows = conn.execute("SELECT kind, subject, last_error FROM open_index.tasks WHERE kind LIKE %s AND status = 'queued' ORDER BY created_at, subject",
                        [PREFIX + "%"]).fetchall()
    return [(kind.removeprefix(PREFIX), s, json.loads(note)) for kind, s, note in rows]
