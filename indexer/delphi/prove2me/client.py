"""Prove2Me authenticated REST client and cached public HTML catalog/detail fetchers."""

from __future__ import annotations

import concurrent.futures
import hashlib
import http.client
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .parse import parse_catalog_page, parse_mission_detail, parse_theorem_detail
from .urls import (
    API_BASE,
    CACHE_DIR,
    RETRYABLE_STATUSES,
    SITE_BASE,
    USER_AGENT,
    canonical_prove2me_url,
    encode_mission_slug,
)

_CATALOG_INCOMPLETE = False


def _cache_dir(override: Path | None = None) -> Path:
    return CACHE_DIR if override is None else override


def is_catalog_incomplete() -> bool:
    return _CATALOG_INCOMPLETE


# A request that failed, or a reply that is not JSON.
FETCH_ERRORS = (OSError, http.client.HTTPException, ValueError)


class Prove2meClient:
    """Authenticated reader for the Prove2me REST API with pagination, retry, and theorem caching."""

    def __init__(
        self,
        api_key: str,
        *,
        api_base: str = API_BASE,
        timeout: int = 20,
        max_retries: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
        urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self.api_key = api_key.strip()
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self._sleep = sleep_fn
        self._urlopen = urlopen_fn
        self._token = ""
        self._expires_at = 0.0
        self._theorems: dict[str, dict[str, Any] | None] = {}
        self.last_list_truncated = False

    def _retry_delay(self, attempt: int, exc: Exception) -> float:
        if isinstance(exc, urllib.error.HTTPError) and exc.headers:
            retry_after = exc.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(30.0, max(0.5, float(retry_after)))
                except ValueError:
                    pass
        return min(16.0, 0.75 * (2 ** attempt))

    def _open_json(self, req: urllib.request.Request) -> dict[str, Any]:
        for attempt in range(self.max_retries + 1):
            try:
                with self._urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    data = json.loads(raw) if raw.strip() else {}
                    return data if isinstance(data, dict) else {}
            except urllib.error.HTTPError as exc:
                if exc.code in RETRYABLE_STATUSES and attempt < self.max_retries:
                    self._sleep(self._retry_delay(attempt, exc))
                    continue
                raise
            except urllib.error.URLError as exc:
                if attempt < self.max_retries:
                    self._sleep(self._retry_delay(attempt, exc))
                    continue
                raise
        raise RuntimeError("unreachable")

    def _access_token(self, *, force_refresh: bool = False) -> str:
        if not force_refresh and self._token and time.time() < self._expires_at - 60:
            return self._token
        payload = json.dumps({"api_key": self.api_key}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.api_base}/agent/refresh",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        data = self._open_json(req)
        token = str(data.get("access_token") or "").strip()
        if not token:
            raise RuntimeError("Prove2me /agent/refresh returned no access_token")
        self._token = token
        self._expires_at = float(data.get("expires_at") or (time.time() + 3000))
        return self._token

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        qs = f"?{urllib.parse.urlencode(params)}" if params else ""
        url = f"{self.api_base}/{path.lstrip('/')}{qs}"
        for refreshed in (False, True):
            req = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {self._access_token(force_refresh=refreshed)}",
                    "Accept": "application/json",
                    "User-Agent": USER_AGENT,
                },
            )
            try:
                return self._open_json(req)
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and not refreshed:
                    self._token = ""
                    continue
                raise
        raise RuntimeError("unreachable")

    def _paginate(self, path: str, key: str, *, page_size: int = 100, max_pages: int = 20) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        offset = 0
        for _ in range(max_pages):
            data = self.get(path, {"limit": page_size, "offset": offset})
            batch = data.get(key) or []
            if not isinstance(batch, list) or not batch:
                break
            out.extend(item for item in batch if isinstance(item, dict))
            if len(batch) < page_size:
                break
            offset += len(batch)
        return out

    def list_public_missions(self, limit: int = 200) -> list[dict[str, Any]]:
        missions: list[dict[str, Any]] = []
        offset = 0
        page_size = min(100, max(1, limit))
        self.last_list_truncated = False
        while len(missions) < limit:
            data = self.get("missions", {"limit": page_size, "offset": offset})
            batch = data.get("missions") or []
            if not isinstance(batch, list) or not batch:
                break
            for m in batch:
                if isinstance(m, dict) and str(m.get("visibility") or "public").lower() == "public":
                    missions.append(m)
                    if len(missions) >= limit:
                        self.last_list_truncated = True
                        break
            if self.last_list_truncated or len(batch) < page_size:
                break
            offset += len(batch)
        return missions

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        data = self.get(f"missions/{urllib.parse.quote(mission_id, safe='')}")
        if isinstance(data.get("mission"), dict):
            return data["mission"]
        return data if data.get("id") else None

    def mission_resources(self, mission_id: str, *, max_pages: int = 20) -> list[dict[str, Any]]:
        return self._paginate(
            f"missions/{urllib.parse.quote(mission_id, safe='')}/resources",
            "resources",
            page_size=100,
            max_pages=max_pages,
        )

    def mission_milestones(self, mission_id: str, *, max_pages: int = 20) -> list[dict[str, Any]]:
        return self._paginate(
            f"missions/{urllib.parse.quote(mission_id, safe='')}/milestones",
            "milestones",
            page_size=100,
            max_pages=max_pages,
        )

    def milestone_history(self, milestone_id: str) -> list[dict[str, Any]]:
        data = self.get(f"milestones/{urllib.parse.quote(milestone_id, safe='')}/history", {"limit": 20})
        rows = data.get("events") or []
        return [e for e in rows if isinstance(e, dict)]

    def theorem(self, theorem_id: str) -> dict[str, Any] | None:
        tid = str(theorem_id or "").strip()
        if not tid:
            return None
        if tid in self._theorems:
            return self._theorems[tid]
        try:
            data = self.get(f"theorems/{urllib.parse.quote(tid, safe='')}")
            thm = data.get("theorem") if isinstance(data.get("theorem"), dict) else (data if data.get("id") else None)
        except FETCH_ERRORS:
            thm = None
        self._theorems[tid] = thm
        return thm

    def environments(self) -> dict[str, dict[str, Any]]:
        data = self.get("environments")
        envs = data.get("environments") or []
        return {str(e.get("mathlib_rev") or ""): e for e in envs if isinstance(e, dict) and e.get("mathlib_rev")}


