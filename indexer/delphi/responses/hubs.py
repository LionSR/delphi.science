"""Curated non-RSS academic commentary & verification hub strategies (static HTML indexes and GitHub commentary repos)."""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
from pathlib import Path
from typing import Callable, Literal, TypedDict

import delphi.sources.discussion as SD
import delphi.sources.base as SB

from .base import (
    Candidate,
    DiscoveryStrategy,
    SearchContext,
    candidate,
    in_window,
    linked_ids,
    named,
    parse_line_dates,
)
from .feeds import FediverseAccount, YouTubeChannel

SUTHERLAND = "https://math.mit.edu/~drew/"
SERFATY_HUB = "https://serfatysylvia.github.io/AI-proofs-commentary/"


class Hub(TypedDict, total=False):
    name: str
    kind: Literal["html-index", "github-repo"]
    url: str
    repo: str
    author: str
    line_filter: str
    href_pattern: str
    exclude_hrefs: list[str]
    path_pattern: str


def load_hubs(path: Path) -> tuple[list[Hub], list[FediverseAccount]]:
    if not path.exists():
        return [], []
    data = json.loads(path.read_text())
    hubs = data.get("hubs") or []
    fedi = data.get("fediverse") or []
    for h in hubs:
        if not (set(h) <= set(Hub.__annotations__) and isinstance(h.get("name"), str) and h.get("kind") in ("html-index", "github-repo")):
            raise ValueError(f"{path.name}: not a hub entry: {h!r}")
    for f in fedi:
        if not (
            set(f) <= set(FediverseAccount.__annotations__)
            and isinstance(f.get("name"), str)
            and isinstance(f.get("feed"), str)
            and isinstance(f.get("author"), str)
        ):
            raise ValueError(f"{path.name}: not a fediverse entry: {f!r}")
    return hubs, fedi


def load_youtube(path: Path) -> list[YouTubeChannel]:
    """Loads pollable YouTube channels from `media_whitelist.json` (`youtube_channels` with `poll: true`)
    or legacy `hubs.json` (`youtube`)."""
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if "youtube_channels" in data:
        out: list[YouTubeChannel] = []
        for c in data.get("youtube_channels") or []:
            if not c.get("poll", False):
                continue
            if not (isinstance(c.get("name"), str) and isinstance(c.get("channel_id"), str)):
                raise ValueError(f"{path.name}: not a pollable youtube channel entry: {c!r}")
            entry: YouTubeChannel = {"name": c["name"], "channel_id": c["channel_id"]}
            if c.get("author"):
                entry["author"] = str(c["author"])
            out.append(entry)
        return out
    channels = data.get("youtube") or []
    for c in channels:
        if not (
            set(c) <= set(YouTubeChannel.__annotations__)
            and isinstance(c.get("name"), str)
            and isinstance(c.get("channel_id"), str)
            and isinstance(c.get("author", ""), str)
        ):
            raise ValueError(f"{path.name}: not a youtube channel entry: {c!r}")
    return channels


def github_recent_files(repo: str, start: dt.date, end: dt.date, *, max_commits: int = 10) -> dict[str, str]:
    """Maps repo-relative filenames touched in [start, end] to their most recent commit date."""
    q = urllib.parse.urlencode({"since": f"{start.isoformat()}T00:00:00Z", "until": f"{end.isoformat()}T23:59:59Z", "per_page": max_commits})
    commits = SB.get_json(f"https://api.github.com/repos/{repo}/commits?{q}", cache=False)
    touched: dict[str, str] = {}
    for c in (commits if isinstance(commits, list) else [])[:max_commits]:
        sha = c.get("sha")
        cdate = SB.iso_date(((c.get("commit") or {}).get("committer") or (c.get("commit") or {}).get("author") or {}).get("date"))
        if not sha or not in_window(cdate, start, end):
            continue
        try:
            detail = SB.get_json(f"https://api.github.com/repos/{repo}/commits/{sha}", cache=False)
        except (SB.NotFound, SB.SourceError):
            continue
        for f in detail.get("files") or []:
            fn = f.get("filename") or ""
            if fn and f.get("status") != "removed" and fn not in touched:
                touched[fn] = cdate
    return touched


def hub_page_author(hub: Hub, m: SB.MetaParser, title: str) -> str:
    """Extracts the commentator name for a hub subpage (explicit hub author, meta tag, or leading 'Name · ...' title)."""
    if hub.get("author"):
        return hub["author"]
    meta_author = SD.page_author(m)
    if meta_author:
        return meta_author
    parts = re.split(r"\s*[·•|—–]\s*", SB.clean(m.title or title))
    if len(parts) >= 2 and 2 <= len(parts[0].split()) <= 4 and not re.search(r"[:/\d]", parts[0]):
        return parts[0].strip()
    return ""


class HubStrategy(DiscoveryStrategy):
    """Base class for curated non-RSS academic commentary/verification hubs."""

    category = "hub"

    def __init__(self, hub: Hub, *, recent_files_fn: Callable[[str, dt.date, dt.date], dict[str, str]] | None = None):
        self.hub = hub
        self.name = hub["name"]
        self._recent_files_fn = recent_files_fn

    def recent_files(self, repo: str, start: dt.date, end: dt.date) -> dict[str, str]:
        return (self._recent_files_fn or github_recent_files)(repo, start, end)


