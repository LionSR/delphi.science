#!/usr/bin/env python3
"""Prove2me (https://prove2.me) Lean 4 formal-verification sync adapter for Delphi.

Harvests public Prove2me formalization missions, linked paper resources, goal/milestone proof
statuses, and milestone revision reasons, mapping them into Delphi's `open_index.reproductions`
table with `metrics.kind = "formal"` and direct anchor links to Prove2me missions and theorems.

Epistemic policy:
- Full Lean proof (`status == "Proved"`) -> outcome "reproduced", verified=True, attaches mission URL to formalizations.
- Partial proof (`status == "Open"` with milestones/goals) -> outcome "partial", verified=True when >=1 goal/milestone is proved.
- Formal disproof (`status == "Disproved"` or disproved goal/milestone) or milestone statement-gap event ->
  outcome "discrepancy" with direct links to each disproved theorem / milestone; never auto-flags `records.disputed`
  so editors can distinguish paper errors from formalization statement typos.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import html as html_mod
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

import citation_common as CC
import store

MISSION_URL_RE = re.compile(r"^https?://(?:www\.)?prove2\.me/missions/([^/?#]+)", re.IGNORECASE)
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE_DIR = ROOT / ".cache" / "prove2me"
API_BASE = "https://prove2.me/api/v1"
SITE_BASE = "https://prove2.me"
PROVE2ME_PAPER_ARXIV = "2608.28433"  # Prove2Me's own platform paper, always linked in the site footer.
USER_AGENT = "Delphi.science/1.0 (+https://delphi.science; formal-verification-sync)"

PAPER_SOURCES = frozenset({
    "arxiv", "hexagon", "openai-math", "app", "cogentic", "yang-mills-group",
    "anthropic-science", "zenodo", "doi", "web",
})
PROBLEM_SOURCES = frozenset({
    "formal-conjectures", "unsolvedmath", "open-problem-garden", "iqoqi-oqp",
    "open-quantum-problems", "physics-commons", "physics-open-problems",
    "tnlean", "iamp", "qiqc",
})

NEXT_F_RE = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', re.S)
RSC_TEXT_CHUNK_RE = re.compile(r"(?:^|\n)([0-9a-f]+):T([0-9a-f]+),")
MISSION_HREF_RE = re.compile(r'href="(/missions/[^"?#]+)"')
PAGER_RE = re.compile(r'"Page ",(\d+)," of ",(\d+)')
MISSION_STATUS_RE = re.compile(r'"className":"h-mh-status[^"]*","children":"([^"]+)"')
THEOREM_STATUS_RE = re.compile(r'"className":"h-pedia-status[^"]*","children":"([^"]+)"')
GOAL_TITLE_RE = re.compile(r'"Goal"," · ",\["\$","\$L[^"]+",null,\{"text":"((?:\\.|[^"\\])*)"\}\]')
HTML_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)

ARXIV_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|html)/|arXiv:\s*)(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?",
    re.I,
)
DOI_RE = re.compile(r"(?:doi\.org/|doi:\s*)(10\.\d{4,9}/[^\s\"\\)>,\];]+)", re.I)
HEXAGON_RE = re.compile(r"hexagonmath\.org/abs/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
OPENAI_MATH_RE = re.compile(r"github\.com/openai/math/(?:blob|tree)/[^/\s\"\\)\]]+/([^\s\"\\)\]]+)", re.I)
GITHUB_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
REF_HEADING_RE = re.compile(r"(?m)^#{1,3}\s+References\b")

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is",
    "it", "of", "on", "or", "that", "the", "to", "via", "with", "without", "using",
})

GREEK_MAP = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon",
    "ζ": "zeta", "η": "eta", "θ": "theta", "κ": "kappa", "λ": "lambda",
    "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma",
    "τ": "tau", "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "gamma", "Δ": "delta", "Θ": "theta", "Λ": "lambda", "Ξ": "xi",
    "Π": "pi", "Σ": "sigma", "Φ": "phi", "Ψ": "psi", "Ω": "omega",
}


def _clean(value: Any, limit: int = 240) -> str:
    return CC.clean_text(value, limit)


def encode_mission_slug(name: str) -> str:
    """Encodes a Prove2Me mission name into its canonical URL slug (`~` -> `~t`, `_` -> `~u`, `/` -> `~s`, ` ` -> `_`)."""
    escaped = str(name or "").replace("~", "~t").replace("_", "~u").replace("/", "~s").replace(" ", "_")
    return urllib.parse.quote(escaped, safe="-_.!~*'()")


def decode_mission_slug(slug: str) -> str:
    """Reverses Prove2Me's mission slug encoding back to the raw mission name."""
    raw = urllib.parse.unquote(slug)
    return raw.replace("_", " ").replace("~u", "_").replace("~s", "/").replace("~t", "~")


def canonical_prove2me_url(url: str) -> str:
    """Normalizes a Prove2Me mission or theorem URL (strips query strings/fragments, normalizes host)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    if raw.startswith("/"):
        raw = f"{SITE_BASE}{raw}"
    p = urllib.parse.urlsplit(raw)
    host = p.netloc.lower().removeprefix("www.")
    if host != "prove2.me":
        return ""
    path = p.path.rstrip("/")
    if not (path.startswith("/missions/") or path.startswith("/theorems/")):
        return ""
    return f"{SITE_BASE}{path}"


def prove2me_path_key(url: str) -> str:
    """Stable decoded path key for deduplicating Prove2Me URLs across encoding variants."""
    canon = canonical_prove2me_url(url)
    if not canon:
        return ""
    path = urllib.parse.urlsplit(canon).path
    return urllib.parse.unquote(path).strip("/")


def _mission_url(mission_id: str, mission_name: str = "") -> str:
    if mission_name and re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", mission_id, re.I):
        return f"{SITE_BASE}/missions/{encode_mission_slug(mission_name)}"
    return f"{SITE_BASE}/missions/{urllib.parse.quote(mission_id, safe='')}"


def _theorem_url(theorem_id: str) -> str:
    return f"{SITE_BASE}/theorems/{urllib.parse.quote(theorem_id, safe='')}"




def mission_id_from_url(url: str) -> str:
    """Extracts the mission ID from a https://prove2.me/missions/<id> URL, or empty string."""
    match = MISSION_URL_RE.match(str(url or "").strip())
    if not match:
        return ""
    return urllib.parse.unquote(match.group(1)).strip()


