"""GitHub repository mission and structured reproduction discovery orchestrators."""

from __future__ import annotations

from typing import Any, Callable

from delphi.manifests.software import parse_reproduction_manifest
from delphi.manifests.yaml_util import safe_yaml_dict
from delphi.missions.benchmark_yaml import parse_benchmark_paper_yaml, parse_benchmark_queue_yaml
from delphi.missions.certified_gaps import parse_certified_gaps_records_yaml
from delphi.missions.manifest import _dedup_refs, _finalize_mission, parse_mission_manifest_doc

BENCHMARK_SKIP_YMLS = frozenset({"comparisons.yml", "explore.yml", "index.yml", "protocol.yml", "queue.yml", "tags.yml"})


def discover_repo_mission(
    owner_repo: str,
    branch: str,
    root_files: set[str],
    fetch_text: Callable[[str], str | None],
    *,
    homepage: str = "",
    page_to_papers: dict[str, list[str]] | None = None,
    all_papers: list[str] | None = None,
    completed_count: int = 0,
    discrepancy_count: int = 0,
) -> tuple[str, dict[str, Any]]:
    """Discovers a repository's Mission metadata from `mission.yaml` / `reproduction.yaml` or native structured queues."""
    manifest_file = next((n for n in ("mission.yaml", "reproduction.yaml") if n in root_files), "")
    explicit: dict[str, Any] = {}
    raw_doc: dict[str, Any] = {}
    if manifest_file:
        if txt := fetch_text(manifest_file):
            raw_doc = safe_yaml_dict(txt)
            explicit = parse_mission_manifest_doc(raw_doc)

    # Native queue enrichment when declared via mission.yaml pointers or auto-detected in well-known locations.
    derived: dict[str, Any] = {}
    queue_file = str(raw_doc.get("queue_file") or ("docs/benchmarks/queue.yml" if "docs" in root_files else "")).strip()
    leaderboard_file = str(raw_doc.get("leaderboard_file") or ("home_page/_data/records.yml" if "home_page" in root_files else "")).strip()

    if queue_file and (q_txt := fetch_text(queue_file)):
        derived = parse_benchmark_queue_yaml(
            q_txt,
            owner_repo=owner_repo,
            branch=branch,
            site_url=homepage,
            page_to_papers=page_to_papers,
            all_papers=all_papers,
            completed_count=completed_count,
            discrepancy_count=discrepancy_count,
        )
        if derived and not manifest_file:
            manifest_file = queue_file
    elif leaderboard_file and (l_txt := fetch_text(leaderboard_file)):
        derived = parse_certified_gaps_records_yaml(
            l_txt,
            owner_repo=owner_repo,
            branch=branch,
            site_url=homepage,
        )
        if derived and not manifest_file:
            manifest_file = leaderboard_file

    if not explicit and not derived:
        return manifest_file, {}
    # Explicit mission.yaml fields override auto-derived defaults while keeping derived tasks/stats if omitted.
    merged = {**derived, **explicit}
    if derived.get("stats"):
        stats = dict(derived["stats"])
        if explicit.get("tasks"):  # the count is of the queue's tasks, and the manifest lists its own
            stats.pop("open_tasks", None)
        merged["stats"] = {**stats, **(explicit.get("stats") or {})}
    return manifest_file, _finalize_mission(merged)


def discover_repo_reproductions(
    citing_id: str,
    owner_repo: str,
    branch: str,
    root_files: set[str],
    fetch_text: Callable[[str], str | None],
    *,
    list_benchmark_ymls: Callable[[], list[str]] | None = None,
    homepage: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]]:
    """Harvests structured reproductions from `mission.yaml` / `reproduction.yaml` and `docs/benchmarks/*/*.yml`."""
    reports: list[dict[str, Any]] = []
    refs: list[dict[str, Any]] = []
    page_map: dict[str, list[str]] = {}
    seen_rep: set[tuple[str, str]] = set()

    for rmf in ("reproduction.yaml", "mission.yaml"):
        if rmf not in root_files:
            continue
        if txt := fetch_text(rmf):
            ev = f"https://github.com/{owner_repo}/blob/{branch}/{rmf}"
            r_refs, r_reports = parse_reproduction_manifest(txt, citing_id, manifest_url=ev)
            for rep in r_reports:
                key = (rep["target_id"], rep["artifact_url"])
                if key not in seen_rep:
                    seen_rep.add(key)
                    reports.append(rep)
            refs.extend(r_refs)

    if "docs" in root_files and list_benchmark_ymls:
        for rel in list_benchmark_ymls():
            base = rel.rsplit("/", 1)[-1]
            if base in BENCHMARK_SKIP_YMLS or rel.count("/") < 3:
                continue
            if txt := fetch_text(rel):
                p_reps, p_refs, p_map = parse_benchmark_paper_yaml(
                    txt,
                    rel,
                    citing_id=citing_id,
                    owner_repo=owner_repo,
                    branch=branch,
                    site_url=homepage,
                )
                for rep in p_reps:
                    key = (rep["target_id"], rep["artifact_url"])
                    if key not in seen_rep:
                        seen_rep.add(key)
                        reports.append(rep)
                refs.extend(p_refs)
                for k, vals in p_map.items():
                    page_map.setdefault(k, [])
                    for v in vals:
                        if v not in page_map[k]:
                            page_map[k].append(v)

    return reports, _dedup_refs(refs), page_map
