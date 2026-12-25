"""Linked-response (`discuss`) management, stance proposals, and editorial reception summaries."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import sys
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg

import delphi.db.store as store
import delphi.sources as S
import delphi.sources.base as SB
import delphi.sources.discussion as SD
from delphi.sources.discussion import YOUTUBE_HOSTS, discussion_link as _DEFAULT_DISCUSSION_LINK, infer_response_type
from delphi.sources.media_whitelist import check_media_link, extract_youtube_channel
from delphi.index.common import (
    BATCH,
    DISPUTING,
    RECEPTION_CHARS,
    STANCE_FILE,
    STANCES,
    UPVOTING,
    _drop_empty,
    load,
    pick,
    read_entry,
    rid,
    save,
    saved,
)
from delphi.index.deepseek import LABELER_ERRORS, MODEL, ask_all, canned_replies, is_text, prompt, validate_labeler

KEPT = ("added", "stance", "type", "duration", "views", "likes", "series")  # a link's fields set by a person or metadata enrichment, kept when the link is read again
DESCRIBED = ("title", "author", "date", "type", "site")  # a web link's description; discuss --title/--author/--date/--type give or correct it
DISCUSSED = "entry ? 'discussion' AND jsonb_typeof(entry->'discussion') = 'array' AND jsonb_array_length(entry->'discussion') > 0"
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")  # a GitHub login


def upvoting(links: list[dict[str, Any]]) -> int:
    """How many responses count as upvotes, unlabelled ones included if stances.json says so."""
    return sum(1 for d in links if (d["stance"] in UPVOTING if "stance" in d else STANCE_FILE["unlabelled_upvotes"]))


def disputed(links: list[dict[str, Any]]) -> bool:
    return any(d.get("stance") in DISPUTING for d in links)


def unlabelled(e: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in e.get("discussion") or [] if "stance" not in d]


def with_stance(link: dict[str, Any], stance: str | None) -> dict[str, Any]:
    """The link with that stance; "none" clears it, None leaves it unchanged."""
    if not stance:
        return link
    out = {k: v for k, v in link.items() if k != "stance"}
    return out if stance == "none" else {**out, "stance": stance}


def reread(old: dict[str, Any], fresh: dict[str, Any]) -> dict[str, Any]:
    """Merges a fresh read of a link into the stored link. A web page keeps the title, author and date it was
    attached with, because a person may have given or corrected them (a PDF has none; a blog's window title may
    name the blog instead of the guest who wrote the post). An X post keeps only what the post shows now."""
    kept = pick(old, DESCRIBED) if fresh.get("kind") == "web" else {}
    return {**fresh, **kept, **pick(old, KEPT)}


Read = dict[str, Any] | Exception  # what a link shows now, or why it could not be read


def read_link(url: str) -> Read:
    try:
        return S.discussion_link(url)
    except (S.NotFound, ValueError, S.SourceError) as err:
        return err


def read_site(urls: list[str]) -> list[tuple[str, Read]]:
    """One site's links in turn. After two in a row get no answer, which takes a minute each, the rest are not tried."""
    out: list[tuple[str, Read]] = []
    for url in urls:
        down = len(out) >= 2 and all(isinstance(r, S.Unreachable) for _, r in out[-2:])
        out.append((url, S.Unreachable("not tried, the site is not answering") if down else read_link(url)))
    return out


def read_links(urls: list[str]) -> dict[str, Read]:
    """Each distinct link read once. Sites are read side by side, the links of one site one after another."""
    sites: dict[str, list[str]] = defaultdict(list)
    for url in dict.fromkeys(urls):
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        # Every Stack Exchange site is read through one API, and x.com and twitter.com through another.
        sites["stackexchange" if host in S.STACKEXCHANGE else "x" if host in S.X_HOSTS else host].append(url)
    with ThreadPoolExecutor(8) as pool:
        return dict(pair for site in pool.map(read_site, sorted(sites.values(), key=len, reverse=True)) for pair in site)