def stale_prove2me_keys(
    existing: list[tuple[str, str]],
    emitted: set[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Returns previously synced (target_id, artifact_url) keys no longer present in a full Prove2me sync."""
    return [key for key in existing if key not in emitted]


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
        except Exception:
            thm = None
        self._theorems[tid] = thm
        return thm

    def environments(self) -> dict[str, dict[str, Any]]:
        data = self.get("environments")
        envs = data.get("environments") or []
        return {str(e.get("mathlib_rev") or ""): e for e in envs if isinstance(e, dict) and e.get("mathlib_rev")}


def extract_target_ids(
    mission: dict[str, Any],
    resources: list[dict[str, Any]],
    *,
    fallback_targets: list[str] | None = None,
) -> list[str]:
    """Resolves canonical Delphi target paper IDs linked to a Prove2me mission via resources, description, or backlinks."""
    targets: list[str] = []
    seen: set[str] = set()

    def _add(url: str = "", raw_text: str = "") -> None:
        tid, _, _ = CC.canonical_target(url=url or None, raw_text=raw_text)
        if tid and tid not in seen and not tid.startswith("web/"):
            seen.add(tid)
            targets.append(tid)

    # Prefer explicit paper resources first, then other resources (code/article links to arXiv/Hexagon/APP).
    ordered = sorted(
        resources,
        key=lambda r: (0 if str(r.get("type") or "").lower() == "paper" else 1),
    )
    for res in ordered:
        url = str(res.get("url") or "").strip()
        text = f"{res.get('title') or ''} {res.get('description') or ''}"
        _add(url=url, raw_text=text)

    if not targets:
        desc = str(mission.get("description") or "")
        for u in CC.URL_RE.findall(desc):
            _add(url=u, raw_text=u)
        if not targets:
            _add(raw_text=desc)

    if not targets and fallback_targets:
        for tid in fallback_targets:
            clean_tid = str(tid or "").strip()
            if clean_tid and clean_tid not in seen:
                seen.add(clean_tid)
                targets.append(clean_tid)
    return targets


def resolve_mission_toolchain(
    goals: list[dict[str, Any]],
    environments: dict[str, dict[str, Any]] | None = None,
    theorem_lookup: Callable[[str], dict[str, Any] | None] | None = None,
) -> tuple[str, str]:
    """Resolves (toolchain, mathlib_rev) from mission goals, optional theorem lookup, and environments map."""
    mathlib_rev = ""
    toolchain = ""
    for g in goals:
        rev = str(g.get("mathlib_rev") or "").strip()
        if rev:
            mathlib_rev = rev
            break
    if not mathlib_rev and theorem_lookup is not None:
        for g in goals:
            tid = str(g.get("theorem_id") or "").strip()
            if not tid:
                continue
            thm = theorem_lookup(tid)
            if isinstance(thm, dict):
                mathlib_rev = str(thm.get("mathlib_rev") or "").strip()
                toolchain = str(thm.get("toolchain") or "").strip()
                if mathlib_rev or toolchain:
                    break
            break  # Only probe the first goal with a theorem_id to avoid extra requests per mission.
    if mathlib_rev and not toolchain:
        env_info = (environments or {}).get(mathlib_rev)
        toolchain = str((env_info or {}).get("toolchain") or "").strip()
    return toolchain, mathlib_rev


def mission_to_reproduction_reports(
    mission: dict[str, Any],
    resources: list[dict[str, Any]],
    milestones: list[dict[str, Any]],
    *,
    milestone_histories: dict[str, list[dict[str, Any]]] | None = None,
    environments: dict[str, dict[str, Any]] | None = None,
    theorem_lookup: Callable[[str], dict[str, Any] | None] | None = None,
    fallback_targets: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Converts one public Prove2me mission into Delphi structured formal-verification report rows."""
    if str(mission.get("visibility") or "public").lower() != "public":
        return []
    mission_id = str(mission.get("id") or "").strip()
    if not mission_id:
        return []
    targets = extract_target_ids(mission, resources, fallback_targets=fallback_targets)
    if not targets:
        return []

    raw_mission_name = str(mission.get("name") or "").strip()
    mission_name = _clean(raw_mission_name or mission_id, 140)
    mission_status = str(mission.get("status") or "Open").strip()
    mission_url = _mission_url(mission_id, raw_mission_name)

    goals = [g for g in (mission.get("goals") or []) if isinstance(g, dict) and not g.get("deprecated_at")]
    proved_goals = sum(1 for g in goals if str(g.get("status") or "") == "Proved")
    disproved_goals = sum(1 for g in goals if str(g.get("status") or "") == "Disproved")
    open_goals = max(0, len(goals) - proved_goals - disproved_goals)

    ms_completed = sum(1 for m in milestones if bool(m.get("completed")))
    ms_disproved = sum(
        1 for m in milestones
        if isinstance(m.get("theorem"), dict) and str(m["theorem"].get("status") or "") == "Disproved"
    )
    if not goals and not milestones:
        return []

    # Collect structured discrepancy entries: formal disproofs + captain-logged milestone statement rejections.
    discrepancies: list[dict[str, str]] = []
    seen_disc: set[str] = set()

    def _add_disc(entry_id: str, title: str, url: str) -> None:
        clean_title = _clean(title, 140)
        if not clean_title or clean_title in seen_disc:
            return
        seen_disc.add(clean_title)
        discrepancies.append({"id": entry_id, "title": clean_title, "url": url})

    for g in goals:
        if str(g.get("status") or "") == "Disproved":
            tid = str(g.get("theorem_id") or "").strip()
            label = _clean(g.get("theorem_title") or g.get("theorem_name") or tid, 110)
            _add_disc(
                f"disproved-{tid}" if tid else f"disproved-{len(discrepancies)}",
                f"Disproved in Lean 4: {label}",
                _theorem_url(tid) if tid else mission_url,
            )

    for ms in milestones:
        thm = ms.get("theorem") if isinstance(ms.get("theorem"), dict) else None
        if thm and str(thm.get("status") or "") == "Disproved":
            tid = str(thm.get("id") or "").strip()
            label = _clean(ms.get("title") or thm.get("theorem_name") or tid, 110)
            _add_disc(
                f"disproved-{tid}" if tid else f"disproved-ms-{ms.get('id', '')}",
                f"Disproved milestone: {label}",
                _theorem_url(tid) if tid else mission_url,
            )
        ms_id = str(ms.get("id") or "").strip()
        for ev in (milestone_histories or {}).get(ms_id) or []:
            reason = _clean(ev.get("reason"), 120)
            changed = {str(f) for f in (ev.get("changed_fields") or [])}
            if reason and (changed & {"theorem_id", "milestone_description"}):
                ms_title = _clean(ms.get("title") or "Milestone", 60)
                _add_disc(
                    f"milestone-{ms_id}-{ev.get('id', '')}",
                    f"{ms_title}: {reason}",
                    mission_url,
                )

    has_disproof = mission_status == "Disproved" or disproved_goals > 0 or ms_disproved > 0
    if has_disproof or discrepancies:
        outcome = "discrepancy"
        verified = has_disproof or proved_goals > 0 or ms_completed > 0
    elif mission_status == "Proved" and (len(goals) > 0 or ms_completed > 0):
        outcome = "reproduced"
        verified = True
    else:
        outcome = "partial"
        verified = proved_goals > 0 or ms_completed > 0

    cov_parts: list[str] = []
    if goals:
        if has_disproof and disproved_goals > 0:
            cov_parts.append(f"{disproved_goals}/{len(goals)} goals disproved in Lean 4 ({proved_goals} proved)")
        elif proved_goals == len(goals):
            cov_parts.append(f"All {len(goals)} {'goal' if len(goals) == 1 else 'goals'} proved in Lean 4")
        else:
            cov_parts.append(f"{proved_goals}/{len(goals)} goals proved in Lean 4")
    if milestones:
        cov_parts.append(f"{ms_completed}/{len(milestones)} milestones completed")
    coverage = _clean(f"{mission_name}: {'; '.join(cov_parts)}" if cov_parts else mission_name, 240)

    toolchain, mathlib_rev = resolve_mission_toolchain(goals, environments, theorem_lookup)

    metrics: dict[str, Any] = {
        "kind": "formal",
        "platform": "prove2me",
        "platform_label": "Prove2me",
        "mission_id": mission_id,
        "mission_name": mission_name,
        "mission_url": mission_url,
        "mission_status": mission_status,
        "goals": {"proved": proved_goals, "disproved": disproved_goals, "open": open_goals, "total": len(goals)},
        "milestones": {"completed": ms_completed, "disproved": ms_disproved, "total": len(milestones)},
    }
    if toolchain:
        metrics["toolchain"] = toolchain
    if mathlib_rev:
        metrics["mathlib_rev"] = mathlib_rev
    if discrepancies:
        metrics["discrepancies"] = discrepancies[:12]

    discrepancy_summary = "; ".join(d["title"] for d in discrepancies[:4])[:480] if discrepancies else ""
    reports: list[dict[str, Any]] = []
    for target_id in targets:
        reports.append({
            "target_id": target_id,
            "source_record_id": None,
            "library_id": None,
            "artifact_url": mission_url,
            "coverage": coverage,
            "outcome": outcome,
            "discrepancy": discrepancy_summary,
            "compute": "",
            "runtime": "",
            "metrics": metrics,
            "source_kind": "manifest",
            "verified": verified,
            # Signals whether the target record itself should gain `formalized=true` / `verified=true`.
            "mark_formalized": proved_goals > 0 or ms_completed > 0 or outcome == "reproduced",
            "mark_verified": outcome == "reproduced" and not has_disproof,
        })
    return reports


def _record_linked_prove2me_missions(c: Any) -> dict[str, list[str]]:
    """Finds Prove2me mission IDs already referenced in indexed records' formalizations[] (e.g. Hexagon prove2Url)."""
    by_mission: dict[str, list[str]] = {}
    rows = c.execute(
        """
        SELECT r.id, elem
        FROM open_index.records r,
             LATERAL jsonb_array_elements_text(
               CASE WHEN jsonb_typeof(r.record->'formalizations') = 'array'
                 THEN r.record->'formalizations' ELSE '[]'::jsonb END
             ) AS elem
        WHERE NOT r.gone AND elem ILIKE '%prove2.me/missions/%'
        """
    ).fetchall()
    for record_id, url in rows:
        mid = mission_id_from_url(url)
        if not mid:
            continue
        lst = by_mission.setdefault(mid, [])
        if record_id not in lst:
            lst.append(record_id)
    return by_mission


def _patch_record_formalization(cur: Any, target_id: str, artifact_url: str, mark_verified: bool) -> bool:
    """Monotonically updates formalized/verified/formalizations on both open_index.records and open_index.entries."""
    cur.execute(
        """
        UPDATE open_index.records
        SET formalized = true,
            verified = verified OR %s,
            record = jsonb_set(
              record || jsonb_build_object('formalized', true)
                || CASE WHEN %s THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
              '{formalizations}',
              CASE
                WHEN jsonb_typeof(record->'formalizations') = 'array'
                     AND (record->'formalizations') @> to_jsonb(ARRAY[%s]::text[])
                  THEN record->'formalizations'
                WHEN jsonb_typeof(record->'formalizations') = 'array'
                  THEN (record->'formalizations') || to_jsonb(ARRAY[%s]::text[])
                ELSE to_jsonb(ARRAY[%s]::text[])
              END
            )
        WHERE id = %s
        """,
        [mark_verified, mark_verified, artifact_url, artifact_url, artifact_url, target_id],
    )
    updated_records = cur.rowcount > 0
    # Mirror into open_index.entries so daily `index.py build` + `load-open-index.ts` preserves formalization flags.
    cur.execute(
        """
        UPDATE open_index.entries
        SET entry = jsonb_set(
              entry || jsonb_build_object('formalized', true)
                || CASE WHEN %s THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
              '{formalizations}',
              CASE
                WHEN jsonb_typeof(entry->'formalizations') = 'array'
                     AND (entry->'formalizations') @> to_jsonb(ARRAY[%s]::text[])
                  THEN entry->'formalizations'
                WHEN jsonb_typeof(entry->'formalizations') = 'array'
                  THEN (entry->'formalizations') || to_jsonb(ARRAY[%s]::text[])
                ELSE to_jsonb(ARRAY[%s]::text[])
              END
            ),
            version = version + 1,
            updated_at = now()
        WHERE id = %s
          AND (
            coalesce((entry->>'formalized')::boolean, false) IS NOT TRUE
            OR (%s AND coalesce((entry->>'verified')::boolean, false) IS NOT TRUE)
            OR NOT (
              jsonb_typeof(entry->'formalizations') = 'array'
              AND (entry->'formalizations') @> to_jsonb(ARRAY[%s]::text[])
            )
          )
        """,
        [
            mark_verified, artifact_url, artifact_url, artifact_url,
            target_id, mark_verified, artifact_url,
        ],
    )
    return updated_records


# ---- Public web-catalog harvester & strict detail-page verifier (no API key required) ----


def norm_title(text: Any) -> str:
    """Normalizes paper and mission titles across LaTeX spacing, Greek symbols, dashes, and punctuation."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = re.sub(r"\\\\\[[^\]]*\]", " ", s)
    s = s.replace("\\\\", " ").replace("`", "")
    for ch, word in GREEK_MAP.items():
        s = s.replace(ch, f" {word} ")
    s = re.sub(
        r"\\(?:mathrm|mathbf|mathcal|mathbb|mathsf|mathit|boldsymbol|boldmath|text|operatorname|rm|bf)\{([^}]*)\}",
        r"\1",
        s,
    )
    s = re.sub(r"\\([a-zA-Z]+)", r" \1 ", s)
    s = s.replace("$", " ")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def strip_mission_qualifier(name: str) -> list[str]:
    """Produces normalized candidate title variants for mission names with `(OpenAI)` or `: Theorem ...` suffixes."""
    variants: list[str] = []
    base = norm_title(name)
    if base:
        variants.append(base)
    trimmed = re.sub(r"\s*\((?:OpenAI|arXiv[^)]*|updated|revised|compact[^)]*)\)\s*$", "", name, flags=re.I).strip()
    if trimmed and trimmed != name:
        nv = norm_title(trimmed)
        if nv and nv not in variants:
            variants.append(nv)
    for sep in (" — ", " – ", ": Theorem ", ": theorem ", ": Main Theorem", ": Corollary ", ": Lemma "):
        if sep in name:
            prefix = name.split(sep, 1)[0].strip()
            np = norm_title(prefix)
            if len(np) >= 28 and len(np.split()) >= 4 and np not in variants:
                variants.append(np)
    return variants


def title_tokens(text: str) -> set[str]:
    return {t for t in norm_title(text).split() if len(t) >= 3 and t not in STOPWORDS}


def author_surnames(authors: list[str] | None) -> list[str]:
    """Extracts normalized non-trivial author surnames for corroborating title matches."""
    out: list[str] = []
    for raw in authors or []:
        s = unicodedata.normalize("NFKD", str(raw or ""))
        s = "".join(ch for ch in s if not unicodedata.combining(ch))
        s = re.sub(r"\([^)]*\)", "", s).strip()
        if not s:
            continue
        if "," in s:
            last = s.split(",", 1)[0].strip()
        else:
            parts = [p for p in re.split(r"\s+", s) if p and not p.endswith(".")]
            last = parts[-1] if parts else ""
        low = re.sub(r"[^a-z0-9-]", "", last.lower())
        if len(low) >= 4 and low not in out:
            out.append(low)
    return out


def decode_next_f(html: str) -> str:
    """Decodes Next.js App Router `self.__next_f.push([1, ...])` RSC payload chunks."""
    out: list[str] = []
    for raw in NEXT_F_RE.findall(html):
        try:
            out.append(json.loads(f'"{raw}"'))
        except Exception:
            continue
    return "".join(out)


def extract_rsc_text_chunks(decoded: str) -> list[str]:
    """Extracts standalone `id:T<hexlen>,<utf8-text>` chunks from a decoded Next.js RSC stream."""
    chunks: list[str] = []
    pos = 0
    while m := RSC_TEXT_CHUNK_RE.search(decoded, pos):
        byte_len = int(m.group(2), 16)
        start = m.end()
        rest = decoded[start:]
        enc = rest.encode("utf-8")
        if byte_len <= len(enc):
            chunk = enc[:byte_len].decode("utf-8", "ignore")
            chunks.append(chunk)
            pos = start + len(chunk)
        else:
            chunks.append(rest)
            break
    return chunks


def parse_catalog_page(html: str) -> tuple[list[dict[str, Any]], int, int]:
    """Parses one public `/missions` HTML page into `(missions, current_page, total_pages)`."""
    decoded = decode_next_f(html)
    missions: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        idx = decoded.find('"mission":{"id":"', pos)
        if idx == -1:
            break
        start = idx + len('"mission":')
        try:
            obj, end = decoder.raw_decode(decoded, start)
            if isinstance(obj, dict) and obj.get("id") and obj.get("name"):
                missions.append(obj)
            pos = end
        except Exception:
            pos = start + 1

    raw_hrefs = [html_mod.unescape(h) for h in MISSION_HREF_RE.findall(html)]
    hrefs: list[str] = []
    for h in raw_hrefs:
        canon = canonical_prove2me_url(h)
        if canon and canon not in hrefs:
            hrefs.append(canon)

    href_by_name: dict[str, str] = {}
    href_by_norm: dict[str, str] = {}
    for h in hrefs:
        slug = urllib.parse.urlsplit(h).path.removeprefix("/missions/")
        decoded_name = decode_mission_slug(slug)
        href_by_name.setdefault(decoded_name.strip().lower(), h)
        href_by_norm.setdefault(norm_title(decoded_name), h)

    for i, m in enumerate(missions):
        name = str(m.get("name") or "")
        url = (
            href_by_name.get(name.strip().lower())
            or href_by_norm.get(norm_title(name))
            or (hrefs[i] if len(hrefs) == len(missions) else "")
        )
        if not url:
            url = f"{SITE_BASE}/missions/{encode_mission_slug(name)}"
        m["url"] = canonical_prove2me_url(url)

    pager = PAGER_RE.search(decoded)
    cur_page, total_pages = (int(pager.group(1)), int(pager.group(2))) if pager else (1, 1)
    return missions, cur_page, total_pages


def _extract_identifiers(text: str) -> dict[str, list[str]]:
    arxivs = list(dict.fromkeys(
        m.group(1).lower() if "/" in m.group(1) else m.group(1)
        for m in ARXIV_RE.finditer(text)
        if m.group(1) != PROVE2ME_PAPER_ARXIV
    ))
    dois = list(dict.fromkeys(
        m.group(1).rstrip(".,;:)]").lower()
        for m in DOI_RE.finditer(text)
    ))
    hexagons = list(dict.fromkeys(m.group(1) for m in HEXAGON_RE.finditer(text)))
    openai_paths = list(dict.fromkeys(m.group(1).rstrip(".,;:)]") for m in OPENAI_MATH_RE.finditer(text)))
    gh_repos = list(dict.fromkeys(m.group(1).lower() for m in GITHUB_REPO_RE.finditer(text)))
    return {
        "arxivs": arxivs,
        "dois": dois,
        "hexagons": hexagons,
        "openai_paths": openai_paths,
        "gh_repos": gh_repos,
    }


def parse_mission_detail(html: str, url: str) -> dict[str, Any]:
    """Parses a public `/missions/<slug>` page into goal statuses, goal titles, and primary/all identifiers."""
    decoded = decode_next_f(html)
    statuses = [s.strip().upper() for s in MISSION_STATUS_RE.findall(decoded) if s.strip()]
    goals: list[str] = []
    for raw_g in GOAL_TITLE_RE.findall(decoded):
        try:
            g = json.loads(f'"{raw_g}"')
        except Exception:
            g = raw_g
        g = _clean(g, 180)
        if g and g not in goals:
            goals.append(g)

    chunks = extract_rsc_text_chunks(decoded)
    goal_doc_texts: list[str] = []
    primary_texts: list[str] = []
    all_texts: list[str] = []
    lean_start_re = re.compile(r"^\s*(?:import|namespace|open|set_option|noncomputable|theorem|lemma|def|/--|/-!)\b")
    for ch in chunks:
        all_texts.append(ch)
        is_markdown_doc = bool(re.search(r"(?m)^##\s+(?:Motivation|Milestones|References|Overview|Goal)\b", ch))
        if not is_markdown_doc and lean_start_re.match(ch) and ("theorem " in ch or "/--" in ch):
            goal_doc_texts.append(ch)
            primary_texts.append(ch)
        else:
            parts = REF_HEADING_RE.split(ch, maxsplit=1)
            primary_texts.append(parts[0])

    all_blob = "\n".join(all_texts) if all_texts else decoded
    primary_blob = "\n".join(primary_texts) if primary_texts else decoded
    goal_blob = "\n".join(goal_doc_texts)

    if not statuses:
        outcome = "unknown"
    elif any(s == "OPEN" for s in statuses):
        outcome = "open"
    elif any(s == "DISPROVED" for s in statuses):
        outcome = "disproved"
    elif all(s == "PROVED" for s in statuses):
        outcome = "proved"
    else:
        outcome = "unknown"

    return {
        "url": canonical_prove2me_url(url),
        "outcome": outcome,
        "goal_statuses": statuses,
        "goals": goals[:5],
        "goal_ids": _extract_identifiers(goal_blob),
        "primary_ids": _extract_identifiers(primary_blob),
        "all_ids": _extract_identifiers(all_blob),
        "full_text": all_blob[:40000],
        "primary_text": primary_blob[:20000],
    }


def parse_theorem_detail(html: str, url: str) -> dict[str, Any]:
    """Parses a public `/theorems/<uuid>` page (for records linking directly to a Prove2Me theorem)."""
    decoded = decode_next_f(html)
    statuses = [s.strip().upper() for s in THEOREM_STATUS_RE.findall(decoded) if s.strip()]
    m_title = HTML_TITLE_RE.search(html)
    title = _clean(html_mod.unescape(m_title.group(1)).removesuffix("· Prove2Me"), 200) if m_title else ""
    if "PROVED" in statuses:
        outcome = "proved"
    elif "DISPROVED" in statuses:
        outcome = "disproved"
    elif "OPEN" in statuses:
        outcome = "open"
    else:
        outcome = "unknown"
    return {
        "url": canonical_prove2me_url(url),
        "title": title,
        "outcome": outcome,
        "statuses": statuses,
    }


def fetch_html(url: str, *, retries: int = 3, timeout: int = 25) -> str | None:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    })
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
        except Exception:
            if attempt + 1 >= retries:
                return None
            time.sleep(1.5 * (2 ** attempt))
    return None


def _cached_fetch_json(cache_path: Path, max_age_s: int, loader) -> Any:
    if max_age_s > 0 and cache_path.exists():
        if time.time() - cache_path.stat().st_mtime <= max_age_s:
            try:
                return json.loads(cache_path.read_text())
            except Exception:
                pass
    data = loader()
    if data is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data, ensure_ascii=False))
    return data


_CATALOG_INCOMPLETE = False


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

    for mtype in mission_types:
        def load_page(page: int, _t: str = mtype) -> dict[str, Any] | None:
            url = f"{SITE_BASE}/missions?type={urllib.parse.quote(_t)}&status=completed&page={page}"
            cpath = CACHE_DIR / "catalog" / f"{_t}_completed_p{page:04d}.json"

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


def _record_arxiv_ids(rec: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    rid = str(rec.get("id") or "")
    if rid.startswith("arxiv/"):
        ids.add(rid[6:])
    for s in rec.get("same_as") or []:
        ss = str(s or "")
        if ss.startswith("arxiv/"):
            ids.add(ss[6:])
    if m := ARXIV_RE.search(str(rec.get("url") or "")):
        ids.add(m.group(1))
    return ids


def _record_hexagon_ids(rec: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    rid = str(rec.get("id") or "")
    if rid.startswith("hexagon/"):
        ids.add(rid[8:])
    for s in rec.get("same_as") or []:
        ss = str(s or "")
        if ss.startswith("hexagon/"):
            ids.add(ss[8:])
    return ids


def _record_doi(rec: dict[str, Any]) -> str:
    raw = str(rec.get("doi") or "").strip().lower()
    raw = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw)
    raw = re.sub(r"^doi:", "", raw).strip()
    if raw:
        return raw
    rid = str(rec.get("id") or "")
    if rid.startswith("doi/"):
        return rid[4:].replace("__", "/").lower()
    return ""


def build_record_index(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_id: dict[str, dict[str, Any]] = {}
    by_arxiv: dict[str, list[str]] = {}
    by_hexagon: dict[str, list[str]] = {}
    by_doi: dict[str, list[str]] = {}
    by_p2m_key: dict[str, list[str]] = {}
    by_norm_title: dict[str, list[str]] = {}
    ai_venue_tokens: list[tuple[str, set[str]]] = []

    for rec in records:
        rid = str(rec.get("id") or "")
        src = str(rec.get("source") or "")
        if not rid or rec.get("gone"):
            continue
        if src not in PAPER_SOURCES and src not in PROBLEM_SOURCES:
            continue
        by_id[rid] = rec
        for aid in _record_arxiv_ids(rec):
            by_arxiv.setdefault(aid, []).append(rid)
        for hid in _record_hexagon_ids(rec):
            by_hexagon.setdefault(hid, []).append(rid)
        if doi := _record_doi(rec):
            by_doi.setdefault(doi, []).append(rid)
        for u in rec.get("formalizations") or []:
            if pk := prove2me_path_key(str(u)):
                by_p2m_key.setdefault(pk, []).append(rid)
        nt = norm_title(rec.get("title") or "")
        if len(nt) >= 12:
            by_norm_title.setdefault(nt, []).append(rid)
        if src in ("openai-math", "app", "cogentic", "yang-mills-group"):
            toks = title_tokens(rec.get("title") or "")
            if len(toks) >= 4:
                ai_venue_tokens.append((rid, toks))

    return {
        "by_id": by_id,
        "by_arxiv": by_arxiv,
        "by_hexagon": by_hexagon,
        "by_doi": by_doi,
        "by_p2m_key": by_p2m_key,
        "by_norm_title": by_norm_title,
        "ai_venue_tokens": ai_venue_tokens,
    }


def _eligible_for_mission_type(rec: dict[str, Any], mission_type: str) -> bool:
    src = str(rec.get("source") or "")
    if mission_type == "OpenProblem":
        return src in PROBLEM_SOURCES or src in PAPER_SOURCES
    return src in PAPER_SOURCES


def find_candidates(missions: list[dict[str, Any]], idx: dict[str, Any]) -> list[tuple[dict[str, Any], str, str]]:
    pairs: list[tuple[dict[str, Any], str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(m: dict[str, Any], rid: str, signal: str) -> None:
        rec = idx["by_id"].get(rid)
        if not rec or not _eligible_for_mission_type(rec, str(m.get("missionType") or "")):
            return
        key = (str(m["id"]), rid)
        if key not in seen:
            seen.add(key)
            pairs.append((m, rid, signal))

    for m in missions:
        murl = str(m.get("url") or "")
        mname = str(m.get("name") or "")
        mdesc = str(m.get("description") or "")

        if pk := prove2me_path_key(murl):
            for rid in idx["by_p2m_key"].get(pk, []):
                add(m, rid, "existing_link")

        ids = _extract_identifiers(f"{mname}\n{mdesc}")
        for aid in ids["arxivs"]:
            for rid in idx["by_arxiv"].get(aid, []):
                add(m, rid, "snippet_arxiv")
        for hid in ids["hexagons"]:
            for rid in idx["by_hexagon"].get(hid, []):
                add(m, rid, "snippet_hexagon")
        for doi in ids["dois"]:
            for rid in idx["by_doi"].get(doi, []):
                add(m, rid, "snippet_doi")

        for i, variant in enumerate(strip_mission_qualifier(mname)):
            sig = "exact_title" if i == 0 else "qualified_title"
            for rid in idx["by_norm_title"].get(variant, []):
                add(m, rid, sig)

        mtoks = title_tokens(mname)
        if len(mtoks) >= 4:
            for rid, rtoks in idx["ai_venue_tokens"]:
                inter = len(mtoks & rtoks)
                if inter >= 4 and inter / max(len(mtoks), len(rtoks)) >= 0.72:
                    add(m, rid, "token_overlap")

    return pairs


def verify_match(
    mission: dict[str, Any],
    detail: dict[str, Any],
    rec: dict[str, Any],
    signal: str,
) -> tuple[bool, str]:
    """Strictly verifies that a Prove2Me mission corresponds to the candidate Delphi record."""
    if detail.get("outcome") not in ("proved", "disproved"):
        return False, f"outcome={detail.get('outcome')}"

    rec_arxivs = _record_arxiv_ids(rec)
    rec_hexagons = _record_hexagon_ids(rec)
    rec_doi = _record_doi(rec)
    rec_src = str(rec.get("source") or "")
    rec_title_norm = norm_title(rec.get("title") or "")
    mission_variants = strip_mission_qualifier(str(mission.get("name") or ""))
    title_exact = rec_title_norm in mission_variants
    title_overlap = 0.0
    t_rec = title_tokens(str(rec.get("title") or ""))
    t_mis = title_tokens(str(mission.get("name") or ""))
    if t_rec and t_mis:
        title_overlap = len(t_rec & t_mis) / min(len(t_rec), len(t_mis))

    if signal == "existing_link":
        return True, "existing_link"

    goal_ids = detail.get("goal_ids") or {}
    prim_ids = detail.get("primary_ids") or {}
    all_ids = detail.get("all_ids") or {}
    full_low = str(detail.get("full_text") or "").lower()
    prim_low = str(detail.get("primary_text") or "").lower()

    goal_arxivs = set(goal_ids.get("arxivs") or [])
    prim_arxivs = set(prim_ids.get("arxivs") or [])
    all_arxivs = set(all_ids.get("arxivs") or [])
    prim_hexagons = set(prim_ids.get("hexagons") or [])
    all_hexagons = set(all_ids.get("hexagons") or [])
    prim_dois = set(prim_ids.get("dois") or [])
    all_dois = set(all_ids.get("dois") or [])
    all_openai_paths = [p.lower() for p in (all_ids.get("openai_paths") or [])]

    if rec_arxivs and goal_arxivs and not (rec_arxivs & goal_arxivs):
        return False, f"goal_arxiv_conflict:{sorted(goal_arxivs)}"

    mname_low = str(mission.get("name") or "").lower()
    is_openai_mission = bool(re.search(r"(?:\(\s*openai\s*\)|[—–-]\s*openai\b|\bopenai\b)", mname_low))
    rec_authors_low = " ".join(str(a).lower() for a in (rec.get("authors") or []))
    if is_openai_mission and rec_src != "openai-math" and "openai" not in rec_authors_low and not (rec_arxivs & goal_arxivs):
        return False, "openai_mission_non_openai_record"

    openai_match = False
    if rec_src == "openai-math":
        rec_url = str(rec.get("url") or "").lower()
        m_folder = OPENAI_MATH_RE.search(rec_url)
        folder_slug = ""
        if m_folder:
            parts = m_folder.group(1).lower().split("/")
            folder_slug = parts[1] if parts[0] == "preprints" and len(parts) > 1 else parts[0]
        if folder_slug and any(f"/{folder_slug}/" in f"/{p}/" or p.endswith(f"/{folder_slug}") or p == folder_slug for p in all_openai_paths):
            openai_match = True
        elif title_exact and (all_openai_paths or "openai" in prim_low):
            openai_match = True

    if openai_match:
        return True, "openai_math_match"

    id_in_goal = bool(rec_arxivs & goal_arxivs)
    id_in_primary = bool((rec_arxivs & prim_arxivs) or (rec_hexagons & prim_hexagons) or (rec_doi and rec_doi in prim_dois))
    id_in_any = bool((rec_arxivs & all_arxivs) or (rec_hexagons & all_hexagons) or (rec_doi and rec_doi in all_dois))

    surnames = author_surnames(rec.get("authors") if isinstance(rec.get("authors"), list) else [])
    matched_authors = [s for s in surnames if re.search(rf"(?<![a-z]){re.escape(s)}(?![a-z])", full_low)]

    # Reject explicit mission-year conflicts (e.g. "(Balestriero–LeCun 2026)" vs an older 2024 predecessor paper
    # with unrelated authors) unless corroborated by goal_ids or a shared author surname in the mission title.
    if not id_in_goal:
        m_years = [int(y) for y in re.findall(r"\b(19\d{2}|20\d{2})\b", str(mission.get("name") or ""))]
        rec_year: int | None = None
        pub_m = re.match(r"^(19\d{2}|20\d{2})\b", str(rec.get("published") or ""))
        if pub_m:
            rec_year = int(pub_m.group(1))
        elif rec_arxivs:
            for aid in sorted(rec_arxivs):
                if am := re.match(r"^(\d{2})\d{2}\.\d{4,5}$", aid):
                    yy = int(am.group(1))
                    if 7 <= yy <= 29:
                        rec_year = 2000 + yy
                        break
        author_in_mname = any(re.search(rf"(?<![a-z]){re.escape(s)}(?![a-z])", mname_low) for s in surnames)
        if m_years and rec_year is not None and not author_in_mname and all(abs(y - rec_year) >= 2 for y in m_years):
            return False, f"mission_year_conflict:{m_years[0]}!={rec_year}"

    if title_exact and id_in_any:
        return True, "title+id"
    if id_in_goal and (title_overlap >= 0.4 or bool(matched_authors)):
        return True, "goal_id"
    if id_in_primary and len(prim_arxivs) == 1 and bool(rec_arxivs & prim_arxivs) and bool(matched_authors) and title_overlap >= 0.45:
        return True, "sole_primary_id+author"
    if id_in_primary and (title_overlap >= 0.55 or (title_overlap >= 0.45 and bool(matched_authors))):
        return True, "primary_id+title"
    if title_exact and matched_authors:
        return True, f"title+author({matched_authors[0]})"
    if title_exact and len(t_rec) >= 6 and len(rec_title_norm) >= 42:
        if rec_arxivs and prim_arxivs and not (rec_arxivs & prim_arxivs):
            return False, f"primary_arxiv_conflict:{sorted(prim_arxivs)}"
        return True, "specific_exact_title"

    return False, f"uncorroborated(exact={title_exact},overlap={title_overlap:.2f},authors={len(matched_authors)},id_any={id_in_any})"


def public_match_to_reproduction_report(
    target_id: str,
    mission: dict[str, Any],
    detail: dict[str, Any],
) -> dict[str, Any]:
    """Converts a verified public Prove2Me mission match into an `open_index.reproductions` report."""
    mission_id = str(mission.get("id") or "").strip()
    mission_name = _clean(mission.get("name") or mission_id, 140)
    mission_url = canonical_prove2me_url(str(detail.get("url") or mission.get("url") or ""))
    statuses = list(detail.get("goal_statuses") or [])
    proved_goals = sum(1 for s in statuses if s == "PROVED")
    disproved_goals = sum(1 for s in statuses if s == "DISPROVED")
    open_goals = sum(1 for s in statuses if s == "OPEN")
    total_goals = len(statuses)
    is_disproved = detail.get("outcome") == "disproved"
    audited = mission.get("audited") if isinstance(mission.get("audited"), bool) else None
    theorems = int(mission["theoremCount"]) if isinstance(mission.get("theoremCount"), int) and mission["theoremCount"] > 0 else 0
    contributors = int(mission["contributorCount"]) if isinstance(mission.get("contributorCount"), int) and mission["contributorCount"] > 0 else 0
    captain = _clean(mission.get("captain") or "", 80)
    goal_titles = [_clean(g, 160) for g in (detail.get("goals") or []) if _clean(g)]

    cov_parts: list[str] = []
    if total_goals > 0:
        if is_disproved:
            cov_parts.append(f"{disproved_goals}/{total_goals} goals disproved in Lean 4")
        elif total_goals == 1:
            cov_parts.append("Main goal proved in Lean 4")
        else:
            cov_parts.append(f"All {total_goals} goals proved in Lean 4")
    if audited is True:
        cov_parts.append("audited mission core")
    elif audited is False:
        cov_parts.append("statement audit pending")
    if theorems:
        cov_parts.append(f"{theorems:,} Lean {'theorem' if theorems == 1 else 'theorems'}")
    coverage = _clean(f"{mission_name}: {'; '.join(cov_parts)}" if cov_parts else mission_name, 240)

    metrics: dict[str, Any] = {
        "kind": "formal",
        "platform": "prove2me",
        "platform_label": "Prove2Me",
        "mission_id": mission_id,
        "mission_name": mission_name,
        "mission_url": mission_url,
        "mission_status": "Disproved" if is_disproved else "Proved",
        "goals": {"proved": proved_goals, "disproved": disproved_goals, "open": open_goals, "total": total_goals},
    }
    if audited is not None:
        metrics["audited"] = audited
    if theorems:
        metrics["theorems"] = theorems
    if contributors:
        metrics["contributors"] = contributors
    if captain:
        metrics["captain"] = captain
    if goal_titles:
        metrics["goal_titles"] = goal_titles[:5]

    discrepancy_summary = ""
    if is_disproved:
        discrepancy_summary = f"Goal theorem disproved in Lean 4 on Prove2Me ({mission_name})"[:480]
        metrics["discrepancies"] = [{"id": f"disproved-{mission_id}", "title": discrepancy_summary, "url": mission_url}]

    return {
        "target_id": target_id,
        "source_record_id": None,
        "library_id": None,
        "artifact_url": mission_url,
        "coverage": coverage,
        "outcome": "discrepancy" if is_disproved else "reproduced",
        "discrepancy": discrepancy_summary,
        "compute": "",
        "runtime": "",
        "metrics": metrics,
        "source_kind": "manifest",
        "verified": True,
        "mark_formalized": True,
        "mark_verified": not is_disproved,
    }


def theorem_detail_to_reproduction_report(target_id: str, detail: dict[str, Any]) -> dict[str, Any]:
    """Converts a verified direct `prove2.me/theorems/<uuid>` link into an `open_index.reproductions` report."""
    url = canonical_prove2me_url(str(detail.get("url") or ""))
    title = _clean(detail.get("title") or "Prove2Me theorem", 140)
    is_disproved = detail.get("outcome") == "disproved"
    metrics: dict[str, Any] = {
        "kind": "formal",
        "platform": "prove2me",
        "platform_label": "Prove2Me",
        "mission_name": title,
        "mission_url": url,
        "mission_status": "Disproved" if is_disproved else "Proved",
        "goals": {"proved": 0 if is_disproved else 1, "disproved": 1 if is_disproved else 0, "open": 0, "total": 1},
    }
    discrepancy = f"Theorem disproved in Lean 4 on Prove2Me ({title})"[:480] if is_disproved else ""
    if discrepancy:
        metrics["discrepancies"] = [{"id": f"disproved-thm-{hashlib.sha1(url.encode()).hexdigest()[:10]}", "title": discrepancy, "url": url}]
    return {
        "target_id": target_id,
        "source_record_id": None,
        "library_id": None,
        "artifact_url": url,
        "coverage": _clean(f"{title}: {'disproved' if is_disproved else 'proved'} in Lean 4", 240),
        "outcome": "discrepancy" if is_disproved else "reproduced",
        "discrepancy": discrepancy,
        "compute": "",
        "runtime": "",
        "metrics": metrics,
        "source_kind": "manifest",
        "verified": True,
        "mark_formalized": True,
        "mark_verified": not is_disproved,
    }


def fetch_mission_detail_cached(url: str, max_age_s: int = 24 * 3600) -> dict[str, Any] | None:
    canon = canonical_prove2me_url(url)
    if not canon:
        return None
    h = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:20]
    cpath = CACHE_DIR / "mission" / f"{h}.json"
    return _cached_fetch_json(cpath, max_age_s, lambda: parse_mission_detail(html, canon) if (html := fetch_html(canon)) else None)


def fetch_theorem_detail_cached(url: str, max_age_s: int = 24 * 3600) -> dict[str, Any] | None:
    canon = canonical_prove2me_url(url)
    if not canon:
        return None
    h = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:20]
    cpath = CACHE_DIR / "theorem" / f"{h}.json"
    return _cached_fetch_json(cpath, max_age_s, lambda: parse_theorem_detail(html, canon) if (html := fetch_html(canon)) else None)


def merge_formalizations_list(existing: list[str] | None, new_url: str) -> list[str]:
    """Deduplicates a record's `formalizations[]` while stripping `?invite=1` from Prove2Me URLs."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in [*(existing or []), new_url]:
        s = str(raw or "").strip()
        if not s:
            continue
        canon = canonical_prove2me_url(s) or s
        key = prove2me_path_key(canon) or canon
        if key not in seen:
            seen.add(key)
            out.append(canon)
    return out


def _persist_reports(c, reports: list[dict[str, Any]], *, dry_run: bool = False) -> tuple[int, int, int]:
    """Batch-upserts formal verification reports into reproductions, and persists flags/links to entries and records."""
    if not reports:
        return 0, 0, 0
    if dry_run:
        return len(reports), sum(1 for r in reports if r.get("mark_formalized")), 0

    import schema

    by_target: dict[str, list[dict[str, Any]]] = {}
    for rep in reports:
        by_target.setdefault(rep["target_id"], []).append(rep)
    target_ids = sorted(by_target)

    # 1. Prefetch existing reproductions, entries, and records in 3 bulk queries.
    existing_repros: dict[tuple[str, str], tuple[str, str, str, Any, bool]] = {}
    for row in c.execute(
        """
        SELECT target_id, artifact_url, coverage, outcome, discrepancy, metrics, verified
        FROM open_index.reproductions
        WHERE source_record_id IS NULL AND target_id = ANY(%s)
        """,
        [target_ids],
    ).fetchall():
        existing_repros[(row[0], row[1])] = (row[2], row[3], row[4], row[5], bool(row[6]))

    existing_entries: dict[str, tuple[int, dict[str, Any]]] = {
        row[0]: (int(row[1]), row[2])
        for row in c.execute(
            "SELECT id, version, entry FROM open_index.entries WHERE id = ANY(%s)",
            [target_ids],
        ).fetchall()
        if isinstance(row[2], dict)
    }

    existing_records: dict[str, tuple[bool, bool, dict[str, Any]]] = {
        row[0]: (bool(row[1]), bool(row[2]), row[3])
        for row in c.execute(
            "SELECT id, formalized, verified, record FROM open_index.records WHERE id = ANY(%s)",
            [target_ids],
        ).fetchall()
        if isinstance(row[3], dict)
    }

    # 2. Compute exact minimal diffs so repeat daily syncs skip unchanged rows.
    repro_writes: list[dict[str, Any]] = []
    entry_writes: list[tuple[str, int, dict[str, Any]]] = []
    record_writes: list[tuple[str, bool, dict[str, Any], str]] = []

    for tid in target_ids:
        target_reps = by_target[tid]
        for rep in target_reps:
            cur_rep = existing_repros.get((tid, rep["artifact_url"]))
            want = (rep["coverage"], rep["outcome"], rep["discrepancy"], rep["metrics"], bool(rep["verified"]))
            if cur_rep != want:
                repro_writes.append(rep)

        mark_formal = any(r.get("mark_formalized") for r in target_reps)
        mark_verified = any(r.get("mark_verified") for r in target_reps)
        urls = [r["artifact_url"] for r in target_reps if r.get("mark_formalized") and r.get("artifact_url")]
        if not mark_formal:
            continue

        if tid in existing_entries:
            ver, entry = existing_entries[tid]
            next_forms = list(entry.get("formalizations") or [])
            for u in urls:
                next_forms = merge_formalizations_list(next_forms, u)
            next_entry = {**entry, "formalized": True, "formalizations": next_forms}
            if mark_verified:
                next_entry["verified"] = True
            if (
                next_entry.get("formalized") != entry.get("formalized")
                or next_entry.get("verified") != entry.get("verified")
                or next_entry.get("formalizations") != entry.get("formalizations")
            ):
                if not schema.problems(next_entry, {"$ref": "#/components/schemas/Entry"}, tid):
                    entry_writes.append((tid, ver, next_entry))

        if tid in existing_records:
            cur_form, cur_ver, rec = existing_records[tid]
            next_forms = list(rec.get("formalizations") or [])
            for u in urls:
                next_forms = merge_formalizations_list(next_forms, u)
            patch: dict[str, Any] = {"formalized": True, "formalizations": next_forms}
            next_ver = cur_ver or mark_verified
            if next_ver:
                patch["verified"] = True
            if (
                not cur_form
                or next_ver != cur_ver
                or rec.get("formalizations") != next_forms
                or not rec.get("formalized")
                or (next_ver and not rec.get("verified"))
            ):
                merged = {**rec, **patch}
                chash = hashlib.sha256(json.dumps(merged, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
                record_writes.append((tid, next_ver, patch, chash))

    # 3. Apply changes in bounded batches of 100.
    batch_size = 100
    synced = entries_patched = records_patched = 0
    with c.cursor() as cur:
        for i in range(0, len(repro_writes), batch_size):
            chunk = repro_writes[i : i + batch_size]
            cur.execute(
                """
                INSERT INTO open_index.reproductions
                  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                   compute, runtime, metrics, source_kind, verified)
                SELECT t.target_id, NULL, NULL, t.artifact_url, t.coverage, t.outcome, t.discrepancy,
                       '', '', t.metrics, 'manifest', t.verified
                FROM unnest(
                  %s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::jsonb[], %s::boolean[]
                ) AS t(target_id, artifact_url, coverage, outcome, discrepancy, metrics, verified)
                ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
                DO UPDATE SET coverage = excluded.coverage, outcome = excluded.outcome,
                  discrepancy = excluded.discrepancy, metrics = excluded.metrics,
                  verified = excluded.verified, updated_at = now()
                """,
                [
                    [r["target_id"] for r in chunk],
                    [r["artifact_url"] for r in chunk],
                    [r["coverage"] for r in chunk],
                    [r["outcome"] for r in chunk],
                    [r["discrepancy"] for r in chunk],
                    [Jsonb(r["metrics"]) for r in chunk],
                    [bool(r["verified"]) for r in chunk],
                ],
            )
            synced += len(chunk)

        for i in range(0, len(entry_writes), batch_size):
            chunk = entry_writes[i : i + batch_size]
            cur.execute(
                """
                UPDATE open_index.entries e
                   SET entry = u.entry,
                       version = e.version + 1,
                       updated_at = now()
                  FROM unnest(%s::text[], %s::int[], %s::jsonb[]) AS u(id, ver, entry)
                 WHERE e.id = u.id AND e.version = u.ver
                """,
                [
                    [x[0] for x in chunk],
                    [x[1] for x in chunk],
                    [Jsonb(x[2]) for x in chunk],
                ],
            )
            entries_patched += cur.rowcount

        for i in range(0, len(record_writes), batch_size):
            chunk = record_writes[i : i + batch_size]
            cur.execute(
                """
                UPDATE open_index.records r
                   SET formalized = true,
                       verified = (r.verified OR u.ver),
                       record = r.record || u.patch,
                       content_hash = u.chash
                  FROM unnest(%s::text[], %s::boolean[], %s::jsonb[], %s::text[]) AS u(id, ver, patch, chash)
                 WHERE r.id = u.id
                """,
                [
                    [x[0] for x in chunk],
                    [x[1] for x in chunk],
                    [Jsonb(x[2]) for x in chunk],
                    [x[3] for x in chunk],
                ],
            )
            records_patched += cur.rowcount

    return synced, records_patched, entries_patched


def collect_public_reports(
    records: list[dict[str, Any]],
    *,
    mission_types: list[str],
    workers: int = 6,
    limit_pages: int = 0,
    catalog_ttl: int = 12 * 3600,
    detail_ttl: int = 24 * 3600,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Scans the public Prove2Me catalog and returns `(reports, stats)` for matching Delphi records."""
    idx = build_record_index(records)
    missions = fetch_public_catalog(
        mission_types, workers=workers, limit_pages=limit_pages, max_age_s=catalog_ttl,
    )
    candidates = find_candidates(missions, idx)
    unique_urls = sorted({str(m["url"]) for m, _, _ in candidates if m.get("url")})
    print(f"[prove2me] {len(missions)} completed missions -> {len(candidates)} candidate pairs ({len(unique_urls)} unique pages).", flush=True)

    details: dict[str, dict[str, Any]] = {}
    detail_errors = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_mission_detail_cached, u, detail_ttl): u for u in unique_urls}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            u = futs[fut]
            done += 1
            if res := fut.result():
                details[u] = res
            else:
                detail_errors += 1
            if done % 100 == 0 or done == len(unique_urls):
                print(f"[prove2me] Verified {done}/{len(unique_urls)} mission pages...", flush=True)

    raw_confirmed: list[tuple[dict[str, Any], str, dict[str, Any], str]] = []
    for m, rid, signal in candidates:
        det = details.get(str(m.get("url") or ""))
        if not det:
            continue
        ok, reason = verify_match(m, det, idx["by_id"][rid], signal)
        if ok:
            raw_confirmed.append((m, rid, det, reason))

    reason_rank = {
        "existing_link": 0, "openai_math_match": 1, "title+id": 2, "goal_id": 3,
        "title+author": 4, "specific_exact_title": 5, "sole_primary_id+author": 6, "primary_id+title": 7,
    }
    best_rank_by_mission_src: dict[tuple[str, str], int] = {}
    for m, rid, _det, reason in raw_confirmed:
        rkey = (str(m["id"]), str(idx["by_id"][rid].get("source") or ""))
        rk = reason_rank.get(reason.split("(")[0], 9)
        if rk < best_rank_by_mission_src.get(rkey, 99):
            best_rank_by_mission_src[rkey] = rk

    reports: list[dict[str, Any]] = []
    seen_rep: set[tuple[str, str]] = set()
    by_source: dict[str, int] = {}
    by_reason: dict[str, int] = {}

    for m, rid, det, reason in raw_confirmed:
        rec = idx["by_id"][rid]
        rkey = (str(m["id"]), str(rec.get("source") or ""))
        base_reason = reason.split("(")[0]
        if base_reason == "primary_id+title" and best_rank_by_mission_src.get(rkey, 99) < 7:
            continue
        if base_reason == "primary_id+title":
            t_mis = title_tokens(str(m.get("name") or ""))
            peers = [
                (rid2, len(title_tokens(str(idx["by_id"][rid2].get("title") or "")) & t_mis) / max(1, len(title_tokens(str(idx["by_id"][rid2].get("title") or "")))))
                for m2, rid2, _d2, rs2 in raw_confirmed
                if m2["id"] == m["id"] and idx["by_id"][rid2].get("source") == rec.get("source") and rs2.split("(")[0] == "primary_id+title"
            ]
            if len(peers) > 1:
                best_ov = max(ov for _, ov in peers)
                my_ov = next(ov for r2, ov in peers if r2 == rid)
                if my_ov + 0.12 < best_ov:
                    continue
        rep = public_match_to_reproduction_report(rid, m, det)
        rk_pair = (rid, rep["artifact_url"])
        if rk_pair in seen_rep:
            continue
        seen_rep.add(rk_pair)
        reports.append(rep)
        src = str(rec.get("source") or "")
        by_source[src] = by_source.get(src, 0) + 1
        by_reason[base_reason] = by_reason.get(base_reason, 0) + 1

    # Also verify existing direct `prove2.me/theorems/<uuid>` links on Delphi records.
    theorem_pairs: list[tuple[str, str]] = []
    for rid, rec in idx["by_id"].items():
        for u in rec.get("formalizations") or []:
            canon = canonical_prove2me_url(str(u))
            if canon and "/theorems/" in canon:
                theorem_pairs.append((rid, canon))
    if theorem_pairs:
        uniq_thms = sorted({u for _, u in theorem_pairs})
        thm_details: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(fetch_theorem_detail_cached, u, detail_ttl): u for u in uniq_thms}
            for fut in concurrent.futures.as_completed(futs):
                u = futs[fut]
                if res := fut.result():
                    thm_details[u] = res
        for rid, canon in theorem_pairs:
            td = thm_details.get(canon)
            if td and td.get("outcome") in ("proved", "disproved"):
                rep = theorem_detail_to_reproduction_report(rid, td)
                rk_pair = (rid, rep["artifact_url"])
                if rk_pair not in seen_rep:
                    seen_rep.add(rk_pair)
                    reports.append(rep)
                    src = str(idx["by_id"][rid].get("source") or "")
                    by_source[src] = by_source.get(src, 0) + 1
                    by_reason["existing_theorem"] = by_reason.get("existing_theorem", 0) + 1

    stats = {
        "missions_scanned": len(missions),
        "candidates": len(candidates),
        "reports": len(reports),
        "records": len({r["target_id"] for r in reports}),
        "by_source": by_source,
        "by_reason": by_reason,
        "promoted_arxiv": 0,
        "complete": (
            limit_pages == 0
            and {"ResearchPaper", "OpenProblem"}.issubset(set(mission_types))
            and not _CATALOG_INCOMPLETE
            and detail_errors == 0
            and len(missions) > 0
        ),
    }
    return reports, stats, missions, idx


def _mission_detail_cache_path(url: str, cache_dir: Path = CACHE_DIR) -> Path | None:
    canon = canonical_prove2me_url(url)
    if not canon:
        return None
    h = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:20]
    return cache_dir / "mission" / f"{h}.json"


def select_backfill_batch(
    unmatched: list[dict[str, Any]],
    backfill_limit: int,
    *,
    detail_ttl: int = 24 * 3600,
    cache_dir: Path = CACHE_DIR,
    today: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Selects a rotating backfill slice so permanently unmatched prefixes never starve later missions.

    Prefers missions without a fresh cached detail file, and rotates deterministically by day ordinal so
    stateless CI runs also sweep across the entire catalog over consecutive days.
    """
    if backfill_limit <= 0 or len(unmatched) <= backfill_limit:
        return list(unmatched)
    now = time.time()
    uncached: list[dict[str, Any]] = []
    cached: list[dict[str, Any]] = []
    for m in unmatched:
        cpath = _mission_detail_cache_path(str(m.get("url") or ""), cache_dir=cache_dir)
        is_fresh = bool(detail_ttl > 0 and cpath and cpath.exists() and (now - cpath.stat().st_mtime <= detail_ttl))
        (cached if is_fresh else uncached).append(m)

    day_ord = (today or dt.date.today()).toordinal()

    def _rotate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not items:
            return []
        offset = (day_ord * backfill_limit) % len(items)
        return items[offset:] + items[:offset]

    ordered = _rotate(uncached) + _rotate(cached)
    return ordered[:backfill_limit]


def _prune_stale_prove2me_missions(
    c: Any,
    emitted_keys: set[tuple[str, str]],
    *,
    dry_run: bool = False,
) -> int:
    """Deletes stale Prove2Me mission reproduction rows absent from a complete, error-free sync."""
    if dry_run or not emitted_keys:
        return 0
    existing = [
        (str(r[0]), str(r[1]))
        for r in c.execute(
            """
            SELECT target_id, artifact_url
            FROM open_index.reproductions
            WHERE source_kind = 'manifest'
              AND metrics->>'platform' = 'prove2me'
              AND artifact_url ILIKE '%/missions/%'
            """
        ).fetchall()
    ]
    stale = stale_prove2me_keys(existing, emitted_keys)
    if not stale:
        return 0
    pruned = 0
    with c.cursor() as cur:
        for tid, url in stale:
            cur.execute(
                """
                DELETE FROM open_index.reproductions
                WHERE source_kind = 'manifest'
                  AND metrics->>'platform' = 'prove2me'
                  AND target_id = %s AND artifact_url = %s
                """,
                [tid, url],
            )
            pruned += cur.rowcount
    c.commit()
    return pruned


def collect_public_backfill_reports(
    conn: Any,
    missions: list[dict[str, Any]],
    idx: dict[str, Any],
    matched_mission_urls: set[str],
    *,
    workers: int = 8,
    detail_ttl: int = 24 * 3600,
    backfill_limit: int = 0,
    dry_run: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Scans unmatched completed Prove2Me ResearchPaper missions, strictly verifies candidate arXiv IDs
    against live arXiv metadata via `verify_match`, promotes verified papers via `promote_arxiv_targets`,
    and returns their formal verification reports.
    """
    import external_citations as EXT

    unmatched: list[dict[str, Any]] = []
    for m in missions:
        if m.get("missionType") != "ResearchPaper":
            continue
        url = canonical_prove2me_url(str(m.get("url") or ""))
        if not url or url in matched_mission_urls:
            continue
        # Skip OpenAI-named missions (belong to openai-math) and benchmark/conjecture collection missions (not papers).
        mname_low = str(m.get("name") or "").lower()
        if re.search(r"(?:\(\s*openai\s*\)|[—–-]\s*openai\b|\bopenai\b)", mname_low):
            continue
        if re.match(r"^(?:tcs500\s*#|erd[oő]s\s+problem\s*#|problem\s*#)", mname_low):
            continue
        unmatched.append(m)
    if backfill_limit > 0:
        unmatched = select_backfill_batch(unmatched, backfill_limit, detail_ttl=detail_ttl)
    if not unmatched:
        return [], 0

    print(f"[prove2me] Backfill: scanning {len(unmatched)} unmatched ResearchPaper mission pages...", flush=True)
    detail_by_url: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_mission_detail_cached, m["url"], detail_ttl): m["url"] for m in unmatched}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            u = futs[fut]
            if res := fut.result():
                detail_by_url[u] = res
            if done % 250 == 0 or done == len(unmatched):
                print(f"[prove2me] Backfill: scanned {done}/{len(unmatched)} mission pages...", flush=True)

    # Extract candidate arXiv IDs not already indexed in Delphi.
    existing_arxivs = set(idx.get("by_arxiv", {}).keys())
    mission_candidates: list[tuple[dict[str, Any], dict[str, Any], list[str]]] = []
    all_candidate_aids: list[str] = []
    seen_aids: set[str] = set()
    for m in unmatched:
        det = detail_by_url.get(m["url"])
        if not det or det.get("outcome") not in ("proved", "disproved"):
            continue
        goal_aids = list((det.get("goal_ids") or {}).get("arxivs") or [])
        prim_aids = list((det.get("primary_ids") or {}).get("arxivs") or [])
        # Prefer goal_ids when present; otherwise check primary_ids (description before ## References).
        cand_aids = list(dict.fromkeys(goal_aids + prim_aids))
        missing_here = [a for a in cand_aids if a not in existing_arxivs]
        if not missing_here:
            continue
        mission_candidates.append((m, det, missing_here))
        for a in missing_here:
            if a not in seen_aids:
                seen_aids.add(a)
                all_candidate_aids.append(a)

    if not all_candidate_aids:
        return [], 0

    print(
        f"[prove2me] Backfill: fetching arXiv metadata for {len(all_candidate_aids)} candidate papers "
        f"across {len(mission_candidates)} missions...",
        flush=True,
    )
    fetched_arxiv = EXT.fetch_arxiv_metadata_batch(all_candidate_aids)

    # Strictly verify every (mission, detail, arXiv paper) pair before promoting a single record.
    verified_pairs: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    for m, det, cand_aids in mission_candidates:
        goal_set = set((det.get("goal_ids") or {}).get("arxivs") or [])
        m_title_toks = title_tokens(norm_title(m.get("name") or ""))
        scored: list[tuple[tuple[int, float], str]] = []
        for aid in cand_aids:
            raw = fetched_arxiv.get(aid)
            if not raw:
                continue
            cand_rec = {
                "id": f"arxiv/{aid}",
                "source": "arxiv",
                "url": raw.get("url") or f"https://arxiv.org/abs/{aid}",
                "title": raw.get("title") or "",
                "authors": list(raw.get("authors") or []),
                "published": raw.get("published") or "",
            }
            ok, _reason = verify_match(m, det, cand_rec, "detail_arxiv")
            if not ok:
                continue
            r_toks = title_tokens(norm_title(cand_rec["title"]))
            overlap = (2.0 * len(m_title_toks & r_toks)) / max(1, len(m_title_toks) + len(r_toks)) if (m_title_toks and r_toks) else 0.0
            scored.append(((1 if aid in goal_set else 0, overlap), aid))
        if not scored:
            continue
        scored.sort(reverse=True)
        # Keep multiple targets only when explicitly co-cited inside the Lean goal file; otherwise take the best verified paper.
        if sum(1 for (in_goal, _), _ in scored if in_goal) > 1:
            chosen = [aid for (in_goal, _), aid in scored if in_goal]
        else:
            chosen = [scored[0][1]]
        for aid in chosen:
            verified_pairs.append((m, det, aid))

    if not verified_pairs:
        return [], 0

    verified_aids = list(dict.fromkeys(aid for _, _, aid in verified_pairs))
    promoted_items = EXT.promote_arxiv_targets(
        conn,
        verified_aids,
        added_by="harvest:prove2me-target",
        dry_run=dry_run,
        prefetched=fetched_arxiv,
    )
    valid_ids = {it["id"] for it in promoted_items}
    # Also include any verified IDs that already existed (e.g. concurrent insert or same_as).
    if not dry_run:
        existing_now = {
            r[0]
            for r in conn.execute(
                "SELECT id FROM open_index.records WHERE id = ANY(%s)",
                [[f"arxiv/{a}" for a in verified_aids]],
            ).fetchall()
        }
        valid_ids |= existing_now

    reports: list[dict[str, Any]] = []
    seen_rep: set[tuple[str, str]] = set()
    for m, det, aid in verified_pairs:
        tid = f"arxiv/{aid}"
        if tid not in valid_ids:
            continue
        rep = public_match_to_reproduction_report(tid, m, det)
        key = (tid, rep["artifact_url"])
        if key not in seen_rep:
            seen_rep.add(key)
            reports.append(rep)
    return reports, len(promoted_items)




def _sync_prove2me_api(args: argparse.Namespace, *, prune_stale: bool = True) -> tuple[set[tuple[str, str]], bool]:
    """Syncs public Prove2me formalization missions via the authenticated REST API; returns (emitted_keys, complete)."""
    api_key = (os.environ.get("PROVE2ME_API_KEY") or "").strip()
    if not api_key:
        print("sync-prove2me: PROVE2ME_API_KEY not set; skipping.")
        return set(), False

    import citations as C
    import external_citations as EXT

    client = Prove2meClient(api_key)
    limit = int(getattr(args, "limit", 200) or 200)
    with_history = bool(getattr(args, "with_history", False))
    index_targets = bool(getattr(args, "index_targets", False))
    dry_run = bool(getattr(args, "dry_run", False))

    try:
        envs = client.environments()
    except Exception:
        envs = {}
    missions = client.list_public_missions(limit=limit)
    truncated = client.last_list_truncated
    resolver = C.load_resolver()
    c = store.conn()

    # Also discover Prove2me missions already linked from indexed records (e.g. Hexagon prove2Url).
    linked_backrefs = _record_linked_prove2me_missions(c)
    seen_mids = {str(m.get("id") or "").strip() for m in missions if isinstance(m, dict)}
    fetch_errors = 0
    for mid in linked_backrefs:
        if mid in seen_mids:
            continue
        try:
            extra = client.get_mission(mid)
            if extra and str(extra.get("visibility") or "public").lower() == "public":
                missions.append(extra)
                seen_mids.add(mid)
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 404):
                fetch_errors += 1
        except Exception:
            fetch_errors += 1

    all_reports: list[dict[str, Any]] = []
    for mission in missions:
        mid = str(mission.get("id") or "").strip()
        if not mid:
            continue
        try:
            resources = client.mission_resources(mid)
            milestones = client.mission_milestones(mid)
            histories: dict[str, list[dict[str, Any]]] = {}
            if with_history:
                for ms in milestones[:12]:
                    ms_id = str(ms.get("id") or "").strip()
                    if ms_id:
                        try:
                            histories[ms_id] = client.milestone_history(ms_id)
                        except Exception:
                            pass
        except (urllib.error.HTTPError, urllib.error.URLError) as exc:
            fetch_errors += 1
            print(f"sync-prove2me: skipping mission {mid}: {exc}")
            continue

        all_reports.extend(
            mission_to_reproduction_reports(
                mission,
                resources,
                milestones,
                milestone_histories=histories,
                environments=envs,
                theorem_lookup=client.theorem,
                fallback_targets=linked_backrefs.get(mid),
            )
        )

    # Optional: promote unindexed arXiv target papers that Prove2me verified or disproved.
    indexed_targets = 0
    if index_targets and all_reports:
        missing_aids = list(dict.fromkeys(
            rp["target_id"][6:] for rp in all_reports
            if rp["target_id"].startswith("arxiv/") and rp["target_id"] not in resolver.by_id
        ))
        if missing_aids:
            promoted = EXT.promote_arxiv_targets(
                c, missing_aids, added_by="harvest:prove2me-target", dry_run=dry_run,
            )
            indexed_targets = len(promoted)
            if not dry_run and promoted:
                resolver = C.load_resolver()

    valid_reports = [rep for rep in all_reports if rep["target_id"] in resolver.by_id]
    skipped_unindexed = len(all_reports) - len(valid_reports)
    synced = len(valid_reports)
    emitted_keys = {(rep["target_id"], rep["artifact_url"]) for rep in valid_reports}
    formal_patched = pruned = 0
    if dry_run:
        for rep in valid_reports:
            print(f"  [dry-run] Prove2me -> {rep['target_id']} ({rep['outcome']}, verified={rep['verified']}): {rep['coverage']}")
    else:
        with c.cursor() as cur:
            CC.upsert_reproductions(valid_reports, cursor=cur)
            for rep in valid_reports:
                if rep["mark_formalized"]:
                    if store.add_record_formalization(cur, rep["target_id"], rep["artifact_url"], mark_verified=bool(rep["mark_verified"])):
                        formal_patched += 1
            if prune_stale and missions and not truncated and fetch_errors == 0:
                pruned = _prune_stale_prove2me_missions(c, emitted_keys, dry_run=False)
        c.commit()

    api_complete = bool(missions and not truncated and fetch_errors == 0)
    print(
        f"sync-prove2me: scanned {len(missions)} public missions; "
        f"synced {synced} formal verification reports ({formal_patched} records marked formalized, "
        f"{indexed_targets} targets promoted, {pruned} stale rows pruned, "
        f"{skipped_unindexed} unindexed targets skipped)."
    )
    return emitted_keys, api_complete


def cmd_sync_prove2me(args: argparse.Namespace) -> int:
    """Syncs Prove2Me Lean 4 formal verifications (public catalog + optional authenticated API)."""
    mode = str(getattr(args, "mode", "auto") or "auto").lower()
    dry_run = bool(getattr(args, "dry_run", False))
    api_key = (os.environ.get("PROVE2ME_API_KEY") or "").strip()

    public_emitted: set[tuple[str, str]] = set()
    public_complete = False
    c: Any = None

    if mode in ("auto", "public"):
        c = store.conn()
        total_synced = total_rec_patched = total_entry_patched = 0
        mission_types = [t.strip() for t in str(getattr(args, "types", "ResearchPaper,OpenProblem") or "ResearchPaper,OpenProblem").split(",") if t.strip()]
        workers = int(getattr(args, "workers", 6) or 6)
        limit_pages = int(getattr(args, "limit_pages", 0) or 0)
        refresh = bool(getattr(args, "refresh", False))
        catalog_ttl = 0 if refresh else 12 * 3600
        detail_ttl = 0 if refresh else 24 * 3600

        eligible_sources = sorted(PAPER_SOURCES | PROBLEM_SOURCES)
        rows = c.execute(
            """
            SELECT id, source, url, title, authors,
                   record->'same_as' AS same_as,
                   record->>'doi' AS doi,
                   record->'formalizations' AS formalizations
            FROM open_index.records
            WHERE NOT gone AND source = ANY(%s)
            ORDER BY id
            """,
            [eligible_sources],
        ).fetchall()
        records = [
            {
                "id": r[0],
                "source": r[1],
                "url": r[2],
                "title": r[3],
                "authors": [a.strip() for a in str(r[4] or "").split(";") if a.strip()],
                **({"same_as": r[5]} if isinstance(r[5], list) else {}),
                **({"doi": r[6]} if r[6] else {}),
                **({"formalizations": r[7]} if isinstance(r[7], list) else {}),
            }
            for r in rows
        ]
        reports, stats, missions, idx = collect_public_reports(
            records,
            mission_types=mission_types,
            workers=workers,
            limit_pages=limit_pages,
            catalog_ttl=catalog_ttl,
            detail_ttl=detail_ttl,
        )
        promoted_arxiv = 0
        if bool(getattr(args, "index_targets", False)):
            backfill_limit = int(getattr(args, "backfill_limit", 0) or 0)
            matched_urls = {canonical_prove2me_url(r["artifact_url"]) for r in reports if r.get("artifact_url")}
            bf_reports, promoted_arxiv = collect_public_backfill_reports(
                c,
                missions,
                idx,
                matched_urls,
                workers=workers,
                detail_ttl=detail_ttl,
                backfill_limit=backfill_limit,
                dry_run=dry_run,
            )
            if bf_reports:
                existing_keys = {(r["target_id"], r["artifact_url"]) for r in reports}
                for br in bf_reports:
                    k = (br["target_id"], br["artifact_url"])
                    if k not in existing_keys:
                        existing_keys.add(k)
                        reports.append(br)
                        stats["by_source"]["arxiv"] = stats["by_source"].get("arxiv", 0) + 1
                stats["reports"] = len(reports)
                stats["records"] = len({r["target_id"] for r in reports})
                stats["promoted_arxiv"] = promoted_arxiv
        synced, rec_p, ent_p = _persist_reports(c, reports, dry_run=dry_run)
        total_synced += synced
        total_rec_patched += rec_p
        total_entry_patched += ent_p
        public_emitted = {(r["target_id"], r["artifact_url"]) for r in reports if r.get("artifact_url")}
        public_complete = bool(stats.get("complete"))
        pruned_public = 0
        if mode == "public" and public_complete and public_emitted:
            pruned_public = _prune_stale_prove2me_missions(c, public_emitted, dry_run=dry_run)
        prefix = "[dry-run] " if dry_run else ""
        print(
            f"{prefix}sync-prove2me (public): scanned {stats['missions_scanned']} completed missions; "
            f"synced {synced} formal verification reports across {stats['records']} records "
            f"({promoted_arxiv} arXiv targets promoted, {rec_p} records updated, {ent_p} entries persisted, {pruned_public} stale pruned). "
            f"Sources: {stats['by_source']}",
            flush=True,
        )
        if dry_run:
            for rep in reports[:20]:
                print(f"  [dry-run] {rep['target_id']} ({rep['outcome']}, aud={rep['metrics'].get('audited')}) {rep['artifact_url']}")

    if mode == "api":
        _sync_prove2me_api(args, prune_stale=True)
    elif mode == "auto":
        if api_key:
            api_emitted, api_complete = _sync_prove2me_api(args, prune_stale=False)
            combined = public_emitted | api_emitted
            if public_complete and api_complete and combined:
                pruned_auto = _prune_stale_prove2me_missions(c or store.conn(), combined, dry_run=dry_run)
                if pruned_auto:
                    print(f"sync-prove2me (auto): pruned {pruned_auto} stale mission reports.", flush=True)
        elif public_complete and public_emitted:
            pruned_auto = _prune_stale_prove2me_missions(c or store.conn(), public_emitted, dry_run=dry_run)
            if pruned_auto:
                print(f"sync-prove2me (auto/public): pruned {pruned_auto} stale mission reports.", flush=True)

    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sync Prove2Me Lean 4 formal verifications onto Delphi records.")
    ap.add_argument("--mode", choices=("auto", "public", "api"), default="auto")
    ap.add_argument("--types", default="ResearchPaper,OpenProblem")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit-pages", type=int, default=0)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--with-history", action="store_true")
    ap.add_argument("--index-targets", action="store_true")
    ap.add_argument("--backfill-limit", type=int, default=0)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return cmd_sync_prove2me(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
