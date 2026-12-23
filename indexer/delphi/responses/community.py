"""Community, social, and code discovery strategies: Stack Exchange Q&A, Bluesky, and independent GitHub formalizations."""

from __future__ import annotations

import datetime as dt
import re
import time
import urllib.parse
from typing import Any

import delphi.db.store as store
import delphi.index as I
import delphi.sources.discussion as SD
import delphi.sources.base as SB

from .base import (
    MENTIONS,
    Candidate,
    DiscoveryStrategy,
    SearchContext,
    candidate,
    in_window,
    linked_ids,
    live,
    named,
)

SE_SITES = (
    "mathoverflow.net",
    "cstheory.stackexchange.com",
    "physics.stackexchange.com",
    "crypto.stackexchange.com",
    "quantumcomputing.stackexchange.com",
)
BSKY = "https://api.bsky.app/xrpc"
BSKY_SEARCHES: tuple[dict[str, str], ...] = (
    {"url": "https://github.com/openai/math"},
    {"domain": "mathcommunity.github.io"},
    {"url": "https://www.anthropic.com/research"},
    {"domain": "hexagonmath.org"},
    {"domain": "palomar-registry.org"},
    {"url": "https://github.com/google-deepmind/formal-papers"},
    {"url": "https://github.com/google-deepmind/superhuman"},
    {"url": "https://serfatysylvia.github.io/AI-proofs-commentary"},
    {"q": "math.mit.edu/~drew"},
    {"q": "cogentic_research_papers"},
)
BSKY_RECENT_SOURCES = ("openai-math", "yang-mills-group", "anthropic-science", "cogentic", "lean", "web")
BOT = re.compile(r"bot\b|arxiv", re.I)  # accounts that post every new paper
GH_SEARCH_QUERIES = (
    '"openai/math"',
    '"hexagonmath.org"',
    '"anthropics/formal-math"',
    '"google-deepmind/formal-papers"',
    '"google-deepmind/superhuman"',
    '"cogentic_research_papers"',
    '"palomar-registry.org"',
)
GH_LAB_ORGS = ("openai/", "anthropics/", "google-research/", "google-deepmind/")


def post_links(p: dict[str, Any]) -> list[str]:
    """The URLs a Bluesky post links: in its text and its link card."""
    record = p.get("record") or {}
    facets = [f.get("uri", "") for facet in record.get("facets") or [] for f in facet.get("features") or []]
    return [u for u in [*facets, ((record.get("embed") or {}).get("external") or {}).get("uri", "")] if u]


def bluesky_record_targets(end: dt.date, *, live_fn=live) -> list[tuple[dict[str, str], str]]:
    """Records to check on Bluesky by URL: undiscussed high-cited records first, then recent lab and discussed records."""
    cutoff = (end - dt.timedelta(days=30)).isoformat()
    targets: dict[str, str] = {}
    try:
        rows = store.conn().execute(
            "SELECT id, url FROM open_index.records WHERE discussed = 0 AND citations_count > 0 AND url IS NOT NULL "
            "ORDER BY citations_count DESC LIMIT 40"
        ).fetchall()
        for rid, url in rows:
            if url:
                targets.setdefault(url, rid)
        rows = store.conn().execute(
            "SELECT id, url FROM open_index.records WHERE citations_count > 0 AND url IS NOT NULL "
            "ORDER BY citations_count DESC LIMIT 40"
        ).fetchall()
        for rid, url in rows:
            if url:
                targets.setdefault(url, rid)
    except (Exception, SystemExit):
        pass
    recent = sorted(
        live_fn("source = ANY(%s) AND entry->>'published' >= %s", [list(BSKY_RECENT_SOURCES), cutoff]),
        key=lambda e: e.get("published") or "",
        reverse=True,
    )
    for e in recent[:50]:
        if e.get("url"):
            targets.setdefault(e["url"], I.rid(e))
    for e in live_fn(I.DISCUSSED, []):
        if e.get("url"):
            targets.setdefault(e["url"], I.rid(e))
    return [({"url": url}, rid) for url, rid in targets.items()]


class StackExchangeStrategy(DiscoveryStrategy):
    """Questions and answers on a Stack Exchange site (MathOverflow, CSTheory, Physics, Crypto, Quantum Computing)."""

    category = "qa"

    def __init__(self, host: str):
        self.host = host
        self.name = host

    def find(self, ctx: SearchContext) -> list[Candidate]:
        window = {
            "fromdate": int(dt.datetime.combine(ctx.start, dt.time()).timestamp()),
            "todate": int(dt.datetime.combine(ctx.end, dt.time.max).timestamp()),
        }
        out: list[Candidate] = []
        for kind in ("questions", "answers"):
            for page in range(1, 11):
                q = urllib.parse.urlencode({"site": SD.STACKEXCHANGE[self.host], **window, "pagesize": 100, "page": page, "filter": "withbody"})
                data = SB.get_json(f"https://api.stackexchange.com/2.3/{kind}?{q}", cache=False)
                time.sleep(data.get("backoff", 0))  # the API refuses the next request until then
                for item in data.get("items", []):
                    full = f"{item.get('title', '')} {item.get('body', '')}"
                    if (ids := named(item.get("body"))) or MENTIONS.search(full):
                        link = SD.stackexchange_item(item)
                        url = item["link"] if kind == "questions" else f"https://{self.host}/a/{item['answer_id']}"
                        out.append(
                            candidate(
                                url,
                                link["title"] or f"An answer on {self.host}",
                                [link["author"]],
                                link["date"],
                                link["text"],
                                self.host,
                                records=ids,
                                full=full,
                            )
                        )
                if not data.get("has_more") or data.get("quota_remaining") == 0:
                    break
        return out


