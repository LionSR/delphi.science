"""Unexpected finds, from anywhere: news that no listed source carries, and new papers that bear on an open problem
filed in another field.

Rules cast the net and cut it down, DeepSeek picks, and a second question tries to refute each pick. News is grouped by
event, and an event that only one outlet reports says so. For a week after, the radar looks for what people say about it.
The report is for a person; nothing is written to a record.
Each item is asked about once (delphi.batch.memory)."""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
import urllib.parse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import delphi.db.store as store
import delphi.index.deepseek as deepseek
import delphi.sources as S
import delphi.sources.base as SB
from delphi.batch import memory
from delphi.core.constants import DATA
from delphi.core.identity import authors_overlap
from delphi.index.deepseek import Item, quoted
from delphi.responses.community import BOT, BSKY
from delphi.responses.feeds import fetch_feed, posts
from delphi.responses.x_strategies import x_api_search

CONFIG: dict[str, Any] = json.loads((DATA / "radar.json").read_text(encoding="utf-8"))
MOST = 5  # finds of each kind in a report
PAIRS = 150  # pairs put to the model in a run
FOLLOWED = 7  # days in which reactions to an event are looked for
REACTIONS = 3  # reactions to an event in a report
POSTS = 20  # posts about an event taken from each source in a run
RELATIONS = ("settles", "progress", "tool")


@dataclass
class Radar:
    """One run: what was found, how much was read, and which sources failed."""

    news: list[dict[str, Any]] = field(default_factory=list)
    pairs: list[dict[str, Any]] = field(default_factory=list)
    earlier: list[dict[str, Any]] = field(default_factory=list)  # events of the last days with new reactions
    read: Counter[str] = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)


# ---- News --------------------------------------------------------------------------------------------------------------


def _news(where: str, url: str, title: str, date: str, text: str = "", official: bool = False) -> dict[str, Any]:
    return {"where": where, "url": url, "title": SB.clean(title)[:300], "date": date[:10], "text": SB.trim(SB.clean(text), 600), "official": official}


def read_feed(feed: dict[str, Any]) -> list[dict[str, Any]]:
    return [_news(feed["name"], p["link"], p["title"], p["date"], p["body"], bool(feed.get("official"))) for p in posts(fetch_feed(feed["url"]))]


