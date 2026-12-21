"""X (Twitter) response discovery strategies: X API v2 recent search, xAI x_search queries, and xAI approved-handle sweep."""

from __future__ import annotations

import abc
import datetime as dt
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import delphi.sources as S

SEARCH = "https://api.x.com/2/tweets/search/recent"
XAI_RESPONSES = "https://api.x.ai/v1/responses"
DEFAULT_XAI_MODEL = "grok-4-1-fast-non-reasoning"
NOT_RETWEETS = " -is:retweet"
RESEARCHER = re.compile(
    r"\b(prof(essor)?\.?|mathematician|physicist|computer scientist|theorist|ph\.?d|postdoc|lecturer|faculty|"
    r"researcher|research scientist|universit(y|é|ät|at)|institut[e]?|college|\.edu)\b",
    re.I,
)
SKIP_HANDLES = {"grok"}
STATUS_URL = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[^/\s\"'<>)]+/status/(\d+)")
HANDLE_FROM_URL = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/\d+")
HREF_URL = re.compile(r'href=["\'](https?://[^"\']+)["\']')
XAI_RATE_LIMIT = re.compile(r"error 429|rate limit|unable to fetch", re.I)
DEFAULT_XAI_DELAY = 2.5


def norm(url: str) -> str:
    """host/path, lower-case, without www., a trailing slash, or GitHub's tree|blob/<branch>."""
    p = urllib.parse.urlsplit(url.strip())
    path = re.sub(r"^/([^/]+/[^/]+)/(?:tree|blob)/[^/]+", r"/\1", p.path) if p.hostname == "github.com" else p.path
    path = re.sub(r"(?<=\d)v\d+$", "", path.rstrip("/"))
    return f"{(p.hostname or '').removeprefix('www.')}{path}".lower()


class Records:
    """Maps a post's links to indexed records by OpenAI Math folder or URL prefix."""

    FOLDER = re.compile(r"github\.com/openai/math/(?:tree|blob)/[^/]+/preprints/([^/?#]+)|oai-math-revised/papers/([^/?#]+)", re.I)

    def __init__(self, entries: Iterable[dict[str, Any]]):
        self.by_id: dict[str, dict[str, Any]] = {}
        self.by_folder: dict[str, str] = {}
        self.prefixes: list[tuple[str, str]] = []
        for e in entries:
            rid = f"{e['source']}/{e['key']}"
            self.by_id[rid] = e
            if e["source"] == "openai-math":
                self.by_folder[e["url"].rstrip("/").rsplit("/", 1)[-1].lower()] = rid
            elif "/" in norm(e.get("url") or ""):
                self.prefixes.append((norm(e["url"]), rid))
        self.prefixes.sort(key=lambda p: -len(p[0]))

    def linked(self, url: str) -> str | None:
        if m := self.FOLDER.search(url):
            return self.by_folder.get((m[1] or m[2]).lower())
        u = norm(url)
        return next((rid for p, rid in self.prefixes if u == p or u.startswith(p + "/")), None)