class BlueskyStrategy(DiscoveryStrategy):
    """Bluesky posts linking lab hubs, verification indices, or undiscussed/recent/top-cited records."""

    name = "Bluesky"
    category = "social"

    def find(self, ctx: SearchContext) -> list[Candidate]:
        searches: list[tuple[dict[str, str], str | None]] = [(q, None) for q in BSKY_SEARCHES] + bluesky_record_targets(
            ctx.end, live_fn=ctx.live_fn
        )
        found: dict[str, tuple[dict[str, Any], list[str]]] = {}
        ok = 0
        last_err: Exception | None = None
        for search, rid in searches:
            params = {**({"q": "*"} if "q" not in search else {}), **search, "sort": "latest", "limit": 100}
            q = urllib.parse.urlencode(params)
            try:
                posts_list = SB.get_json(f"{BSKY}/app.bsky.feed.searchPosts?{q}", cache=False).get("posts", [])
                ok += 1
            except SB.SourceError as err:
                last_err = err
                continue
            for p in posts_list:
                a = p.get("author") or {}
                text = (p.get("record") or {}).get("text") or ""
                ids = [rid] if rid else linked_ids(post_links(p))
                if (
                    (ids or MENTIONS.search(text))
                    and in_window(p["record"].get("createdAt", ""), ctx.start, ctx.end)
                    and not BOT.search(f"{a.get('handle', '')} {a.get('displayName', '')}")
                ):
                    found.setdefault(p["uri"], (p, []))[1].extend(ids)
        if not ok and last_err:
            raise last_err
        dids = sorted({p["author"]["did"] for p, _ in found.values()})
        bios: dict[str, str] = {}
        for i in range(0, len(dids), 25):
            q = urllib.parse.urlencode([("actors", d) for d in dids[i:i + 25]])
            bios |= {x["did"]: x.get("description") or "" for x in SB.get_json(f"{BSKY}/app.bsky.actor.getProfiles?{q}", cache=False).get("profiles", [])}
        out: list[Candidate] = []
        for p, ids in found.values():
            a = p["author"]
            text = p["record"].get("text") or ""
            name = f"{a.get('displayName') or a['handle']} (@{a['handle']}; {SB.trim(bios.get(a['did']), 120) or 'no profile text'})"
            out.append(
                candidate(
                    f"https://bsky.app/profile/{a['handle']}/post/{p['uri'].rsplit('/', 1)[-1]}",
                    "",
                    [name],
                    p["record"]["createdAt"][:10],
                    SB.trim(text),
                    "Bluesky",
                    records=dict.fromkeys(ids),
                    full=text,
                )
            )
        return out


class GitHubFormalizationStrategy(DiscoveryStrategy):
    """Recently pushed independent GitHub repositories referencing lab proof repositories."""

    name = "GitHub formalizations"
    category = "code"

    def __init__(self, queries: tuple[str, ...] = GH_SEARCH_QUERIES):
        self.queries = queries

    def find(self, ctx: SearchContext) -> list[Candidate]:
        seen: set[str] = set()
        out: list[Candidate] = []
        window = f"pushed:{ctx.start.isoformat()}..{ctx.end.isoformat()}"
        for qterm in self.queries:
            q = urllib.parse.urlencode({"q": f"{qterm} {window}", "sort": "stars", "order": "desc", "per_page": 15})
            try:
                data = SB.get_json(f"https://api.github.com/search/repositories?{q}", cache=False)
            except (SB.NotFound, SB.SourceError):
                continue
            for repo in data.get("items") or []:
                fn = repo.get("full_name") or ""
                if not fn or fn in seen or fn.lower().startswith(GH_LAB_ORGS) or repo.get("fork"):
                    continue
                seen.add(fn)
                day = (repo.get("pushed_at") or repo.get("created_at") or "")[:10]
                if not in_window(day, ctx.start, ctx.end):
                    continue
                desc = SB.clean(repo.get("description") or "")
                branch = repo.get("default_branch") or "main"
                readme = ""
                try:
                    readme = SB.get_text(f"https://raw.githubusercontent.com/{fn}/{branch}/README.md", cache=False)[:6000]
                except (SB.NotFound, SB.SourceError):
                    pass
                full = f"{fn} {desc} {readme}"
                owner = (repo.get("owner") or {}).get("login") or fn.split("/")[0]
                md_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", readme)]
                out.append(
                    candidate(
                        repo.get("html_url") or f"https://github.com/{fn}",
                        f"{fn}: {desc}" if desc else fn,
                        [owner],
                        day,
                        SB.trim(desc or readme),
                        "GitHub",
                        records=dict.fromkeys([*named(readme), *linked_ids(md_urls)]),
                        full=full,
                    )
                )
        return out
