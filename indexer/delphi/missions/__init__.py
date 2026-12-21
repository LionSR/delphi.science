"""Mission manifest and structured reproduction parsers backing `indexer/missions.py`.

- `manifest`       — core `mission.yaml` / `reproduction.yaml` parsing, task cleaning, and schema finalization
- `benchmark_yaml` — native `docs/benchmarks/*/*.yml` paper records, note scoping, and `queue.yml` adapters
- `certified_gaps` — native `home_page/_data/records.yml` certification leaderboard adapter
- `discover`       — GitHub repository mission and reproduction discovery orchestrators
"""

from __future__ import annotations

from delphi.missions.benchmark_yaml import (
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
    parse_mission_manifest,
    parse_mission_manifest_doc,
)

__all__ = [
    "BENCHMARK_SKIP_YMLS",
    "VALID_MISSION_KINDS",
    "discover_repo_mission",
    "discover_repo_reproductions",
    "parse_benchmark_paper_yaml",
    "parse_benchmark_queue_yaml",
    "parse_certified_gaps_records_yaml",
    "parse_mission_manifest",
    "parse_mission_manifest_doc",
]
