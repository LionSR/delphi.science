"""Labels records with a category and subject, by DeepSeek or from canned replies."""

from __future__ import annotations

import sys
from typing import Any

import delphi.core.taxonomy as TX
import delphi.sources.base as SB
from delphi.index.common import BATCH, _drop_empty, load, saved
from delphi.index.deepseek import LABELER_ERRORS, MODEL, ask, canned_replies


def label(relabel_all: bool, labeler: str, limit: int | None = None, missing_subject: bool = False) -> int:
    canned: dict[str, Any] | None = canned_replies(labeler, allow_none=True)
    if missing_subject:
        todo = [(p, e) for p, e in load() if not TX.subject_of(e.get("domain"), e.get("review", {}).get("subject"))][:limit]
    elif relabel_all:
        todo = load(limit=limit)
    else:
        # Bulk-harvested arXiv and IACR ePrint papers are shown as research without a label.
        todo = load("NOT entry ? 'review' AND NOT entry ? 'problem' AND source <> 'iacr' AND coalesce(entry->>'added_by', '') NOT LIKE 'harvest:arxiv-%%'", limit=limit)
    done, failed = 0, False
    for i in range(0, len(todo), BATCH):
        chunk = todo[i : i + BATCH]
        try:
            if labeler == "none":
                replies: dict[str, Any] = {}
            elif canned is not None:
                replies = canned
            else:
                data = [{"key": e["key"], "source": e["source"], "title": e["title"], "authors": e.get("authors", [])[:6],
                         "summary": e.get("summary", ""), "tags": e.get("tags", [])[:8]} for _, e in chunk]
                replies = {r["key"]: r for r in ask("label.md", "ENTRIES", data)}
        except LABELER_ERRORS as err:
            print(f"batch {i // BATCH + 1}: {err}", file=sys.stderr)
            failed = True
            continue
        for ref, e in chunk:
            if not (r := replies.get(e["key"])):
                continue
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
        print(f"labelled {done}/{len(todo)}")
    return 2 if failed else 0
