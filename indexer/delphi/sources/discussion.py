"""Discussion-link metadata extraction (X oEmbed, YouTube, Stack Exchange, web pages & text fragments)."""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
from typing import Any

import delphi.sources as S
from delphi.sources import MetaParser, NotFound, SourceError, clean, iso_date, trim
from delphi.sources.media_whitelist import extract_youtube_channel

# ---- Discussion: posts and articles about a record ----

# An X post is read through X's oEmbed endpoint and keeps only link, author, handle and day (X's embed
# shows the text). Anything else is read from the page's own meta tags.
OEMBED = "https://publish.twitter.com/oembed"
X_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
LINK_CHARS = 300


def parse_oembed(data: dict[str, Any]) -> dict[str, Any]:
    """An X post from its oEmbed record: who wrote it and the day."""
    h = data.get("html", "")
    when = re.search(r">([A-Z][a-z]+ \d{1,2}, \d{4})</a>\s*</blockquote>", h)
    handle = (data.get("author_url") or "").rstrip("/").rsplit("/", 1)[-1]
    post = re.search(r"/status/(\d+)", data.get("url") or "")
    return {
        "kind": "x", "url": f"https://x.com/{handle}/status/{post[1]}" if handle and post else data.get("url", ""),
        "author": clean(data.get("author_name")), "handle": handle,
        "date": dt.datetime.strptime(when[1], "%B %d, %Y").date().isoformat() if when else "",
    }


def passage(page: str, fragment: str) -> tuple[str, str]:
    """Returns (prefix, the page's text from start onward) for a text-fragment URL
    (#:~:text=prefix-,start,end,-suffix). The prefix may name the person quoted. The fragment is still URL-encoded, so %2C is a literal comma."""
    text = clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I))
    parts = [urllib.parse.unquote(x) for x in fragment.split(",")]
    prefix = clean(parts.pop(0)[:-1]) if parts[0].endswith("-") else ""
    start = clean(parts[0]) if parts else ""
    low = text.lower()
    after = low.find(prefix.lower()) if prefix else 0
    i = low.find(start.lower(), after) if start and after >= 0 else -1
    return (prefix, trim(text[i:], LINK_CHARS)) if i >= 0 else ("", "")


YOUTUBE_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}
YOUTUBE_BOILERPLATE = re.compile(
    r"^(?:Enjoy the videos and music you love|Auf YouTube findest du die angesagtesten Videos|"
    r"Profitez des vidéos et de la musique|Disfruta de los videos y la música|"
    r"Share your videos with friends)",
    re.I,
)
GITHUB_HOSTS = {"github.com", "www.github.com"}
GITHUB_BOILERPLATE = re.compile(r"^Contribute to [^\s]+ development by creating an account on GitHub\.?$", re.I)

RESPONSE_TYPES = ("talk", "workshop", "blog", "paper", "forum", "post")
_POST_URL_RE = re.compile(r"^https?://(?:[^/]+\.)?(?:x\.com|twitter\.com|bsky\.app|mathstodon\.xyz)(?:/|$)", re.I)
_FORUM_URL_RE = re.compile(r"^https?://(?:[^/]+\.)?(?:mathoverflow\.net|[^/]+\.stackexchange\.com)(?:/|$)", re.I)
_PAPER_URL_RE = re.compile(r"^https?://(?:[^/]+\.)?(?:arxiv\.org|hexagonmath\.org|eprint\.iacr\.org|zenodo\.org|doi\.org|hal\.science)(?:/|$)", re.I)
_WORKSHOP_URL_RE = re.compile(
    r"^https?://(?:online\.kitp\.ucsb\.edu/online/[^/#?]+/?(?:$|\?|#)|scgp\.stonybrook\.edu/archives/|"
    r"www\.slmath\.org/workshops/|www\.ipam\.ucla\.edu/programs/|www\.simonsfoundation\.org/events/|"
    r"simons\.berkeley\.edu/ai-tcs-working-group|challeckdube\.github\.io/mathematics-and-ai-seminar\.html|"
    r"math-events\.uni-bonn\.de/event/|www\.fields\.utoronto\.ca/activities/)",
    re.I,
)
_TALK_URL_RE = re.compile(
    r"^https?://(?:(?:www\.|m\.)?youtube\.com/|(?:www\.)?youtu\.be/|(?:www\.)?vimeo\.com/|"
    r"online\.kitp\.ucsb\.edu/online/[^/#?]+/[^/#?]+|scgp\.stonybrook\.edu/video_portal/|"
    r"simons\.berkeley\.edu/talks/|pirsa\.org/|www\.carmin\.tv/|www\.ias\.edu/video/|"
    r"[^/]+/calendar/seminars/|www\.fmf\.uni-lj\.si/en/news/event/)|slides\.pdf(?:$|\?|#)",
    re.I,
)


