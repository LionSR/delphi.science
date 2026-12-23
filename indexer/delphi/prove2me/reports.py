"""Report builders turning verified Prove2Me API missions, public catalog matches, and theorems into reproduction rows."""

from __future__ import annotations

import hashlib
from typing import Any, Callable

from delphi.core.identity import clean_text
from .matching import extract_target_ids, resolve_mission_toolchain
from .urls import _mission_url, _theorem_url, canonical_prove2me_url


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
    mission_name = clean_text(raw_mission_name or mission_id, 140)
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

    discrepancies: list[dict[str, str]] = []
    seen_disc: set[str] = set()

    def _add_disc(entry_id: str, title: str, url: str) -> None:
        clean_title = clean_text(title, 140)
        if not clean_title or clean_title in seen_disc:
            return
        seen_disc.add(clean_title)
        discrepancies.append({"id": entry_id, "title": clean_title, "url": url})

    for g in goals:
        if str(g.get("status") or "") == "Disproved":
            tid = str(g.get("theorem_id") or "").strip()
            label = clean_text(g.get("theorem_title") or g.get("theorem_name") or tid, 110)
            _add_disc(
                f"disproved-{tid}" if tid else f"disproved-{len(discrepancies)}",
                f"Disproved in Lean 4: {label}",
                _theorem_url(tid) if tid else mission_url,
            )

    for ms in milestones:
        thm = ms.get("theorem") if isinstance(ms.get("theorem"), dict) else None
        if thm and str(thm.get("status") or "") == "Disproved":
            tid = str(thm.get("id") or "").strip()
            label = clean_text(ms.get("title") or thm.get("theorem_name") or tid, 110)
            _add_disc(
                f"disproved-{tid}" if tid else f"disproved-ms-{ms.get('id', '')}",
                f"Disproved milestone: {label}",
                _theorem_url(tid) if tid else mission_url,
            )
        ms_id = str(ms.get("id") or "").strip()
        for ev in (milestone_histories or {}).get(ms_id) or []:
            reason = clean_text(ev.get("reason"), 120)
            changed = {str(f) for f in (ev.get("changed_fields") or [])}
            if reason and (changed & {"theorem_id", "milestone_description"}):
                ms_title = clean_text(ms.get("title") or "Milestone", 60)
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
    coverage = clean_text(f"{mission_name}: {'; '.join(cov_parts)}" if cov_parts else mission_name, 240)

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
    return [
        {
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
            "mark_formalized": proved_goals > 0 or ms_completed > 0 or outcome == "reproduced",
            "mark_verified": outcome == "reproduced" and not has_disproof,
        }
        for target_id in targets
    ]


def public_match_to_reproduction_report(
    target_id: str,
    mission: dict[str, Any],
    detail: dict[str, Any],
) -> dict[str, Any]:
    """Converts a verified public Prove2Me mission match into an `open_index.reproductions` report."""
    mission_id = str(mission.get("id") or "").strip()
    mission_name = clean_text(mission.get("name") or mission_id, 140)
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
    captain = clean_text(mission.get("captain") or "", 80)
    goal_titles = [clean_text(g, 160) for g in (detail.get("goals") or []) if clean_text(g, 240)]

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
    coverage = clean_text(f"{mission_name}: {'; '.join(cov_parts)}" if cov_parts else mission_name, 240)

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
    title = clean_text(detail.get("title") or "Prove2Me theorem", 140)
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
        "coverage": clean_text(f"{title}: {'disproved' if is_disproved else 'proved'} in Lean 4", 240),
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
