"""The daily review by DeepSeek: every open question about the records that the rules leave open, asked once.

Each question selects its items with a rule, asks about them in batches, checks every answer against a fixed vocabulary,
the item's own candidates or a verbatim quote, and stores it with the same appliers as a batch checked by hand. An answer
that would call a result wrong, call a problem solved or promise money waits for a person (`held`)."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import psycopg

import delphi.core.taxonomy as TX
import delphi.db.store as store
import delphi.index.deepseek as deepseek
from delphi.ai_ack.uses import AI_USE_SET, classify_ai_uses, needs_llm_review, normalize_ai_uses
from delphi.batch import curate, memory
from delphi.batch.export import (
    CORE_TAG_SOURCES,
    PROBLEM_TAG_SOURCES,
    export_missing_ai_uses,
    export_problem_prizes,
    export_problem_status,
    export_receptions,
    export_stances,
    export_subjects,
    export_summaries,
    export_tags,
)
from delphi.index.deepseek import Item, quoted
from delphi.index.discuss import check_reception, check_stance, stance_item
from delphi.index.labeling import UNLABELLED

BY = "deepseek"
Answers = list[tuple[Item, Any]]
HELD_STANCES = ("refutes", "questions", "priority", "solves")  # refutes/questions mark a record disputed, priority marks a priority claim, solves marks a problem solved


@dataclass
class Question:
    """One question put to many items. An item's keys that start with "_" are not sent: `_id` names it, and `_asked`, if
    given, is what a change must touch for it to be asked about again (otherwise everything that is sent)."""

    name: str
    system: Callable[[], str]
    items: Callable[[Any], list[Item]]
    check: deepseek.Check
    store: Callable[[Any, Answers], Any]
    size: int = 20
    held: Callable[[Any], bool] = lambda value: False
    settles: Callable[[Any], bool] = lambda value: True  # False: ask again if the same thing comes up
    note: Callable[[Item, Any], dict[str, Any]] = lambda item, value: {}  # what a held answer needs to be shown and stored later


def _subject(item: Item) -> str:
    return memory.subject(item["_id"], item.get("_asked") or {k: v for k, v in item.items() if not k.startswith("_")})


# ---- Subject, tags and summary, in one question for each record --------------------------------------------------------


def record_items(conn: Any) -> list[Item]:
    """Records that miss a field. One without its first label is left to `index.py label`, which also tells whether it is
    research at all, and would skip an entry that already has a review."""
    unlabelled = {i for (i,) in conn.execute(f"SELECT id FROM open_index.entries WHERE {UNLABELLED}", [])}
    items: dict[str, Item] = {}
    for need, rows in (
        ("subject", export_subjects(conn)),
        ("tags", export_tags(conn, sources=CORE_TAG_SOURCES + PROBLEM_TAG_SOURCES)),
        ("summary", export_summaries(conn)),
    ):
        for row in rows:
            if row["id"] in unlabelled:
                continue
            item = items.setdefault(row["id"], {"need": [], "_id": row["id"]})
            item.update({k: v for k, v in row.items() if v and k != "subject"})
            item["need"].append(need)
    for item in items.values():
        item["_asked"] = [item.get(k) for k in ("title", "summary", "statement")]
    return list(items.values())


def check_record(item: Item, r: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "subject" in item["need"] and (code := r["subject"]) is not None:
        if code not in TX.NAMES:
            raise ValueError("not a subject")
        out["subject"] = code
    if "tags" in item["need"]:
        out["tags"] = curate.clean_tags(r["tags"])
    if "summary" in item["need"] and (text := str(r["summary"] or "").strip()):
        if len(text) > 400:
            raise ValueError("the summary is too long")
        out["summary"] = text
    return out


def store_records(conn: Any, answers: Answers) -> dict[str, int]:
    def having(key: str) -> dict[str, Any]:
        return {item["_id"]: r[key] for item, r in answers if r.get(key)}

    return {
        "subjects": curate.apply_subjects(conn, having("subject"))["records"],
        "tags": curate.apply_tags(conn, having("tags"))["records"],
        "summaries": curate.apply_summaries(conn, having("summary"))["records"],
    }


# ---- Responses: stances, then what they say together -------------------------------------------------------------------


def stance_items(conn: Any) -> list[Item]:
    # An X post is stored without its text, so there is nothing to judge.
    return [{**stance_item({"title": d["rec_title"], "summary": d["rec_summary"], "is_problem": d["is_problem"]}, d),
             "_id": f"{d['rec_id']} {d['url']}", "_record": d["rec_id"], "_url": d["url"]}
            for d in export_stances(conn) if d["title"].strip() or d["text"].strip()]


def store_stances(conn: Any, answers: Answers) -> dict[str, int]:
    return curate.apply_stances(conn, [{"rec_id": item["_record"], "url": item["_url"], "stance": r["stance"]} for item, r in answers])


def reception_items(conn: Any) -> list[Item]:
    """Records with two or more responses, at least one of them an assessment, and none still waiting for its stance."""
    unsettled = {a["record"] for kind, _, a in memory.waiting(conn) if kind == "stances"}
    return [{**{k: v for k, v in r.items() if k not in ("id", "basis")}, "_id": r["id"], "_basis": r["basis"], "_asked": [r["title"], r["basis"]]}
            for r in export_receptions(conn)
            if r["id"] not in unsettled and any(d["stance"] not in ("", "reacts") for d in r["responses"])]


def store_receptions(conn: Any, answers: Answers) -> dict[str, int]:
    return curate.apply_reception_drafts(conn, {item["_id"]: {**r, "basis": item["_basis"]} for item, r in answers}, drafted_by=BY, auto=True)


# ---- Problems ----------------------------------------------------------------------------------------------------------


def _problem_items(rows: list[dict[str, Any]]) -> list[Item]:
    return [{"title": r["title"], "summary": r["summary"], "statement": r["statement"], "_id": r["id"]} for r in rows]


def _shown(item: Item, quote: Any) -> str:
    if not any(quoted(quote, item[k]) for k in ("title", "summary", "statement")):
        raise ValueError("the quote is not in the text")
    return str(quote)[:300]


def check_status(item: Item, r: dict[str, Any]) -> dict[str, Any]:
    if r["status"] == "open":
        return {"status": "open"}
    if r["status"] not in curate.PROBLEM_STATUS_TARGETS:
        raise ValueError("not a status")
    return {"status": r["status"], "quote": _shown(item, r["quote"])}


def check_prize(item: Item, r: dict[str, Any]) -> dict[str, Any]:
    prize = str(r["prize"] or "").strip()
    if not prize:
        return {"prize": ""}
    if len(prize) > 80 or not any(c.isdigit() for c in prize):
        raise ValueError("not an amount")
    return {"prize": prize, "quote": _shown(item, r["quote"])}


# ---- AI declarations ---------------------------------------------------------------------------------------------------


def ai_use_items(conn: Any) -> list[Item]:
    """The declarations whose uses the rules cannot tell; those they can are stored on the way."""
    by_rule: dict[str, list[str]] = {}
    items = []
    for row in export_missing_ai_uses(conn):
        uses = classify_ai_uses(row["quote"])
        if needs_llm_review(row["quote"], uses):
            items.append({"quote": row["quote"], "_id": memory.digest(row["quote"]), "_ids": row["ids"], "_asked": [row["quote"], row["ids"]]})
        elif uses:
            by_rule.update(dict.fromkeys(row["ids"], uses))
    curate.apply_ai_uses(conn, by_rule, uses_by="rules")
    return items


def check_uses(_item: Item, r: dict[str, Any]) -> list[str]:
    if not isinstance(r["uses"], list) or not set(r["uses"]) <= AI_USE_SET:
        raise ValueError("not uses")
    return normalize_ai_uses(r["uses"])


def store_uses(conn: Any, answers: Answers) -> dict[str, int]:
    return curate.apply_ai_uses(conn, {rid: uses for item, uses in answers for rid in item["_ids"]}, uses_by=BY)


def disclosure_items(conn: Any) -> list[Item]:
    from delphi.ai_ack.crawl import review_queue

    return [{**item, "_id": item["id"]} for item in review_queue(conn)]


def store_disclosures(_conn: Any, answers: Answers) -> dict[str, int]:
    from delphi.ai_ack.verify import apply_verifications

    return apply_verifications([v for _, v in answers], {item["_id"]: item["_record"] for item, _ in answers})


def language_items(conn: Any) -> list[Item]:
    from delphi.code_languages import export_helium_candidates

    return [{"title": r["title"], "abstract": r["abstract"], "quote": r["quote"], "current_languages": r["current_languages"], "_id": r["id"],
             "_asked": [r["title"], r["abstract"], r["quote"]]}
            for r in export_helium_candidates(conn)]


def check_languages(_item: Item, r: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(r["languages"], list) or not isinstance(r["code_tools"], list):
        raise ValueError("not lists")
    return {"languages": r["languages"], "code_tools": r["code_tools"]}


def store_languages(conn: Any, answers: Answers) -> dict[str, int]:
    from delphi.code_languages import import_helium_results

    return import_helium_results(conn, [{"id": item["_id"], **r} for item, r in answers], by=BY)


# ---- Citations: references and readers' proposals ----------------------------------------------------------------------


@dataclass
class Citations:
    """The two questions that need the resolver, which reads every record and is loaded once."""

    _resolver: Any = field(default=None, repr=False)

    @property
    def resolver(self) -> Any:
        if self._resolver is None:
            from delphi.citations.resolver import load_resolver

            self._resolver = load_resolver()
        return self._resolver

    def references(self, _conn: Any) -> list[Item]:
        from delphi.citations.llm_resolve import ambiguous_references

        # Asked again when a new record becomes a candidate, although an earlier answer was "none of them".
        return [{**item, "_id": memory.digest(item["_reference"]), "_asked": [item["_reference"], [c["id"] for c in item["candidates"]]]}
                for item in ambiguous_references(self.resolver, again=True)]

    def store_references(self, _conn: Any, answers: Answers) -> dict[str, int]:
        from delphi.citations.llm_resolve import store_matches

        return store_matches(answers, self.resolver)

    def proposals(self, conn: Any) -> list[Item]:
        from delphi.citations.external.proposals import held_proposals

        return [{**item, "_id": f"proposal {item['_proposal']['pid']}"} for item in held_proposals(conn, self.resolver)]

    def store_proposals(self, conn: Any, answers: Answers) -> dict[str, int]:
        from delphi.citations.external.proposals import store_cites

        return store_cites(conn, answers, self.resolver)


def questions() -> list[Question]:
    """In the order they are asked: what readers see first, and the long tail of references last."""
    from delphi.ai_ack.verify import check_verdict, system_prompt
    from delphi.citations.external.proposals import check_cites
    from delphi.citations.llm_resolve import MIN_CONFIDENCE, check_match

    citations = Citations()

    def file(name: str) -> Callable[[], str]:
        return lambda: deepseek.prompt(name)

    return [
        Question("stances", file("stance"), stance_items, check_stance, store_stances,
                 held=lambda r: r["stance"] in HELD_STANCES,
                 note=lambda item, r: {"record": item["_record"], "url": item["_url"], "value": r["stance"], "why": r["reason"]}),
        Question("receptions", file("reception"), reception_items, check_reception, store_receptions, size=4),
        Question("problem-status", file("problem_status"), lambda c: _problem_items(export_problem_status(c)), check_status,
                 lambda c, answers: curate.apply_problem_statuses(c, {i["_id"]: r["status"] for i, r in answers}),
                 held=lambda r: r["status"] == "solved",
                 note=lambda item, r: {"record": item["_id"], "value": r["status"], "why": r["quote"]}),
        Question("problem-prizes", file("problem_prizes"), lambda c: _problem_items(export_problem_prizes(c)), check_prize,
                 lambda c, answers: curate.apply_problem_prizes(c, {i["_id"]: r["prize"] for i, r in answers}),
                 held=lambda r: bool(r["prize"]),
                 note=lambda item, r: {"record": item["_id"], "value": r["prize"], "why": r["quote"]}),
        Question("proposals", file("citation_proposals"), citations.proposals, check_cites, citations.store_proposals, size=5),
        Question("records", file("records"), record_items, check_record, store_records, size=12),
        Question("ai-disclosures", system_prompt, disclosure_items, check_verdict, store_disclosures),
        Question("ai-uses", file("ai_uses"), ai_use_items, check_uses, store_uses, size=30),
        Question("languages", file("code_languages"), language_items, check_languages, store_languages),
        Question("references", file("resolve_citations"), citations.references, check_match, citations.store_references,
                 # A match resolves the references there are; another paper may cite the same work tomorrow.
                 settles=lambda r: r["resolved_id"] is None or r["confidence"] < MIN_CONFIDENCE),
    ]


@dataclass
class Result:
    name: str
    tally: deepseek.Tally = field(default_factory=deepseek.Tally)
    waiting: int = 0
    stored: dict[str, int] = field(default_factory=dict)
    error: str = ""


def answer(q: Question, *, limit: int | None = None) -> Result:
    """Asks the question about the items not asked about before, and stores each batch with the memory of it."""
    result = Result(q.name)
    known = memory.settled(store.conn(), q.name)
    items = list({s: item for item in q.items(store.conn()) if (s := _subject(item)) not in known}.values())
    print(f"{q.name}: {len(items)} to ask about", flush=True)

    def use(answers: Answers, failed: list[Item]) -> None:
        held = [(item, r) for item, r in answers if q.held(r)]
        rest = [(item, r) for item, r in answers if not q.held(r)]

        def write(conn: Any) -> dict[str, Any]:
            with conn.transaction():
                stored = q.store(conn, rest) if rest else {}
                memory.remember(conn, q.name, [_subject(i) for i, r in rest if q.settles(r)], [_subject(i) for i in failed],
                                [(_subject(i), q.note(i, r)) for i, r in held])
            return stored

        # The pooler can close a connection left idle while the model answers.
        for k, n in store.retrying(write).items():
            if isinstance(n, int):
                result.stored[k] = result.stored.get(k, 0) + n
        result.waiting += len(held)

    result.tally = deepseek.ask_all(q.system(), items[:limit], q.check, use, size=q.size)
    result.tally.left += len(items) - len(items[:limit])
    return result


def run(only: Iterable[str] = (), *, limit: int | None = None) -> tuple[list[Result], bool]:
    """Every question, or those named, within the run's budget; and whether a person must look at the run. One that
    fails does not stop the others, but an empty balance or a refused key does."""
    results: list[Result] = []
    names = set(only)
    for q in questions():
        if names and q.name not in names:
            continue
        try:
            results.append(answer(q, limit=limit))
        except deepseek.Refused as err:
            results.append(Result(q.name, error=str(err)))
            break
        except Exception as err:  # noqa: BLE001 - reported, and the run fails at its end
            if isinstance(err, psycopg.OperationalError):
                store.reset()
            results.append(Result(q.name, error=f"{type(err).__name__}: {err}"))
            print(f"{q.name}: {results[-1].error}", file=sys.stderr)
    answered = sum(r.tally.answered for r in results)
    silent = not answered and (any(r.tally.unreached for r in results) or sum(r.tally.failed for r in results) >= 20)
    return results, silent or any(r.error for r in results)


def waiting(conn: Any) -> list[tuple[str, str, dict[str, Any]]]:
    """What waits for a person. An answer that no longer applies, because someone set the field meanwhile or the record
    changed and was asked about again, is dropped."""
    rows = memory.waiting(conn)
    if not rows:
        return []
    asked = {
        "stances": {i["_id"] for i in stance_items(conn)},
        "problem-status": {r["id"] for r in export_problem_status(conn)},
        "problem-prizes": {r["id"] for r in export_problem_prizes(conn)},
    }
    latest = {(kind, s.rsplit("#", 1)[0]): (kind, s, a) for kind, s, a in rows}
    kept = [row for (kind, ident), row in latest.items() if ident in asked.get(kind, ())]
    for kind, s, _ in rows:
        if not any(k == kind and s == t for k, t, _ in kept):
            memory.remember(conn, kind, [s])
    return kept


def report(results: list[Result], held: list[tuple[str, str, dict[str, Any]]]) -> str:
    """The run as Markdown, with everything that waits for a person."""
    lines = []
    if results:
        lines = [f"## DeepSeek review: {deepseek.GENERATION_BUDGET}", "", "| Question | Answers | Stored | For a person |", "| --- | --- | --- | --- |"]
        for r in results:
            stored = ", ".join(f"{k} {n}" for k, n in r.stored.items() if n)
            lines.append(f"| {r.name} | {('**failed:** ' + _cell(r.error)) if r.error else r.tally} | {stored} | {r.waiting or ''} |")
    if held:
        lines += ["", f"## Waiting for a person: {len(held)}", "",
                  "Run the DeepSeek review workflow with these names under `approve` or `dismiss`, separated by spaces, or "
                  "`python3 indexer/batch_curate.py settle --approve <name>...`.", "",
                  "| Name | Proposed | Record | Because |", "| --- | --- | --- | --- |"]
        for kind, subject, a in held:
            what = f"[{a['record']}](https://delphi.science/r/{a['record']})" + (f", [response]({a['url']})" if a.get("url") else "")
            lines.append(f"| `{memory.ticket(kind, subject)}` | {kind}: {_cell(a['value'])} | {what} | {_cell(a['why'])} |")
    return "\n".join(lines) + "\n"


def _cell(text: Any) -> str:
    return " ".join(str(text).replace("|", "\\|").replace("<", "&lt;").split())[:300]


def store_approved(conn: Any, kind: str, a: dict[str, Any]) -> dict[str, int]:
    if kind == "stances":
        return curate.apply_stances(conn, [{"rec_id": a["record"], "url": a["url"], "stance": a["value"]}])
    if kind == "problem-status":
        return curate.apply_problem_statuses(conn, {a["record"]: a["value"]})
    if kind == "problem-prizes":
        return curate.apply_problem_prizes(conn, {a["record"]: a["value"]})
    raise ValueError(f"nothing waits under {kind}")


def settle(approve: Iterable[str] = (), dismiss: Iterable[str] = ()) -> list[str]:
    """Stores the waiting answers a person approved and forgets those they dismissed. Returns the names not found."""
    conn = store.conn()
    open_ = {memory.ticket(kind, s): (kind, s, a) for kind, s, a in waiting(conn)}
    approve = list(approve)
    unknown = [t for t in (*approve, *dismiss) if t not in open_]
    for t in dict.fromkeys((*approve, *dismiss)):
        if t in open_:
            kind, s, a = open_[t]
            with conn.transaction():
                done = store_approved(conn, kind, a) if t in approve else "dismissed"
                memory.remember(conn, kind, [s])
            print(f"{t} {kind} {a['record']}: {a['value']} -> {done}")
    return unknown