def infer_response_type(link: dict[str, Any]) -> str:
    """Infers canonical response format: talk, workshop, blog, paper, forum, or post."""
    explicit = str(link.get("type") or "").strip().lower()
    if explicit in RESPONSE_TYPES:
        return explicit
    if link.get("kind") == "x":
        return "post"
    url = str(link.get("url") or "").strip()
    if _POST_URL_RE.search(url):
        return "post"
    if _FORUM_URL_RE.search(url):
        return "forum"
    if link.get("record") or _PAPER_URL_RE.search(url):
        return "paper"
    if _WORKSHOP_URL_RE.search(url):
        return "workshop"
    if _TALK_URL_RE.search(url):
        return "talk"
    return "blog"


def youtube(url: str, page: str) -> dict[str, str]:
    """A talk on YouTube: the channel as author (oEmbed), the upload date and description from the page."""
    link, _ = youtube_with_meta(url, page)
    return link


def youtube_with_meta(url: str, page: str) -> tuple[dict[str, str], dict[str, str]]:
    """Like `youtube()`, also returning verified `(channel_id, channel_handle)` metadata for whitelist checks."""
    try:
        data = S.get_json("https://www.youtube.com/oembed?" + urllib.parse.urlencode({"url": url, "format": "json"}), cache=False)
    except (NotFound, SourceError):
        return {}, {}
    when = re.search(r'"publishDate":"(\d{4}-\d{2}-\d{2})', page)
    desc = ""
    if m := re.search(r'"shortDescription":"((?:\\.|[^"\\])*)"', page):
        try:
            raw_desc = clean(json.loads(f'"{m[1]}"'))
            if raw_desc and not YOUTUBE_BOILERPLATE.search(raw_desc):
                desc = trim(raw_desc, LINK_CHARS)
        except json.JSONDecodeError:
            pass
    out = {"title": clean(data.get("title")), "author": clean(data.get("author_name")), "date": when[1] if when else ""}
    if desc:
        out["text"] = desc
    cid, handle = extract_youtube_channel(page, data if isinstance(data, dict) else None)
    meta = {k: v for k, v in (("channel_id", cid), ("channel_handle", handle)) if v}
    return out, meta


STACKEXCHANGE = {
    "mathoverflow.net": "mathoverflow",
    "math.stackexchange.com": "math",
    "cstheory.stackexchange.com": "cstheory",
    "physics.stackexchange.com": "physics",
    "crypto.stackexchange.com": "crypto",
    "quantumcomputing.stackexchange.com": "quantumcomputing",
    "astronomy.stackexchange.com": "astronomy",
}
# An answer: /a/<id>, /answers/<id>, or /questions/<question id>/<slug>/<answer id>, the link Stack Exchange shares.
SE_ANSWER = re.compile(r"/(?:a|answers)/(\d+)|/questions/\d+/[^/?#]+/(\d+)")
SE_QUESTION = re.compile(r"/questions/(\d+)")


def stackexchange(host: str, url: str) -> dict[str, str]:
    """A MathOverflow (or Stack Exchange) question or answer: its author, the day posted, the opening of the body."""
    path = urllib.parse.urlsplit(url).path
    if m := SE_ANSWER.search(path):
        kind, post = "answers", m[1] or m[2]
    elif m := SE_QUESTION.search(path):
        kind, post = "questions", m[1]
    else:
        return {}
    try:
        data = S.get_json(f"https://api.stackexchange.com/2.3/{kind}/{post}?site={STACKEXCHANGE[host]}&filter=withbody", cache=False)
    except (NotFound, SourceError):
        return {}
    q = (data.get("items") or [{}])[0]
    if not q:
        raise NotFound(url)
    if kind == "answers":  # an answer has no title of its own
        question = S.get_json(f"https://api.stackexchange.com/2.3/questions/{q['question_id']}?site={STACKEXCHANGE[host]}", cache=False)
        q["title"] = "Answer to: " + ((question.get("items") or [{}])[0].get("title") or "")
    return stackexchange_item(q)


def stackexchange_item(q: dict[str, Any]) -> dict[str, str]:
    """The title, author, opening text and date of a Stack Exchange API question or answer (filter=withbody)."""
    created = q.get("creation_date")
    return {"title": clean(q.get("title")), "author": clean((q.get("owner") or {}).get("display_name")),
            "text": trim(q.get("body"), LINK_CHARS), "date": dt.date.fromtimestamp(created).isoformat() if created else ""}