def read_google_news(query: str, days: int) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({"q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
    out = []
    for p in posts(fetch_feed(f"https://news.google.com/rss/search?{params}")):
        title, _, outlet = SB.clean(p["title"]).rpartition(" - ")
        out.append(_news(outlet or "Google News", p["link"], title or outlet, p["date"]))
    return out


def read_hacker_news(query: str, start: dt.date) -> list[dict[str, Any]]:
    since = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
    params = urllib.parse.urlencode({"tags": "story", "query": query, "numericFilters": f"points>10,created_at_i>{since}", "hitsPerPage": 50})
    hits = SB.get_json(f"https://hn.algolia.com/api/v1/search_by_date?{params}", cache=False)["hits"]
    return [_news("Hacker News", h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}", h["title"], h["created_at"]) for h in hits]


def read_x(query: str, start: dt.date, most: int, token: str) -> list[dict[str, Any]]:
    """Posts by the X API, which charges for each one it returns. Their text goes to the model and is not kept."""
    # A day's search may not begin in the future or more than seven days ago.
    reply = x_api_search(query, dt.datetime.combine(start, dt.time(), dt.timezone.utc), most, token)
    users = {u["id"]: u for u in (reply.get("includes") or {}).get("users", [])}
    out = []
    for t in reply.get("data") or []:
        u = users.get(t.get("author_id"), {})
        who = f"X, @{u.get('username', '?')} ({SB.trim(SB.clean(u.get('description', '')), 100) or 'no profile text'})"
        out.append(_news(who, f"https://x.com/{u.get('username', 'i')}/status/{t['id']}", SB.trim(SB.clean(t.get("text")), 100), t.get("created_at") or "", t.get("text") or ""))
    return out


def gather(start: dt.date, radar: Radar, x_token: str = "") -> list[dict[str, Any]]:
    """Everything the sources carry since `start`, each link and each title once. A source that fails is noted."""
    days = max(1, (dt.date.today() - start).days)
    sources: list[tuple[str, Callable[[], list[dict[str, Any]]]]] = [
        *((f["name"], lambda f=f: read_feed(f)) for f in CONFIG["feeds"]),
        *((f"Google News: {q}", lambda q=q: read_google_news(q, days)) for q in CONFIG["news"]),
        *((f"Hacker News: {q}", lambda q=q: read_hacker_news(q, start)) for q in CONFIG["hacker_news"]),
    ]
    if x_token:
        each = max(10, CONFIG["x_posts"] // len(CONFIG["x"]))
        sources += [(f"X: {q[:40]}", lambda q=q: read_x(q, start, each, x_token)) for q in CONFIG["x"]]
    found: dict[str, dict[str, Any]] = {}
    titles: set[tuple[str, str]] = set()
    for name, read in sources:
        try:
            items = read()
        except Exception as err:  # noqa: BLE001 - one source must not stop the others
            radar.errors.append(f"{name} ({type(err).__name__}: {str(err)[:120]})")
            continue
        for item in items:
            title = (item["where"], item["title"].casefold())
            if item["url"].startswith("https://") and item["title"] and item["date"] >= start.isoformat() and title not in titles:
                titles.add(title)
                found.setdefault(S.identity(item["url"]), item)
        radar.read[name.split(":")[0]] += len(items)
    return list(found.values())


def unlinked(conn: Any, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The items that are neither a record nor linked to one."""
    by_id = {S.identity(i["url"]): i for i in items}
    known = {i for (i,) in conn.execute("SELECT id FROM open_index.entries WHERE id = ANY(%s)", [list(by_id)])}
    known |= {S.identity(u) for (u,) in conn.execute(
        """
        SELECT d->>'url' FROM open_index.records r, jsonb_array_elements(r.record->'discussion') d
        WHERE jsonb_typeof(r.record->'discussion') = 'array' AND d->>'url' = ANY(%s)
        """, [[i["url"] for i in items]])}
    return [i for key, i in by_id.items() if key not in known]


def check_news(item: Item, r: dict[str, Any]) -> dict[str, Any]:
    if type(r["importance"]) is not int or not 0 <= r["importance"] <= 3:
        raise ValueError("not an importance")
    if r["importance"] >= 2 and not any(quoted(r["quote"], item[k]) for k in ("title", "text")):
        raise ValueError("the quote is not in the item")
    return {"importance": r["importance"], "event": str(r.get("event") or "")[:160]}


def check_digest(item: Item, r: dict[str, Any]) -> list[dict[str, Any]]:
    keep, used = [], set()
    for k in r["keep"][:MOST]:
        indexes = [i for i in dict.fromkeys(k["reports"]) if i not in used]
        if not indexes or not all(type(i) is int and 0 <= i < len(item["reports"]) for i in indexes) or not deepseek.is_text(k["headline"], 300) \
                or not deepseek.is_text(k["search"], 80):
            raise ValueError("not reports of the list")
        used |= set(indexes)
        keep.append({"reports": indexes, "headline": k["headline"], "search": k["search"]})
    return keep


def _ask(kind: str, prompt: str, items: list[Item], check: deepseek.Check, size: int) -> list[tuple[Item, Any]]:
    """The answers about the items not asked about before (`_id` names an item)."""
    conn = store.conn()
    known = memory.settled(conn, kind)
    todo = [i for i in items if memory.subject(i["_id"], "") not in known]
    out: list[tuple[Item, Any]] = []

    def use(answers: list[tuple[Item, Any]], failed: list[Item]) -> None:
        out.extend(answers)
        store.retrying(lambda c: memory.remember(c, kind, [memory.subject(i["_id"], "") for i, _ in answers], [memory.subject(i["_id"], "") for i in failed]))

    tally = deepseek.ask_all(deepseek.prompt(prompt), todo, check, use, size=size)
    print(f"{kind}: {len(items)} candidates, {len(items) - len(todo)} known, {tally}", file=sys.stderr, flush=True)
    return out


def find_news(conn: Any, start: dt.date, radar: Radar, x_token: str = "") -> None:
    items = [{**{k: i[k] for k in ("where", "date", "title", "text")}, "_id": S.identity(i["url"]), "_item": i}
             for i in unlinked(conn, gather(start, radar, x_token))]
    picked = sorted((p for p in _ask("radar-news", "radar_news", items, check_news, 20) if p[1]["importance"] >= 2),
                    key=lambda p: (-p[1]["importance"], not p[0]["_item"]["official"]))[:60]
    if not picked:
        return
    reports = [{"i": n, "event": r["event"], "where": i["where"], "title": i["title"], "date": i["date"]} for n, (i, r) in enumerate(picked)]
    earlier = [e["headline"] for e in memory.notes(conn, "radar-event", FOLLOWED)]
    digest: list[dict[str, Any]] = []
    deepseek.ask_all(deepseek.prompt("radar_digest"), [{"reports": reports, "earlier": earlier}], check_digest, lambda answers, _: digest.extend(k for _, keep in answers for k in keep))
    for k in digest:
        sources = [picked[i][0]["_item"] for i in k["reports"]]
        outlets = {s["where"] for s in sources}
        papers = any(S.identity(s["url"]).split("/")[0] in ("arxiv", "iacr", "doi") for s in sources)
        radar.news.append({"headline": k["headline"], "search": k["search"], "reactions": [], "sources": sources, "confirmed": papers or len(outlets) > 1 or any(s["official"] for s in sources)})


# ---- Reactions ---------------------------------------------------------------------------------------------------------


def read_bluesky(query: str, start: dt.date) -> list[dict[str, Any]]:
    """Posts about an event, the most liked and the newest, with what their authors say of themselves."""
    found: dict[str, dict[str, Any]] = {}
    for sort in ("top", "latest"):
        params = urllib.parse.urlencode({"q": query, "sort": sort, "since": f"{start}T00:00:00Z", "limit": 25})
        for p in SB.get_json(f"{BSKY}/app.bsky.feed.searchPosts?{params}", cache=False).get("posts", []):
            if not BOT.search(f"{p['author']['handle']} {p['author'].get('displayName') or ''}"):
                found.setdefault(p["uri"], p)
    dids = sorted({p["author"]["did"] for p in found.values()})
    bios: dict[str, str] = {}
    for i in range(0, len(dids), 25):
        params = urllib.parse.urlencode([("actors", d) for d in dids[i:i + 25]])
        bios |= {a["did"]: a.get("description") or "" for a in SB.get_json(f"{BSKY}/app.bsky.actor.getProfiles?{params}", cache=False).get("profiles", [])}
    return [_news(f"Bluesky, @{a['handle']} ({SB.trim(SB.clean(bios.get(a['did'])), 100) or 'no profile text'})",
                  f"https://bsky.app/profile/{a['handle']}/post/{uri.rsplit('/', 1)[-1]}", SB.trim(SB.clean(p["record"].get("text")), 100),
                  p["record"].get("createdAt") or "", p["record"].get("text") or "")
            for uri, p in found.items() for a in [p["author"]]]


def read_comments(query: str, start: dt.date) -> list[dict[str, Any]]:
    since = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
    params = urllib.parse.urlencode({"tags": "comment", "query": query, "numericFilters": f"created_at_i>{since}", "hitsPerPage": 20})
    hits = SB.get_json(f"https://hn.algolia.com/api/v1/search_by_date?{params}", cache=False)["hits"]
    return [_news(f"Hacker News, {h['author']}", f"https://news.ycombinator.com/item?id={h['objectID']}", f"On {h.get('story_title')}",
                  h["created_at"], h.get("comment_text") or "") for h in hits]


def check_reactions(item: Item, r: dict[str, Any]) -> list[dict[str, Any]]:
    keep = []
    for k in r["keep"][:REACTIONS]:
        if type(k["i"]) is not int or not 0 <= k["i"] < len(item["posts"]):
            raise ValueError("not a post of the list")
        post = item["posts"][k["i"]]
        if not any(quoted(k["quote"], post[f]) for f in ("title", "text")):
            raise ValueError("the quote is not in the post")
        keep.append({"i": k["i"], "quote": SB.trim(k["quote"], 280)})
    return keep


def find_reactions(conn: Any, start: dt.date, radar: Radar, x_token: str = "", follow: str = "") -> None:
    """What people say about today's news, about that of the last week, and about `follow`, an event named by hand.
    Each post is considered once for an event."""
    new = [{"headline": n["headline"], "search": n["search"], "urls": [s["url"] for s in n["sources"]]} for n in radar.news]
    if follow:
        new.append({"headline": follow, "search": follow, "urls": []})
    events = {e["headline"]: e for e in [*new, *memory.notes(conn, "radar-event", FOLLOWED)]}
    memory.remember(conn, "radar-event", [], noted=[(memory.subject(e["headline"], ""), e) for e in new])
    days = max(1, (dt.date.today() - start).days)
    paid = {n["headline"] for n in radar.news[:CONFIG["x_reactions"] // 10]} if x_token else set()  # X returns ten posts at least
    known = memory.settled(conn, "radar-reactions")
    items = []
    for headline, event in events.items():
        q = event["search"]
        sources: list[tuple[str, Callable[[], list[dict[str, Any]]]]] = [
            ("Bluesky", lambda: read_bluesky(q, start)), ("Hacker News comments", lambda: read_comments(q, start)), ("Google News", lambda: read_google_news(q, days))]
        if headline in paid:
            sources.append(("X", lambda: read_x(q, start, 10, x_token)))
        posts_: dict[str, dict[str, Any]] = {}
        for name, read in sources:
            try:
                found = read()
            except Exception as err:  # noqa: BLE001 - one source must not stop the others
                radar.errors.append(f"{name} on {q} ({type(err).__name__}: {str(err)[:120]})")
                continue
            radar.read[f"reactions on {name}"] += len(found)
            for p in found[:POSTS]:
                subject = memory.subject(S.identity(p["url"]), headline)
                if p["url"] not in event["urls"] and p["date"] >= start.isoformat() and subject not in known:
                    posts_.setdefault(subject, p)
        if posts_:
            chosen = list(posts_.items())
            items.append({"event": headline, "posts": [{"i": i, **{k: p[k] for k in ("where", "date", "title", "text")}} for i, (_, p) in enumerate(chosen)],
                          "_posts": chosen})

    today = {n["headline"]: n for n in radar.news}

    def use(answers: list[tuple[Item, Any]], _failed: list[Item]) -> None:
        for item, keep in answers:
            reactions = [{**item["_posts"][k["i"]][1], "quote": k["quote"]} for k in keep]
            if item["event"] in today:
                today[item["event"]]["reactions"] = reactions
            elif reactions:
                radar.earlier.append({"headline": item["event"], "reactions": reactions})
            store.retrying(lambda c, item=item: memory.remember(c, "radar-reactions", [s for s, _ in item["_posts"]]))

    tally = deepseek.ask_all(deepseek.prompt("radar_reactions"), items, check_reactions, use, size=1)
    print(f"radar-reactions: {len(events)} events, {tally}", file=sys.stderr, flush=True)


# ---- New papers and open problems ---------------------------------------------------------------------------------------


def rare_words(text: str) -> set[str]:
    found = re.findall(r"[a-z][a-z-]{3,}", re.sub(r"\\[a-z]+", " ", text.lower()))
    return {w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in found}


def match_pairs(papers: list[dict[str, Any]], problems: list[dict[str, Any]], most: int = PAIRS) -> list[tuple[float, dict[str, Any], dict[str, Any]]]:
    """The pairs that share at least three words that few texts use, the closest first, at most two problems a paper."""
    words = [[rare_words(f"{r['title']} {r['text']}") for r in side] for side in (papers, problems)]
    df = Counter(w for side in words for ws in side for w in ws)
    total = len(papers) + len(problems)
    idf = {w: math.log(total / n) for w, n in df.items() if 2 <= n <= max(3, total * 0.004)}
    holders: dict[str, list[int]] = defaultdict(list)
    for i, ws in enumerate(words[1]):
        for w in ws & idf.keys():
            holders[w].append(i)
    out = []
    for paper, ws in zip(papers, words[0]):
        score: Counter[int] = Counter()
        shared: Counter[int] = Counter()
        for w in ws & idf.keys():
            for i in holders[w]:
                score[i] += idf[w]  # type: ignore[assignment]
                shared[i] += 1
        close = [(s, i) for i, s in score.most_common(6) if shared[i] >= 3 and not authors_overlap(paper["authors"], problems[i]["authors"])]
        out += [(s, paper, problems[i]) for s, i in close[:2]]
    return sorted(out, key=lambda p: -p[0])[:most]


def read_side(conn: Any, where: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"""
        SELECT id, title, coalesce(authors, ''), coalesce(subject, ''),
               left(coalesce(nullif(record->'problem'->>'statement', ''), record->>'summary', ''), 1200)
        FROM open_index.records WHERE NOT gone AND NOT withdrawn AND {where} ORDER BY id
        """, list(params))
    return [{"id": i, "title": t, "authors": a, "subject": s, "text": x} for i, t, a, s, x in rows]


def check_pair(item: Item, r: dict[str, Any]) -> dict[str, Any]:
    if r["relation"] == "none":
        return {"relation": "none"}
    if r["relation"] not in RELATIONS or not deepseek.is_text(r["why"], 400):
        raise ValueError("not a relation")
    for side in ("paper", "problem"):
        if not quoted(r[f"{side}_quote"], f"{item[side]['title']} {item[side]['text']}", 12):
            raise ValueError("a quote is not in the text")
    return {"relation": r["relation"], "why": r["why"]}


def check_doubt(_item: Item, r: dict[str, Any]) -> dict[str, Any]:
    if type(r["holds"]) is not bool:
        raise ValueError("not a verdict")
    return {"holds": r["holds"], "objection": str(r.get("objection") or "")[:300]}


def find_pairs(conn: Any, start: dt.date, radar: Radar) -> None:
    papers = read_side(conn, "source IN ('arxiv', 'iacr', 'hexagon', 'openai-math', 'cogentic') AND NOT record ? 'problem' AND published >= %s", [start])
    problems = read_side(conn, "record->'problem'->>'status' = 'open'")
    radar.read["new papers"], radar.read["open problems"] = len(papers), len(problems)
    linked = {(a, b) for a, b in conn.execute("SELECT citing_id, cited_id FROM open_index.citations WHERE citing_id = ANY(%s)", [[p["id"] for p in papers]])}

    def side(r: dict[str, Any]) -> dict[str, str]:
        return {k: r[k] for k in ("subject", "title", "text")}

    items = [{"paper": side(p), "problem": side(q), "_id": f"{p['id']} {q['id']}", "_pair": (p, q)}
             for _, p, q in match_pairs(papers, problems) if (p["id"], q["id"]) not in linked]
    claims = [{**item, "relation": r["relation"], "why": r["why"]} for item, r in _ask("radar-pairs", "radar_pairs", items, check_pair, 6) if r["relation"] != "none"]
    held: list[dict[str, Any]] = []
    deepseek.ask_all(deepseek.prompt("radar_doubt"), claims, check_doubt, lambda answers, _: held.extend(
        {"paper": i["_pair"][0], "problem": i["_pair"][1], "relation": i["relation"], "why": i["why"], "objection": r["objection"]} for i, r in answers if r["holds"]), size=4)
    # What settles a problem first; then what comes from another field, which is the least likely to be noticed.
    held.sort(key=lambda h: (RELATIONS.index(h["relation"]), h["paper"]["subject"].split(".")[0] == h["problem"]["subject"].split(".")[0]))
    radar.pairs = held[:MOST]


# ---- The run -----------------------------------------------------------------------------------------------------------


def run(days: int, *, x_token: str = "", follow: str = "") -> Radar:
    radar = Radar()
    start = dt.date.today() - dt.timedelta(days=days)
    conn = store.conn()
    for name, find in (("news", lambda: find_news(conn, start, radar, x_token)),
                       ("reactions", lambda: find_reactions(store.conn(), start, radar, x_token, follow)),
                       ("pairs", lambda: find_pairs(store.conn(), start, radar))):
        try:
            find()
        except deepseek.Refused:
            raise
        except Exception as err:  # noqa: BLE001 - the other parts are still worth reading
            radar.errors.append(f"{name} ({type(err).__name__}: {str(err)[:200]})")
            print(f"{name}: {err!r}", file=sys.stderr)
    return radar


def report(radar: Radar) -> str:
    def text(s: Any) -> str:
        return " ".join(str(s).replace("<", "&lt;").replace("|", "\\|").replace("[", "(").replace("]", ")").split())

    def link(r: dict[str, Any]) -> str:
        return f"[{text(r['title'])}](https://delphi.science/r/{r['id']})"

    def said(r: dict[str, Any]) -> str:
        who = text(r["where"].split(" (")[0])
        quote = "" if r["where"].startswith("X, ") else f": “{text(r['quote'])}”"  # the text of X is not passed on
        return f"{who}, {r['date']}{quote} <{r['url']}>"

    lines = [f"# Radar, {dt.date.today()}", "", "Found by rules and DeepSeek and checked by no person. Read the sources before passing anything on.", "", "## News", ""]
    for n in radar.news:
        lines.append(f"- **{text(n['headline'])}**" + ("" if n["confirmed"] else " (one source only, not confirmed)"))
        lines += [f"  - {text(s['where'].split(' (')[0])}, {s['date']}: <{s['url']}>" for s in n["sources"][:4]]
        lines += [f"  - Reaction: {said(r)}" for r in n["reactions"]]
    lines += [] if radar.news else ["Nothing worth your time today."]
    if radar.earlier:
        lines += ["", "## New reactions to earlier news", ""]
        for e in radar.earlier:
            lines += [f"- **{text(e['headline'])}**", *(f"  - {said(r)}" for r in e["reactions"])]
    lines += ["", "## New papers that meet an open problem", ""]
    for p in radar.pairs:
        lines += [f"- **{p['relation']}**: {link(p['paper'])} ({text(p['paper']['subject'])}) and {link(p['problem'])} ({text(p['problem']['subject'])})",
                  f"  - {text(p['why'])}", f"  - Against it: {text(p['objection'])}"]
    lines += [] if radar.pairs else ["None that held up today."]
    lines += ["", "Read: " + ", ".join(f"{k} {n}" for k, n in radar.read.items()) + f". DeepSeek: {deepseek.GENERATION_BUDGET}."]
    lines += [f"Not read: {text('; '.join(radar.errors))}."] if radar.errors else []
    return "\n".join(lines) + "\n"
