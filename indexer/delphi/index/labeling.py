"""Labels records with a category and subject, by DeepSeek or from canned replies."""

from __future__ import annotations

from typing import Any

import delphi.core.taxonomy as TX
import delphi.sources.base as SB
from delphi.index.common import BATCH, CATEGORIES, _drop_empty, load, saved
from delphi.index.deepseek import MODEL, ask_all, canned_replies, is_text, prompt


# Entries that wait for a label. Bulk-harvested arXiv and IACR ePrint papers are shown as research without one.
UNLABELLED = "NOT entry ? 'review' AND NOT entry ? 'problem' AND source <> 'iacr' AND coalesce(entry->>'added_by', '') NOT LIKE 'harvest:arxiv-%%'"


def check_label(_item: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """The label, if it uses the known categories and subjects."""
    if r["category"] not in CATEGORIES or not isinstance(r["subject"], str) or not TX.is_code(r["subject"]):
        raise ValueError("not a category and subject")
    if not isinstance(r["tags"], list) or not all(is_text(t, 80) for t in r["tags"]) or not is_text(r["reason"], 400):
        raise ValueError("no usable tags or reason")
    return {**r, "tags": r["tags"][:4]}


def label(relabel_all: bool, labeler: str, limit: int | None = None, missing_subject: bool = False) -> int:
    canned: dict[str, Any] | None = canned_replies(labeler, allow_none=True)
    if missing_subject:
        todo = [(p, e) for p, e in load() if not TX.subject_of(e.get("domain"), e.get("review", {}).get("subject"))][:limit]
    elif relabel_all:
        todo = load(limit=limit)
    else:
        todo = load(UNLABELLED, limit=limit)
    done, failed = 0, False

    def store_reply(ref: Any, e: dict[str, Any], r: dict[str, Any]) -> None:
        nonlocal done, failed
        e["review"] = _drop_empty({
            "category": r["category"],
            "subject": str(r.get("subject", ""))[:24],
            "tags": [str(t) for t in r.get("tags", [])][:6],
            "reason": str(r.get("reason", ""))[:200],
            "by": "canned" if canned is not None else MODEL,
            "at": SB.today(),
        })
        if saved(ref, e):
            done += 1
        else:
            failed = True

    if labeler == "none":
        return 0
    if canned is not None:
        for ref, e in todo:
            if r := canned.get(e["key"]):
                store_reply(ref, e, r)
        print(f"labelled {done}/{len(todo)}")
        return 2 if failed else 0

    def use(answers: list[tuple[dict[str, Any], Any]], unanswered: list[dict[str, Any]]) -> None:
        for item, r in answers:
            store_reply(*item["_entry"], r)
        print(f"labelled {done}/{len(todo)}", flush=True)

    items = [{"source": e["source"], "title": e["title"], "authors": e.get("authors", [])[:6], "summary": e.get("summary", ""),
              "tags": e.get("tags", [])[:8], "_entry": (ref, e)} for ref, e in todo]
    tally = ask_all(prompt("label"), items, check_label, use, size=BATCH)
    print(f"labels: {tally}")
    # An entry without a usable answer is asked about again tomorrow; that alone does not fail the job.
    return 2 if failed or (tally.unreached and not tally.answered) else 0