def discussion_link(url: str) -> dict[str, Any]:
    """Reads a discussion link from the post or page. Raises NotFound when the post or page is gone. A text-fragment URL
    (page#:~:text=a%20passage) quotes that passage."""
    link, _ = discussion_link_with_meta(url)
    return link


def discussion_link_with_meta(url: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Like `discussion_link()`, also returning non-persisted source metadata (e.g. YouTube channel ID/handle)."""
    url = url.strip()
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in X_HOSTS:
        if not re.search(r"/status/\d+", url):
            raise ValueError(f"not a post: {url}")
        q = urllib.parse.urlencode({"url": url, "omit_script": "true", "dnt": "true"})
        link, meta = parse_oembed(S.get_json(f"{OEMBED}?{q}", cache=False)), {}
    else:
        link, meta = _web_link_with_meta(url, parts, host)
    return {k: v for k, v in link.items() if v}, meta


def page_author(m: MetaParser) -> str:
    """The page's author from its meta tags, or from a window title like "Post title | Asaf Karagila"."""
    # citation_author (arXiv, journals) is "Last, First"; shown as "First Last".
    authors = [" ".join(reversed(clean(a).split(", ", 1))) for a in m.meta.get("citation_author", []) if clean(a)]
    author = ", ".join(authors[:4]) + (" et al." if len(authors) > 4 else "") or clean(m.one("author") or m.one("article:author"))
    byline = re.split(r"\s+[|–—]\s+", clean(m.title))
    if not author and len(byline) > 1 and byline[-1] != clean(m.one("og:site_name")):
        author = byline[-1]
    return author


def web_link(url: str, parts: urllib.parse.SplitResult, host: str) -> dict[str, Any]:
    link, _ = _web_link_with_meta(url, parts, host)
    return link


def _web_link_with_meta(url: str, parts: urllib.parse.SplitResult, host: str) -> tuple[dict[str, Any], dict[str, str]]:
    # Stack Exchange is read through its API only; YouTube falls back to oEmbed if watch HTML returns 429.
    if host in STACKEXCHANGE:
        body = b""
    elif host in YOUTUBE_HOSTS:
        try:
            body = S.get(urllib.parse.urlunsplit(parts._replace(fragment="")), cache=False)
        except SourceError:
            body = b""
    else:
        body = S.get(urllib.parse.urlunsplit(parts._replace(fragment="")), cache=False)
    if body.lstrip()[:5] == b"%PDF-":  # a note on someone's home page: its title and author are given by a person
        return {"kind": "web", "url": url, "site": host.removeprefix("www.")}, {}
    page = body.decode("utf-8", "replace")
    who, quoted = passage(page, parts.fragment[len(":~:text="):]) if parts.fragment.startswith(":~:text=") else ("", "")
    if who:  # the URL keeps only the passage; the name goes in author
        url = urllib.parse.urlunsplit(parts._replace(fragment=":~:text=" + parts.fragment.split("-,", 1)[1]))
    m = MetaParser(page)
    one = m.one
    meta: dict[str, str] = {}
    if host in YOUTUBE_HOSTS:
        extra, meta = youtube_with_meta(url, page)
    elif host in STACKEXCHANGE:
        extra = stackexchange(host, url)
    else:
        extra = {}
    if host in YOUTUBE_HOSTS and not body and not extra:
        raise SourceError(f"could not read YouTube metadata for {url}")
    author = who or page_author(m)
    text = quoted or extra.get("text") or trim(one("og:description") or one("description") or m.p, LINK_CHARS)
    if (host in YOUTUBE_HOSTS and YOUTUBE_BOILERPLATE.search(text or "")) or (
        host in GITHUB_HOSTS and GITHUB_BOILERPLATE.search(text or "")
    ):
        text = ""
    return {
        "kind": "web", "url": url,
        "title": extra.get("title") or clean(one("citation_title") or one("og:title") or m.title or m.h1),
        "site": ("YouTube" if host in YOUTUBE_HOSTS else clean(one("og:site_name")) or host.removeprefix("www.")),
        "author": extra.get("author") or ("" if "://" in author else author),
        "text": text,
        "date": extra.get("date") or iso_date(one("article:published_time") or one("citation_publication_date") or one("citation_date")
                                              or one("citation_online_date") or one("date") or one("article:modified_time")),
    }, meta


