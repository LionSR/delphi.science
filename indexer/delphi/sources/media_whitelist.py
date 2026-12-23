"""Curated whitelist enforcement for YouTube, podcast, talk, and conference/workshop discussion links.

Gated multi-creator media platforms (YouTube, Vimeo, Spotify, Apple Podcasts, SoundCloud, TikTok,
Bilibili, etc.) are default-deny: links from those hosts are rejected by `discuss` unless they match
an entry in `indexer/media_whitelist.json` or the editor explicitly passes `--allow-unlisted`.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from delphi.core.constants import DATA

DEFAULT_WHITELIST_PATH = DATA / "media_whitelist.json"

VALID_YOUTUBE_TIERS = frozenset({"institute", "researcher", "scicomm", "podcast"})
YOUTUBE_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_YOUTUBE_HOSTS = frozenset({"youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"})
_ARCHIVE_HOSTS = frozenset({
    "arxiv.org",
    "github.com",
    "zenodo.org",
    "hal.science",
    "hexagonmath.org",
    "eprint.iacr.org",
    "doi.org",
})


@dataclass(frozen=True)
class WhitelistVerdict:
    """Result of checking a candidate discussion link against the curated media whitelist."""

    allowed: bool
    gated: bool
    category: str | None = None  # youtube | podcast | conference | None
    tier: str | None = None      # institute | researcher | scicomm | podcast | academic | None
    matched: str | None = None
    reason: str = ""


class MediaWhitelist:
    """In-memory index of `indexer/media_whitelist.json` for fast link validation."""

    def __init__(self, data: dict[str, Any], path: Path | None = None):
        self.path = path or DEFAULT_WHITELIST_PATH
        self.gated_hosts: frozenset[str] = frozenset(
            _norm_host(h) for h in (data.get("gated_media_hosts") or []) if h
        )
        self.academic_tlds: tuple[str, ...] = tuple(
            str(t).strip().lower() for t in (data.get("academic_tlds") or []) if str(t).strip()
        )
        self.conference_hosts: frozenset[str] = frozenset(
            _norm_host(h) for h in (data.get("conferences_and_institutes") or []) if h
        )

        self.youtube_channels: list[dict[str, Any]] = list(data.get("youtube_channels") or [])
        self.yt_by_id: dict[str, dict[str, Any]] = {}
        self.yt_by_handle: dict[str, dict[str, Any]] = {}
        self.yt_by_name: dict[str, dict[str, Any]] = {}
        for ch in self.youtube_channels:
            name = str(ch.get("name") or "").strip()
            tier = str(ch.get("tier") or "").strip().lower()
            cid = str(ch.get("channel_id") or "").strip()
            handle = _norm_handle(ch.get("handle") or "")
            if not name or tier not in VALID_YOUTUBE_TIERS or (not cid and not handle):
                raise ValueError(f"{self.path.name}: invalid youtube_channels entry: {ch!r}")
            if cid and not YOUTUBE_CHANNEL_ID_RE.match(cid):
                raise ValueError(f"{self.path.name}: invalid YouTube channel_id {cid!r} for {name!r}")
            if cid:
                if cid in self.yt_by_id:
                    raise ValueError(f"{self.path.name}: duplicate YouTube channel_id {cid!r}")
                self.yt_by_id[cid] = ch
            if handle:
                if handle in self.yt_by_handle:
                    raise ValueError(f"{self.path.name}: duplicate YouTube handle {handle!r}")
                self.yt_by_handle[handle] = ch
            self.yt_by_name[name.lower()] = ch
            if ch.get("author"):
                self.yt_by_name[str(ch["author"]).strip().lower()] = ch

        self.podcasts: list[dict[str, Any]] = list(data.get("podcasts") or [])
        self.podcast_hosts: dict[str, dict[str, Any]] = {}
        self.podcast_shows: dict[str, dict[str, Any]] = {}
        self.podcast_prefixes: list[tuple[str, dict[str, Any]]] = []
        for pod in self.podcasts:
            pname = str(pod.get("name") or "").strip()
            if not pname:
                raise ValueError(f"{self.path.name}: invalid podcasts entry: {pod!r}")
            for h in pod.get("hosts") or []:
                nh = _norm_host(h)
                if nh:
                    self.podcast_hosts[nh] = pod
            for sn in [pname, *(pod.get("show_names") or [])]:
                key = str(sn).strip().lower()
                if key:
                    self.podcast_shows[key] = pod
            for pref in pod.get("url_prefixes") or []:
                p = str(pref).strip().lower()
                if p:
                    self.podcast_prefixes.append((p, pod))

    def match_youtube(
        self,
        *,
        channel_id: str = "",
        channel_handle: str = "",
        channel_name: str = "",
        allow_name_fallback: bool = False,
    ) -> dict[str, Any] | None:
        """Matches a YouTube channel by verified ID or `@handle`.

        Display-name fallback is disabled by default so an unlisted or unreachable YouTube link
        cannot spoof a whitelisted researcher/institute via `--author` or a copied channel title.
        """
        cid = channel_id.strip()
        handle = _norm_handle(channel_handle)
        if cid and cid in self.yt_by_id:
            return self.yt_by_id[cid]
        if handle and handle in self.yt_by_handle:
            return self.yt_by_handle[handle]
        if cid or handle or not allow_name_fallback:
            return None
        name = channel_name.strip().lower()
        return self.yt_by_name.get(name) if name else None

    def match_conference_host(self, host: str) -> tuple[bool, str | None]:
        """Checks whether a host belongs to a whitelisted institute, conference portal, or academic TLD."""
        nh = _norm_host(host)
        if not nh:
            return False, None
        if nh in self.conference_hosts or any(nh.endswith("." + h) for h in self.conference_hosts):
            return True, "institute"
        if any(nh.endswith(tld) for tld in self.academic_tlds):
            return True, "academic"
        if nh in _ARCHIVE_HOSTS or any(nh.endswith("." + h) for h in _ARCHIVE_HOSTS):
            return True, "archive"
        if nh in self.podcast_hosts or any(nh.endswith("." + h) for h in self.podcast_hosts):
            return True, "podcast"
        return False, None

    def match_podcast(self, url: str, host: str, *, site: str = "", author: str = "", title: str = "") -> dict[str, Any] | None:
        nh = _norm_host(host)
        low_url = url.strip().lower()
        if nh in self.podcast_hosts or any(nh.endswith("." + h) for h in self.podcast_hosts):
            for h, pod in self.podcast_hosts.items():
                if nh == h or nh.endswith("." + h):
                    return pod
        for pref, pod in self.podcast_prefixes:
            if low_url.startswith(pref):
                return pod
        for candidate_label in (site, author):
            key = candidate_label.strip().lower()
            if key and key in self.podcast_shows:
                return self.podcast_shows[key]
        low_title = title.strip().lower()
        if low_title:
            for show_name, pod in self.podcast_shows.items():
                if len(show_name) >= 8 and show_name in low_title:
                    return pod
        return None


def _norm_host(host: str) -> str:
    return host.strip().lower().removeprefix("www.")


def _norm_handle(handle: str) -> str:
    h = handle.strip().lower()
    if not h:
        return ""
    if "youtube.com/" in h:
        h = h.split("youtube.com/", 1)[1].strip("/")
    if h.startswith("@"):
        return h.split("/", 1)[0]
    return ""


def extract_youtube_channel(page: str = "", oembed: dict[str, Any] | None = None) -> tuple[str, str]:
    """Extracts `(channel_id, @handle)` from YouTube watch HTML and/or oEmbed payload."""
    cid = ""
    handle = ""
    if oembed:
        author_url = str(oembed.get("author_url") or "").strip()
        if m := re.search(r"/channel/(UC[A-Za-z0-9_-]{22})", author_url):
            cid = m.group(1)
        handle = _norm_handle(author_url)
    if page:
        if not cid:
            if m := (
                re.search(r'"channelId":"(UC[A-Za-z0-9_-]{22})"', page)
                or re.search(r'"externalId":"(UC[A-Za-z0-9_-]{22})"', page)
                or re.search(r'channel_id=(UC[A-Za-z0-9_-]{22})', page)
            ):
                cid = m.group(1)
        if not handle:
            if m := re.search(r'"canonicalBaseUrl":"(/@[A-Za-z0-9._-]+)"', page):
                handle = m.group(1).lstrip("/").lower()
    return cid, handle


@lru_cache(maxsize=4)
def _load_cached(resolved_path: str, mtime_ns: int) -> MediaWhitelist:
    p = Path(resolved_path)
    return MediaWhitelist(json.loads(p.read_text(encoding="utf-8")), path=p)


def load_media_whitelist(path: Path | None = None) -> MediaWhitelist:
    """Loads and validates `indexer/media_whitelist.json` (cached by path and mtime)."""
    p = (path or DEFAULT_WHITELIST_PATH).resolve()
    return _load_cached(str(p), p.stat().st_mtime_ns)


def is_gated_media_host(host: str, whitelist: MediaWhitelist | None = None) -> bool:
    wl = whitelist or load_media_whitelist()
    nh = _norm_host(host)
    return nh in wl.gated_hosts or any(nh.endswith("." + h) for h in wl.gated_hosts)


def check_media_link(
    url: str,
    *,
    link: dict[str, Any] | None = None,
    channel_id: str = "",
    channel_handle: str = "",
    response_type: str = "",
    strict_youtube_identity: bool = True,
    whitelist: MediaWhitelist | None = None,
) -> WhitelistVerdict:
    """Validates a candidate discussion link against the curated media/podcast/conference whitelist.

    Returns a `WhitelistVerdict`:
      - Non-media links (papers, blogs, forums, X posts) return `allowed=True, gated=False`.
      - YouTube and other gated multi-creator media hosts are default-deny (`gated=True`).
      - Explicit `talk` / `workshop` links on non-gated web hosts require a whitelisted
        conference/institute host or academic TLD.
    """
    wl = whitelist or load_media_whitelist()
    parts = urllib.parse.urlsplit(url.strip())
    host = _norm_host(parts.hostname or "")
    info = link or {}
    rtype = (response_type or str(info.get("type") or "")).strip().lower()

    # 1. YouTube: strictly gated by channel_id / @handle whitelist.
    if host in _YOUTUBE_HOSTS or any(host.endswith("." + h) for h in _YOUTUBE_HOSTS):
        # Channel URL itself can carry channel_id or @handle directly.
        if not channel_id and (m := re.search(r"/channel/(UC[A-Za-z0-9_-]{22})", parts.path)):
            channel_id = m.group(1)
        if not channel_handle:
            channel_handle = _norm_handle(url)
        ch = wl.match_youtube(
            channel_id=channel_id,
            channel_handle=channel_handle,
            channel_name=str(info.get("author") or ""),
            allow_name_fallback=not strict_youtube_identity,
        )
        if ch:
            return WhitelistVerdict(
                allowed=True,
                gated=True,
                category="youtube",
                tier=ch.get("tier"),
                matched=ch["name"],
            )
        who = channel_handle or channel_id or str(info.get("author") or "unknown channel")
        return WhitelistVerdict(
            allowed=False,
            gated=True,
            category="youtube",
            reason=(
                f"unlisted YouTube channel ({who}); add vetted channels to indexer/media_whitelist.json "
                "or pass --allow-unlisted for a verified one-off talk/interview"
            ),
        )

    # 2. Other multi-creator video/podcast platforms (Spotify, Apple Podcasts, Vimeo, TikTok, Bilibili, ...).
    if is_gated_media_host(host, wl):
        pod = wl.match_podcast(
            url,
            host,
            site=str(info.get("site") or ""),
            author=str(info.get("author") or ""),
            title=str(info.get("title") or ""),
        )
        if pod:
            return WhitelistVerdict(
                allowed=True,
                gated=True,
                category="podcast",
                tier="podcast",
                matched=pod["name"],
            )
        return WhitelistVerdict(
            allowed=False,
            gated=True,
            category="podcast",
            reason=(
                f"unlisted media/podcast source on {host}; add vetted shows to indexer/media_whitelist.json "
                "or pass --allow-unlisted"
            ),
        )

    # 3. Dedicated podcast domains (always allowed and tagged).
    if host in wl.podcast_hosts or any(host.endswith("." + h) for h in wl.podcast_hosts):
        pod = wl.match_podcast(url, host)
        return WhitelistVerdict(
            allowed=True,
            gated=True,
            category="podcast",
            tier="podcast",
            matched=pod["name"] if pod else host,
        )

    # 4. Conference / workshop / talk links on general web hosts.
    if rtype in ("talk", "workshop"):
        ok, tier = wl.match_conference_host(host)
        if ok:
            return WhitelistVerdict(
                allowed=True,
                gated=True,
                category="conference",
                tier=tier,
                matched=host,
            )
        return WhitelistVerdict(
            allowed=False,
            gated=True,
            category="conference",
            reason=(
                f"unlisted talk/workshop venue ({host}); add vetted institutes/conferences to "
                "indexer/media_whitelist.json or pass --allow-unlisted"
            ),
        )

    return WhitelistVerdict(allowed=True, gated=False)