class HtmlIndexHubStrategy(HubStrategy):
    """Static HTML / GitHub Pages commentary hub with dated index lines or commit-tracked subpages."""

    def find(self, ctx: SearchContext) -> list[Candidate]:
        hub = self.hub
        base = hub["url"]
        index_html = SB.get_text(base, cache=False)
        line_filter = hub.get("line_filter") or ""
        href_re = re.compile(hub["href_pattern"], re.I) if hub.get("href_pattern") else None
        exclude = set(hub.get("exclude_hrefs") or [])
        repo_dates = self.recent_files(hub["repo"], ctx.start, ctx.end) if hub.get("repo") else None
        candidates_hrefs: list[tuple[str, str]] = []
        seen: set[str] = set()
        for line in index_html.splitlines():
            if line_filter and line_filter not in line:
                continue
            fallback_date = ""
            if line_filter:
                dates = parse_line_dates(line, ctx.end)
                if not dates or not any(ctx.start <= d <= ctx.end for d in dates):
                    continue
                fallback_date = max(d for d in dates if d <= ctx.end).isoformat()
            for href in re.findall(r'href=["\']([^"\']+)["\']', line):
                if href.startswith(("http://", "https://", "#", "mailto:")) or href.endswith(".pdf") or href in exclude:
                    continue
                if href_re and not href_re.search(href):
                    continue
                if repo_dates is not None:
                    rel = href.lstrip("./")
                    matched_date = repo_dates.get(rel) or next(
                        (d for fn, d in repo_dates.items() if fn.endswith("/" + rel)),
                        "",
                    )
                    if not matched_date:
                        continue
                    fallback_date = matched_date
                url = urllib.parse.urljoin(base, href)
                if url not in seen:
                    seen.add(url)
                    candidates_hrefs.append((url, fallback_date))
        out: list[Candidate] = []
        where = "math.mit.edu/~drew" if base == SUTHERLAND else (urllib.parse.urlsplit(base).hostname or hub["name"])
        for url, fallback_date in candidates_hrefs:
            try:
                page = SB.get_text(url, cache=False)
            except (SB.NotFound, SB.SourceError):
                continue
            m = SB.MetaParser(page)
            title = SB.clean(m.title or m.h1 or url.rsplit("/", 1)[-1])
            body = SB.clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I))
            day = SB.iso_date(body[:600]) or fallback_date
            if not day or not in_window(day, ctx.start, ctx.end):
                continue
            who = hub_page_author(hub, m, title)
            extra_labs = (
                (" OpenAI" if "openai/math" in page.lower() else "")
                + (" Anthropic Claude" if "anthropic" in page.lower() or "claude" in page.lower() else "")
                + (" DeepMind" if "google-deepmind" in page.lower() else "")
            )
            out.append(
                candidate(
                    url,
                    title,
                    [who or hub["name"]],
                    day,
                    SB.trim(body),
                    where,
                    records=named(page),
                    full=f"{title} {body[:1600]}{extra_labs}",
                    author=who,
                )
            )
        return out


class GitHubRepoHubStrategy(HubStrategy):
    """Curated expository/assessment GitHub repository tracked via recently committed files."""

    def find(self, ctx: SearchContext) -> list[Candidate]:
        hub = self.hub
        repo = hub["repo"]
        path_re = re.compile(hub["path_pattern"], re.I) if hub.get("path_pattern") else None
        touched = self.recent_files(repo, ctx.start, ctx.end)
        if not touched:
            return []
        info = SB.get_json(f"https://api.github.com/repos/{repo}", max_age=3600)
        branch = info.get("default_branch") or "main"
        who = hub.get("author") or repo.split("/")[0]
        out: list[Candidate] = []
        for fn, day in touched.items():
            if path_re and not path_re.search(fn):
                continue
            if fn.lower().endswith(".pdf") and f"{fn[:-4]}.tex" in touched:
                continue  # prefer companion .tex when both updated together
            url = f"https://github.com/{repo}/blob/{branch}/{fn}"
            text = ""
            if not fn.lower().endswith(".pdf"):
                try:
                    text = SB.get_text(f"https://raw.githubusercontent.com/{repo}/{branch}/{fn}", cache=False)[:8000]
                except (SB.NotFound, SB.SourceError):
                    pass
            md_urls = [u.rstrip(".,;:)") for u in re.findall(r"https?://[^\s<>\"'()\[\]`]+", text)]
            title = SB.clean(re.sub(r"[-_]+", " ", fn.rsplit("/", 1)[-1].rsplit(".", 1)[0]))
            out.append(
                candidate(
                    url,
                    f"{hub['name']}: {title}",
                    [who],
                    day,
                    SB.trim(text or title),
                    hub["name"],
                    records=dict.fromkeys([*named(text), *linked_ids(md_urls)]),
                    full=f"{title} {text}",
                    author=who,
                )
            )
        return out


def build_hub_strategy(hub: Hub, *, recent_files_fn: Callable[[str, dt.date, dt.date], dict[str, str]] | None = None) -> HubStrategy:
    """Factory mapping a declarative Hub entry to HtmlIndexHubStrategy or GitHubRepoHubStrategy."""
    if hub["kind"] == "html-index":
        return HtmlIndexHubStrategy(hub, recent_files_fn=recent_files_fn)
    if hub["kind"] == "github-repo":
        return GitHubRepoHubStrategy(hub, recent_files_fn=recent_files_fn)
    raise ValueError(f"unknown hub kind: {hub['kind']!r}")