def recheck(links: list[dict[str, Any]], read: dict[str, Read] | None = None) -> list[dict[str, Any]]:
    """Each link as it reads now. A deleted link is dropped; an unreachable one, or one not in `read`, is kept unchanged."""
    out = []
    for d in links:
        now = read_link(d["url"]) if read is None else read.get(d["url"], d)
        if isinstance(now, SB.NotFound):
            print(f"dropped  {d['url']}")
        elif isinstance(now, Exception):
            print(f"kept     {d['url']}: {now}", file=sys.stderr)
            out.append(d)
        else:
            out.append(d if now is d else reread(d, now))
    return out


def stance_item(record: dict[str, Any], link: dict[str, Any]) -> dict[str, Any]:
    """The question about one link: the record (title, summary, is_problem) and what the link says."""
    return {"record": record, **{k: str(link.get(k) or "")[:500] for k in ("author", "site", "title", "text")}}


def check_stance(item: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """{stance, reason}; stance None if the response does not show one. Only a problem can be solved."""
    stance = r["stance"]
    if stance is not None and stance not in STANCES:
        raise ValueError("not a stance")
    if stance == "solves" and not item["record"]["is_problem"]:
        stance = None
    return {"stance": stance, "reason": str(r.get("reason") or "")[:200]}


def propose_stances(records: list[str], labeler: str) -> int:
    """Prints a proposed `discuss --stance` command for each unlabelled link; writes nothing.
    canned:<file.json> reads {url: {stance, reason}}."""
    canned = canned_replies(labeler)
    todo = [e for _, e in load(DISCUSSED) if (not records or rid(e) in records) and unlabelled(e)]
    proposed: dict[tuple[str, str], dict[str, Any]] = {}
    failed = False
    if canned is not None:
        proposed = {(rid(e), d["url"]): canned.get(d["url"]) or {} for e in todo for d in unlabelled(e)}
    else:
        items = [{**stance_item({"title": e["title"], "summary": e.get("summary", ""), "is_problem": "problem" in e}, d), "_link": (rid(e), d["url"])}
                 for e in todo for d in unlabelled(e)]
        tally = ask_all(prompt("stance"), items, check_stance, lambda answers, _: proposed.update((i["_link"], r) for i, r in answers), size=BATCH)
        print(f"stances: {tally}", file=sys.stderr)
        failed = bool(tally.failed or tally.unreached)
    n = 0
    for e in todo:
        print(f"\n# {rid(e)}: {e['title'][:90]}")
        for d in unlabelled(e):
            p = proposed.get((rid(e), d["url"])) or {}
            if p.get("stance") in STANCES:
                n += 1
                print(f"python3 indexer/index.py discuss {shlex.quote(rid(e))} {shlex.quote(d['url'])} --stance {p['stance']}"
                      f"   # {str(p.get('reason', ''))[:120]}")
            else:
                print(f"# no proposal, open it: {d['url']}")
    print(f"\n{n} stances proposed for {sum(len(unlabelled(e)) for e in todo)} unlabelled links on {len(todo)} records; nothing written."
          " Run the commands you agree with.")
    return 2 if failed else 0


def recheck_all(records: list[str], dry_run: bool) -> int:
    """Rereads every record's links (or the named records'), so a deleted post is removed within a day."""
    def discussed() -> list[tuple[store.Ref, dict[str, Any]]]:
        return [(p, e) for p, e in load(DISCUSSED) if not records or rid(e) in records]

    read = read_links([d["url"] for _, e in discussed() for d in e["discussion"]])
    try:
        todo = discussed()  # again: other jobs change entries meanwhile
    except psycopg.OperationalError:  # the pooler can close a connection left idle while the links are read
        store.reset()
        todo = discussed()
    n = dropped = unfit = 0
    for ref, e in todo:
        links = recheck(e["discussion"], read)
        n += len(e["discussion"])
        dropped += len(e["discussion"]) - len(links)
        if links != e["discussion"] and not dry_run:
            try:
                saved(ref, {**e, "discussion": links})
            except ValueError as err:  # the stored entry does not fit the schema: go on with the rest, then fail
                unfit += 1
                print(f"::error::not saved: {err}")
    print(f"rechecked {n} links on {len(todo)} records: {dropped} dropped")
    return 1 if unfit else 0


def discuss(
    record: str,
    urls: list[str],
    drop: bool,
    dry_run: bool,
    stance: str | None = None,
    described: dict[str, str] | None = None,
    allow_unlisted: bool = False,
) -> int:
    """Attaches links about a record, or removes them with drop. With a stance, new links get it, and links
    already attached get it without being read again. `described` (--title, --author, --date) supplies what a
    page does not say about itself, as with a PDF; a web page with no title is not attached.

    Gated media platforms (YouTube, podcasts, video hosts) and talk/workshop venues are checked against
    `indexer/media_whitelist.json` unless `allow_unlisted=True`."""
    described = _drop_empty(described or {})
    if not urls:
        print("name the links to attach, or use --recheck")
        return 2
    if not (found := read_entry(record)):
        return 2
    ref, e = found
    links = e.get("discussion", [])
    if drop:
        gone = {S.identity(u) for u in urls}
        links = [x for x in links if S.identity(x["url"]) not in gone]
        print(f"{len(e.get('discussion', [])) - len(links)} dropped")
    else:
        for url in urls:
            old = next((x for x in links if S.identity(x["url"]) == S.identity(url)), None)
            if old and (stance or described):
                changed = with_stance({**old, **described}, stance)
                links = [changed if x is old else x for x in links]
                print(f"= {stance or 'described':<10} {old['url']}")
                continue
            meta: dict[str, str] = {}
            try:
                if S.discussion_link is not _DEFAULT_DISCUSSION_LINK:
                    d = S.discussion_link(url)
                else:
                    d, meta = S.discussion_link_with_meta(url)
            except SB.SourceError as err:
                if described.get("title") and described.get("author"):
                    host = (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")
                    d = {"kind": "web", "url": url.strip(), "site": described.get("site") or host}
                else:
                    print(f"skipped {url}: {err}", file=sys.stderr)
                    continue
            except (ValueError, SB.NotFound) as err:
                print(f"skipped {url}: {err}", file=sys.stderr)
                continue
            if d.get("kind") == "web" and not (described.get("title") or d.get("title")):
                print(f"skipped {url}: the page gives no title (a PDF?); give --title and --author", file=sys.stderr)
                continue
            candidate_link = {**d, **described}
            same = next((x for x in links if S.identity(x["url"]) == S.identity(d["url"])), None)
            if not allow_unlisted and not old and not same:
                verdict = check_media_link(
                    candidate_link["url"],
                    link=candidate_link,
                    channel_id=meta.get("channel_id", ""),
                    channel_handle=meta.get("channel_handle", ""),
                    response_type=described.get("type") or infer_response_type(candidate_link),
                    strict_youtube_identity=True,
                )
                if not verdict.allowed:
                    print(f"skipped {url}: {verdict.reason}", file=sys.stderr)
                    continue
            new = {**candidate_link, "added": SB.today(), **pick(old or same or {}, KEPT)}
            links = [x for x in links if x is not same and x is not old] + [with_stance(new, stance)]
            print(f"+ {d.get('author') or d.get('site')}: {(d.get('text') or d.get('title') or d['url'])[:90]}")
    e["discussion"] = sorted(links, key=lambda d: d.get("date", ""))
    if not dry_run:
        save(ref, e)
    return 0


def _resolve_youtube_oembed(url: str) -> tuple[str, tuple[str, str, str]]:
    """Returns `(url, (channel_id, channel_handle, channel_name))` from YouTube's public oEmbed API."""
    try:
        q = urllib.parse.urlencode({"url": url, "format": "json"})
        data = S.get_json(f"https://www.youtube.com/oembed?{q}", cache=False)
        cid, handle = extract_youtube_channel("", data if isinstance(data, dict) else None)
        return url, (cid, handle, S.clean((data or {}).get("author_name")))
    except (S.NotFound, S.SourceError, ValueError):
        return url, ("", "", "")


def audit_media_whitelist(records: list[str] | None = None, *, resolve_youtube: bool = True) -> int:
    """Checks stored discussion links against `indexer/media_whitelist.json` and reports unlisted media/talk sources."""
    selected = [(p, e) for p, e in load(DISCUSSED) if not records or rid(e) in records]
    yt_meta: dict[str, tuple[str, str, str]] = {}
    if resolve_youtube:
        yt_urls = sorted({
            d["url"]
            for _, e in selected
            for d in (e.get("discussion") or [])
            if d.get("url") and (urllib.parse.urlsplit(d["url"]).hostname or "").lower() in YOUTUBE_HOSTS
        })
        if yt_urls:
            with ThreadPoolExecutor(8) as pool:
                yt_meta = dict(pool.map(_resolve_youtube_oembed, yt_urls))

    gated = unlisted = 0
    for _, e in selected:
        rec_id = rid(e)
        for d in e.get("discussion") or []:
            url = d.get("url") or ""
            if not url:
                continue
            cid, handle, cname = yt_meta.get(url, ("", "", ""))
            check_d = {**d, "author": cname or d.get("author", "")} if cname else d
            verdict = check_media_link(
                url,
                link=check_d,
                channel_id=cid,
                channel_handle=handle,
                response_type=infer_response_type(d),
                strict_youtube_identity=bool(cid or handle),
            )
            if not verdict.gated:
                continue
            gated += 1
            if not verdict.allowed:
                unlisted += 1
                who = cname or d.get("author") or d.get("site") or "?"
                print(f"unlisted  {rec_id}  {who}  {url}  ({verdict.reason})")
    print(f"audited {gated} gated media/talk links across {len(selected)} records: {unlisted} unlisted")
    return 0


def basis(links: list[dict[str, Any]]) -> str:
    """A short hash of the links and their stances."""
    pairs = sorted([d["url"], d.get("stance") or ""] for d in links)
    return hashlib.sha1(json.dumps(pairs).encode()).hexdigest()[:12]


def reception_state(e: dict[str, Any]) -> str | None:
    """published (human-reviewed or auto AI summary), draft (unreviewed), stale (links changed since), or None."""
    r = e.get("reception")
    if not r:
        return None
    if r.get("basis") != basis(e.get("discussion") or []):
        return "stale"
    return "published" if r.get("text") and (r.get("reviewed_by") or r.get("auto")) else "draft"


def published_reception(e: dict[str, Any]) -> dict[str, Any] | None:
    if reception_state(e) != "published":
        return None
    r = e["reception"]
    if r.get("reviewed_by"):
        return pick(r, ("text", "written", "links", "reviewed_by"))
    return pick(r, ("text", "written", "links", "drafted_by"))


def check_reception(item: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """{text, links}: a short text resting on links that the record really has."""
    known = {d["url"] for d in item["responses"]}
    if not is_text(r["text"], RECEPTION_CHARS) or not r["links"] or not set(r["links"]) <= known:
        raise ValueError("no text of the right length, or a link that is not the record's")
    return {"text": SB.clean(r["text"]), "links": list(dict.fromkeys(r["links"]))}


def draft_reception(e: dict[str, Any], labeler: str) -> dict[str, Any]:
    """The model's draft from the labelled links. canned:<file.json> reads {record id: {text, links}}."""
    validate_labeler(labeler)
    labelled = [d for d in e.get("discussion") or [] if d.get("stance")]
    if not labelled:
        raise ValueError("no labelled links: label them first (discuss --stance, or --propose-stances)")
    canned = canned_replies(labeler)
    if canned is not None:
        reply = canned.get(rid(e)) or {}
    else:
        data = {
            "id": rid(e),
            "title": e["title"],
            "summary": e.get("summary", ""),
            "withdrawn": e.get("withdrawn_on") or bool(e.get("withdrawn")),
            "responses": [pick(d, ("url", "kind", "author", "site", "date", "stance", "title", "text")) for d in labelled],
        }
        replies: list[Any] = []
        ask_all(prompt("reception"), [data], check_reception, lambda answers, _: replies.extend(r for _, r in answers))
        reply = replies[0] if replies else {}
    if not isinstance(reply, dict):
        raise ValueError("the labeler did not reply with an object")
    text = SB.clean(str(reply.get("text", "")))
    if not text:
        raise ValueError("the labeler gave no text")
    urls = {d["url"] for d in labelled}
    return {
        "text": text[:RECEPTION_CHARS],
        "links": [u for u in reply.get("links", []) if u in urls] or sorted(urls),
        "drafted_by": "canned" if canned is not None else MODEL,
    }


def list_receptions() -> int:
    rows = [(rid(e), reception_state(e), e["reception"]) for _, e in load("entry ? 'reception'")]
    for i, state, r in rows:
        print(f"{state:<9} {i}  {r.get('text', '')[:80]}  {'@' + r['reviewed_by'] if r.get('reviewed_by') else ''}")
    print(f"{len(rows)} receptions: {sum(s == 'published' for _, s, _ in rows)} published")
    return 0


def reception(
    record: str | None,
    draft: bool,
    text: str | None,
    reviewed_by: str | None,
    links: list[str] | None,
    labeler: str,
    dry_run: bool,
) -> int:
    """Draft, write or review a record's reception; with no record, list every reception."""
    if not record:
        return list_receptions()
    if not (found := read_entry(record)):
        return 2
    ref, e = found
    attached = e.get("discussion") or []
    old = e.get("reception") or {}
    if reviewed_by and not LOGIN.match(reviewed_by):
        print(f"not a GitHub login: {reviewed_by}")
        return 2
    if draft and (reviewed_by or text):
        print("a draft is reviewed after it is read: run --draft first, then --reviewed-by (or --text) on its own")
        return 2
    if not (draft or text or reviewed_by):
        print(json.dumps(old, indent=2, ensure_ascii=False) if old else f"{record} has no reception")
        print(f"state: {reception_state(e)}")
        return 0
    if not attached:
        print(f"{record} has no links to rest a reception on (discuss attaches them)")
        return 2
    try:
        if draft:
            new = draft_reception(e, labeler)
        elif text is not None:
            new = {"text": SB.clean(text), "links": old.get("links") or [d["url"] for d in attached]}
        else:
            new = pick(old, ("text", "links", "drafted_by"))
            if not new.get("text"):
                raise ValueError("nothing to review: draft it (--draft) or write it (--text) first")
    except (ValueError, *LABELER_ERRORS) as err:
        print(f"no reception written: {err}")
        return 2
    urls = {d["url"] for d in attached}
    if links:
        stored = {S.identity(u): u for u in urls}
        new["links"] = [stored.get(S.identity(u), u) for u in links]
    if missing := [u for u in new["links"] if u not in urls]:
        print(f"not among {record}'s links: {', '.join(missing)}")
        return 2
    if len(new["text"]) > RECEPTION_CHARS:
        print(f"the text has {len(new['text'])} characters; keep it to one or two sentences, under {RECEPTION_CHARS}")
        return 2
    e["reception"] = _drop_empty({**new, "written": SB.today(), "reviewed_by": None if draft else reviewed_by, "basis": basis(attached)})
    print(json.dumps(e["reception"], indent=2, ensure_ascii=False))
    print(f"state: {reception_state(e)}" + ("" if reviewed_by else f"; a person publishes it with: python3 indexer/index.py reception {record} --reviewed-by <login>"))
    if not dry_run:
        save(ref, e)
    return 0
