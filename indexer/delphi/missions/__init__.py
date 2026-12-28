"""Mission manifest and structured reproduction parsers.

- `manifest`       — core `mission.yaml` / `reproduction.yaml` parsing, task cleaning, and schema finalization
- `benchmark_yaml` — native `docs/benchmarks/*/*.yml` paper records, note scoping, and `queue.yml` adapters
- `certified_gaps` — native `home_page/_data/records.yml` certification leaderboard adapter
- `discover`       — GitHub repository mission and reproduction discovery orchestrators
"""

from __future__ import annotations

from delphi.missions.benchmark_yaml import (
    _expand_measurements,
    _first_sentence,
    _infer_queue_run_paper,
    parse_benchmark_paper_yaml,
    parse_benchmark_queue_yaml,
)
from delphi.missions.certified_gaps import parse_certified_gaps_records_yaml
from delphi.missions.discover import discover_repo_mission, discover_repo_reproductions
from delphi.missions.manifest import parse_mission_manifest

__all__ = [
    "_expand_measurements",
    "_first_sentence",
    "_infer_queue_run_paper",
    "discover_repo_mission",
    "discover_repo_reproductions",
    "parse_benchmark_paper_yaml",
    "parse_benchmark_queue_yaml",
    "parse_certified_gaps_records_yaml",
    "parse_mission_manifest",
]
