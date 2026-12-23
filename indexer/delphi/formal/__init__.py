"""Curated Lean 4 formalization manifests and multi-package corpus sync (`formal-papers`, `lean-pool`).

- `curated` — primary-source-verified `curated_formalizations.json` expansion and Postgres sync
- `discrepancies` — `delphi-discrepancies/v1` calibrated `(target, S1–S5, C1–C5)` proof-gap manifest loader
- `corpora` — sparse-checkout `formalization.yaml` monorepo corpus sync (DeepMind Formal Papers & LeanPool)
"""

from __future__ import annotations

from delphi.formal.corpora import (
    FORMAL_PAPERS_DEFAULT_YEARS,
    FORMAL_PAPERS_SYNC_TAG,
    LEAN_POOL_SYNC_TAG,
    build_formal_paper_report,
    build_lean_pool_report,
    discover_formal_papers_years,
    resolve_yaml_targets,
    sparse_checkout_yamls,
    sync_corpora,
)
from delphi.formal.curated import (
    CURATED_MANIFEST,
    CURATED_SYNC_TAG,
    SUPERSEDED_SYNCS,
    expand_curated_manifest,
    load_curated_reports,
    sync_curated,
)

from delphi.formal.discrepancies import (
    CURATED_DISCREPANCIES_MANIFEST,
    DISCREPANCY_SCHEMA,
    attach_discrepancies_to_report,
    format_discrepancy_summary,
    load_discrepancy_manifest,
    normalize_finding,
    parse_discrepancy_manifest,
    resolve_source_url,
)

__all__ = [
    "CURATED_DISCREPANCIES_MANIFEST",
    "CURATED_MANIFEST",
    "CURATED_SYNC_TAG",
    "DISCREPANCY_SCHEMA",
    "FORMAL_PAPERS_DEFAULT_YEARS",
    "FORMAL_PAPERS_SYNC_TAG",
    "LEAN_POOL_SYNC_TAG",
    "SUPERSEDED_SYNCS",
    "attach_discrepancies_to_report",
    "build_formal_paper_report",
    "build_lean_pool_report",
    "discover_formal_papers_years",
    "expand_curated_manifest",
    "format_discrepancy_summary",
    "load_curated_reports",
    "load_discrepancy_manifest",
    "normalize_finding",
    "parse_discrepancy_manifest",
    "resolve_source_url",
    "resolve_yaml_targets",
    "sparse_checkout_yamls",
    "sync_corpora",
    "sync_curated",
]
