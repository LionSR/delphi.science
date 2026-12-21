"""Backward-compatible facade for offline repository manifest and citation metadata parsers.

Core modules live in `delphi.manifests` (`indexer/delphi/manifests/`):
  - `delphi.manifests.yaml_util`     — shared fast PyYAML `CSafeLoader` / `SafeLoader` helpers
  - `delphi.manifests.lake`          — Lean 4 `lakefile.toml`, `lakefile.lean`, and `lake-manifest.json`
  - `delphi.manifests.citation_cff`  — `CITATION.cff` metadata, companion paper info, and references
  - `delphi.manifests.formalization` — `formalization.yaml` v0.4 metadata/refs and Lean README leads
  - `delphi.manifests.software`      — `NOTICE`, `pyproject.toml`, git manifests, and `reproduction.yaml`
"""

from __future__ import annotations

from delphi.manifests.citation_cff import (
    _cff_authors,
    parse_citation_cff_companion_and_refs,
    parse_citation_cff_metadata,
    parse_citation_cff_refs,
)
from delphi.manifests.formalization import (
    HUMAN_REVIEW_STATUSES,
    SKIP_FORMALIZE_TARGETS,
    STANDARD_LEAN_AXIOMS,
    STATEMENT_ONLY_ROLES,
    _INLINE_HEXAGON_RE,
    _PAPER_TARGET_PREFIXES,
    _README_FORMALIZES_RE,
    _README_STOP_SECTION_RE,
    _yaml_source_relation,
    extract_readme_formalizes,
    parse_formalization_yaml_meta,
    parse_formalization_yaml_refs,
)
from delphi.manifests.lake import (
    parse_lake_manifest,
    parse_lake_manifest_entries,
    parse_lake_manifest_refs,
    parse_lakefile_lean,
    parse_lakefile_refs,
    parse_lakefile_toml,
)
from delphi.manifests.software import (
    parse_git_manifest_urls,
    parse_notice_attributions,
    parse_pyproject_deps,
    parse_reproduction_manifest,
)
from delphi.manifests.yaml_util import (
    safe_yaml_dict,
    safe_yaml_load,
)

_safe_yaml_load = safe_yaml_load

__all__ = [
    "HUMAN_REVIEW_STATUSES",
    "SKIP_FORMALIZE_TARGETS",
    "STANDARD_LEAN_AXIOMS",
    "STATEMENT_ONLY_ROLES",
    "_INLINE_HEXAGON_RE",
    "_PAPER_TARGET_PREFIXES",
    "_README_FORMALIZES_RE",
    "_README_STOP_SECTION_RE",
    "_cff_authors",
    "_safe_yaml_load",
    "_yaml_source_relation",
    "extract_readme_formalizes",
    "parse_citation_cff_companion_and_refs",
    "parse_citation_cff_metadata",
    "parse_citation_cff_refs",
    "parse_formalization_yaml_meta",
    "parse_formalization_yaml_refs",
    "parse_git_manifest_urls",
    "parse_lake_manifest",
    "parse_lake_manifest_entries",
    "parse_lake_manifest_refs",
    "parse_lakefile_lean",
    "parse_lakefile_refs",
    "parse_lakefile_toml",
    "parse_notice_attributions",
    "parse_pyproject_deps",
    "parse_reproduction_manifest",
    "safe_yaml_dict",
    "safe_yaml_load",
]
