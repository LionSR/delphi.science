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
from typing import Any

from psycopg.types.json import Jsonb

import citation_common as CC
import store

API_BASE = "https://prove2.me/api/v1"
SITE_BASE = "https://prove2.me"
USER_AGENT = "Delphi.science/1.0 (+https://delphi.science; formal-verification-sync)"


def _clean(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _mission_url(mission_id: str) -> str:
    return f"{SITE_BASE}/missions/{urllib.parse.quote(mission_id, safe='')}"


def _theorem_url(theorem_id: str) -> str:
    return f"{SITE_BASE}/theorems/{urllib.parse.quote(theorem_id, safe='')}"


class Prove2meClient:
    """Minimal authenticated reader for the Prove2me REST API."""

    def __init__(self, api_key: str, *, api_base: str = API_BASE, timeout: int = 20) -> None:
        self.api_key = api_key.strip()
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout
        self._token = ""
        self._expires_at = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        payload = json.dumps({"api_key": self.api_key}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.api_base}/agent/refresh",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        token = str(data.get("access_token") or "").strip()
        if not token:
            raise RuntimeError("Prove2me /agent/refresh returned no access_token")
        self._token = token
        self._expires_at = float(data.get("expires_at") or (time.time() + 3000))
        return self._token

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        qs = f"?{urllib.parse.urlencode(params)}" if params else ""
        url = f"{self.api_base}/{path.lstrip('/')}{qs}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {self._access_token()}",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def list_public_missions(self, limit: int = 200) -> list[dict[str, Any]]:
        missions: list[dict[str, Any]] = []
        offset = 0
        page_size = min(100, max(1, limit))
        while len(missions) < limit:
            data = self.get("missions", {"limit": page_size, "offset": offset})
            batch = data.get("missions") or []
            if not isinstance(batch, list) or not batch:
                break
            for m in batch:
                if isinstance(m, dict) and str(m.get("visibility") or "public").lower() == "public":
                    missions.append(m)
                    if len(missions) >= limit:
                        break
            if len(batch) < page_size:
                break
            offset += len(batch)
        return missions

    def mission_resources(self, mission_id: str) -> list[dict[str, Any]]:
        data = self.get(f"missions/{urllib.parse.quote(mission_id, safe='')}/resources", {"limit": 100})
        rows = data.get("resources") or []
        return [r for r in rows if isinstance(r, dict)]

    def mission_milestones(self, mission_id: str) -> list[dict[str, Any]]:
        data = self.get(f"missions/{urllib.parse.quote(mission_id, safe='')}/milestones", {"limit": 100})
        rows = data.get("milestones") or []
        return [m for m in rows if isinstance(m, dict)]

    def milestone_history(self, milestone_id: str) -> list[dict[str, Any]]:
        data = self.get(f"milestones/{urllib.parse.quote(milestone_id, safe='')}/history", {"limit": 20})
        rows = data.get("events") or []
        return [e for e in rows if isinstance(e, dict)]

    def environments(self) -> dict[str, dict[str, Any]]:
        data = self.get("environments")
        envs = data.get("environments") or []
        return {str(e.get("mathlib_rev") or ""): e for e in envs if isinstance(e, dict) and e.get("mathlib_rev")}


def extract_target_ids(mission: dict[str, Any], resources: list[dict[str, Any]]) -> list[str]:
    """Resolves canonical Delphi target paper IDs linked to a Prove2me mission via resources or description."""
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
    return targets


def mission_to_reproduction_reports(
    mission: dict[str, Any],
    resources: list[dict[str, Any]],
    milestones: list[dict[str, Any]],
    *,
    milestone_histories: dict[str, list[dict[str, Any]]] | None = None,
    environments: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Converts one public Prove2me mission into Delphi structured formal-verification report rows."""
    if str(mission.get("visibility") or "public").lower() != "public":
        return []
    mission_id = str(mission.get("id") or "").strip()
    if not mission_id:
        return []
    targets = extract_target_ids(mission, resources)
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

    mathlib_rev = ""
    for g in goals:
        rev = str(g.get("mathlib_rev") or "").strip()
        if rev:
            mathlib_rev = rev
            break
    env_info = (environments or {}).get(mathlib_rev) if mathlib_rev else None
    toolchain = str((env_info or {}).get("toolchain") or "").strip()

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


def cmd_sync_prove2me(args: argparse.Namespace) -> int:
    """Syncs public Prove2me formalization missions into open_index.reproductions and target formalizations."""
    api_key = (os.environ.get("PROVE2ME_API_KEY") or "").strip()
    if not api_key:
        print("sync-prove2me: PROVE2ME_API_KEY not set; skipping.")
        return 0

    import citations as C

    client = Prove2meClient(api_key)
    limit = int(getattr(args, "limit", 200) or 200)
    with_history = bool(getattr(args, "with_history", False))
    dry_run = bool(getattr(args, "dry_run", False))

    try:
        envs = client.environments()
    except Exception:
        envs = {}
    missions = client.list_public_missions(limit=limit)
    resolver = C.load_resolver()
    c = store.conn()

    synced = skipped_unindexed = formal_patched = 0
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
        except urllib.error.HTTPError as exc:
            print(f"sync-prove2me: skipping mission {mid}: HTTP {exc.code}")
            continue

        reports = mission_to_reproduction_reports(
            mission, resources, milestones,
            milestone_histories=histories,
            environments=envs,
        )
        for rep in reports:
            tid = rep["target_id"]
            if tid not in resolver.by_id:
                skipped_unindexed += 1
                continue
            synced += 1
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
                    # Append the Prove2me mission URL into record.formalizations and promote formalized/verified flags monotonically.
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
                                WHEN coalesce(record->'formalizations', '[]'::jsonb) @> to_jsonb(ARRAY[%s]::text[])
                                  THEN coalesce(record->'formalizations', '[]'::jsonb)
                                ELSE coalesce(record->'formalizations', '[]'::jsonb) || to_jsonb(ARRAY[%s]::text[])
                              END
                            )
                        WHERE id = %s
                        """,
                        [rep["mark_verified"], rep["mark_verified"], rep["artifact_url"], rep["artifact_url"], tid],
                    )
                    formal_patched += 1
        if not dry_run:
            c.commit()

    print(
        f"sync-prove2me: scanned {len(missions)} public missions; "
        f"synced {synced} formal verification reports ({formal_patched} records marked formalized; "
        f"{skipped_unindexed} unindexed targets skipped)."
    )
    return 0