def fetch_html(url: str, *, retries: int = 3, timeout: int = 25) -> str | None:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                return None
            if attempt + 1 >= retries:
                return None
            time.sleep(1.5 * (2 ** attempt))
        except (OSError, http.client.HTTPException):
            if attempt + 1 >= retries:
                return None
            time.sleep(1.5 * (2 ** attempt))
    return None


def _cached_fetch_json(cache_path: Path, max_age_s: int, loader: Callable[[], Any]) -> Any:
    if max_age_s > 0 and cache_path.exists():
        if time.time() - cache_path.stat().st_mtime <= max_age_s:
            try:
                return json.loads(cache_path.read_text())
            except (OSError, ValueError):
                pass
    data = loader()
    if data is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data, ensure_ascii=False))
    return data


def fetch_public_catalog(
    mission_types: list[str],
    *,
    workers: int = 6,
    limit_pages: int = 0,
    max_age_s: int = 12 * 3600,
) -> list[dict[str, Any]]:
    """Fetches completed public missions from https://prove2.me/missions across the given mission types."""
    global _CATALOG_INCOMPLETE
    _CATALOG_INCOMPLETE = False
    all_missions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    cdir = _cache_dir()

    for mtype in mission_types:
        def load_page(page: int, _t: str = mtype) -> dict[str, Any] | None:
            url = f"{SITE_BASE}/missions?type={urllib.parse.quote(_t)}&status=completed&page={page}"
            cpath = cdir / "catalog" / f"{_t}_completed_p{page:04d}.json"

            def _fetch() -> dict[str, Any] | None:
                html = fetch_html(url)
                if not html:
                    return None
                ms, cur, total = parse_catalog_page(html)
                return {"page": cur, "total_pages": total, "missions": ms}

            return _cached_fetch_json(cpath, max_age_s, _fetch)

        first = load_page(1)
        if not first:
            _CATALOG_INCOMPLETE = True
            print(f"[prove2me] failed to fetch page 1 for type={mtype}", file=sys.stderr)
            continue
        reported_pages = int(first.get("total_pages") or 1)
        total_pages = min(reported_pages, limit_pages) if limit_pages > 0 else reported_pages
        if limit_pages > 0 and reported_pages > limit_pages:
            _CATALOG_INCOMPLETE = True
        print(f"[prove2me] {mtype}: {total_pages} pages to scan", flush=True)

        pages_data = [first]
        if total_pages > 1:
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {ex.submit(load_page, p): p for p in range(2, total_pages + 1)}
                for fut in concurrent.futures.as_completed(futs):
                    if res := fut.result():
                        pages_data.append(res)
                    else:
                        _CATALOG_INCOMPLETE = True
        if len(pages_data) < total_pages:
            _CATALOG_INCOMPLETE = True

        pages_data.sort(key=lambda d: int(d.get("page") or 0))
        for pdata in pages_data:
            for m in pdata.get("missions") or []:
                mid = str(m.get("id") or "")
                if mid and mid not in seen_ids:
                    seen_ids.add(mid)
                    mname = str(m.get("name") or "")
                    cur_url = str(m.get("url") or "")
                    if mname and (not cur_url or (":" in cur_url.split("/missions/", 1)[-1]) or ("$" in cur_url) or ("_" in mname and "~u" not in cur_url)):
                        m["url"] = canonical_prove2me_url(f"{SITE_BASE}/missions/{encode_mission_slug(mname)}")
                    all_missions.append(m)

    return all_missions


def _mission_detail_cache_path(url: str, cache_dir: Path | None = None) -> Path | None:
    canon = canonical_prove2me_url(url)
    if not canon:
        return None
    h = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:20]
    return _cache_dir(cache_dir) / "mission" / f"{h}.json"


def fetch_mission_detail_cached(url: str, max_age_s: int = 24 * 3600) -> dict[str, Any] | None:
    canon = canonical_prove2me_url(url)
    if not canon:
        return None
    cpath = _mission_detail_cache_path(canon)
    assert cpath is not None
    return _cached_fetch_json(cpath, max_age_s, lambda: parse_mission_detail(html, canon) if (html := fetch_html(canon)) else None)


def fetch_theorem_detail_cached(url: str, max_age_s: int = 24 * 3600) -> dict[str, Any] | None:
    canon = canonical_prove2me_url(url)
    if not canon:
        return None
    h = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:20]
    cpath = _cache_dir() / "theorem" / f"{h}.json"
    return _cached_fetch_json(cpath, max_age_s, lambda: parse_theorem_detail(html, canon) if (html := fetch_html(canon)) else None)
