"""RSS/Atom feed discovery strategies: research blogs/magazines and Fediverse (Mathstodon) researcher accounts."""

from __future__ import annotations

import email.utils
import gzip
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Iterator, TypedDict

import delphi.sources.base as SB

from .base import (
    FEED_HEADERS,
    MENTIONS,
    Candidate,
    DiscoveryStrategy,
    SearchContext,
    candidate,
    in_window,
    linked_ids,
    named,
)

FEED = {
    "a": "http://www.w3.org/2005/Atom",
    "dc": "http://purl.org/dc/elements/1.1/",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "rss1": "http://purl.org/rss/1.0/",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


class YouTubeChannel(TypedDict, total=False):
    name: str
    channel_id: str
    author: str


class Blog(TypedDict, total=False):
    name: str
    feed: str
    authors: dict[str, str]  # the feed's author names, by the full names to credit
    author: str  # the full name for posts whose feed entry names no author


class FediverseAccount(TypedDict):
    name: str
    feed: str
    author: str


def load_blogs(path: Path) -> list[Blog]:
    blogs = json.loads(path.read_text())["blogs"]
    for b in blogs:
        if not (
            set(b) <= set(Blog.__annotations__)
            and isinstance(b.get("name"), str)
            and isinstance(b.get("feed"), str)
            and isinstance(b.get("authors", {}), dict)
            and isinstance(b.get("author", ""), str)
        ):
            raise ValueError(f"{path.name}: not a blog entry: {b!r}")
    return blogs


def rss_date(text: str) -> str:
    try:
        return email.utils.parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError):
        return SB.iso_date(text)


def posts(feed: bytes) -> Iterator[dict[str, str]]:
    """Each post in an RSS or Atom feed: its link, title, author as the feed names it, date, and body (HTML)."""
    root = ET.fromstring(feed)

    def t(el: ET.Element, *paths: str) -> str:
        return next((x for p in paths if (x := (el.findtext(p, "", FEED) or "").strip())), "")

    def body(el: ET.Element, *paths: str) -> str:
        """Escaped HTML, or Atom's inline XHTML serialized with its links."""
        for found in (el.find(p, FEED) for p in paths):
            if found is not None and (x := ((found.text or "") + "".join(ET.tostring(c, encoding="unicode") for c in found)).strip()):
                return x
        return ""

    for it in root.iter("item"):
        yield {
            "link": t(it, "link"),
            "title": t(it, "title"),
            "author": t(it, "dc:creator"),
            "date": rss_date(t(it, "pubDate", "dc:date")),
            "body": body(it, "content:encoded", "description"),
        }
    # RSS 1.0 / RDF feeds (e.g. Nature, Science) use the rss/1.0 namespace for <item> elements.
    for it in root.iter(f"{{{FEED['rss1']}}}item"):
        yield {
            "link": t(it, "rss1:link"),
            "title": t(it, "rss1:title"),
            "author": t(it, "dc:creator"),
            "date": rss_date(t(it, "dc:date")),
            "body": body(it, "content:encoded", "rss1:description"),
        }
    owner = t(root, "a:author/a:name")
    for it in root.iter(f"{{{FEED['a']}}}entry"):
        link = next((x.get("href", "") for x in it.findall("a:link", FEED) if x.get("rel", "alternate") == "alternate"), "")
        yield {
            "link": link,
            "title": t(it, "a:title"),
            "author": t(it, "a:author/a:name") or owner,
            "date": SB.iso_date(t(it, "a:published", "a:updated")),
            "body": body(it, "a:content", "a:summary", "media:group/media:description"),
        }


def youtube_feed_metrics(feed: bytes) -> dict[str, dict[str, int]]:
    """Extracts live view and like counts per 11-character YouTube video ID from an official Atom RSS feed."""
    root = ET.fromstring(feed)
    metrics: dict[str, dict[str, int]] = {}
    for it in root.iter(f"{{{FEED['a']}}}entry"):
        vid = (it.findtext("yt:videoId", "", FEED) or "").strip()
        if not vid:
            continue
        m: dict[str, int] = {}
        stats = it.find(".//media:statistics", FEED)
        if stats is not None and (v := stats.attrib.get("views", "")).isdigit() and int(v) > 0:
            m["views"] = int(v)
        rating = it.find(".//media:starRating", FEED)
        if rating is not None and (c := rating.attrib.get("count", "")).isdigit() and int(c) > 0:
            m["likes"] = int(c)
        if m:
            metrics[vid] = m
    return metrics


def fetch_feed(url: str) -> bytes:
    """Fetches an RSS/Atom feed; retries once with browser headers when a host (e.g. Substack) returns HTTP 403."""
    try:
        body = SB.get(url, cache=False)
    except SB.SourceError as err:
        if "HTTP 403" not in str(err):
            raise
        body = SB.get(url, cache=False, headers=FEED_HEADERS)
    return gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body  # some hosts compress without being asked


