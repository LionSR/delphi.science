"""What every source adapter shares: cached HTTP, text helpers, the `Source` class and the venue blocklist."""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator

from delphi.core.http import active_github_token
from delphi.core.constants import ROOT, _BLOCKLIST, _compile_venue_pattern

CACHE = ROOT / ".cache"
USER_AGENT = "delphi/0.1 (+https://github.com/LionSR/delphi.science; research index, metadata only)"
SUMMARY_CHARS = 600


class NotFound(Exception):
    """The record does not exist or is not public."""


class SourceError(Exception):
    """The source answered, but not in the shape this adapter expects."""


# ---- HTTP: cached, with a per-host delay ----

_last_hit: dict[str, float] = {}
DELAY = {
    "data.palomar-registry.org": 0.1,
    "www.anthropic.com": 1.0,
    "export.arxiv.org": 3.0,
    "arxiv.org": 1.0,
    "hexagonmath.org": 0.5,
    "aixiv.online": 0.5,
    "www.openproblemgarden.org": 0.5,
    "api.semanticscholar.org": 1.5,
    "api.stackexchange.com": 1.0,
    "api.openalex.org": 0.12,
    "api.x.ai": 0.5,
}


def cache_path(url: str, *, accept: str | None = None, data: bytes | None = None) -> Path:
    return CACHE / hashlib.sha1(f"{accept}|{url}".encode() + (b"|" + data if data else b"")).hexdigest()


def invalidate_cache(url: str, *, accept: str | None = None, data: bytes | None = None) -> None:
    cache_path(url, accept=accept, data=data).unlink(missing_ok=True)


def get(
    url: str,
    *,
    accept: str | None = None,
    cache: bool = True,
    max_age: float = 86400,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> bytes:
    """The body at url; with data, the body of a POST of that JSON. Extra headers are not part of the cache key."""
    host = urllib.parse.urlsplit(url).hostname or ""
    path = cache_path(url, accept=accept, data=data)
    if cache and path.exists() and time.time() - path.stat().st_mtime < max_age:
        return path.read_bytes()
    wait = DELAY.get(host, 0.2) - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    headers = {"User-Agent": USER_AGENT, **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if accept:
        headers["Accept"] = accept
    if host == "api.github.com" and (token := active_github_token()):
        headers["Authorization"] = f"Bearer {token}"
    try:
        for attempt in (1, 2):  # retry once: arXiv sometimes times out
            try:
                with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=45) as r:
                    body = r.read()
                break
            except (TimeoutError, ConnectionResetError):
                if attempt == 2:
                    raise SourceError(f"timed out reading {url}") from None
                time.sleep(5)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503) or attempt == 2:
                    raise
                delay = int(e.headers.get("Retry-After") or (3 if e.code == 503 else 20))
                # OpenAlex sends a day-long Retry-After once the shared free budget is spent.
                if host == "api.openalex.org" and delay > 60:
                    raise
                time.sleep(delay)  # rate limited or transient 503: wait once and retry
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NotFound(url) from None
        raise SourceError(f"HTTP {e.code} from {url}") from None
    except urllib.error.URLError as e:
        raise SourceError(f"cannot reach {url}: {e.reason}") from None
    finally:
        _last_hit[host] = time.time()
    if cache:
        CACHE.mkdir(exist_ok=True)
        path.write_bytes(body)
    return body


def get_json(url: str, accept: str = "application/json", **kw: Any) -> Any:
    try:
        return json.loads(get(url, accept=accept, **kw))
    except json.JSONDecodeError:
        raise SourceError(f"{url} did not return JSON") from None


def get_text(url: str, **kw: Any) -> str:
    return get(url, **kw).decode("utf-8", "replace")


# ---- Text helpers ----

# Some sites (ai.viXra) write characters outside the BMP as two UTF-16 halves: &#55349;&#56395;.
SURROGATE_PAIR = re.compile(r"&#(5[5-6]\d{3});&#(5[6-7]\d{3});")


def _join_pair(m: re.Match[str]) -> str:
    hi, lo = int(m[1]), int(m[2])
    if 0xD800 <= hi <= 0xDBFF and 0xDC00 <= lo <= 0xDFFF:
        return chr(0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00))
    return m[0]


