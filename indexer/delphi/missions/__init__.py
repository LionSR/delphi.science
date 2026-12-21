"""Mission manifest and structured reproduction parsers backing `indexer/missions.py`.

- `manifest`       — core `mission.yaml` / `reproduction.yaml` parsing, task cleaning, and schema finalization
- `benchmark_yaml` — native `docs/benchmarks/*/*.yml` paper records, note scoping, and `queue.yml` adapters
- `certified_gaps` — native `home_page/_data/records.yml` certification leaderboard adapter
- `discover`       — GitHub repository mission and reproduction discovery orchestrators
"""

from __future__ import annotations

from delphi.missions.benchmark_yaml import (
    ARXIV_HINT_RE,
    ARXIV_PREFIX_RE,
    CONFIDENCE_TAG_RE,
    DISCREPANCY_REASON_TAGS,
    MEASUREMENT_PLACEHOLDER_RE,
    SEVERITY_TAG_RE,
    _base_ref,
    _benchmark_paper_outcome,
    _build_benchmark_page_map,
    _clean_markdown,
    _expand_measurements,
    _extract_scores,
    _first_sentence,
    _format_discrepancy_summary,
    _infer_queue_run_paper,
    _merge_score,
    _parse_benchmark_notes,
    _scope_notes_for_paper,
    parse_benchmark_paper_yaml,
    parse_benchmark_queue_yaml,
)
from delphi.missions.certified_gaps import (
    parse_certified_gaps_records_yaml,
)
from delphi.missions.discover import (
    BENCHMARK_SKIP_YMLS,
    discover_repo_mission,
    discover_repo_reproductions,
)
from delphi.missions.manifest import (
    VALID_MISSION_KINDS,
    _clean,
    _clean_stats,
    _clean_task,
    _dedup_refs,
    _finalize_mission,
    _paper_arxiv_id,
    _resolve_repo_url,
    parse_mission_manifest,
    parse_mission_manifest_doc,
)

__all__ = [
    "ARXIV_HINT_RE",
    "ARXIV_PREFIX_RE",
    "BENCHMARK_SKIP_YMLS",
    "CONFIDENCE_TAG_RE",
    "DISCREPANCY_REASON_TAGS",
    "MEASUREMENT_PLACEHOLDER_RE",
    "SEVERITY_TAG_RE",
    "VALID_MISSION_KINDS",
    "_base_ref",
    "_benchmark_paper_outcome",
    "_build_benchmark_page_map",
    "_clean",
    "_clean_markdown",
    "_clean_stats",
    "_clean_task",
    "_dedup_refs",
    "_expand_measurements",
    "_extract_scores",
    "_finalize_mission",
    "_first_sentence",
    "_format_discrepancy_summary",
    "_infer_queue_run_paper",
    "_merge_score",
    "_paper_arxiv_id",
    "_parse_benchmark_notes",
    "_resolve_repo_url",
    "_scope_notes_for_paper",
    "discover_repo_mission",
    "discover_repo_reproductions",
    "parse_benchmark_paper_yaml",
    "parse_benchmark_queue_yaml",
    "parse_certified_gaps_records_yaml",
    "parse_mission_manifest",
    "parse_mission_manifest_doc",
]
