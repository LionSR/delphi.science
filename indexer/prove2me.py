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
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from psycopg.types.json import Jsonb

import citation_common as CC
import store

API_BASE = "https://prove2.me/api/v1"
SITE_BASE = "https://prove2.me"
USER_AGENT = "Delphi.science/1.0 (+https://delphi.science; formal-verification-sync)"
MISSION_URL_RE = re.compile(r"^https?://(?:www\.)?prove2\.me/missions/([^/?#]+)", re.IGNORECASE)
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _clean(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _mission_url(mission_id: str) -> str:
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

    mission_name = _clean(mission.get("name") or mission_id, 140)
    mission_status = str(mission.get("status") or "Open").strip()
    mission_url = _mission_url(mission_id)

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


def cmd_sync_prove2me(args: argparse.Namespace) -> int:
    """Syncs public Prove2me formalization missions into open_index.reproductions and target formalizations."""
    api_key = (os.environ.get("PROVE2ME_API_KEY") or "").strip()
    if not api_key:
        print("sync-prove2me: PROVE2ME_API_KEY not set; skipping.")
        return 0

    import citations as C
    import external_citations as EXT
    import index as I
    import sources as S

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
            fetched = S.ArXiv().fetch_many(missing_aids)
            day = S.today()
            for aid, raw in fetched.items():
                entry = {**raw, "added": day, "added_by": "harvest:prove2me-target", "refreshed": day}
                item = I.to_item(entry)
                if not item:
                    continue
                indexed_targets += 1
                if not dry_run:
                    with c.cursor() as cur:
                        EXT._upsert_promoted_entry(cur, entry, item)
            if not dry_run and fetched:
                c.commit()
                resolver = C.load_resolver()

    synced = skipped_unindexed = formal_patched = pruned = 0
    emitted_keys: set[tuple[str, str]] = set()
    for rep in all_reports:
        tid = rep["target_id"]
        if tid not in resolver.by_id:
            skipped_unindexed += 1
            continue
        synced += 1
        emitted_keys.add((tid, rep["artifact_url"]))
        if dry_run:
            print(f"  [dry-run] Prove2me -> {tid} ({rep['outcome']}, verified={rep['verified']}): {rep['coverage']}")
            continue
        with c.cursor() as cur:
            cur.execute(
                """
                INSERT INTO open_index.reproductions
                  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                   compute, runtime, metrics, source_kind, verified)
                VALUES (%s, NULL, NULL, %s, %s, %s, %s, '', '', %s, 'manifest', %s)
                ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
                DO UPDATE SET coverage = excluded.coverage, outcome = excluded.outcome,
                  discrepancy = excluded.discrepancy, metrics = excluded.metrics,
                  verified = excluded.verified, updated_at = now()
                """,
                [
                    tid, rep["artifact_url"], rep["coverage"], rep["outcome"],
                    rep["discrepancy"], Jsonb(rep["metrics"]), rep["verified"],
                ],
            )
            if rep["mark_formalized"]:
                if _patch_record_formalization(cur, tid, rep["artifact_url"], bool(rep["mark_verified"])):
                    formal_patched += 1
    if not dry_run and missions and not truncated and fetch_errors == 0:
        existing = [
            (str(r[0]), str(r[1]))
            for r in c.execute(
                """
                SELECT target_id, artifact_url
                FROM open_index.reproductions
                WHERE source_kind = 'manifest' AND metrics->>'platform' = 'prove2me'
                """
            ).fetchall()
        ]
        stale = stale_prove2me_keys(existing, emitted_keys)
        if stale:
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
    if not dry_run:
        c.commit()

    print(
        f"sync-prove2me: scanned {len(missions)} public missions; "
        f"synced {synced} formal verification reports ({formal_patched} records marked formalized, "
        f"{indexed_targets} targets promoted, {pruned} stale rows pruned, "
        f"{skipped_unindexed} unindexed targets skipped)."
    )
    return 0