def clean(text: str | None) -> str:
    """Collapse whitespace and HTML entities; drop tags and NUL characters, which Postgres text cannot hold."""
    text = SURROGATE_PAIR.sub(_join_pair, text or "").replace("\x00", " ")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def trim(text: str | None, n: int = SUMMARY_CHARS) -> str:
    text = clean(text)
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def markdown_text(markdown: str) -> str:
    """Markdown as text for clean(): links become their text, emphasis and code marks go, and < and > in formulas stay."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown).replace("**", "").replace("`", "")
    text = re.sub(r"(?<![\w*\\^])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", text)  # *italic*, not a^* or x*y
    return html.escape(text, quote=False)


def readme_lead(readme: str) -> tuple[str, str]:
    """A README's first heading, and its first paragraph of prose."""
    head = re.search(r"^#\s+(.+)$", readme, re.M)
    para = next((b for b in re.split(r"\n\s*\n", readme) if b.strip() and not b.lstrip().startswith(("#", "!", "[!", "<", "|", "```"))), "")
    return (head[1].strip() if head else "", para)


def iso_date(text: str | None) -> str:
    """Accepts 2026-10-22T…, 2026/10/22, or 2026-10-22; returns YYYY-MM-DD or ''."""
    m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", text or "")
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def iso_time(text: str | None) -> str | None:
    """A timestamp with an explicit zone as YYYY-MM-DDTHH:MM:SSZ in UTC, else None: a time in an unknown zone is not kept."""
    try:
        at = dt.datetime.fromisoformat((text or "").strip())
    except ValueError:
        return None
    return at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at.tzinfo else None


class MetaParser(HTMLParser):
    """Collects <meta name|property=… content=…> (repeated names become lists), <title>, and the first
    <h1> and <p>, for pages that carry no metadata at all."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.meta: dict[str, list[str]] = {}
        self.title = self.h1 = self.p = ""
        self._in_title = False
        self._in = ""  # "h1" or "p" while inside the first of each
        if text:
            self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "meta" and a.get("content") is not None:
            name = (a.get("name") or a.get("property") or "").lower()
            if name:
                self.meta.setdefault(name, []).append(a["content"] or "")
        self._in_title = tag == "title" and not self.title  # the document's title, not the SVG icons' <title>s after it
        if tag in ("h1", "p") and not getattr(self, tag) and not self._in:
            self._in = tag

    def handle_endtag(self, tag: str) -> None:
        self._in_title = False
        if tag == self._in:
            self._in = ""

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._in:
            setattr(self, self._in, getattr(self, self._in) + data)

    def one(self, name: str) -> str:
        """The first value of a meta tag, or ''."""
        return (self.meta.get(name) or [""])[0]


# ---- Adapters ----


class Source:
    name = ""  # the source label, and the first part of its record ids (<source>/<key>)
    label = ""  # shown on the page
    origin = ""  # "ai-generated" when the venue declares its papers are
    patterns: list[str] = []
    stored: frozenset[str] | set[str] = frozenset()  # record ids already indexed, set by harvest, for a source that pays one request per record

    def match(self, url: str) -> str | None:
        for p in self.patterns:
            m = re.match(p, url.strip())
            if m:
                return self.key_of(m)
        return None

    def key_of(self, m: re.Match[str]) -> str:
        return m.group(1)

    def fetch(self, key: str) -> dict[str, Any]:
        raise NotImplementedError

    def fetch_url(self, url: str) -> dict[str, Any]:
        return self.fetch(self.match(url) or "")

    def refetch(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Fetches the record again, for refresh."""
        return self.fetch(entry["key"])

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        raise NotImplementedError(f"{self.name} has no harvest")

    def entry(self, key: str, **fields: Any) -> dict[str, Any]:
        e = {"key": key, "source": self.name, **{k: v for k, v in fields.items() if v is not None}}
        if self.origin and "origin" not in e:
            e["origin"] = self.origin
        if not e.get("title"):
            raise SourceError(f"{self.name}:{key} has no title")
        return e


# Venues whose listings are mostly pseudoscience or single-author AI paper factories (shared via site/lib/records/blocklist.json).
BLOCKED_HOSTS: tuple[str, ...] = tuple(_BLOCKLIST["hosts"])
BLOCKED_GH_OWNERS: frozenset[str] = frozenset(_BLOCKLIST["venue_github_owners"])
BLOCKED_VENUE_META_RE = _compile_venue_pattern(_BLOCKLIST["venue_metadata_patterns"])
_BLOCKED_GH_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/[\w.-]+(?:\.git)?(?:[/?#].*)?$|"
    r"^(?!10\.\d)([\w.-]+)/[\w.-]+$",
    re.I,
)


def blocked(url: str) -> bool:
    s = url.strip()
    if m := _BLOCKED_GH_RE.match(s):
        owner = (m[1] or m[2] or "").lower()
        if owner in BLOCKED_GH_OWNERS:
            return True
    host = (urllib.parse.urlsplit(s if "://" in s else f"https://{s}").hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS)


def today() -> str:
    return dt.date.today().isoformat()
