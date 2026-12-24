"""Links new responses to the records they respond to, where DeepSeek can tell and the source needs no person's judgement.

The strategies find candidates by link, citation or title. For those from arXiv, IACR ePrint and the lists of researchers
in delphi/data (blogs, hubs, Fediverse accounts, YouTube channels), the model decides whether the item says something about
the record, and must quote the words that show it. Anyone can post on the other sites, so whether an author has a scholarly
record stays a person's decision, and those candidates stay in the report. A new link has no stance yet: the daily review
asks for it (delphi.batch.daily)."""

from __future__ import annotations

import sys
from typing import Any

import delphi.db.store as store
import delphi.index.common as common
import delphi.index.deepseek as deepseek
import delphi.sources as S
from delphi.batch import memory
from delphi.core.identity import authors_overlap
from delphi.index.discuss import discuss

from .base import Candidate
from .matching import Matched, discuss_command

CURATED = ("blog", "hub", "fediverse", "youtube")
MODERATED = ("arxiv", "iacr")
KIND = "responses"


def trusted(c: Candidate) -> bool:
    """True for an item of a listed researcher or a moderated preprint server."""
    if c.get("via") in CURATED:
        return True
    try:
        return S.detect(c["url"])[0].name in MODERATED
    except ValueError:
        return False


def check_response(item: dict[str, Any], r: dict[str, Any]) -> bool:
    if r["responds"] is not True:
        return False
    if not any(deepseek.quoted(r["quote"], item["item"][k], 12) for k in ("title", "text")):
        raise ValueError("the quote is not in the item")
    return True


def attach(c: Candidate, e: dict[str, Any]) -> bool:
    """Attaches the item as `index.py discuss` does, with its media whitelist. False if the page could not be read."""
    rid, url = common.rid(e), S.identity(c["url"])
    discuss(rid, [c["url"]], False, False, described={"author": c["author"]})
    found = store.get(rid)
    return bool(found and any(S.identity(d["url"]) == url for d in found[1].get("discussion") or []))


def decide(matched: Matched) -> tuple[Matched, list[str]]:
    """Settles what it can. Returns the matches left for a person, and the report's lines about the others."""
    known = memory.settled(store.conn(), KIND)
    asked: set[str] = set()  # two strategies can find the same item
    items: list[dict[str, Any]] = []
    settled: set[tuple[str, str]] = set()  # (record id, URL)
    for c, matches in matched:
        for match in matches if trusted(c) else ():
            e = match[2]
            if authors_overlap("; ".join(c["authors"]), "; ".join(e.get("authors") or [])):
                continue  # by the record's own authors: a person decides
            subject = memory.subject(f"{common.rid(e)} {S.identity(c['url'])}", c["title"])
            if subject in known:
                settled.add((common.rid(e), S.identity(c["url"])))
            elif subject not in asked:
                asked.add(subject)
                items.append({
                    "record": {"title": e.get("title", ""), "authors": (e.get("authors") or [])[:6], "summary": str(e.get("summary") or "")[:500]},
                    "item": {"title": c["title"], "authors": c["authors"][:6], "where": c["where"], "text": c["text"][:2000]},
                    "how": match[1], "_c": c, "_e": e, "_subject": subject, "_ident": (common.rid(e), S.identity(c["url"])),
                })
    linked: list[str] = []
    refused: list[str] = []

    def use(answers: list[tuple[dict[str, Any], bool]], failed: list[dict[str, Any]]) -> None:
        done = []
        for item, responds in answers:
            c, e = item["_c"], item["_e"]
            if responds and not attach(c, e):
                continue  # stays in the report
            settled.add(item["_ident"])
            done.append(item["_subject"])
            line = f"- [{c['title'] or c['url']}]({c['url']}), `{common.rid(e)}`: {e.get('title')}"
            linked.append(line) if responds else refused.append(f"{line}\n  {discuss_command(c, e)}")
        store.retrying(lambda conn: memory.remember(conn, KIND, done, [i["_subject"] for i in failed]))

    try:
        tally = deepseek.ask_all(deepseek.prompt("response_links"), items, check_response, use, size=6)
        print(f"responses: {tally}; {deepseek.GENERATION_BUDGET}", file=sys.stderr)
    except deepseek.Refused as err:
        print(f"::error::DeepSeek: {err}. The candidates are left for a person.", file=sys.stderr)
    left = [(c, kept) for c, ms in matched if (kept := [m for m in ms if (common.rid(m[2]), S.identity(c["url"])) not in settled])]
    lines = []
    if linked:
        lines += ["", "---", "", f"## Linked automatically: {len(linked)}", "", *linked]
    if refused:
        lines += ["", "---", "", f"## Found not to respond to the record: {len(refused)}", "", *refused]
    return left, lines
