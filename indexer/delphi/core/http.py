"""Disk-cached HTTP client with per-host concurrency caps, rate limiting, retries, and GitHub auth."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from delphi.core.constants import CACHE


def github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


NOT_FOUND = b"__404__"

_active_token: str | None = None


def set_github_token(token: str | None) -> None:
    """Sets the token sent with every api.github.com request that does not pass its own."""
    global _active_token
    _active_token = token


def active_github_token() -> str | None:
    return _active_token


_HOST_LOCKS_GUARD = threading.Lock()
_HOST_SEMS: dict[str, threading.Semaphore] = {}
_HOST_RATE_LOCKS: dict[str, threading.Lock] = {}
_HOST_LAST: dict[str, float] = {}
HOST_CONCURRENCY = {
    "hexagonmath.org": 4,
    "aixiv.online": 4,
    "data.palomar-registry.org": 6,
    "api.github.com": 6,
    "api.openalex.org": 5,
    "arxiv.org": 3,
}
HOST_DELAY = {"arxiv.org": 0.45, "api.openalex.org": 0.12}


def _host_sem(url: str) -> threading.Semaphore:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    with _HOST_LOCKS_GUARD:
        sem = _HOST_SEMS.get(host)
        if sem is None:
            sem = threading.Semaphore(HOST_CONCURRENCY.get(host, 8))
            _HOST_SEMS[host] = sem
        return sem


def _throttle_host(host: str, delay: float) -> None:
    if delay <= 0:
        return
    with _HOST_LOCKS_GUARD:
        lock = _HOST_RATE_LOCKS.setdefault(host, threading.Lock())
    with lock:
        wait = delay - (time.time() - _HOST_LAST.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        _HOST_LAST[host] = time.time()


def cache_path(url: str, bucket: str, cache_root: Path | None = None) -> Path:
    """Where cached_bytes keeps the reply to `url`; a file holding NOT_FOUND records a 404."""
    return (cache_root or CACHE) / bucket / hashlib.sha256(url.encode()).hexdigest()[:24]


def github_graphql(query: str, token: str) -> dict[str, Any]:
    """GitHub's reply to a GraphQL query: `data`, and `errors` for the parts that failed."""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "delphi-citations/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def cached_bytes(
    url: str,
    bucket: str,
    timeout: int = 15,
    retries: int = 4,
    *,
    refresh: bool = False,
    offline: bool = False,
    cache_root: Path | None = None,
    user_agent: str = "delphi-citations/1.0",
    delay: float | None = None,
    token: str | None = None,
) -> bytes | None:
    """Fetches a URL with persistent disk caching, per-host concurrency cap, optional delay, and retry.

    With `offline` it reads the cache only, and `refresh` has no effect."""
    path = cache_path(url, bucket, cache_root)
    if (offline or not refresh) and path.exists():
        raw = path.read_bytes()
        return None if raw == NOT_FOUND else raw
    if offline:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": user_agent}
    tok = _active_token if token is None else token
    if tok and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {tok}"
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    eff_delay = HOST_DELAY.get(host, 0.0) if delay is None else delay
    sem = _host_sem(url)
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            _throttle_host(host, eff_delay)
            with sem:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read()
            path.write_bytes(raw)
            return raw
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                path.write_bytes(NOT_FOUND)
                return None
            if err.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                retry_after = err.headers.get("Retry-After") if err.headers else None
                if retry_after and retry_after.isdigit():
                    ra = float(retry_after)
                    if ra > 60:
                        return None
                    wait = min(20.0, ra)
                else:
                    wait = min(12.0, 1.0 * (2 ** attempt))
                time.sleep(wait)
                continue
            return None
        except (OSError, urllib.error.URLError, TimeoutError):
            if attempt + 1 < retries:
                time.sleep(min(8.0, 0.75 * (2 ** attempt)))
                continue
            return None
    return None


def cached_json(
    url: str,
    bucket: str,
    timeout: int = 12,
    *,
    refresh: bool = False,
    offline: bool = False,
    cache_root: Path | None = None,
    user_agent: str = "delphi-citations/1.0",
    token: str | None = None,
) -> Any:
    raw = cached_bytes(
        url, bucket, timeout=timeout, refresh=refresh, offline=offline, cache_root=cache_root, user_agent=user_agent, token=token,
    )
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None


def cached_text(
    url: str,
    bucket: str,
    timeout: int = 12,
    *,
    refresh: bool = False,
    offline: bool = False,
    cache_root: Path | None = None,
    user_agent: str = "delphi-citations/1.0",
    token: str | None = None,
) -> str | None:
    raw = cached_bytes(
        url, bucket, timeout=timeout, refresh=refresh, offline=offline, cache_root=cache_root, user_agent=user_agent, token=token,
    )
    return raw.decode("utf-8", "replace") if raw else None
