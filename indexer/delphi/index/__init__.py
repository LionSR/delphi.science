"""Delphi.science indexing, DeepSeek classification, linked-response curation, consolidation, and static build.

Submodules:
  - `common`      — shared paths, constants, stances config, and entry persistence helpers
  - `deepseek`    — bounded DeepSeek chat client, `GenerationBudget`, and JSON response validators
  - `discuss`     — linked-response management, stance proposals, and editorial reception summaries
  - `consolidate` — problem deduplication, record cross-linking, and GitHub/Palomar/paper consolidation
  - `build`       — record projection (`to_item`), `items()` assembly, and static `dist/index.json` build
"""

from __future__ import annotations

from delphi.index.build import to_item
from delphi.index.common import load, rid
from delphi.index.discuss import DISCUSSED

__all__ = [
    "DISCUSSED",
    "load",
    "rid",
    "to_item",
]
