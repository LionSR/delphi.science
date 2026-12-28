"""Curated Lean 4 formalization manifests and multi-package corpus sync (`formal-papers`, `lean-pool`).

- `curated` — primary-source-verified `curated_formalizations.json` expansion and Postgres sync
- `discrepancies` — `delphi-discrepancies/v1` calibrated `(target, S1–S5, C1–C5)` proof-gap manifest loader
- `corpora` — sparse-checkout `formalization.yaml` monorepo corpus sync (DeepMind Formal Papers & LeanPool)
"""

from __future__ import annotations

from delphi.formal.curated import load_curated_reports
from delphi.formal.discrepancies import (
    attach_discrepancies_to_report,
    load_discrepancy_manifest,
    normalize_finding,
    resolve_source_url,
)

__all__ = [
    "attach_discrepancies_to_report",
    "load_curated_reports",
    "load_discrepancy_manifest",
    "normalize_finding",
    "resolve_source_url",
]
