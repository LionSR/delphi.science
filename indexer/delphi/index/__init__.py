"""Delphi.science indexing, DeepSeek classification, linked-response curation, consolidation, and static build.

Submodules:
  - `common`      — shared paths, constants, stances config, facade helper, and entry persistence helpers
  - `deepseek`    — bounded DeepSeek chat client, `GenerationBudget`, and JSON response validators
  - `discuss`     — linked-response management, stance proposals, and editorial reception summaries
  - `consolidate` — problem deduplication, record cross-linking, and GitHub/Palomar/paper consolidation
  - `build`       — record projection (`to_item`), `items()` assembly, and static `dist/index.json` build
"""

from __future__ import annotations

from delphi.index.build import build, dumps, items, to_item
from delphi.index.common import CATEGORIES, DIST, HERE, ROOT, load, rid, save, saved
from delphi.index.consolidate import (
    consolidate_papers,
    consolidate_repos,
    crosslink,
    merge_palomar_into_github,
    merge_paper_duplicates,
    one_per_problem,
    plan_paper_consolidation,
    plan_repo_consolidation,
)
from delphi.index.deepseek import GenerationBudget, ask, chat, generation_settings, parse_usd
from delphi.index.discuss import DISCUSSED, discuss, disputed, reception, reception_state, upvoting

__all__ = [
    "CATEGORIES",
    "DISCUSSED",
    "DIST",
    "GenerationBudget",
    "HERE",
    "ROOT",
    "ask",
    "build",
    "chat",
    "consolidate_papers",
    "consolidate_repos",
    "crosslink",
    "discuss",
    "disputed",
    "dumps",
    "generation_settings",
    "items",
    "load",
    "merge_palomar_into_github",
    "merge_paper_duplicates",
    "one_per_problem",
    "parse_usd",
    "plan_paper_consolidation",
    "plan_repo_consolidation",
    "reception",
    "reception_state",
    "rid",
    "save",
    "saved",
    "to_item",
    "upvoting",
]