class FeedStrategy(DiscoveryStrategy):
    """Shared base for RSS/Atom feed strategies with 403 browser retry and pluggable fetch hook."""

    def __init__(self, feed_url: str, *, fetch_fn: Callable[[str], bytes] | None = None):
        self.feed_url = feed_url
        self._fetch_fn = fetch_fn

    def fetch(self, url: str) -> bytes:
        return (self._fetch_fn or fetch_feed)(url)


class BlogFeedStrategy(FeedStrategy):
    """Research blog or magazine feed; expands teaser-only RSS entries by fetching the article page."""

    category = "blog"

    def __init__(self, blog: Blog, *, fetch_fn: Callable[[str], bytes] | None = None):
        super().__init__(blog["feed"], fetch_fn=fetch_fn)
        self.blog = blog
        self.name = blog["name"]

    def find(self, ctx: SearchContext) -> list[Candidate]:
        out: list[Candidate] = []
        for p in posts(self.fetch(self.blog["feed"])):
            if not in_window(p["date"], ctx.start, ctx.end):
                continue
            body = p["body"]
            records = named(body)
            full = f"{p['title']} {body}"
            excerpt = SB.trim(body, 4000)
            has_direct = any(not r.startswith("https://") for r in records)
            # Summary-only RSS feeds (e.g. Quanta) truncate the post; fetch the full page when an in-window teaser has no match yet.
            if p["link"] and not has_direct and not MENTIONS.search(full) and len(SB.clean(body)) < 500:
                try:
                    page = self.fetch(p["link"]).decode("utf-8", "replace")
                    body_html = (
                        m[0]
                        if (m := re.search(r"<(?:article|main)\b[^>]*>.*?</(?:article|main)>", page, flags=re.S | re.I))
                        else page
                    )
                    records = named(body_html)
                    clean_page = SB.clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body_html, flags=re.S | re.I))
                    full = f"{p['title']} {clean_page}"
                    excerpt = SB.trim(clean_page, 4000)
                except (SB.NotFound, SB.SourceError):
                    pass
            author = self.blog.get("authors", {}).get(p["author"], "") if p["author"] else self.blog.get("author", "")
            out.append(
                candidate(
                    p["link"],
                    SB.clean(p["title"]),
                    [author or p["author"]],
                    p["date"],
                    excerpt,
                    self.blog["name"],
                    records=records,
                    full=full,
                    author=author,
                )
            )
        return out


class FediverseFeedStrategy(FeedStrategy):
    """Researcher microblog account on the Fediverse (e.g. Mathstodon RSS feed without item titles or dc:creator)."""

    category = "fediverse"

    def __init__(self, account: FediverseAccount, *, fetch_fn: Callable[[str], bytes] | None = None):
        super().__init__(account["feed"], fetch_fn=fetch_fn)
        self.account = account
        self.name = f"Mathstodon ({account['name']})"

    def find(self, ctx: SearchContext) -> list[Candidate]:
        out: list[Candidate] = []
        host = urllib.parse.urlsplit(self.account["feed"]).hostname or "Mathstodon"
        where = "Mathstodon" if host == "mathstodon.xyz" else host
        for p in posts(self.fetch(self.account["feed"])):
            if not in_window(p["date"], ctx.start, ctx.end):
                continue
            body = p["body"] or ""
            clean_body = SB.clean(body)
            if not clean_body:
                continue
            raw_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", body)]
            records = list(dict.fromkeys([*named(body), *linked_ids(raw_urls)]))
            if not records and not MENTIONS.search(clean_body):
                continue
            title = SB.clean(p["title"]) or SB.trim(clean_body, 90)
            out.append(
                candidate(
                    p["link"],
                    title,
                    [self.account["author"]],
                    p["date"],
                    SB.trim(clean_body, 1200),
                    where,
                    records=records,
                    full=clean_body,
                    author=self.account["author"],
                )
            )
        return out


class YouTubeFeedStrategy(FeedStrategy):
    """Academic seminar, institute, or researcher YouTube channel polled via YouTube's public Atom RSS feed."""

    category = "youtube"

    def __init__(self, channel: YouTubeChannel, *, fetch_fn: Callable[[str], bytes] | None = None):
        feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['channel_id']}"
        super().__init__(feed_url, fetch_fn=fetch_fn)
        self.channel = channel
        self.name = f"YouTube ({channel['name']})"

    def find(self, ctx: SearchContext) -> list[Candidate]:
        out: list[Candidate] = []
        for p in posts(self.fetch(self.feed_url)):
            if not in_window(p["date"], ctx.start, ctx.end):
                continue
            body = p["body"] or ""
            title = SB.clean(p["title"])
            full = f"{title} {body}"
            raw_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", body)]
            records = list(dict.fromkeys([*named(full), *linked_ids(raw_urls)]))
            if not records and not MENTIONS.search(full):
                continue
            who = self.channel.get("author") or p["author"] or self.channel["name"]
            out.append(
                candidate(
                    p["link"],
                    title,
                    [who],
                    p["date"],
                    SB.trim(SB.clean(body), 1200),
                    f"YouTube ({self.channel['name']})",
                    records=records,
                    full=full,
                    author=self.channel.get("author", ""),
                )
            )
        return out
