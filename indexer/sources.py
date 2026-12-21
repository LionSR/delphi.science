"""Source adapters: one class per site or registry that hosts research outputs.

Each adapter has match(url) -> key or None, fetch(key) -> entry, and harvest(query, n) -> entries.
Entries are plain dicts in the shape of the Entry schema (site/lib/api/openapi.ts). A record that cannot be
read raises NotFound or SourceError.
"""

from __future__ import annotations

import datetime as dt
import functools
import hashlib
import html
import io
import json
import re
import subprocess
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterator

import taxonomy as TX

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".cache"
USER_AGENT = "delphi/0.1 (+https://github.com/LionSR/delphi.science; research index, metadata only)"
SUMMARY_CHARS = 600


class NotFound(Exception):
    """The record does not exist or is not public."""


class SourceError(Exception):
    """The source answered, but not in the shape this adapter expects."""


# ---- HTTP: cached, with a per-host delay ----

_last_hit: dict[str, float] = {}
DELAY = {"data.palomar-registry.org": 0.1, "www.anthropic.com": 1.0, "export.arxiv.org": 3.0, "arxiv.org": 1.0, "hexagonmath.org": 0.5,
         "aixiv.online": 0.5, "www.openproblemgarden.org": 0.5, "api.semanticscholar.org": 1.5, "api.stackexchange.com": 1.0, "api.openalex.org": 0.12,
         "api.x.ai": 0.5}
TOKEN: str | None = None  # GitHub token, set by index.py


def get(url: str, *, accept: str | None = None, cache: bool = True, max_age: float = 86400, data: bytes | None = None,
        headers: dict[str, str] | None = None) -> bytes:
    """The body at url; with data, the body of a POST of that JSON. Extra headers are not part of the cache key."""
    host = urllib.parse.urlsplit(url).hostname or ""
    path = CACHE / hashlib.sha1(f"{accept}|{url}".encode() + (b"|" + data if data else b"")).hexdigest()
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
    if host == "api.github.com" and TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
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


def youtube(url: str, page: str) -> dict[str, str]:
    """A talk on YouTube: the channel as author (oEmbed), the upload date and description from the page."""
    try:
        data = get_json("https://www.youtube.com/oembed?" + urllib.parse.urlencode({"url": url, "format": "json"}), cache=False)
    except (NotFound, SourceError):
        return {}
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
    return out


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
        data = get_json(f"https://api.stackexchange.com/2.3/{kind}/{post}?site={STACKEXCHANGE[host]}&filter=withbody", cache=False)
    except (NotFound, SourceError):
        return {}
    q = (data.get("items") or [{}])[0]
    if not q:
        raise NotFound(url)
    if kind == "answers":  # an answer has no title of its own
        question = get_json(f"https://api.stackexchange.com/2.3/questions/{q['question_id']}?site={STACKEXCHANGE[host]}", cache=False)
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
    url = url.strip()
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in X_HOSTS:
        if not re.search(r"/status/\d+", url):
            raise ValueError(f"not a post: {url}")
        q = urllib.parse.urlencode({"url": url, "omit_script": "true", "dnt": "true"})
        link = parse_oembed(get_json(f"{OEMBED}?{q}", cache=False))
    else:
        link = web_link(url, parts, host)
    return {k: v for k, v in link.items() if v}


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
    # Stack Exchange is read through its API only.
    body = b"" if host in STACKEXCHANGE else get(urllib.parse.urlunsplit(parts._replace(fragment="")), cache=False)
    if body.lstrip()[:5] == b"%PDF-":  # a note on someone's home page: its title and author are given by a person
        return {"kind": "web", "url": url, "site": host.removeprefix("www.")}
    page = body.decode("utf-8", "replace")
    who, quoted = passage(page, parts.fragment[len(":~:text="):]) if parts.fragment.startswith(":~:text=") else ("", "")
    if who:  # the URL keeps only the passage; the name goes in author
        url = urllib.parse.urlunsplit(parts._replace(fragment=":~:text=" + parts.fragment.split("-,", 1)[1]))
    m = MetaParser(page)
    one = m.one
    extra = youtube(url, page) if host in YOUTUBE_HOSTS else stackexchange(host, url) if host in STACKEXCHANGE else {}
    author = who or page_author(m)
    text = quoted or extra.get("text") or trim(one("og:description") or one("description") or m.p, LINK_CHARS)
    if (host in YOUTUBE_HOSTS and YOUTUBE_BOILERPLATE.search(text or "")) or (
        host in GITHUB_HOSTS and GITHUB_BOILERPLATE.search(text or "")
    ):
        text = ""
    return {
        "kind": "web", "url": url,
        "title": extra.get("title") or clean(one("citation_title") or one("og:title") or m.title or m.h1),
        "site": clean(one("og:site_name")) or host.removeprefix("www."),
        "author": extra.get("author") or ("" if "://" in author else author),
        "text": text,
        "date": extra.get("date") or iso_date(one("article:published_time") or one("citation_publication_date") or one("citation_date")
                                              or one("citation_online_date") or one("date") or one("article:modified_time")),
    }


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


def owner_name(login: str) -> str:
    """A GitHub account's display name (Anthropic for anthropics), or its login when it has none."""
    try:
        return clean(get_json(f"https://api.github.com/users/{login}").get("name")) or login
    except (NotFound, SourceError):
        return login