def x_api_search(query: str, start: dt.datetime, max_results: int, token: str) -> dict[str, Any]:
    params = {
        "query": query + NOT_RETWEETS,
        "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_results": max(10, min(100, max_results)),
        "tweet.fields": "created_at,author_id,entities,referenced_tweets",
        "expansions": "author_id",
        "user.fields": "name,username,description,verified,public_metrics",
    }
    req = urllib.request.Request(
        f"{SEARCH}?{urllib.parse.urlencode(params)}",
        headers={"Authorization": f"Bearer {token}", "User-Agent": S.USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise S.SourceError(f"X API HTTP {e.code} for {query[:40]!r}") from None
    except urllib.error.URLError as e:
        raise S.SourceError(f"cannot reach the X API: {e.reason}") from None


def x_api_posts(reply: dict[str, Any], about: list[str], records: Records) -> list[dict[str, Any]]:
    """Extracts non-retweet posts from an X API v2 reply and maps them onto indexed records."""
    users = {u["id"]: u for u in (reply.get("includes") or {}).get("users", [])}
    out = []
    for t in reply.get("data") or []:
        if any(r.get("type") == "retweeted" for r in t.get("referenced_tweets") or []):
            continue
        u = users.get(t.get("author_id"), {})
        links = [x.get("unwound_url") or x.get("expanded_url") or "" for x in (t.get("entities") or {}).get("urls", [])]
        ids = list(dict.fromkeys([*about, *filter(None, map(records.linked, links))]))
        ids = [i for i in ids if i in records.by_id]
        if not ids or u.get("username", "").lower() in SKIP_HANDLES:
            continue
        out.append({
            "id": t["id"],
            "url": f"https://x.com/{u.get('username', 'i/web')}/status/{t['id']}",
            "text": t.get("text", ""),
            "date": (t.get("created_at") or "")[:10],
            "name": u.get("name", ""),
            "handle": u.get("username", ""),
            "bio": u.get("description", ""),
            "followers": (u.get("public_metrics") or {}).get("followers_count", 0),
            "researcher": bool(RESEARCHER.search(u.get("description", ""))),
            "records": ids,
        })
    return out


def xai_prompt(query: str, about: list[str], records: Records) -> str:
    """Builds the x_search prompt for one query."""
    if about:
        targets = "; ".join(f"{rid} ({records.by_id[rid].get('title', '')})" if rid in records.by_id else rid for rid in about)
        focus = f"specifically discussing, verifying, extending, or critiquing: {targets} (search terms: {query})"
    else:
        focus = f"linking any of these research pages or repositories: {query}"
    return (
        f"Search X for posts {focus}. "
        "Focus on identifiable mathematicians, scientists, professors, PhDs, Lean formalizers, research labs, or science journalists; "
        "skip retweets, generic AI news aggregators, and @grok. "
        "Output one line per post in the exact format: https://x.com/<handle>/status/<id> | <author's X profile bio>"
    )


def extract_xai_status_ids(reply: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """Extracts unique status ids from xAI output text and citations, plus best-effort bio hints per id."""
    ids: list[str] = []
    bios: dict[str, str] = {}
    for item in reply.get("output") or []:
        if item.get("type") != "message":
            continue
        for content in item.get("content") or []:
            if content.get("type") != "output_text":
                continue
            text = content.get("text") or ""
            for line in text.splitlines():
                if m := STATUS_URL.search(line):
                    sid = m[1]
                    ids.append(sid)
                    if "|" in line:
                        hint = line.split("|", 1)[1].strip()
                        if hint and sid not in bios:
                            bios[sid] = hint[:200]
            for m in STATUS_URL.finditer(text):
                ids.append(m[1])
            for ann in content.get("annotations") or []:
                if m := STATUS_URL.search(ann.get("url") or ""):
                    ids.append(m[1])
    return list(dict.fromkeys(ids)), bios


def xai_search(
    prompt: str,
    start: dt.date,
    end: dt.date,
    api_key: str,
    model: str = DEFAULT_XAI_MODEL,
    *,
    allowed_handles: list[str] | None = None,
) -> dict[str, Any]:
    """Queries xAI's Responses API with x_search over [start, end], retrying on HTTP 429 and silent HTTP-200 tool-429s."""
    tool: dict[str, Any] = {"type": "x_search", "from_date": start.isoformat(), "to_date": end.isoformat()}
    if allowed_handles:
        tool["allowed_x_handles"] = allowed_handles[:10]
    payload = {"model": model, "tools": [tool], "input": prompt}
    for attempt in range(1, 4):
        req = urllib.request.Request(
            XAI_RESPONSES,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": S.USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                reply = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(int(e.headers.get("Retry-After") or 6 * attempt))
                continue
            raise S.SourceError(f"xAI API HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise S.SourceError(f"cannot reach the xAI API: {getattr(e, 'reason', e)}") from None
        ids, _ = extract_xai_status_ids(reply)
        raw_text = "\n".join(
            c.get("text") or ""
            for item in reply.get("output") or []
            if item.get("type") == "message"
            for c in item.get("content") or []
            if c.get("type") == "output_text"
        )
        if not ids and XAI_RATE_LIMIT.search(raw_text):
            if attempt < 3:
                time.sleep(6 * attempt)
                continue
            raise S.SourceError("xAI x_search internal rate limit (429)")
        return reply
    raise S.SourceError("xAI API failed")


def approved_handles(entries: Iterable[dict[str, Any]]) -> list[str]:
    """Unique researcher handles already attached across indexed discussions, sorted case-insensitively."""
    seen: dict[str, str] = {}
    for e in entries:
        for d in e.get("discussion") or []:
            if m := HANDLE_FROM_URL.search(d.get("url", "")):
                h = m[1]
                if h.lower() not in SKIP_HANDLES and h.lower() != "i":
                    seen.setdefault(h.lower(), h)
    return [seen[k] for k in sorted(seen)]


def handle_batch_prompt(handles: list[str]) -> str:
    """Builds an x_search prompt sweeping a batch of up to 10 approved researcher handles."""
    who = ", ".join(f"@{h}" for h in handles)
    return (
        f"List all posts by {who} discussing AI-generated math, physics, CS, or cryptography proofs, "
        "OpenAI Math, Anthropic formal-math, Hexagon, Palomar, Cogentic, Lean 4 formalizations, "
        "or major recent arXiv preprints. Skip retweets. "
        "Output one line per post in the exact format: https://x.com/<handle>/status/<id> | <short topic>"
    )


def deduplicate_retweets(found_posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drops likely retweet copies that share identical text (modulo URLs) with an earlier status id."""
    seen_norm: set[str] = set()
    kept: list[dict[str, Any]] = []
    for p in sorted(found_posts, key=lambda x: int(x["id"]) if str(x.get("id", "")).isdigit() else 0):
        norm_text = re.sub(r"https?://\S+", "", p.get("text") or "").strip().lower()[:120]
        if len(norm_text) >= 40 and norm_text in seen_norm:
            continue
        if len(norm_text) >= 40:
            seen_norm.add(norm_text)
        kept.append(p)
    return kept


def verify_oembed(status_id: str) -> dict[str, Any] | None:
    """Verifies a status id live via X's public oEmbed endpoint."""
    q = urllib.parse.urlencode({"url": f"https://x.com/i/status/{status_id}", "omit_script": "true", "dnt": "true"})
    try:
        data = S.get_json(f"{S.OEMBED}?{q}", cache=False)
    except (S.NotFound, S.SourceError):
        return None
    parsed = S.parse_oembed(data)
    raw_html = data.get("html") or ""
    p_match = re.search(r"<p[^>]*>(.*?)</p>", raw_html, re.S | re.I)
    text = S.clean(html.unescape(p_match[1] if p_match else raw_html))
    links = [html.unescape(u) for u in HREF_URL.findall(raw_html)]
    return {**parsed, "id": status_id, "text": text, "links": links}


def expand_shortlink(url: str) -> str:
    """Expands a t.co shortlink via a single non-redirecting HEAD request."""
    if urllib.parse.urlsplit(url).hostname != "t.co":
        return url

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: Any, **kwargs: Any) -> Any:
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(urllib.request.Request(url, method="HEAD", headers={"User-Agent": S.USER_AGENT}), timeout=10)
    except urllib.error.HTTPError as e:
        if loc := e.headers.get("Location"):
            return loc
    except (urllib.error.URLError, TimeoutError):
        pass
    return url


def xai_posts(
    reply: dict[str, Any],
    about: list[str],
    records: Records,
    *,
    start: dt.date,
    end: dt.date,
    known: set[str],
    max_results: int,
    verify_fn: Callable[[str], dict[str, Any] | None] = verify_oembed,
    expand_fn: Callable[[str], str] = expand_shortlink,
) -> list[dict[str, Any]]:
    """Verifies status ids returned by xAI via oEmbed and maps them onto indexed records."""
    status_ids, bios = extract_xai_status_ids(reply)
    out = []
    for sid in status_ids:
        if sid in known:
            continue
        if len(out) >= max_results:
            break
        verified = verify_fn(sid)
        if not verified:
            continue
        handle = verified.get("handle") or ""
        if handle.lower() in SKIP_HANDLES:
            continue
        day = verified.get("date") or ""
        if day and not (start.isoformat() <= day <= end.isoformat()):
            continue
        raw_links = verified.get("links") or []
        links = [expand_fn(u) for u in raw_links] if not about else raw_links
        linked = [r for u in links if (r := records.linked(u))]
        ids = list(dict.fromkeys([*about, *linked]))
        if records.by_id:
            ids = [i for i in ids if i in records.by_id]
        if not ids:
            continue
        bio = bios.get(sid, "")
        out.append({
            "id": sid,
            "url": verified["url"],
            "text": verified.get("text", ""),
            "date": day,
            "name": verified.get("author", "") or handle,
            "handle": handle,
            "bio": bio,
            "followers": 0,
            "researcher": bool(RESEARCHER.search(bio)),
            "records": ids,
        })
    return out


@dataclass
class XSearchContext:
    """Shared context for executing X discovery strategies."""
    start: dt.datetime
    end: dt.datetime
    records: Records
    known: set[str]
    max_results: int = 25
    entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class XRunResult:
    """Merged posts and per-query errors across one or more XSearchStrategy runs."""
    posts_by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def merge(self, batch: Iterable[dict[str, Any]], known: set[str]) -> None:
        for p in batch:
            if p["id"] in known:
                continue
            seen = self.posts_by_id.setdefault(p["id"], p)
            seen["records"] = list(dict.fromkeys(seen["records"] + p["records"]))


class XSearchStrategy(abc.ABC):
    """Base strategy for discovering X responses."""

    name: str = ""

    @abc.abstractmethod
    def run(self, ctx: XSearchContext, result: XRunResult) -> None:
        """Populates `result` with newly found posts and any recoverable errors."""


class XApiSearchStrategy(XSearchStrategy):
    """X API v2 recent search strategy over a list of (query, about_record_ids) pairs."""

    name = "x-api"

    def __init__(
        self,
        queries: list[tuple[str, list[str]]],
        token: str,
        *,
        search_fn: Callable[[str, dt.datetime, int, str], dict[str, Any]] = x_api_search,
    ):
        self.queries = queries
        self.token = token
        self._search_fn = search_fn

    def run(self, ctx: XSearchContext, result: XRunResult) -> None:
        for query, about in self.queries:
            try:
                reply = self._search_fn(query, ctx.start, ctx.max_results, self.token)
                result.merge(x_api_posts(reply, about, ctx.records), ctx.known)
            except S.SourceError as err:
                result.errors.append(str(err))


class XaiQueryStrategy(XSearchStrategy):
    """xAI x_search query strategy with sequential pacing and live X oEmbed verification."""

    name = "xai-queries"

    def __init__(
        self,
        queries: list[tuple[str, list[str]]],
        api_key: str,
        *,
        model: str = DEFAULT_XAI_MODEL,
        delay: float = DEFAULT_XAI_DELAY,
        xai_search_fn: Callable[..., dict[str, Any]] = xai_search,
        verify_fn: Callable[[str], dict[str, Any] | None] = verify_oembed,
        expand_fn: Callable[[str], str] = expand_shortlink,
    ):
        self.queries = queries
        self.api_key = api_key
        self.model = model
        self.delay = delay
        self._xai_search_fn = xai_search_fn
        self._verify_fn = verify_fn
        self._expand_fn = expand_fn

    def run(self, ctx: XSearchContext, result: XRunResult) -> None:
        for idx, (query, about) in enumerate(self.queries):
            if idx > 0 and self.delay > 0:
                time.sleep(self.delay)
            try:
                reply = self._xai_search_fn(xai_prompt(query, about, ctx.records), ctx.start.date(), ctx.end.date(), self.api_key, self.model)
                batch = xai_posts(
                    reply,
                    about,
                    ctx.records,
                    start=ctx.start.date(),
                    end=ctx.end.date(),
                    known=ctx.known,
                    max_results=ctx.max_results,
                    verify_fn=self._verify_fn,
                    expand_fn=self._expand_fn,
                )
                result.merge(batch, ctx.known)
            except S.SourceError as err:
                result.errors.append(str(err))


class XaiHandleSweepStrategy(XSearchStrategy):
    """xAI x_search strategy sweeping approved researcher handles in batches of 10."""

    name = "xai-handles"

    def __init__(
        self,
        api_key: str,
        *,
        handles: list[str] | None = None,
        model: str = DEFAULT_XAI_MODEL,
        delay: float = DEFAULT_XAI_DELAY,
        xai_search_fn: Callable[..., dict[str, Any]] = xai_search,
        verify_fn: Callable[[str], dict[str, Any] | None] = verify_oembed,
        expand_fn: Callable[[str], str] = expand_shortlink,
    ):
        self.api_key = api_key
        self.handles = handles
        self.model = model
        self.delay = delay
        self._xai_search_fn = xai_search_fn
        self._verify_fn = verify_fn
        self._expand_fn = expand_fn

    def run(self, ctx: XSearchContext, result: XRunResult) -> None:
        handles = self.handles if self.handles is not None else approved_handles(ctx.entries)
        for i in range(0, len(handles), 10):
            hbatch = handles[i:i + 10]
            if self.delay > 0:
                time.sleep(self.delay)
            try:
                reply = self._xai_search_fn(
                    handle_batch_prompt(hbatch),
                    ctx.start.date(),
                    ctx.end.date(),
                    self.api_key,
                    self.model,
                    allowed_handles=hbatch,
                )
                batch = xai_posts(
                    reply,
                    [],
                    ctx.records,
                    start=ctx.start.date(),
                    end=ctx.end.date(),
                    known=ctx.known,
                    max_results=ctx.max_results,
                    verify_fn=self._verify_fn,
                    expand_fn=self._expand_fn,
                )
                result.merge(batch, ctx.known)
            except S.SourceError as err:
                result.errors.append(str(err))
