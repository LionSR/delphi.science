"""Native CertifiedGaps-style `home_page/_data/records.yml` leaderboard mission adapter."""

from __future__ import annotations

from typing import Any

from delphi.core.identity import clean_text
import delphi.core as CC
from delphi.manifests.yaml_util import safe_yaml_dict
from delphi.missions.manifest import _finalize_mission, _resolve_repo_url


def _build_challenge_task(
    ch: dict[str, Any],
    *,
    families: dict[str, str],
    owner_repo: str,
    branch: str,
    queue_url: str,
) -> tuple[dict[str, Any] | None, str]:
    """Builds `(task, target_paper_id)` for a single CertifiedGaps `challenges:` item."""
    cid = clean_text(ch.get("id"), 80)
    if not cid:
        return None, ""
    link = _resolve_repo_url(str(ch.get("link") or ""), owner_repo, branch)
    tid = ""
    if link:
        cand, _, _ = CC.canonical_target(url=link, raw_text=link)
        if cand and not cand.startswith("github/"):
            tid = cand
    raw_need = str(ch.get("need") or "")
    need = clean_text(raw_need, 340)
    kind = "lean" if "lean 4 kernel" in raw_need.lower() or "unconditional" in raw_need.lower() else "certificate"
    task: dict[str, Any] = {
        "id": cid,
        "title": clean_text(ch.get("title") or cid, 160),
        "kind": kind,
        "group": families.get(str(ch.get("family") or ""), clean_text(ch.get("family"), 80)),
        "url": link or queue_url,
        "summary": need,
    }
    if tid:
        task["paper"] = tid
    return task, tid


def _build_target_record_task(
    rec: dict[str, Any],
    *,
    families: dict[str, str],
    base_site: str,
    queue_url: str,
) -> dict[str, Any] | None:
    """Builds a certification task for a `tier: target` leaderboard record."""
    rid = clean_text(rec.get("id"), 80)
    if not rid:
        return None
    fam = families.get(str(rec.get("family") or ""), clean_text(rec.get("family"), 80))
    param = clean_text(rec.get("parameter"), 60)
    est = rec.get("estimate") if isinstance(rec.get("estimate"), dict) else {}
    summary = clean_text(est.get("text") or rec.get("notes") or f"Certify uniform spectral gap for {fam} ({param}).", 340)
    return {
        "id": rid,
        "title": f"{fam}: {param}" if fam and param else (fam or rid),
        "kind": "certificate",
        "group": fam,
        "url": f"{base_site}/leaderboard.html#{rid}" if base_site else queue_url,
        "summary": summary,
    }


def _certified_gaps_prompt(owner_repo: str, queue_url: str) -> str:
    return "\n".join([
        f"Work on an open spectral-gap certification challenge or tighter bound in https://github.com/{owner_repo} ({queue_url}).",
        "Read AGENTS.md and CONTRIBUTING.md first. Check existing certified points in home_page/_data/records.yml and Delphi forum threads before running compute.",
        "Produce a standalone Julia checker (`code/models/<slug>/check.jl`), a Lean 4 theorem under `code/leaderboard/` (using only standard axioms), update `home_page/_data/records.yml`, validate with `check_records.jl`, and open a PR.",
    ])


def parse_certified_gaps_records_yaml(
    text: str,
    *,
    owner_repo: str,
    branch: str = "main",
    site_url: str = "",
) -> dict[str, Any]:
    """Parses a CertifiedGaps-style `home_page/_data/records.yml` leaderboard into an OpenAPI Mission dict."""
    doc = safe_yaml_dict(text)
    if not doc or not isinstance(doc.get("records"), list):
        return {}

    families = {
        str(f.get("key") or ""): clean_text(f.get("name") or f.get("key"), 120)
        for f in (doc.get("families") or [])
        if isinstance(f, dict) and f.get("key")
    }
    base_site = site_url.rstrip("/") if site_url else ""
    queue_url = (
        f"{base_site}/leaderboard.html#challenges"
        if base_site
        else f"https://github.com/{owner_repo}/blob/{branch}/home_page/_data/records.yml"
    )
    contribute_url = (
        f"{base_site}/contribute.html"
        if base_site
        else f"https://github.com/{owner_repo}/blob/{branch}/CONTRIBUTING.md"
    )

    tasks: list[dict[str, Any]] = []
    queue_ids: list[str] = []

    for ch in doc.get("challenges") or []:
        if not isinstance(ch, dict):
            continue
        task, tid = _build_challenge_task(
            ch,
            families=families,
            owner_repo=owner_repo,
            branch=branch,
            queue_url=queue_url,
        )
        if not task:
            continue
        if tid and tid not in queue_ids:
            queue_ids.append(tid)
        tasks.append(task)

    completed = 0
    for rec in doc.get("records") or []:
        if not isinstance(rec, dict):
            continue
        tier = str(rec.get("tier") or "").strip().lower()
        if tier != "target":
            completed += 1
            continue
        if target_task := _build_target_record_task(
            rec,
            families=families,
            base_site=base_site,
            queue_url=queue_url,
        ):
            tasks.append(target_task)

    repo_name = owner_repo.split("/", 1)[-1]
    return _finalize_mission({
        "title": f"{repo_name}: Certified spectral gap challenges & open targets",
        "summary": f"Open computer-certified gap bounds, tighter thresholds, and unconditional Lean 4 kernel proofs across {len(families)} quantum spin chain and ladder families.",
        "kind": "certification",
        "queue_url": queue_url,
        "contribute_url": contribute_url,
        "skill": "AGENTS.md",
        "prompt": _certified_gaps_prompt(owner_repo, queue_url),
        "queue": queue_ids[:50],
        "tasks": tasks[:60],
        "stats": {
            "open_tasks": len(tasks),
            "completed": completed,
            "families": len(families),
        },
    })