MINOR_WORDS = frozenset({"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "via", "with"})


def repo_title(name: str) -> str:
    """Turns an all-lowercase slug like 'riemann-hypothesis' into 'Riemann Hypothesis'; keeps mixed-case names like 'nanoGPT' as-is."""
    words = re.sub(r"[-_]+", " ", name).strip()
    if words != words.lower():
        return words
    return " ".join(w if i > 0 and w in MINOR_WORDS else w[:1].upper() + w[1:] for i, w in enumerate(words.split()))


def _parse_citation_cff(text: str) -> dict[str, Any]:
    """Parses a CITATION.cff (YAML) file into clean title, authors, summary, doi, license, and keywords."""
    import repo_parsers as RP
    return RP.parse_citation_cff_metadata(text)


RESERVOIR_TARBALL = "https://codeload.github.com/leanprover/reservoir-index/tar.gz/refs/heads/master"
RESERVOIR_DEV_KEYWORDS = frozenset({
    "devtool", "web", "http", "database", "ffi", "cli", "tui", "gui", "game",
    "editor", "lsp", "parser", "serialization", "json", "xml", "yaml",
})
RESERVOIR_RESEARCH_KEYWORDS = frozenset({
    "math", "mathematics", "physics", "formalization", "formal-verification", "palomar",
    "combinatorics", "additive-combinatorics", "number-theory", "probability", "measure-theory",
    "algebra", "algebraic-geometry", "analysis", "geometry", "topology", "cryptography", "logic",
    "quantum", "verification", "category-theory", "spectral-theory",
})


def _claimed_github_repos() -> set[str]:
    """Lowercased owner/repo slugs already canonically represented by app/* or standalone lean/* records."""
    import citation_common as CC
    import store

    try:
        rows = store.conn().execute(
            """
            SELECT source, url, coalesce(record->>'repo', '')
            FROM open_index.records
            WHERE NOT gone AND source IN ('app', 'lean')
            """
        ).fetchall()
    except (Exception, SystemExit):
        return set()
    claimed: set[str] = set()
    for src, url, repo in rows:
        if src == "lean" and CC.GH_SUBPATH_RE.search(url or ""):
            continue
        if slug := (CC.norm_gh_repo(repo) or CC.norm_gh_repo(url)):
            claimed.add(slug.lower())
    return claimed


def _reservoir_entries(min_stars: int, limit: int, stored: set[str]) -> Iterator[dict[str, Any]]:
    """Harvests Lean 4 research libraries from the official leanprover/reservoir-index tarball (1 HTTP request)."""
    import citation_common as CC

    raw = get(RESERVOIR_TARBALL)
    pkgs: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not (member.isfile() and member.name.endswith("/metadata.json")):
                continue
            f = tf.extractfile(member)
            if not f:
                continue
            try:
                meta = json.loads(f.read().decode("utf-8", "replace"))
            except json.JSONDecodeError:
                continue
            gh = next((s for s in (meta.get("sources") or []) if isinstance(s, dict) and s.get("host") == "github"), None)
            full_name = str((gh or {}).get("fullName") or "").strip()
            if not full_name or "/" not in full_name:
                continue
            kws = [clean(str(k)) for k in (meta.get("keywords") or []) if clean(str(k))]
            desc = trim(meta.get("description"))
            pkg_name = clean(str(meta.get("name") or ""))
            if CC.is_non_research_github_repo(full_name, title=pkg_name, description=desc, topics=kws):
                continue
            kw_low = {k.lower() for k in kws}
            if kw_low and kw_low <= RESERVOIR_DEV_KEYWORDS:
                continue
            stars = int(meta.get("stars") or 0)
            has_research_kw = bool(kw_low & RESERVOIR_RESEARCH_KEYWORDS)
            if stars < min_stars and not (desc and has_research_kw):
                continue
            if not desc and stars < max(5, min_stars):
                continue
            pkgs.append((stars, full_name, meta, gh or {}))

    # Highest-starred libraries first, deduplicated by canonical GitHub owner/repo.
    pkgs.sort(key=lambda x: (-x[0], x[1].lower()))
    stored_low = {s.lower() for s in stored}
    claimed = _claimed_github_repos()
    seen: set[str] = set()
    yielded = 0
    gh_src = GitHub()
    for stars, full_name, meta, gh in pkgs:
        low = full_name.lower()
        if low in seen or low in claimed:
            continue
        seen.add(low)
        key = full_name.replace("/", "__")
        if f"github/{key}".lower() in stored_low:
            continue
        owner, repo_name = full_name.split("/", 1)
        pkg_name = clean(str(meta.get("name") or ""))
        title = pkg_name if pkg_name and pkg_name.lower() != repo_name.lower() and any(c.isupper() for c in pkg_name) else repo_title(repo_name)
        repo_url = str(gh.get("repoUrl") or f"https://github.com/{full_name}").rstrip("/")
        lic = clean(str(meta.get("license") or ""))
        if lic == "NOASSERTION":
            lic = ""
        kws = [clean(str(k)) for k in (meta.get("keywords") or []) if clean(str(k))]
        tags = list(dict.fromkeys(["lean4", *kws]))[:12]
        yield gh_src.entry(
            key,
            url=repo_url,
            repo=repo_url,
            title=title,
            authors=[owner],
            summary=trim(meta.get("description")),
            tags=tags,
            published=iso_date(meta.get("createdAt")),
            updated=iso_date(meta.get("updatedAt")),
            stars=stars,
            formalized=True,
            license=lic,
        )
        yielded += 1
        if yielded >= limit:
            break


def _cited_github_repos(min_cites: int, limit: int, stored: set[str]) -> list[str]:
    """Finds unresolved research GitHub owner/repo slugs cited by >= min_cites distinct indexed works."""
    import citation_common as CC

    rows = CC.unresolved_cited_github_repos(
        min_cites, limit, exclude_stored=stored, exclude_repos=_claimed_github_repos(),
    )
    return [repo for repo, _, _ in rows]


def _parse_mission_manifest(text: str) -> dict[str, Any]:
    """Parses reproduction.yaml / mission.yaml into an OpenAPI-compliant Mission dict."""
    import missions as M

    return M.parse_mission_manifest(text)


_NON_REPO_GH_OWNERS = frozenset({
    "topics", "orgs", "users", "settings", "features", "marketplace", "sponsors", "apps",
    "codespaces", "user-attachments", "notifications", "pulls", "issues", "explore", "login", "signup",
})


class GitHub(Source):
    name, label = "github", "GitHub"
    patterns = [r"^(?:https?://)?github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?(?:/.*)?$", r"^(?!10\.\d)([\w.-]+/[\w.-]+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        owner = m.group(1).split("/", 1)[0].lower()
        if owner in _NON_REPO_GH_OWNERS:
            return ""
        return m.group(1).replace("/", "__")

    def fetch(self, key: str) -> dict[str, Any]:
        repo = key.replace("__", "/", 1)
        d = get_json(f"https://api.github.com/repos/{repo}")
        if d.get("private"):
            raise NotFound(repo)
        return self.from_api(d)

    def from_api(self, d: dict[str, Any]) -> dict[str, Any]:
        repo = d["full_name"]
        branch = d.get("default_branch") or "main"
        try:
            listing = get_json(f"https://api.github.com/repos/{repo}/contents/")
            files = {f["name"] for f in listing} if isinstance(listing, list) else set()
        except (NotFound, SourceError):
            files = set()
        cff: dict[str, Any] = {}
        if "CITATION.cff" in files:
            try:
                cff = _parse_citation_cff(get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/CITATION.cff"))
            except (NotFound, SourceError):
                cff = {}
        import missions as M

        def _fetch_raw(rel_path: str) -> str | None:
            try:
                return get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/{rel_path}")
            except (NotFound, SourceError):
                return None

        homepage = str(d.get("homepage") or "").strip()
        manifest_file, mission = M.discover_repo_mission(repo, branch, files, _fetch_raw, homepage=homepage)
        is_lean = bool(files & {"lakefile.toml", "lakefile.lean"}) or (d.get("language") or "").lower() == "lean"
        spdx = ((d.get("license") or {}).get("spdx_id") or "").strip()
        if spdx == "NOASSERTION":
            spdx = ""
        topics = list(dict.fromkeys([*(d.get("topics") or []), *(cff.get("keywords") or [])]))[:12]
        summary = trim(d.get("description")) or cff.get("summary") or ""
        if not summary and "README.md" in files:
            try:
                _, para = readme_lead(get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/README.md"))
                summary = trim(markdown_text(para))
            except (NotFound, SourceError):
                pass
        parent = (d.get("parent") or {}).get("full_name") or (d.get("template_repository") or {}).get("full_name") or ""
        owner_login = ((d.get("owner") or {}).get("login") or "").strip()
        return self.entry(
            repo.replace("/", "__"),
            url=d["html_url"],
            repo=d["html_url"],
            title=cff.get("title") or repo_title(d["name"]),
            authors=cff.get("authors") or ([owner_name(owner_login)] if owner_login else []),
            summary=summary,
            tags=topics,
            published=iso_date(d.get("created_at")),
            updated=iso_date(d.get("pushed_at")),
            stars=d.get("stargazers_count", 0),
            agent_ready=bool(files & {"AGENTS.md", "CLAUDE.md"}) or bool(manifest_file),
            citation_cff="CITATION.cff" in files,
            formalized=is_lean,
            doi=cff.get("doi") or "",
            license=cff.get("license") or spdx,
            fork_of=parent,
            repo_owner=owner_login.lower(),
            reproduction_manifest=manifest_file,
            mission=mission or None,
        )

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        q_raw = (query or "").strip()
        # Mode 1: Official Lean 4 Reservoir index tarball ("reservoir" or "reservoir:min_stars=3")
        if q_raw == "reservoir" or q_raw.startswith("reservoir:"):
            min_stars = 3
            if m := re.search(r"min_stars=(\d+)", q_raw):
                min_stars = int(m[1])
            yield from _reservoir_entries(min_stars=min_stars, limit=limit, stored=self.stored)
            return
        # Mode 2: Citation-driven discovery from open_index.record_references ("cited:3")
        if m := re.fullmatch(r"cited:(\d+)", q_raw):
            import citation_common as CC

            repos = _cited_github_repos(min_cites=int(m[1]), limit=limit, stored=self.stored)
            for repo in repos:
                try:
                    d = get_json(f"https://api.github.com/repos/{repo}")
                    if d.get("private") or d.get("fork"):
                        continue
                    entry = self.from_api(d)
                    if CC.is_non_research_github_repo(
                        d.get("full_name") or repo,
                        title=str(entry.get("title") or ""),
                        description=str(entry.get("summary") or d.get("description") or ""),
                        topics=entry.get("tags") or d.get("topics") or (),
                        has_citation_cff=bool(entry.get("citation_cff")),
                    ):
                        continue
                    yield entry
                except (NotFound, SourceError):
                    continue
            return
        # Mode 3: Explicit space-separated owner/repo list
        tokens = q_raw.split()
        if tokens and all(re.fullmatch(r"[\w.-]+/[\w.-]+", tok) for tok in tokens):
            for tok in tokens[:limit]:
                key = tok.replace("/", "__")
                if f"github/{key}" in self.stored:
                    continue
                try:
                    yield self.fetch(key)
                except (NotFound, SourceError):
                    continue
            return
        # Mode 4: GitHub repository search query
        import citation_common as CC

        q = urllib.parse.quote(q_raw)
        items = get_json(f"https://api.github.com/search/repositories?q={q}&sort=updated&per_page={min(limit, 100)}").get("items", [])
        for d in items[:limit]:
            entry = self.from_api(d)
            if CC.is_non_research_github_repo(
                d.get("full_name") or "",
                title=str(entry.get("title") or ""),
                description=str(entry.get("summary") or d.get("description") or ""),
                topics=entry.get("tags") or d.get("topics") or (),
                has_citation_cff=bool(entry.get("citation_cff")),
            ):
                continue
            yield entry


class ArXiv(Source):
    name, label = "arxiv", "arXiv"
    patterns = [r"^(?:https?://)?(?:www\.)?arxiv\.org/(?:abs|pdf|html)/([\w./-]+?)(?:v\d+)?(?:\.pdf)?/?$", r"^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$"]
    NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    PAGE = 1000

    def _feed(self, params: str, cache: bool = True) -> tuple[int, list[ET.Element]]:
        """The total hits and this page's entries. The API reports its own failures as an entry."""
        root = ET.fromstring(get(f"https://export.arxiv.org/api/query?{params}", cache=cache))
        entries = root.findall("a:entry", self.NS)
        if any("/api/errors" in e.findtext("a:id", "", self.NS) for e in entries):
            raise SourceError(f"arXiv API error for {params}")
        total = int(root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults", "0"))
        return total, [e for e in entries if e.find("a:title", self.NS) is not None]

    def _entry(self, e: ET.Element) -> dict[str, Any]:
        t = lambda p: (e.findtext(p, "", self.NS) or "").strip()  # noqa: E731
        key = re.sub(r"v\d+$", "", t("a:id").rsplit("/abs/", 1)[-1])
        cat = e.find("x:primary_category", self.NS)
        return self.entry(
            key,
            url=f"https://arxiv.org/abs/{key}",
            title=clean(t("a:title")),
            authors=[clean(a.findtext("a:name", "", self.NS)) for a in e.findall("a:author", self.NS)],
            summary=trim(t("a:summary")),
            domain=cat.get("term", "") if cat is not None else "",
            tags=[c.get("term", "") for c in e.findall("a:category", self.NS)],
            published=iso_date(t("a:published")),
            updated=iso_date(t("a:updated")),
            doi=clean(t("x:doi")),
            journal_ref=clean(t("x:journal_ref")),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        _, found = self._feed(f"id_list={urllib.parse.quote(key)}")
        if not found:
            raise NotFound(f"arXiv:{key}")
        return self._entry(found[0])

    def fetch_many(self, keys: list[str], batch: int = 25) -> dict[str, dict[str, Any]]:
        """Batch-fetches arXiv entries via comma-separated id_list (much faster than sequential fetch)."""
        out: dict[str, dict[str, Any]] = {}
        clean_keys = list(dict.fromkeys(re.sub(r"v\d+$", "", k.strip()) for k in keys if k.strip()))
        for i in range(0, len(clean_keys), batch):
            chunk = clean_keys[i : i + batch]
            _, found = self._feed(f"id_list={urllib.parse.quote(','.join(chunk))}&max_results={len(chunk)}")
            for elem in found:
                try:
                    item = self._entry(elem)
                    out[item["key"]] = item
                except SourceError:
                    continue
        return out

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        q = urllib.parse.quote(query or "")
        start, total = 0, limit
        while start < min(limit, total):
            params = f"search_query={q}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={min(self.PAGE, limit - start)}"
            for attempt in range(3):  # the API sometimes answers with an error or an empty page: retry uncached
                try:
                    total, page = self._feed(params, cache=attempt == 0)
                except SourceError:
                    page = []
                if page or start >= total:
                    break
                time.sleep(10)
            if not page:
                if start >= total:
                    return
                raise SourceError(f"arXiv returned nothing at {start} of {total} for {query!r}")
            yield from map(self._entry, page)
            start += len(page)


class Zenodo(Source):
    name, label = "zenodo", "Zenodo"
    patterns = [r"^(?:https?://)?zenodo\.org/(?:records?|doi/10\.5281/zenodo\.)/?(\d+)", r"^(?:https?://doi\.org/)?10\.5281/zenodo\.(\d+)$"]

    def _entry(self, d: dict[str, Any], *, key: str | None = None) -> dict[str, Any]:
        m = d.get("metadata", {})
        # Zenodo answers an older version id with the latest concept record. A fetch
        # by the id a citation already uses keeps that id, so the record matches the edge.
        returned = str(d["id"])
        rid = key or returned
        pinned = key is not None and key != returned
        raw_tags = m.get("keywords") or []
        if not isinstance(raw_tags, list):
            raw_tags = [raw_tags] if isinstance(raw_tags, str) else []
        return self.entry(
            rid,
            url=f"https://zenodo.org/records/{rid}" if pinned else (d.get("links", {}).get("self_html") or f"https://zenodo.org/records/{returned}"),
            title=clean(m.get("title")),
            authors=[clean(c.get("name")) for c in m.get("creators", [])],
            summary=trim(m.get("description")),
            tags=[t for t in raw_tags if isinstance(t, str)],
            domain=(m.get("resource_type") or {}).get("type", ""),
            published=iso_date(m.get("publication_date")),
            doi=f"10.5281/zenodo.{rid}" if pinned else d.get("doi", ""),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        return self._entry(get_json(f"https://zenodo.org/api/records/{key}"), key=key)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        import citation_common as CC

        yielded, page = 0, 1
        seen: set[str] = set()
        while yielded < limit:
            params = urllib.parse.urlencode({"q": query or "", "sort": "mostrecent", "size": 25, "page": page})
            hits = get_json(f"https://zenodo.org/api/records?{params}").get("hits", {}).get("hits", [])
            if not hits:
                return
            for d in hits:
                key = str(d["id"])
                if key in seen:
                    continue
                seen.add(key)
                m = d.get("metadata") or {}
                title = clean(m.get("title"))
                authors = [clean(c.get("name")) for c in (m.get("creators") or []) if isinstance(c, dict)]
                desc = trim(m.get("description"))
                lang = str(m.get("language") or "")
                pub = iso_date(m.get("publication_date"))
                if CC.is_suspicious_zenodo_record(title, authors=authors, summary=desc, language=lang, published=pub):
                    continue
                yield self._entry(d)
                yielded += 1
                if yielded >= limit:
                    return
            if len(hits) < 25:
                return
            page += 1


class HuggingFace(Source):
    name, label = "huggingface", "Hugging Face"
    patterns = [r"^(?:https?://)?huggingface\.co/((?:datasets/|spaces/)?[\w.-]+/[\w.-]+)/?$"]

    def key_of(self, m: re.Match[str]) -> str:
        path = m.group(1)
        kind = path.split("/")[0] if path.startswith(("datasets/", "spaces/")) else "models"
        return f"{kind}__{path.removeprefix(kind + '/').replace('/', '__')}"

    def fetch(self, key: str) -> dict[str, Any]:
        kind, rest = key.split("__", 1)
        repo = rest.replace("__", "/", 1)
        d = get_json(f"https://huggingface.co/api/{kind}/{repo}")
        page = "" if kind == "models" else f"{kind}/"
        card = d.get("cardData") or {}
        return self.entry(
            key,
            url=f"https://huggingface.co/{page}{repo}",
            title=repo_title(repo.split("/")[-1]),
            authors=[d.get("author") or repo.split("/")[0]],
            summary=trim(card.get("description") or (d.get("description") if isinstance(d.get("description"), str) else "")),
            tags=[t for t in d.get("tags", []) if ":" not in t][:12],
            domain=kind.rstrip("s"),
            published=iso_date(d.get("createdAt")),
            updated=iso_date(d.get("lastModified")),
        )


class OpenAIMath(Source):
    """github.com/openai/math: manuscripts by an OpenAI model, grouped into result families.

    Read from four files: CONTENTS.md (manuscripts and abstracts by family), overview.tex (each family's
    discipline), lean/formalization.yaml (formalized papers), and history.md (withdrawals). The key drops
    the folder's date, so a revised edition replaces the earlier one.
    """

    name, label, origin = "openai-math", "OpenAI Math", "ai-generated"
    REPO, RAW = "openai/math", "https://raw.githubusercontent.com/openai/math/main"
    # Any branch or commit of the repository, and the community's mirror with its reactions to each paper.
    patterns = [r"^(?:https?://)?(?:github\.com/openai/math/(?:blob|tree)|raw\.githubusercontent\.com/openai/math)/[^/]+/preprints/([^/]+?)(?:/.*)?$",
                r"^(?:https?://)?mathcommunity\.github\.io/oai-math-revised/papers/([^/]+?)(?:/.*)?$"]
    MONTHS = "January February March April May June July August September October November December".split()
    DATED = re.compile(rf"-({'|'.join(MONTHS)})-(\d{{1,2}})-(\d{{4}})$")

    def key_of(self, m: re.Match[str]) -> str:
        return self.DATED.sub("", m.group(1))

    def _date(self, folder: str) -> str:
        m = self.DATED.search(folder)
        return f"{m[3]}-{self.MONTHS.index(m[1]) + 1:02d}-{int(m[2]):02d}" if m else ""

    @staticmethod
    def _norm(title: str) -> str:
        return re.sub(r"[^a-z0-9]", "", title.lower())

    @functools.cached_property
    def catalogue(self) -> dict[str, dict[str, Any]]:
        contents = get_text(f"{self.RAW}/CONTENTS.md", max_age=3600)
        overview = get_text(f"{self.RAW}/overview.tex", max_age=3600)
        lean = get_text(f"{self.RAW}/lean/formalization.yaml", max_age=3600)
        history = get_text(f"{self.RAW}/history.md", max_age=3600)

        discipline, current = {}, ""
        for m in re.finditer(r"\\cataloguesection\{([^}]*)\}\{\d+\}|\\resultentry\{(\d{3})\}", overview):
            if m[1]:
                current = m[1]
            elif current:
                discipline[m[2]] = current
        formalized = set(re.findall(r"id: \.\./preprints/([^/\s]+)/", lean))

        records: dict[str, dict[str, Any]] = {}
        family = family_title = ""
        for block in re.split(r"</td>\s*</tr></tbody>", contents):
            fam = re.search(r"\*\*(\d{3})\.\s+(.+?)\.\*\*", block)
            if fam:
                family, family_title = fam[1], clean(fam[2])
                continue
            # Folder names can contain parentheses ("CAT(0)"), so a link ends at ".pdf)".
            ms = re.search(r"&emsp;\[(.+?)\]\(preprints/([^/]+)/([^/]+?)\.pdf\)\s*(.*)", block, re.S)
            if not ms or not family:
                continue
            folder, file = ms[2], ms[3]
            key = self.DATED.sub("", folder)
            if key in records:  # two editions both listed, or two papers in one folder: keep both
                key = folder if file == "paper" else f"{folder}__{file}"
            records[key] = self.entry(
                key,
                url=f"https://github.com/{self.REPO}/tree/main/preprints/{folder}",
                pdf=f"https://github.com/{self.REPO}/blob/main/preprints/{folder}/{file}.pdf",
                title=clean(ms[1]),
                authors=["OpenAI"],
                summary=trim(ms[4]),
                domain=discipline.get(family, ""),
                published=self._date(folder),
                family=family,
                family_title=family_title,
                formalized=folder in formalized,
            )
        listed = contents.count("&emsp;[")
        if len(records) != listed:
            raise SourceError(f"{self.RAW}/CONTENTS.md lists {listed} manuscripts but {len(records)} were parsed")
        if len(records) < 100:
            raise SourceError(f"{self.RAW}/CONTENTS.md: only {len(records)} manuscripts parsed; the layout may have changed")

        # Withdrawn manuscripts are gone from CONTENTS.md; history.md names them, and their folders remain.
        withdrawn = re.findall(r"^- (.+)$", history.split("**Withdrawals**", 1)[-1].split("**Fixes**", 1)[0], re.M)
        if withdrawn:
            folders = [f["name"] for f in get_json(f"https://api.github.com/repos/{self.REPO}/contents/preprints", max_age=3600)]
            for title in withdrawn:
                hits = sorted(f for f in folders if self._norm(self.DATED.sub("", f)) == self._norm(title))
                if hits:
                    records.setdefault(self.DATED.sub("", hits[-1]), self._withdrawn(hits[-1], title))
        return records

    def _withdrawn(self, folder: str, title: str) -> dict[str, Any]:
        """A withdrawn manuscript, from the withdrawal notice in its folder's README."""
        notice = get_text(f"{self.RAW}/preprints/{folder}/README.md", max_age=3600)
        body = notice.split("## Archived manuscript", 1)[0]
        body = re.sub(r"^#.*$|^OpenAI\s*$|\*\*Withdrawn on [^*]+\*\*", "", body, flags=re.M)
        on = re.search(r"Withdrawn on ([A-Z][a-z]+ \d{1,2}, \d{4})", notice)
        archived = re.search(r"\[Pre-withdrawal PDF\]\((https://[^)]+)\)", notice)
        return self.entry(
            self.DATED.sub("", folder), url=f"https://github.com/{self.REPO}/tree/main/preprints/{folder}", title=clean(title),
            authors=["OpenAI"], published=self._date(folder), withdrawn=True,
            withdrawn_on=dt.datetime.strptime(on[1], "%B %d, %Y").date().isoformat() if on else "",
            pdf=archived[1] if archived else "",
            summary=trim("Withdrawal notice: " + re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        rec = self.catalogue.get(key)
        if not rec:
            raise NotFound(f"openai/math: {key}")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self.catalogue.values())[:limit]


class Palomar(Source):
    """palomar-registry.org: Lean 4 formalizations checked at a pinned commit (CC0 JSON API).

    The full record (one more request) adds provenance: the papers a result formalizes or adapts.
    """

    name, label = "palomar", "Palomar"
    DATA = "https://data.palomar-registry.org"
    patterns = [r"^(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})$", r"^(?:https?://)?data\.palomar-registry\.org/(?:entries|versions)/(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})"]

    def _entry(self, e: dict[str, Any], full: dict[str, Any] | None) -> dict[str, Any]:
        src = e.get("source") or {}
        repo, commit, path = (src.get(k) or "" for k in ("repository", "commit", "project_path"))
        url = f"https://github.com/{repo}/tree/{commit}/{path}".rstrip("/") if repo else f"{self.DATA}/{e['path']}"
        cls = e.get("classification") or {}
        prov = (full or {}).get("provenance") or {}
        sources = [{k: clean(m.get(k)) for k in ("title", "identifier", "relationship")}
                   for m in prov.get("mathematical_sources", []) if m.get("relationship") in ("formalizes", "adapts")][:5]
        review = (full or {}).get("review") or {}
        return self.entry(
            e["id"],
            url=url,
            json=f"{self.DATA}/{e['path']}" if e.get("path") else "",
            title=clean(e.get("title")),
            authors=[clean(a.get("name")) for a in e.get("authors", [])],
            summary=trim(e.get("abstract")),
            domain=(cls.get("arxiv") or [""])[0],
            tags=[*(cls.get("arxiv") or []), *(f"msc:{m}" for m in cls.get("msc2020") or [])],
            published=iso_date(e.get("published_at") or (full or {}).get("first_registered_on")),
            formalized=True,
            verified=e.get("status") == "registered",  # Palomar lists a result once Lean kernels checked it at the pinned commit
            trust=(e.get("trust") or {}).get("level", ""),
            formalizes=sources,
            reviewer_models=review.get("reviewer_models", []),
            repo=f"https://github.com/{repo}" if repo else "",
            commit=commit,
        )

    def _full(self, e: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return get_json(f"{self.DATA}/{e['path']}") if e.get("path") else None
        except (NotFound, SourceError):
            return None

    def fetch(self, key: str) -> dict[str, Any]:
        found = get_json(f"{self.DATA}/api/v1/results?id={key}").get("entries", [])
        if not found:
            raise NotFound(f"Palomar {key}")
        return self._entry(found[0], self._full(found[0]))

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        cursor = None
        while True:
            qs = "order=registered" + (f"&q={urllib.parse.quote(query)}" if query else "") + (f"&cursor={cursor}" if cursor else "")
            page = get_json(f"{self.DATA}/api/v1/results?{qs}", max_age=3600)
            for e in page.get("entries", []):
                yield self._entry(e, self._full(e))
            cursor = page.get("next")
            if not cursor:
                return


AI_NAMES = re.compile(r"\b(Claude|Anthropic|OpenAI|GPT[-\w.]*|Gemini|AlphaProof|AlphaEvolve|Aristotle|Codex|Grok|DeepSeek|Kimi|Qwen)\b", re.I)


class Formalization(Source):
    """Any GitHub project with a formalization.yaml (mathlib-initiative v0.4), e.g. anthropics/formal-math.

    The query names repositories ("owner/repo owner/repo"); the root and each top-level folder are checked.
    AI involvement comes from the file: automation.methods[].models, or AI authors.
    """

    name, label = "lean", "Lean project"
    # Only links to the file itself; other GitHub links are GitHub records.
    patterns = [r"^(?:https?://)?github\.com/([\w.-]+/[\w.-]+)/blob/[^/]+/(?:([\w./-]+?)/)?formalization\.yaml$"]

    def key_of(self, m: re.Match[str]) -> str:
        return m[1].replace("/", "__") + (f"__{m[2].replace('/', '__')}" if m[2] else "")

    def _read(self, repo: str, folder: str) -> dict[str, Any] | None:
        import yaml  # optional dependency, needed only here

        info = get_json(f"https://api.github.com/repos/{repo}")
        branch = info.get("default_branch", "main")
        raw = f"https://raw.githubusercontent.com/{repo}/{branch}/" + (f"{folder}/" if folder else "")
        try:
            doc = yaml.safe_load(get_text(raw + "formalization.yaml")) or {}
        except NotFound:
            doc = None
        if doc is None:  # no catalogue file: the folder's README heading and first paragraph
            try:
                readme = get_text(raw + "README.md")
            except NotFound:
                return None
            head, para = readme_lead(readme)
            doc = {"project": {"name": head or folder, "description": para}}
        proj = doc.get("project") or {}
        models = sorted({str(m) for meth in (doc.get("automation") or {}).get("methods", []) or [] for m in meth.get("models", []) or []})
        authors = [str(a) for a in proj.get("authors", []) or []]
        ai = models or [a for a in authors if AI_NAMES.search(a)]
        papers = [{"title": clean(x.get("title")), "identifier": clean(str(x.get("id", ""))), "relationship": "formalizes"}
                  for x in doc.get("sources", []) or [] if isinstance(x, dict) and x.get("type") in ("article", None)][:5]
        key = f"{repo.replace('/', '__')}__{folder.replace('/', '__')}" if folder else repo.replace("/", "__")
        published = iso_date(proj.get("published") or proj.get("date") or doc.get("date"))
        updated = ""
        if folder and not published:
            try:
                commits = get_json(
                    f"https://api.github.com/repos/{repo}/commits?path={urllib.parse.quote(folder)}&per_page=100",
                    max_age=3600,
                )
            except (NotFound, SourceError):
                commits = []
            if isinstance(commits, list) and commits:
                dates = [
                    iso_date(((c.get("commit") or {}).get("committer") or (c.get("commit") or {}).get("author") or {}).get("date"))
                    for c in commits
                    if isinstance(c, dict)
                ]
                dates = [d for d in dates if d]
                if dates:
                    published = min(dates)
                    updated = max(dates)
        return self.entry(
            key,
            url=f"https://github.com/{repo}/tree/{branch}/{folder}".rstrip("/"),
            title=clean(proj.get("name")) or folder or repo,
            authors=authors or [owner_name(repo.split("/")[0])],
            summary=trim(proj.get("description")),
            published=published or iso_date(info.get("created_at")),
            updated=updated or iso_date(info.get("pushed_at")),
            formalized=True,
            formalizes=papers,
            ai_models=models,
            license=str(proj.get("license") or (info.get("license") or {}).get("spdx_id") or ""),
            repo=f"https://github.com/{repo}",
            **({"origin": "ai-generated"} if ai else {}),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        parts = key.split("__")
        rec = self._read("/".join(parts[:2]), "/".join(parts[2:]))
        if not rec:
            raise NotFound(key)
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        for repo in (query or "").split():
            listing = get_json(f"https://api.github.com/repos/{repo}/contents/")
            names = {f["name"] for f in listing}
            folders = [""] if "formalization.yaml" in names else [f["name"] for f in listing if f["type"] == "dir" and not f["name"].startswith(".")]
            for folder in folders:
                rec = self._read(repo, folder)
                if rec:
                    yield rec


class FormalConjectures(Source):
    """Open problems and conjectures stated in Lean at google-deepmind/formal-conjectures, one record per file.

    A file is taken when it holds a statement tagged `@[category research open]` or `research solved`; the
    record is open while any such statement is. The statement text is the docstring of the first open one, after
    what it relies on: the file's introduction and the docstrings of the definitions above it.
    Docstrings are CC BY 4.0, or CC BY-SA 4.0 where they come from Wikipedia, MathOverflow or the OEIS (README,
    Licensing). arXiv-based files follow each paper's own licence, so their records name no licence; the statement
    kept is the file's docstring, a sentence or two that credits and links the paper.

    The paper or MathOverflow question a file is named after goes under formalizes, and formal_proof links under
    formalizations: each proves one statement of the file, which settles the problem only when its status is solved.
    """

    name, label = "formal-conjectures", "Formal Conjectures"
    REPO = "google-deepmind/formal-conjectures"
    patterns = [r"^(?:https?://)?github\.com/google-deepmind/formal-conjectures/blob/[^/]+/FormalConjectures/([\w./-]+)\.lean$"]
    # Not taken: Erdős problems (erdosproblems.com reserves its content; needs its owner's permission) and Subsets (lists of other files).
    SKIP = ("ErdosProblems", "Subsets")
    SHARE_ALIKE = ("Wikipedia", "Mathoverflow", "OEIS")
    # Folder: the collection it holds, and how a file name gives the problem's number there.
    COLLECTIONS: dict[str, tuple[str, Callable[[str], str]]] = {
        "GreensOpenProblems": ("green", str), "HilbertProblems": ("hilbert", str), "LittProblems": ("litt", str),
        "Kourovka": ("kourovka", lambda s: s.replace("_", ".")), "OEIS": ("oeis", lambda s: f"A{s}"), "Mathoverflow": ("mathoverflow", str),
        "OpenQuantumProblems": ("open-quantum-problems", str), "OptimizationConstants": ("tao-optimization-constants", str),
        "WrittenOnTheWallII": ("written-on-the-wall-ii", lambda s: s.removeprefix("GraphConjecture")), "Millennium": ("millennium", lambda s: ""),
    }
    PREFIX = {"kourovka": "Kourovka Notebook", "oeis": "OEIS"}  # collections whose file headings do not name them
    STATEMENT = re.compile(r"@\[category research (open|solved)\b([^\]]*)\]")
    PROOF = re.compile(r'formal_proof using \w+ at\s+"([^"]+)"')
    DOC = re.compile(r"/--((?:(?!-/).)*)-/\s*(?:set_option [^\n]* in\s*)*$", re.S)  # the docstring that ends right before a statement
    INTRO = re.compile(r"/-!\s*#[^\n]*\n((?:(?!-/|\*References?:?\*|^#).)*)", re.S | re.M)  # the file's opening text, up to its references
    DEFINED = re.compile(r"/--((?:(?!-/).)*)-/\s*(?:@\[[^\]]*\]\s*)*(?:(?:noncomputable|private|protected|public)\s+)*(?:def|abbrev|structure|class|inductive)\b", re.S)

    def _statement(self, lean: str, at: int) -> str:
        """The problem in words: the docstring before position `at`, led by as much of its context as fits a summary."""
        doc, intro = self.DOC.search(lean[:at]), self.INTRO.search(lean)
        said = markdown_text(doc[1]) if doc else ""
        # Escaped text, so < and > in formulas outlast clean(); lengths are close enough for the budget.
        texts = {clean(t): t for t in map(markdown_text, [intro[1] if intro else "", *self.DEFINED.findall(lean[:at])])}
        context = [t for c, t in texts.items() if c and c not in clean(said)]
        while context and sum(len(clean(t)) + 1 for t in context) + len(clean(said)) > SUMMARY_CHARS:
            context.pop(0)
        return trim(" ".join([*context, said]))

    def key_of(self, m: re.Match[str]) -> str:
        return m[1].replace("/", "__")

    def _entry(self, path: str, lean: str) -> dict[str, Any] | None:
        """The record for FormalConjectures/<path>.lean, or None when it states no research problem."""
        found = list(self.STATEMENT.finditer(lean))
        if not found:
            return None
        folder, stem = path.split("/")[0], path.rsplit("/", 1)[-1]
        first = next((m for m in found if m[1] == "open"), found[0])
        head = re.search(r"^# (.+)$", lean, re.M)
        collection, number = "", ""
        if folder in self.COLLECTIONS:
            collection, number = self.COLLECTIONS[folder][0], self.COLLECTIONS[folder][1](stem)
        title = clean(head[1]) if head else stem
        if collection in self.PREFIX:
            title = f"{self.PREFIX[collection]} {number}" + ("" if number in title else f": {title}")
        msc = next((int(n) for m in found for n in re.findall(r"\d+", m[2].partition("AMS")[2]) if int(n) in TX.FROM_MSC), None)
        problem = {"status": first[1], "collection": collection, "number": number}
        # The paper or question that poses the problem, where the folder names it.
        poses = {"Arxiv": f"arXiv:{path.split('/')[1]}" if path.count("/") > 1 else "", "Mathoverflow": f"https://mathoverflow.net/questions/{stem}"}.get(folder)
        return self.entry(
            path.replace("/", "__"),
            url=f"https://github.com/{self.REPO}/blob/main/FormalConjectures/{path}.lean",
            title=title,
            summary=self._statement(lean, first.start()),
            domain=TX.FROM_MSC[msc] if msc else "",
            license="" if folder == "Arxiv" else "CC-BY-SA-4.0" if folder in self.SHARE_ALIKE else "CC-BY-4.0",
            repo=f"https://github.com/{self.REPO}",
            formalized=True,
            formalizes=[{"identifier": poses, "relationship": "formalizes"}] if poses else [],
            formalizations=list(dict.fromkeys(url for m in found for url in self.PROOF.findall(m[2]))),
            problem={k: v for k, v in problem.items() if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        path = key.replace("__", "/")
        rec = self._entry(path, get_text(f"https://raw.githubusercontent.com/{self.REPO}/main/FormalConjectures/{path}.lean"))
        if not rec:
            raise NotFound(f"{key} states no research problem")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Reads the whole repository in one request (its tarball)."""
        with tarfile.open(fileobj=io.BytesIO(get(f"https://api.github.com/repos/{self.REPO}/tarball/main")), mode="r:gz") as tar:
            for member in tar:
                m = re.match(r"[^/]+/FormalConjectures/(.+)\.lean$", member.name)
                if not m or m[1].split("/")[0] in self.SKIP:
                    continue
                rec = self._entry(m[1], tar.extractfile(member).read().decode())  # type: ignore[union-attr]
                if rec:
                    yield rec


class OpenProblemGarden(Source):
    """openproblemgarden.org: a wiki of open problems, mostly graph theory and combinatorics, one record per problem page.

    Its footer distributes the content under the GNU Free Documentation License. The site states no status, so a
    record is open: it is a garden of open problems. About half of what its listings hold is spam posted as problems;
    a page is taken only when it names an author or its statement holds a formula, and the spam has neither.
    """

    name, label = "open-problem-garden", "Open Problem Garden"
    HOME = "https://www.openproblemgarden.org"
    patterns = [r"^(?:https?://)?(?:www\.)?openproblemgarden\.org/op/([\w-]+)/?$"]
    LISTS = ("category/algebra", "category/analysis", "category/combinatorics", "category/geometry", "category/graph_theory", "category/group_theory",
             "category/logic", "category/number_theory_0", "category/pdes", "category/probability", "category/theoretical_computer_science", "topology", "category/unsorted")
    SUBJECT = {"Algebra": "math.RA", "Analysis": "math.CA", "Combinatorics": "math.CO", "Geometry": "math.MG", "Graph Theory": "math.CO", "Group Theory": "math.GR",
               "Logic": "math.LO", "Number Theory": "math.NT", "PDEs": "math.AP", "Probability": "math.PR", "Theoretical Comp. Sci.": "cs.CC", "Topology": "math.GT"}
    ROW = re.compile(r'view-field-node-title"><a href="/op/([\w-]+)">[^<]*</a></td><td[^>]*>(.*?)</td>', re.S)

    @staticmethod
    def _cell(page: str, label: str) -> list[str]:
        """The values in the page's table under a label such as Author(s)."""
        m = re.search(rf'<span class="label">{re.escape(label)}</span>(.*?)</table>', page, re.S)
        return [t for t in (clean(c).strip(" »") for c in re.findall(r"<td>(.*?)</td>", m[1], re.S)) if t] if m else []

    def fetch(self, key: str) -> dict[str, Any]:
        page = get_text(f"{self.HOME}/op/{key}")
        node, title = re.search(r'<div class="node" id="node-(\d+)"', page), re.search(r'<h1 class="title">(.*?)</h1>', page, re.S)
        body = re.search(r'<div class="problem">(.*?)<div class="(?:discussion|related|bibliography|links)">', page, re.S)
        authors = self._cell(page, "Author(s):")
        if not (node and title and body and (authors or "teximage" in body[1])):
            raise NotFound(f"{key} is not a problem page")
        # A formula is an image whose alt text is its TeX, written "$ G $".
        tex = re.sub(r'<img class="teximage"[^>]*alt="\$\s*(.*?)\s*\$"[^>]*>', lambda m: html.escape(f"${html.unescape(m[1])}$"), body[1], flags=re.S)
        prize = re.search(r'<span class="label">Prize:</span>\s*([^<]*)', page)
        problem = {"status": "open", "collection": "open-problem-garden", "number": node[1], "posed_by": [" ".join(reversed(a.split(", ", 1))) for a in authors],
                   "prize": "" if not prize or clean(prize[1]).lower() in ("none", "no") else clean(prize[1])}
        return self.entry(
            key,
            url=f"{self.HOME}/op/{key}",
            title=clean(title[1]),
            summary=trim(tex),
            domain=self.SUBJECT.get((self._cell(page, "Subject:") or [""])[0], ""),
            tags=self._cell(page, "Keywords:")[:12],
            license="GFDL-1.3-or-later",
            problem={k: v for k, v in problem.items() if v},
        )

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Every listed page that is a problem and not yet indexed. A listing row with neither author nor formula may
        still be a problem, so it is read; a row already indexed is not."""
        seen: set[str] = set()
        for path in self.LISTS:
            for n in range(100):
                rows = [key for key, _ in self.ROW.findall(get_text(f"{self.HOME}/{path}?page={n}"))]
                if not set(rows) - seen:  # past the last page the site serves the first again
                    break
                for key in dict.fromkeys(rows):
                    if key in seen or f"{self.name}/{key}" in self.stored:
                        continue
                    seen.add(key)
                    try:
                        yield self.fetch(key)
                    except NotFound:
                        continue
                seen.update(rows)


class UnsolvedMath(Source):
    """Open problems from the UnsolvedMath dataset (ulamai/UnsolvedMath on Hugging Face), one record per published problem.

    The dataset gathers named lists (Oberwolfach reports, AIM workshop lists, the Kourovka Notebook, Kirby's list, Open
    Problem Garden and others). Its statuses and its reworded statements are partly machine-made (README, "machine-generated
    research aids"), so a record says it comes from UnsolvedMath and links the original where the dataset names one. The
    dataset's notes and literature reviews are not taken. Its card licenses the curation CC BY 4.0; source material
    keeps its own terms.
    """

    name, label = "unsolvedmath", "UnsolvedMath"
    DATA = "https://huggingface.co/datasets/ulamai/UnsolvedMath"
    # The dataset has no page per problem, so a record's address is the dataset's with the problem's number.
    patterns = [r"^(?:https?://)?huggingface\.co/datasets/ulamai/UnsolvedMath\?problem=([\w.+-]+)$"]
    SKIP = ("erdos_problems",)  # erdosproblems.com reserves its content; needs its owner's permission
    STATUS = {"open": "open", "partially_solved": "partial", "solved": "solved"}
    # The dataset's sets, under the collection names other sources use for the same lists.
    COLLECTIONS = {
        "green_problems": "green", "hilbert_problems": "hilbert", "kourovka_new_problems_21": "kourovka", "millennium_prize": "millennium",
        "aim_workshop_problem_lists": "aim", "oberwolfach_reports_open_problems": "oberwolfach", "amr_open_problem_lists": "amr",
        "kirby_low_dimensional_topology": "kirby", "opengarden": "open-problem-garden", "smale_problems": "smale", "landau_problems": "landau",
        "darpa_challenges": "darpa", "guy_prime_numbers": "guy", "hardy_littlewood_conjectures": "hardy-littlewood",
    }

    @functools.cache
    def _problems(self) -> dict[str, dict[str, Any]]:
        """Every published problem by its number, from one file of about 80 MB."""
        rows = get_json(f"{self.DATA}/resolve/main/problems.json")
        return {p["problem_number"]: p for p in rows if p.get("published") and (p.get("set") or {}).get("name") not in self.SKIP}

    def _entry(self, p: dict[str, Any]) -> dict[str, Any]:
        number = p["problem_number"]
        collection = self.COLLECTIONS.get((p.get("set") or {}).get("name") or "", "")
        label = number.partition("-")[2]
        by = clean(p.get("proposed_by"))
        problem = {
            "status": self.STATUS.get(p.get("status") or ""), "collection": collection,
            "number": (label.lstrip("0") or "0" if label.isdigit() else label) if collection else "",
            "posed_by": [by] if by and "\\" not in by else [], "posed": p.get("proposed_year") if isinstance(p.get("proposed_year"), int) else None,
            "source": p.get("source_url") or "",
        }
        return self.entry(
            number,
            url=f"{self.DATA}?problem={number}",
            title=clean(p.get("title")),
            summary=trim(p.get("statement")),
            domain=((p.get("category") or {}).get("display_name") or "").lower(),
            license="CC-BY-4.0",
            problem={k: v for k, v in problem.items() if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._problems():
            raise NotFound(key)
        return self._entry(self._problems()[key])

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        for p in self._problems().values():
            if clean(p.get("title")):
                yield self._entry(p)


class IqoqiOqp(Source):
    """IQOQI listing metadata plus separately authored Delphi synopses."""

    name, label = "iqoqi-oqp", "IQOQI Vienna Open Quantum Problems"
    HOME = "https://oqp.iqoqi.oeaw.ac.at"
    LISTS = (("open", "open-quantum-problems", 1), ("solved", "solved-quantum-problems", 2))
    patterns = [r"^(?:https?://)?oqp\.iqoqi\.oeaw\.ac\.at/([a-z0-9-]+)/?(?:[?#].*)?$"]

    def match(self, url: str) -> str | None:
        key = super().match(url)
        return None if key in ("open-quantum-problems", "solved-quantum-problems", "contact", "team", "forum", "forums", "register") else key

    @staticmethod
    @functools.cache
    def synopses() -> dict[str, str]:
        return json.loads(Path(__file__).with_name("iqoqi-synopses.json").read_text(encoding="utf-8"))

    @classmethod
    def with_synopsis(cls, entry: dict[str, Any]) -> dict[str, Any]:
        """Add a Delphi synopsis, not original prose or a change to the catalogue status."""
        summary = cls.synopses().get(entry["key"])
        if not summary:
            return entry
        return {**entry, "summary": entry.get("summary") or summary,
                "problem": {"source": entry["url"], **entry["problem"]}}

    def _listing(self, status: str, path: str, table_id: int) -> Iterator[dict[str, Any]]:
        page = get_text(f"{self.HOME}/{path}")
        table = re.search(rf'<table\b[^>]*\bid="tablepress-{table_id}"[^>]*>(.*?)</table>', page, re.S)
        if not table:
            raise SourceError(f"{self.name}: cannot find the {status} problem table")
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1], re.S):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)
            if not cells:  # column headings
                continue
            if len(cells) != (6 if status == "open" else 7):
                raise SourceError(f"{self.name}: unexpected columns in the {status} problem table")
            number, title = map(clean, cells[:2])
            link = re.search(r'<a\b[^>]*\bhref="([^"]+)"', cells[1])
            url = urllib.parse.urljoin(self.HOME, html.unescape(link[1])) if link else ""
            key = self.match(url)
            if not number.isascii() or not number.isdecimal() or not title or not key:
                raise SourceError(f"{self.name}: malformed row in the {status} problem table")
            yield self.with_synopsis(self.entry(
                key, url=f"{self.HOME}/{key}/", title=title, summary="", license="", domain="quant-ph",
                tags=[clean(cells[-1])] if clean(cells[-1]) else [],
                problem={"status": status, "collection": self.name, "number": number},
            ))

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        records, numbers = {}, set()
        for status, path, table_id in self.LISTS:
            rows = list(self._listing(status, path, table_id))
            if not rows:
                raise SourceError(f"{self.name}: empty {status} problem table")
            for rec in rows:
                key, number = rec["key"], rec["problem"]["number"]
                if key in records or number in numbers:
                    raise SourceError(f"{self.name}: duplicate problem {number} ({key})")
                records[key] = rec
                numbers.add(number)
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        entry = self._catalog().get(key)
        if entry is None:
            raise NotFound(key)
        return entry

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class Qiqc(Source):
    """qiqc-op.com: the Quantum Information and Quantum Computation Open Problem Zoo, a catalog kept by named researchers.

    Its catalog text is CC BY 4.0 only for the records its LICENSING.md lists as confirmed by their authors; earlier
    text waits for that. So a record keeps its statement only when the file lists it, and is otherwise title, status,
    fields and link.
    """

    name, label = "qiqc", "QIQCOP Zoo"
    HOME = "https://qiqc-op.com"
    LICENSING = "https://raw.githubusercontent.com/Naixu-Guo/quantum-open-problems/main/LICENSING.md"
    patterns = [r"^(?:https?://)?qiqc-op\.com/problem/(op_[0-9a-f]{16})(?:/.*)?$", r"^(op_[0-9a-f]{16})$"]
    STATUS = {"Unsolved": "open", "Solved": "solved"}

    @functools.cache
    def _catalog(self) -> tuple[dict[str, dict[str, Any]], frozenset[str]]:
        """Every problem by id, and the ids whose text the licensing file says is confirmed CC BY 4.0."""
        problems = {p["id"]: p for p in get_json(f"{self.HOME}/api/index.json")["problems"]}
        return problems, frozenset(re.findall(r"problems_json/(op_[0-9a-f]{16})\.json", get_text(self.LICENSING)))

    def _entry(self, p: dict[str, Any], licensed: bool) -> dict[str, Any]:
        posed = (p.get("metadata") or {}).get("posed")
        return self.entry(
            p["id"],
            url=p.get("url") or f"{self.HOME}/problem/{p['id']}/",
            json=p.get("json") or "",
            title=clean(p.get("title")),
            summary=trim(p.get("statement")) if licensed else "",
            domain="quant-ph",
            tags=[*(p.get("fields") or []), *(p.get("topics") or [])][:10],
            updated=iso_date(p.get("updated")),
            license="CC-BY-4.0" if licensed else "",
            problem={k: v for k, v in (("status", self.STATUS.get(p.get("status") or "")), ("collection", "qiqc"),
                                       ("posed", int(posed) if str(posed or "").isdigit() else None)) if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        problems, licensed = self._catalog()
        if key not in problems:
            raise NotFound(key)
        return self._entry(problems[key], key in licensed)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        problems, licensed = self._catalog()
        for key, p in problems.items():
            if clean(p.get("title")):
                yield self._entry(p, key in licensed)


class PhysicsOpenProblems(Source):
    """The 84 precise many-body and statistical-physics questions at jgmcm/problems.

    The site's validated data.js is read in one request. PROBLEM is the authoritative full statement; its July
    literature assessment is retained as a check date and provisional evidence, not presented as a current verification.
    """

    name, label = "physics-open-problems", "Physics Open Problems"
    HOME = "https://jgmcm.github.io/problems/"
    DATA = "https://raw.githubusercontent.com/jgmcm/problems/main/data.js"
    patterns = [r"^(?:https?://)?jgmcm\.github\.io/problems/?#problem-(\d{3})$"]

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        page = get_text(self.DATA)
        m = re.search(r"window\.PHYSICS_OPEN_PROBLEMS\s*=\s*(\[.*\]);?\s*$", page, re.S)
        if not m:
            raise SourceError(f"{self.name}: cannot find the generated catalogue")
        try:
            rows = json.loads(m[1])
        except json.JSONDecodeError:
            raise SourceError(f"{self.name}: invalid generated catalogue") from None
        if not rows:
            raise SourceError(f"{self.name}: empty catalogue")
        records = {}
        for p in rows:
            if p["id"] in records:
                raise SourceError(f"{self.name}: duplicate id {p['id']}")
            records[p["id"]] = self._entry(p)
        return records

    @staticmethod
    def _reference(ref: dict[str, Any]) -> dict[str, Any]:
        citation = clean(ref.get("citation"))
        arxiv = re.search(r"arXiv:\s*(\d{4}\.\d{4,5}|[a-z-]+/\d{7})", citation, re.I)
        doi = re.search(r"\b10\.\d{4,9}/[^\s,]+", citation)
        url = f"https://arxiv.org/abs/{arxiv[1]}" if arxiv else f"https://doi.org/{doi[0].rstrip('.')}" if doi else ""
        return {k: v for k, v in (("title", citation), ("url", url), ("role", "reference")) if v}

    def _entry(self, p: dict[str, Any]) -> dict[str, Any]:
        statement = str(p.get("problem") or "").strip()
        if not statement:
            raise SourceError(f"{self.name}:{p.get('id')} has no problem statement")
        checked = ""
        if m := re.match(r"(\d{1,2} [A-Z][a-z]+ \d{4})", p.get("statusChecked") or ""):
            checked = dt.datetime.strptime(m[1], "%d %B %Y").date().isoformat()
        source_status = p.get("status") or ""
        status = {"open": "open", "controversially open": "open", "partial": "partial", "solved": "solved"}.get(source_status)
        if status is None:
            raise SourceError(f"{self.name}:{p.get('id')} has unknown status {source_status!r}")
        return self.entry(
            p["id"],
            url=f"{self.HOME}#problem-{p['id']}", json=self.DATA,
            title=clean(p.get("title")), summary=trim(statement), domain=clean(p.get("area")), tags=p.get("tags") or [],
            license="CC-BY-4.0",
            problem={k: v for k, v in (
                ("statement", statement), ("status", status), ("disputed", source_status == "controversially open" or None),
                ("collection", self.name), ("number", p["id"]),
                ("checked", checked), ("evidence", "provisional literature assessment"),
                ("target", clean(p.get("verificationTarget"))),
                ("references", [self._reference(r) for r in p.get("references") or []]),
                ("related", [f"{self.name}/{key}" for key in p.get("crossReferences") or []]),
            ) if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._catalog():
            raise NotFound(key)
        return self._catalog()[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class PhysicsCommons(Source):
    """OpenRSI Physics Commons: founding problems and its separate frontier/OpenPhysics-Bench tasks.

    Full statements, literature checks, evidence, references, scoped remaining questions and community results come
    from the public JSON. Source-declared aliases resolve to their canonical PC id. Benchmark membership is metadata;
    neither a checker verdict nor a benchmark score changes problem.status.
    """

    name, label = "physics-commons", "Physics Commons"
    HOME = "https://openrsi.foundation/openrsi-physics/"
    DATA = HOME + "data/commons_founding.json"
    OWN_DATA = HOME + "data/commons.json"
    STATUS = {"open": "open", "partially_resolved": "partial", "partial": "partial", "disputed": "open",
              "solved": "solved", "solved by AI": "solved"}

    @staticmethod
    def _pc(number: str | int) -> str:
        digits = str(number).upper().removeprefix("PC-")
        return f"PC-{int(digits):06d}" if digits.isdigit() and int(digits) > 0 else ""

    def match(self, url: str) -> str | None:
        text = url.strip()
        if re.fullmatch(r"PC-\d+", text, re.I):
            return self._pc(text)
        m = re.match(r"^(?:https?://)?openrsi\.foundation/openrsi-physics/#commons/(?:p/)?PC-(\d+)$", text, re.I)
        if m:
            return self._pc(m[1])
        m = re.match(r"^(?:https?://)?openrsi\.foundation/openrsi-physics/#task-([a-z0-9-]+)$", text, re.I)
        return m[1] if m else None

    def _entry(self, p: dict[str, Any], own: bool, fields: dict[str, str], generated: str) -> dict[str, Any]:
        statement = str(p.get("statement") or "").strip()
        if not statement:
            raise SourceError(f"{self.name}:{p.get('id')} has no problem statement")
        key = str(p["id"])
        if not own:
            key = self._pc(key)
        references = []
        for r in p.get("record_sources" if own else "sources") or []:
            title = clean(r.get("title") or r.get("cite") or r.get("venue"))
            year = r.get("year")
            references.append({k: v for k, v in (("title", title), ("url", r.get("url") or ""),
                               ("role", clean(r.get("role")) or "reference"), ("year", year if isinstance(year, int) else None)) if v})
        for r in p.get("settled") or []:
            references.append({k: v for k, v in (("title", clean(r.get("text"))), ("url", r.get("url") or ""),
                               ("role", clean(r.get("locator")) or "evidence")) if v})
        if still_source := p.get("still_open_source"):
            references.append({k: v for k, v in (("title", "Current status evidence"), ("url", still_source.get("url") or ""),
                               ("role", clean(still_source.get("locator")) or "status check")) if v})
        for r in p.get("community_solutions") or []:
            date = iso_date(r.get("date"))
            references.append({k: v for k, v in (("title", trim(r.get("result"), 300)), ("url", r.get("url") or ""),
                               ("role", f"community result ({clean(r.get('status')) or 'accepted'})"),
                               ("year", int(date[:4]) if date else None)) if v})
        references = list({(r.get("title"), r.get("url"), r.get("role"), r.get("year")): r for r in references if r.get("title")}.values())
        remaining = str(p.get("still_open") or "").strip()
        variants = [{"statement": remaining, "source": (p.get("still_open_source") or {}).get("url") or ""}]
        variants = [{k: v for k, v in v.items() if v} for v in variants if remaining and remaining != statement]
        verification = "checker" if own else p.get("verification")
        if p.get("checker_status") == "defective":
            verification = None
        evidence = [str(x) for x in (p.get("evidence"), "published claims disagree" if p.get("status") == "disputed" else "",
                    p.get("status_note"), p.get("community_status"), "checker defective" if p.get("checker_status") == "defective" else "") if x]
        related = [self._pc(r.get("id") or "") for r in p.get("relations") or []]
        status = self.STATUS.get(p.get("status") or "")
        if status is None:
            raise SourceError(f"{self.name}:{key} has unknown status {p.get('status')!r}")
        problem = {k: v for k, v in (
            ("statement", statement), ("status", status),
            ("disputed", p.get("status") == "disputed" or None),
            ("collection", "physics-commons-tasks" if own else self.name), ("number", str(p.get("no") or "")),
            ("posed", p.get("year") if isinstance(p.get("year"), int) else None), ("checked", iso_date(p.get("checked")) or iso_date(generated)),
            ("evidence", "; ".join(dict.fromkeys(evidence))), ("verification", verification),
            ("target", clean(p.get("goal") if own else p.get("checker_scope"))),
            ("benchmark", "OpenPhysics-Bench" if p.get("in_openphysics_bench") else ""),
            ("references", references), ("variants", variants), ("related", [f"{self.name}/{r}" for r in related if r]),
        ) if v}
        return self.entry(
            key, url=f"{self.HOME}{p.get('page') or f'#commons/p/{key}'}", json=self.OWN_DATA if own else self.DATA,
            title=clean(p.get("title")), summary=trim(statement), domain=fields.get(p.get("field"), p.get("field") or ""),
            tags=p.get("tags") or [], license="CC-BY-4.0; Wikipedia-derived material CC-BY-SA-4.0",
            formalized=verification == "lean", problem=problem,
        )

    @functools.cache
    def _catalog(self) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        founding, own = get_json(self.DATA), get_json(self.OWN_DATA)
        if len(founding["problems"]) != founding.get("count") or len(own["problems"]) != own.get("count"):
            raise SourceError(f"{self.name}: catalogue count does not match its rows")
        fields = {f["key"]: f["name"] for f in founding.get("fields") or []}
        redirects = {self._pc(a): self._pc(b) for a, b in (founding.get("redirects") or {}).items()}
        redirects.update({self._pc(p["id"]): self._pc(p["redirect_to"]) for p in founding["problems"] if p.get("redirect_to")})
        records = {}
        for p in founding["problems"]:
            if self._pc(p["id"]) not in redirects:
                rec = self._entry(p, False, fields, founding.get("generated") or "")
                if rec["key"] in records:
                    raise SourceError(f"{self.name}: duplicate id {rec['key']}")
                records[rec["key"]] = rec
        for p in own["problems"]:
            rec = self._entry(p, True, {}, own.get("data_generated") or "")
            if rec["key"] in records:
                raise SourceError(f"{self.name}: duplicate id {rec['key']}")
            records[rec["key"]] = rec
        return records, redirects

    def fetch(self, key: str) -> dict[str, Any]:
        key = self.match(key) or key
        records, redirects = self._catalog()
        seen = set()
        while key in redirects and key not in seen:
            seen.add(key)
            key = redirects[key]
        if key not in records:
            raise NotFound(key)
        return records[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog()[0].values())[:limit]


class OpenQuantumProblems(Source):
    """openquantumproblems.com, distinct from IQOQI Vienna: current literature status and claimed solutions.

    The documented cat-*.js data is read statically, without executing upstream JavaScript. A claimed or announced
    resolution stays open/partial and gets claimed_solved; the catalogue's Lean badge means formalized, not reviewed here.
    """

    name, label = "open-quantum-problems", "Open Quantum Problems"
    HOME = "https://openquantumproblems.com"
    REPO = "https://github.com/jpbruneton/open_quantum_problems"
    RAW = "https://raw.githubusercontent.com/jpbruneton/open_quantum_problems/main/app/data"
    patterns = [r"^(?:https?://)?openquantumproblems\.com/p/([A-Z]+\d+)$"]

    @staticmethod
    def _string(text: str, key: str, default: str = "") -> str:
        m = re.search(rf"(?<![\w])\"?{re.escape(key)}\"?\s*:\s*\"((?:\\.|[^\"\\])*)\"", text)
        return json.loads(f'"{m[1]}"') if m else default

    @staticmethod
    def _balanced(text: str, start: int) -> int:
        pairs = {"[": "]", "{": "}"}
        opener = text[start]
        depth, quote, escaped = 0, "", False
        for i in range(start, len(text)):
            c = text[i]
            if quote:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == quote:
                    quote = ""
                continue
            if c in ('"', "`"):
                quote = c
            elif c == opener:
                depth += 1
            elif c == pairs[opener]:
                depth -= 1
                if depth == 0:
                    return i
        raise SourceError(f"open-quantum-problems: unclosed {opener}")

    @classmethod
    def _array(cls, text: str, key: str) -> str:
        m = re.search(rf"\b{re.escape(key)}\s*[:=]\s*\[", text)
        if not m:
            return ""
        end = cls._balanced(text, m.end() - 1)
        return text[m.end():end]

    @classmethod
    def _objects(cls, text: str) -> Iterator[str]:
        at = 0
        while (start := text.find("{", at)) >= 0:
            end = cls._balanced(text, start)
            yield text[start:end + 1]
            at = end + 1

    @classmethod
    def _template(cls, text: str, key: str) -> str:
        m = re.search(rf"\b{re.escape(key)}:\s*(?:r)?`", text)
        if not m:
            return ""
        end = m.end()
        while (end := text.find("`", end)) >= 0 and text[end - 1] == "\\":
            end += 1
        if end < 0:
            raise SourceError(f"open-quantum-problems: unclosed template {key}")
        return text[m.end():end].replace("${OAI}", "https://github.com/openai/math/blob/1581d4cbdd69a0faf34b2089614fe2a814316a6a/")

    @classmethod
    def _url(cls, obj: str) -> str:
        return cls._string(obj, "url") or cls._template(obj, "url")

    def _entry(self, block: str, category: dict[str, str], checked: str, crossrefs: list[str]) -> dict[str, Any]:
        key = self._string(block, "id")
        statement = self._template(block, "statement")
        if not key or not statement:
            raise SourceError(f"{self.name}:{key or 'unknown'} has no id or statement")
        source_status = self._string(block, "status", "open")
        status = {"open": "open", "improved": "partial", "claimed-solved": "open", "solved": "solved"}.get(source_status)
        if status is None:
            raise SourceError(f"{self.name}:{key} has unknown status {source_status!r}")
        claimed = source_status == "claimed-solved"
        horizon = self._string(block, "horizon")
        references = []
        for section, default_role in (("evidence", "evidence"), ("refs", "reference"), ("catalogues", "catalogue")):
            for obj in self._objects(self._array(block, section)):
                title = clean(self._string(obj, "summary") or self._string(obj, "label") or self._string(obj, "title"))
                url = self._url(obj)
                date = self._string(obj, "date")
                role = self._string(obj, "role") or self._string(obj, "catalogue") or default_role
                note = clean(self._string(obj, "note"))
                references.append({k: v for k, v in (("title", title + (f" — {note}" if note else "")), ("url", url),
                                   ("role", role), ("year", int(date[:4]) if iso_date(date) else None)) if v})
        for obj in crossrefs:
            title = clean(self._string(obj, "title"))
            note = clean(self._string(obj, "note"))
            references.append({k: v for k, v in (("title", title + (f" — {note}" if note else "")), ("url", self._url(obj)),
                               ("role", self._string(obj, "catalogue") or "catalogue")) if v})
        related = [f"{self.name}/{self._string(obj, 'id')}" for obj in self._objects(self._array(block, "relations")) if self._string(obj, "id")]
        for obj in [*self._objects(self._array(block, "catalogues")), *crossrefs]:
            try:
                src, other = detect(self._url(obj))
                if src.name in ("qiqc", "iqoqi-oqp", "formal-conjectures"):
                    related.append(f"{src.name}/{other}")
            except ValueError:
                pass
        # lean is an object, not an array: read its URL directly from the entry when present.
        lean_url = ""
        lean = re.search(r"\blean:\s*(\{)", block)
        if lean:
            lean_url = self._url(block[lean.start(1):self._balanced(block, lean.start(1)) + 1])
        residual = self._template(block, "residual").strip()
        evidence = [x for x in (horizon, "complete solution claimed; independent assessment pending" if claimed else "",
                                "Lean formalization reported; build not rerun by the catalogue" if lean_url else "") if x]
        return self.entry(
            key, url=f"{self.HOME}/p/{key}", repo=self.REPO,
            title=clean(self._string(block, "title")), summary=trim(statement), domain=category["name"], tags=[horizon],
            authors=["Jean-Philippe Bruneton (editor)"], updated=checked, license="CC-BY-4.0", formalized=bool(lean_url),
            formalizations=[lean_url] if lean_url else [],
            problem={k: v for k, v in (
                ("statement", statement), ("status", status), ("claimed_solved", claimed or None),
                ("collection", self.name), ("number", key), ("checked", checked), ("evidence", "; ".join(evidence)),
                ("verification", "lean" if lean_url else ""), ("references", references),
                ("variants", [{"statement": residual}] if residual else []), ("related", list(dict.fromkeys(related))),
            ) if v},
        )

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        aggregator = get_text(f"{self.RAW}/problems.js")
        categories = [{"slug": self._string(o, "slug"), "name": self._string(o, "name")}
                      for o in self._objects(self._array(aggregator, "CATEGORIES"))]
        updates: dict[str, str] = {}
        for obj in self._objects(self._array(aggregator, "LITERATURE_UPDATES")):
            date = self._string(obj, "date")
            for key in re.findall(r'"([A-Z]+\d+)"', self._array(obj, "ids")):
                updates[key] = max(updates.get(key, ""), date)
        cross_text = get_text(f"{self.RAW}/crossrefs.js")
        cross_keys = dict.fromkeys(re.findall(r"^  ([A-Z]+\d+):", cross_text, re.M))
        crossrefs = {key: list(self._objects(self._array(cross_text, key))) for key in cross_keys}
        sitemap = get_text(f"{self.HOME}/sitemap.xml")
        expected = set(re.findall(r"<loc>\s*https://openquantumproblems\.com/p/([A-Z]+\d+)\s*</loc>", sitemap))
        if not expected:
            raise SourceError(f"{self.name}: no problem pages in sitemap")
        records, seen = {}, set()
        for category in categories:
            page = get_text(f"{self.RAW}/cat-{category['slug']}.js")
            starts = list(re.finditer(r'^  \{ id: "[A-Z]+\d+"', page, re.M))
            for i, m in enumerate(starts):
                block = page[m.start():starts[i + 1].start() if i + 1 < len(starts) else len(page)]
                key = self._string(block, "id")
                if key in seen:
                    raise SourceError(f"{self.name}: duplicate id {key}")
                seen.add(key)
                if re.search(r"\barchive:\s*\{", block):
                    continue
                rec = self._entry(block, category, max(self._string(block, "reviewedAt", "2026-09-04"), updates.get(key, "")),
                                  crossrefs.get(key, []))
                if rec["key"] in records:
                    raise SourceError(f"{self.name}: duplicate id {rec['key']}")
                records[rec["key"]] = rec
        if not records:
            raise SourceError(f"{self.name}: empty catalogue")
        if seen != expected:
            raise SourceError(f"{self.name}: data/sitemap mismatch; missing={sorted(expected - seen)}, unexpected={sorted(seen - expected)}")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._catalog():
            raise NotFound(key)
        return self._catalog()[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class IampArchive(Source):
    """Michael Aizenman's 1998–99 IAMP archive: original formulations and contributor attribution.

    The archive's solved.gif markers are retained as historical status. No checked date is invented and every entry
    says that current literature status has not been reviewed by this historical source.
    """

    name, label = "iamp", "IAMP Mathematical Physics Archive"
    HOME = "https://web.math.princeton.edu/~aizenman/OpenProblems_MathPhys/"
    patterns = [r"^(?:https?://)?web\.math\.princeton\.edu/~aizenman/OpenProblems_MathPhys/([\w().-]+)\.html$"]
    ENTRY = re.compile(r"^(\d{4})\.([\w()-]+)$")

    @functools.cache
    def _listings(self) -> dict[str, dict[str, Any]]:
        page = get_text(self.HOME + "OPlist.html")
        records = {}
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.S | re.I):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S | re.I)
            link = re.search(r'href=["\']?([\w().-]+\.html)', row, re.I)
            if len(cells) < 3 or not link or not self.ENTRY.match(link[1][:-5]):
                continue
            key = link[1][:-5]
            records[key] = {"key": key, "title": clean(cells[0]), "authors": [clean(x) for x in re.split(r"\s+and\s+", clean(cells[1]))],
                            "date": clean(cells[2])}
        expected = {name[:-5] for name in re.findall(r'href=["\']?([\w().-]+\.html)', page, re.I) if self.ENTRY.match(name[:-5])}
        if not records or set(records) != expected:
            raise SourceError(f"{self.name}: archive listing format changed or rows are incomplete")
        return records

    def _entry(self, listing: dict[str, Any], page: str) -> dict[str, Any]:
        key = listing["key"]
        title = re.search(r"<h[12]\b[^>]*>.*?</h[12]>", page, re.S | re.I)
        contributed = re.search(r"<h3\b[^>]*>.*?Contributed by:.*?</h3>", page, re.S | re.I)
        if not title or not contributed:
            raise SourceError(f"{self.name}:{key} has no title or contributor")
        text = re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
        start = contributed.end()
        stop = re.search(r"<h[1-4]\b[^>]*>\s*(?:<[^>]+>\s*)*(?:References:|Back to:|Return:|Mail comments|Further discussion)|"
                         r"<h3\b[^>]*>\s*E\.\s*H\.\s*Lieb,\s*Phys|<hr\b[^>]*>\s*<h3\b[^>]*>\s*<ol", text[start:], re.S | re.I)
        end = start + stop.start() if stop else len(text)
        statement = clean(text[start:end])
        if not statement:
            raise SourceError(f"{self.name}:{key} has an empty statement")
        solved = bool(re.search(r"solved\.gif", page, re.I))
        year = 1900 + int(key[:2])
        return self.entry(
            key, url=f"{self.HOME}{key}.html", title=listing["title"], authors=listing["authors"],
            summary=trim(statement), domain="mathematical physics", license="",
            problem={k: v for k, v in (
                ("statement", statement), ("status", "solved" if solved else "open"), ("collection", self.name),
                ("number", key[:4]), ("posed", year), ("evidence", "Historical archive; current literature status not reviewed" +
                 ("; archive carries a solved marker" if solved else "")),
                ("references", [{"title": "Original IAMP archive statement", "url": f"{self.HOME}{key}.html", "role": "posed", "year": year}]),
            ) if v},
        )

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        return {key: self._entry(listing, get_text(f"{self.HOME}{key}.html")) for key, listing in self._listings().items()}

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._listings():
            raise NotFound(key)
        return self._entry(self._listings()[key], get_text(f"{self.HOME}{key}.html"))

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class TNLeanProblems(Source):
    """TNLean's dated tensor-network/many-body reference list, with CertifiedGaps as certificate evidence."""

    name, label = "tnlean", "TNLean Open Problems"
    HOME = "https://github.com/LionSR/TNLean"
    DATA = "https://raw.githubusercontent.com/LionSR/TNLean/main/docs/open_problems.md"
    CERTIFICATES = "https://github.com/LionSR/CertifiedGaps"
    CHECKED = "2026-12-19"

    @staticmethod
    def _cells(row: str) -> list[str]:
        return [c.strip() for c in re.split(r"(?<!\\)\|", row.strip().strip("|"))]

    @staticmethod
    def _status(text: str) -> tuple[str, bool]:
        low = text.lower()
        claimed = "announced" in low
        proved = "proved in the library" in low or "refuted" in low and "library" in low
        open_part = "open" in re.sub(r"\bopen (?:square grids?|chains?)\b", "", low)
        return ("partial" if open_part and (proved or claimed) else "open" if open_part or claimed else "solved" if proved else "open"), claimed

    def _entry(self, key: str, title: str, statement: str, reference: str, status_text: str, peps: bool) -> dict[str, Any]:
        statement = clean(markdown_text(statement))
        status_text = clean(markdown_text(status_text))
        status, claimed = self._status(status_text)
        references = []
        if peps:
            references.append({"title": "Cirac, Garre-Rubio and Pérez-García, Mathematical open problems in projected entangled pair states",
                               "url": "https://arxiv.org/abs/1903.09439", "role": "posed", "year": 2019})
        elif reference:
            references.append({"title": clean(markdown_text(reference)), "role": "posed"})
        urls = re.findall(r"\[[^]]+\]\((https?://[^)]+)\)", reference + " " + status_text)
        for arxiv in re.findall(r"arXiv:(\d{4}\.\d{4,5})", reference + " " + status_text, re.I):
            urls.append(f"https://arxiv.org/abs/{arxiv}")
        for url in dict.fromkeys(urls):
            references.append({"title": url, "url": url, "role": "source"})
        if "gap" in statement.lower():
            references.append({"title": "CertifiedGaps: certificates and spectral-gap bounds", "url": self.CERTIFICATES,
                               "role": "certificates and bounds"})
        references.append({"title": "TNLean library status and declarations", "url": self.DATA, "role": "library status"})
        return self.entry(
            key, url=f"{self.HOME}/blob/main/docs/open_problems.md", repo=self.HOME,
            title=title, summary=trim(statement), domain="quantum many-body physics", tags=["tensor networks"],
            license="Apache-2.0", formalized="library" in status_text.lower(),
            problem={k: v for k, v in (
                ("statement", statement), ("status", status), ("claimed_solved", claimed or None),
                ("collection", "tnlean-peps" if peps else "tnlean-many-body"), ("number", key),
                ("checked", self.CHECKED), ("evidence", status_text),
                ("verification", "lean" if "library" in status_text.lower() else "expert"),
                ("references", references),
            ) if v},
        )

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        page = get_text(self.DATA)
        required = ("Questions of Cirac, Garre-Rubio and Pérez-García", "Spectral gaps of specific models", "Further problems on quantum many-body systems")
        if any(f"## {heading}" not in page for heading in required):
            raise SourceError(f"{self.name}: a documented problem table is missing")
        section, records, statuses = "", {}, {}
        for line in page.splitlines():
            if line.startswith("## "):
                section = clean(line[3:])
                continue
            if not line.startswith("|"):
                continue
            cells = self._cells(line)
            if section == "Questions of Cirac, Garre-Rubio and Pérez-García" and len(cells) == 4 and cells[0].isdigit():
                number = int(cells[0])
                status = cells[3]
                if alias := re.fullmatch(r"As for question (\d+)\.", status):
                    status = statuses.get(int(alias[1]), status)
                statuses[number] = status
                key = f"peps-{number:02d}"
                rec = self._entry(key, f"Cirac–Garre-Rubio–Pérez-García PEPS problem {number}", cells[2], "", status, True)
            elif section in ("Spectral gaps of specific models", "Further problems on quantum many-body systems") and len(cells) == 3 and cells[0] not in ("Problem", "---"):
                statement = clean(markdown_text(cells[0]))
                if "outside the scope" in cells[2].lower():
                    continue
                slug = re.sub(r"[^a-z0-9]+", "-", statement.lower()).strip("-")[:45].strip("-")
                key = f"model-{slug}-{hashlib.sha1(statement.encode()).hexdigest()[:6]}"
                rec = self._entry(key, trim(statement, 120), cells[0], cells[1], cells[2], False)
            else:
                continue
            records[key] = rec
        missing = {f"peps-{i:02d}" for i in range(1, 17)} - records.keys()
        if not records or missing:
            raise SourceError(f"{self.name}: empty reference list or missing PEPS questions {sorted(missing)}")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._catalog():
            raise NotFound(key)
        return self._catalog()[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class AnthropicScience(Source):
    """anthropic.com/science: Anthropic's posts on research done with Claude."""

    name, label = "anthropic-science", "Anthropic Science"
    patterns = [r"^(?:https?://)?(?:www\.)?anthropic\.com/research/([\w-]+)/?$"]

    def fetch(self, key: str) -> dict[str, Any]:
        url = f"https://www.anthropic.com/research/{key}"
        m = MetaParser(get_text(url))
        one = m.one
        return self.entry(
            key, url=url, title=clean(one("og:title") or m.title), authors=["Anthropic"],
            summary=trim(one("og:description") or one("description")), published=iso_date(one("article:published_time")),
        )

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        page = get_text("https://www.anthropic.com/science", max_age=3600)
        keys = list(dict.fromkeys(re.findall(r'href="/research/([a-z0-9-]+)"', page)))
        if not keys:
            raise SourceError("https://www.anthropic.com/science: no posts found; the page layout may have changed")
        for key in keys[:limit]:
            yield self.fetch(key)


class Cogentic(Source):
    """google-research/google-research/cogentic_research_papers: papers written by Cogentic (arXiv:2609.40324),
    Google's agent harness for proof discovery, one folder each.

    The directory's README lists the papers under date headings; each folder's README gives the abstract, either
    under "## Abstract" or as the text before the first heading, and may name the base model.
    """

    name, label, origin = "cogentic", "Cogentic", "ai-generated"
    REPO, DIR = "google-research/google-research", "cogentic_research_papers"
    RAW = f"https://raw.githubusercontent.com/{REPO}/master/{DIR}"
    patterns = [rf"^(?:https?://)?(?:github\.com/{REPO}/(?:blob|tree)/[^/]+|raw\.githubusercontent\.com/{REPO}/[^/]+)/{DIR}/([\w.-]+)(?:/.*)?$"]
    DATE = re.compile(r"^###\s+([A-Z][a-z]+ \d{1,2}, \d{4})\s*$")
    PAPER = re.compile(r"^\*\s+\[\*?(.+?)\*?\]\(([\w.-]+)/?\)\s*\(\[PDF[^\]]*\]\(([^)]+)\)\)")
    MODEL = re.compile(r"(?:using |used (?:an internal version of )?)(Gemini[\w .-]*?)(?: as the base model|\.(?:\s|$)|[,;\n]| and\b)")

    def _entry(self, key: str, folder: str, title: str, pdf: str, published: str, *, shared: bool = False) -> dict[str, Any]:
        readme = get_text(f"{self.RAW}/{folder}/README.md", max_age=3600)
        abstract = re.search(r"^## Abstract\s*$(.*?)(?=^## |\Z)", readme, re.M | re.S)
        lead = re.sub(r"^# .*$", "", re.split(r"^## ", readme, maxsplit=1, flags=re.M)[0], count=1, flags=re.M)
        body = abstract[1] if abstract else lead
        if shared:
            pdf_name = pdf.rstrip("/").rsplit("/", 1)[-1]
            bullet = re.search(rf"^\*\s+[^\n]*{re.escape(pdf_name)}.*?(?=^\*\s+|^## |\Z)", readme, re.M | re.S)
            if bullet:
                body = re.sub(r"\s+", " ", re.sub(r"^\*\s+", "", bullet[0])).strip()
        model = self.MODEL.search(readme)
        pdf_url = pdf if pdf.startswith(("http://", "https://")) else f"https://github.com/{self.REPO}/blob/master/{self.DIR}/{pdf}"
        url = pdf_url if (shared and pdf.startswith(("http://", "https://"))) else f"https://github.com/{self.REPO}/tree/master/{self.DIR}/{folder}"
        formalized = bool(re.search(r"^## Lean 4 Formalization\b", readme, re.M))
        return self.entry(
            key,
            url=url,
            pdf=pdf_url,
            title=clean(title),
            authors=["Google"],
            summary=trim(markdown_text(body)),
            published=published,
            ai_models=[model[1].strip()] if model else [],
            license="CC-BY-4.0" if "(CC-BY-4.0)" in readme else "Apache-2.0",  # the folder's own, else the repository's
            repo=f"https://github.com/{self.REPO}",
            **({"formalized": True} if formalized else {}),
        )

    @functools.cached_property
    def catalogue(self) -> dict[str, dict[str, Any]]:
        rows: list[tuple[str, str, str, str]] = []
        listed, published = 0, ""
        for line in get_text(f"{self.RAW}/README.md", max_age=3600).splitlines():
            if d := self.DATE.match(line):
                published = dt.datetime.strptime(d[1], "%B %d, %Y").date().isoformat()
            elif re.match(r"^\*\s+\[", line):
                listed += 1
                if (p := self.PAPER.match(line)) and published:
                    rows.append((p[2], p[1], p[3], published))
        counts: dict[str, int] = {}
        for folder, *_ in rows:
            counts[folder] = counts.get(folder, 0) + 1
        records: dict[str, dict[str, Any]] = {}
        for folder, title, pdf, pub in rows:
            shared = counts[folder] > 1
            stem = re.sub(r"\.pdf$", "", pdf.rstrip("/").rsplit("/", 1)[-1], flags=re.I)
            key = f"{folder}__{stem}" if shared else folder
            records[key] = self._entry(key, folder, title, pdf, pub, shared=shared)
        if not records or len(records) != listed:
            raise SourceError(f"{self.RAW}/README.md lists {listed} papers but {len(records)} were parsed; the layout may have changed")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        rec = self.catalogue.get(key)
        if not rec:
            raise NotFound(f"{self.REPO}/{self.DIR}: {key}")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self.catalogue.values())[:limit]


class YangMillsGroup(Source):
    """github.com/yang-mills-group: the proofs submitted to the Yang–Mills group, which David Gross chairs at KITP to check
    claimed constructions of four-dimensional gauge theories. One record per original-submission repository.

    Read from the group's index, submissions/README.md: a section heading names the submitter ("## OpenAI submissions"),
    and each table row gives the date received and links the submission. The repository gives the title (its README
    heading, else the index's link text), the summary (its description, else its README's first paragraph), a PDF at
    its root, and whether it holds Lean code. The group's assessments are responses, attached with index.py discuss.
    """

    name, label = "yang-mills-group", "Yang–Mills group"
    ORG = "yang-mills-group"
    patterns = [rf"^(?:https?://)?github\.com/{ORG}/([\w.-]+?)(?:\.git)?(?:/.*)?$"]
    SECTION = re.compile(r"^##\s+(.+?)\s+submissions\s*$")
    ROW = re.compile(rf"^\|\s*([^|]*?)\s*\|\s*\[([^\]]+)\]\(https://github\.com/{ORG}/([\w.-]+)/?\)")
    DAY = re.compile(r"(\d{1,2}) ([A-Z][a-z]+) (\d{4})")

    def _entry(self, repo: str, link_text: str, received: str, submitter: str) -> dict[str, Any]:
        api = f"https://api.github.com/repos/{self.ORG}/{repo}"
        info = get_json(api, max_age=3600)
        files = get_json(f"{api}/contents/", max_age=3600)
        readme = next((f for f in files if f["name"].lower() == "readme.md"), None)
        head, lead = readme_lead(get_text(readme["download_url"], max_age=3600)) if readme else ("", "")
        pdf = next((f["html_url"] for f in files if f["name"].lower().endswith(".pdf")), "")
        day = self.DAY.findall(received)
        return self.entry(
            repo,
            url=info["html_url"],
            repo=info["html_url"],
            pdf=pdf,
            title=clean(markdown_text(head or link_text)),
            authors=[submitter],
            summary=trim(info.get("description") or markdown_text(lead)),
            published=dt.datetime.strptime(" ".join(day[-1]), "%d %B %Y").date().isoformat() if day else "",
            updated=iso_date(info.get("pushed_at")),
            formalized="Lean" in get_json(f"{api}/languages", max_age=3600),
            license=(info.get("license") or {}).get("spdx_id") or "",
        )

    @functools.cached_property
    def catalogue(self) -> dict[str, dict[str, Any]]:
        index = get_text(f"https://raw.githubusercontent.com/{self.ORG}/submissions/main/README.md", max_age=3600)
        records: dict[str, dict[str, Any]] = {}
        submitter = ""
        for line in index.splitlines():
            if s := self.SECTION.match(line):
                submitter = s[1]
            elif (row := self.ROW.match(line)) and submitter and row[3] not in records:
                records[row[3]] = self._entry(row[3], row[2], row[1], submitter)
        if not records:
            raise SourceError(f"github.com/{self.ORG}/submissions: no submissions found; the README layout may have changed")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        rec = self.catalogue.get(key)
        if not rec:
            raise NotFound(f"github.com/{self.ORG}/{key} is not listed as a submission")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self.catalogue.values())[:limit]


class Hexagon(Source):
    """hexagonmath.org: an arXiv-style archive for LLM-assisted mathematics, with a JSON API.

    Records keep the deposit's declarations (authorship, how much a human understood) for readers to judge.
    """

    name, label = "hexagon", "Hexagon"
    API = "https://hexagonmath.org/api/v1/works"
    # The bare form is arXiv's too, so a bare id needs the hexagon: prefix.
    patterns = [r"^(?:https?://)?(?:www\.)?hexagonmath\.org/(?:abs/|pdf/|src/|api/v1/works/)?(\d{4}\.\d{4,5})(?:v\d+)?/?$", r"^hexagon:(\d{4}\.\d{4,5})(?:v\d+)?$"]

    def _entry(self, w: dict[str, Any]) -> dict[str, Any]:
        links = w.get("links") or {}
        formal = [f.get("url") for f in w.get("formalizations") or [] if f.get("url")]
        formal += [w[k] for k in ("mathlibCommitUrl", "palomarUrl", "prove2Url") if w.get(k) and w[k] not in formal]
        return self.entry(
            w["identifier"],
            url=links.get("record") or f"https://hexagonmath.org/abs/{w['identifier']}",
            pdf=links.get("pdf", ""),
            title=clean(w.get("title")),
            authors=[clean(a.get("name")) for a in w.get("authors", [])],
            summary=trim(w.get("abstract")),
            domain=w.get("subject") or "",
            tags=[*(w.get("crossListSubjects") or []), *(f"msc:{m}" for m in w.get("mscCodes") or []), *(w.get("tags") or [])][:12],
            published=iso_date(w.get("publishedAt") or w.get("createdAt")),
            updated=iso_date(w.get("versionCreatedAt")),
            version=w.get("versionNumber"),
            doi=w.get("doi") or "",
            ai_models=[t["name"] for t in w.get("tools") or [] if t.get("name") and t["name"] != "Lean"],
            authorship=w.get("authorshipMode") or "",
            human_understanding=w.get("humanUnderstanding") or "",
            **({"origin": "ai-generated"} if w.get("authorshipMode") != "human" else {}),
            formalized=bool(formal),
            formalizations=formal,
            withdrawn=bool(w.get("withdrawnAt")) or w.get("status") == "withdrawn",
            withdrawn_on=iso_date(w.get("withdrawnAt")),
        )

    def _detail(self, versioned: str) -> dict[str, Any]:
        return get_json(f"{self.API}/{versioned}")["work"]

    def fetch(self, key: str) -> dict[str, Any]:
        try:
            return self._entry(self._detail(key))
        except (NotFound, SourceError):
            pass
        latest = None  # the API may require a version: try v1, v2, ... and keep the last one found
        for v in range(1, 51):
            try:
                latest = self._detail(f"{key}v{v}")
            except NotFound:
                break
        if latest is None:
            raise NotFound(f"Hexagon {key}")
        return self._entry(latest)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Newest first, one record per work. The detail record adds the formalization links the list leaves out."""
        cursor = None
        while True:
            page = get_json(f"{self.API}?limit=100" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""), max_age=3600)
            for w in page.get("works", []):
                try:
                    w = {**w, **self._detail(w["id"].removeprefix("hexagon:"))}
                except (NotFound, SourceError):
                    pass  # the list record is enough to index it
                yield self._entry(w)
            pg = page.get("page") or {}
            cursor = pg.get("next_cursor")
            if not pg.get("has_more") or not cursor:
                return


class AiXivOnline(Source):
    """aixiv.online: open archive for AI-assisted research packets (paper + verifiable repo + agent process).

    Harvests strictly high-signal native submissions (skipping mirrored arXiv/Hexagon/Zenodo records):
    requires a verified public repository, editorial pick, or independent reproduction.
    """

    name, label = "aixiv-online", "aiXiv.online"
    API = "https://aixiv.online/api/v1/papers"
    patterns = [
        r"^(?:https?://)?(?:www\.)?aixiv\.online/(?:abs|pdf|api/v1/papers)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?$",
        r"^aixiv-online:(\d{4}\.\d{4,5})(?:v\d+)?$",
    ]
    _NON_AI_TOOLS = re.compile(
        r"^(?:python|lean(?:\s|$)|mathlib(?:\s|$)|julia|mathematica|sage|sagemath|rust|c\+\+|coq|isabelle)",
        re.I,
    )

    @classmethod
    def _is_reproduced(cls, p: dict[str, Any]) -> bool:
        st = str(p.get("reproduction_status") or "").strip().lower()
        return bool(st) and st not in {"none", "unverified", "unreproduced", "claimed"} and not st.startswith("no ")

    @classmethod
    def _is_high_signal_native(cls, p: dict[str, Any]) -> bool:
        if p.get("kind") != "native" or p.get("withdrawn") or p.get("listed") is False:
            return False
        meta_text = " ; ".join([
            *(clean(a) for a in (p.get("authors") or []) if clean(a)),
            clean(p.get("title")),
            clean(p.get("abstract")),
        ])
        if BLOCKED_VENUE_META_RE.search(meta_text):
            return False
        repo = p.get("repository") if isinstance(p.get("repository"), dict) else {}
        repo_url = str(repo.get("url") or "").strip()
        if repo_url and blocked(repo_url):
            return False
        has_verified_repo = bool(repo_url and repo.get("verified") is True and re.match(r"^https?://", repo_url, re.I))
        return has_verified_repo or bool(p.get("editors_pick")) or cls._is_reproduced(p)

    def _entry(self, p: dict[str, Any]) -> dict[str, Any]:
        aid = re.sub(r"v\d+$", "", str(p.get("aixiv_id") or "").strip(), flags=re.I)
        repo = p.get("repository") if isinstance(p.get("repository"), dict) else {}
        repo_url = str(repo.get("url") or "").strip()
        if not (repo_url and re.match(r"^https?://", repo_url, re.I) and not blocked(repo_url)):
            repo_url = ""
        proc = p.get("ai_process") if isinstance(p.get("ai_process"), dict) else {}
        raw_models = [clean(x) for x in str(proc.get("models") or "").split(",") if clean(x)]
        ai_models = [m for m in raw_models if not self._NON_AI_TOOLS.match(m)][:10]
        has_lean = any(re.search(r"\blean\b", m, re.I) for m in raw_models) or bool(p.get("lean_formalization"))
        contrib = clean(proc.get("contribution_level"))
        is_ai_gen = contrib.lower() in {"ai-authored", "ai-discovered", "ai-derived"}
        ver_m = re.search(r"(\d+)", str(p.get("latest_version") or ""))
        tags = list(dict.fromkeys([
            *(clean(c) for c in (p.get("categories") or []) if clean(c)),
            *([f"msc:{clean(p.get('msc_class'))}"] if clean(p.get("msc_class")) else []),
        ]))[:12]
        return self.entry(
            aid,
            url=clean(p.get("url")) or f"https://aixiv.online/abs/{aid}",
            pdf=clean(p.get("pdf_url")) or f"https://aixiv.online/pdf/{aid}",
            repo=repo_url,
            title=clean(p.get("title")),
            authors=[clean(a) for a in (p.get("authors") or []) if clean(a)],
            summary=trim(p.get("abstract")),
            domain=clean(p.get("primary_category")),
            tags=tags,
            published=iso_date(p.get("published")),
            updated=iso_date(p.get("updated_at")),
            version=int(ver_m[1]) if ver_m else None,
            license=clean(p.get("license")),
            ai_models=ai_models,
            authorship=contrib,
            **({"origin": "ai-generated"} if is_ai_gen else {}),
            formalized=has_lean,
            withdrawn=bool(p.get("withdrawn")),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        p = get_json(f"{self.API}/{urllib.parse.quote(key)}")
        if not isinstance(p, dict) or not p.get("aixiv_id"):
            raise NotFound(f"aixiv-online/{key}")
        if p.get("kind") != "native":
            raise ValueError(f"aixiv-online/{key} is mirrored from another archive; submit the original link instead")
        meta_text = " ; ".join([
            *(clean(a) for a in (p.get("authors") or []) if clean(a)),
            clean(p.get("title")),
            clean(p.get("abstract")),
        ])
        repo = p.get("repository") if isinstance(p.get("repository"), dict) else {}
        repo_url = str(repo.get("url") or "").strip()
        if BLOCKED_VENUE_META_RE.search(meta_text) or (repo_url and blocked(repo_url)):
            raise ValueError(f"not taken: aixiv-online/{key} belongs to a venue this index does not list")
        return self._entry(p)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Yields high-signal native aiXiv.online papers (verified repo, editors' pick, or reproduced)."""
        seen: set[str] = set()
        yielded = 0
        # 1. Independently reproduced native papers first.
        try:
            rep_page = get_json(f"{self.API}?reproduced=1&limit=100", max_age=3600)
            for p in rep_page.get("papers") or []:
                aid = re.sub(r"v\d+$", "", str(p.get("aixiv_id") or "").strip(), flags=re.I)
                if not aid or aid in seen or not self._is_high_signal_native(p):
                    continue
                seen.add(aid)
                yield self._entry(p)
                yielded += 1
                if yielded >= limit:
                    return
        except (SourceError, NotFound):
            pass

        # 2. Paginate native submissions (newest first), keeping verified-repo / editors-pick / reproduced packets.
        offset = 0
        max_scan = max(limit * 10, 2000)
        while offset < max_scan and yielded < limit:
            page = get_json(f"{self.API}?kind=native&limit=100&offset={offset}", max_age=3600)
            batch = page.get("papers") or []
            if not batch:
                return
            for p in batch:
                aid = re.sub(r"v\d+$", "", str(p.get("aixiv_id") or "").strip(), flags=re.I)
                if not aid or aid in seen or not self._is_high_signal_native(p):
                    continue
                seen.add(aid)
                yield self._entry(p)
                yielded += 1
                if yielded >= limit:
                    return
            if len(batch) < 100:
                return
            offset += len(batch)


class Doi(Source):
    """Any DOI, resolved through doi.org content negotiation (Crossref, DataCite, …)."""

    name, label = "doi", "DOI"
    patterns = [r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        return m.group(1).replace("/", "__")

    def fetch(self, key: str) -> dict[str, Any]:
        doi = key.replace("__", "/")
        d = get_json(f"https://doi.org/{urllib.parse.quote(doi, safe='/')}", accept="application/vnd.citationstyles.csl+json")
        parts = ((d.get("issued") or {}).get("date-parts") or [[]])[0]
        return self.entry(
            key,
            url=f"https://doi.org/{doi}",
            title=clean(d.get("title") if isinstance(d.get("title"), str) else (d.get("title") or [""])[0]),
            authors=[clean(f"{a.get('given', '')} {a.get('family', '')}") or clean(a.get("literal")) for a in d.get("author", [])],
            summary=trim(d.get("abstract")),
            domain=d.get("type", ""),
            published="-".join(f"{p:02d}" for p in parts) if len(parts) == 3 else "",
            doi=doi,
        )


def web_key(url: str) -> str:
    """Readable, deterministic key for a web URL: '<host>__<path-slug>' (matching source-fetch.ts webKey)."""
    u = urllib.parse.urlsplit(url.strip())
    host = (u.hostname or "").lower().removeprefix("www.")
    raw = re.sub(r"\.(?:html?|pdf)$", "", u.path.rstrip("/"), flags=re.I)
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    normalized = f"{u.scheme.lower()}://{u.netloc.lower()}{u.path or '/'}{('?' + u.query) if u.query else ''}"
    h = hashlib.sha1(normalized.encode()).hexdigest()[:6]
    if not slug:
        return f"{host}__{h}"
    if u.query or len(slug) > 64:
        return f"{host}__{slug[:57].rstrip('-')}-{h}"
    return f"{host}__{slug}"


class Web(Source):
    """Anything else: the page's own citation_* or Open Graph tags."""

    name, label = "web", "Web"
    patterns = [r"^(https?://\S+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        return web_key(m.group(1))

    def fetch_url(self, url: str) -> dict[str, Any]:
        try:
            result = subprocess.run(["node", "--experimental-strip-types", "site/scripts/read-web.ts"],
                                    cwd=ROOT, input=json.dumps({"url": url}), text=True, capture_output=True, timeout=12)
            if result.returncode or len(result.stdout) > 16_384:
                raise SourceError("bounded webpage retrieval could not complete")
            data = json.loads(result.stdout)
            if isinstance(data, dict) and data.get("error") == "not_found":
                raise NotFound("public webpage not found")
            if not isinstance(data, dict) or data.get("source") != "web" or not data.get("title"):
                raise SourceError("public HTML metadata is unavailable or unsupported")
            return data
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise SourceError("bounded webpage retrieval requires Node.js") from error

    def refetch(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {**self.fetch_url(entry["url"]), "key": entry["key"]}


# The first adapter that matches wins, so specific ones come before GitHub, DOI and Web.
SOURCES: list[Source] = [OpenAIMath(), Palomar(), AnthropicScience(), Cogentic(), YangMillsGroup(), Hexagon(), AiXivOnline(), ArXiv(), Zenodo(), HuggingFace(), Formalization(), FormalConjectures(), OpenQuantumProblems(), TNLeanProblems(), Qiqc(), IqoqiOqp(), PhysicsCommons(), PhysicsOpenProblems(), IampArchive(), OpenProblemGarden(), UnsolvedMath(), GitHub(), Doi(), Web()]
BY_NAME = {s.name: s for s in SOURCES}


# Venues whose listings are mostly pseudoscience or single-author AI paper factories (shared via site/lib/records/blocklist.json).
_BLOCKLIST = json.loads((ROOT / "site" / "lib" / "records" / "blocklist.json").read_text(encoding="utf-8"))
BLOCKED_HOSTS: tuple[str, ...] = tuple(_BLOCKLIST["hosts"])
BLOCKED_GH_OWNERS: frozenset[str] = frozenset(_BLOCKLIST["venue_github_owners"])
BLOCKED_VENUE_META_RE = re.compile(r"\b(?:" + "|".join(_BLOCKLIST["venue_metadata_patterns"]) + r")\b", re.I)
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


def detect(url: str) -> tuple[Source, str]:
    """The adapter and key for a URL or bare ID. Raises ValueError if nothing matches or the venue is blocked."""
    if blocked(url):
        raise ValueError(f"not taken: {url!r} is on a venue this index does not list")
    for s in SOURCES:
        key = s.match(url)
        if key:
            return s, key
    raise ValueError(f"not a URL or a known ID: {url!r}")


TRACKING = re.compile(r"utm_.*|fbclid|gclid|ref|ref_src|r|s|t")  # query parameters that do not identify a page


def identity(url: str) -> str:
    """What a link points at, so two spellings of one link compare equal: its record id, or for any other page its URL
    over https without fragment, tracking parameters or trailing slash (a blog post can be ?p=15979), with X posts
    under x.com."""
    url = urllib.parse.urldefrag(url.strip())[0]
    try:
        src, key = detect(url)
    except ValueError:
        src, key = BY_NAME["web"], ""
    if src.name != "web":
        return f"{src.name}/{key}"
    u = urllib.parse.urlsplit(url)
    host = "x.com" if u.hostname in X_HOSTS else u.hostname or ""
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(u.query) if not TRACKING.fullmatch(k)])
    return urllib.parse.urlunsplit(("https", host, u.path.rstrip("/"), query, ""))


def today() -> str:
    return dt.date.today().isoformat()
