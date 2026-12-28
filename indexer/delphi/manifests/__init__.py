"""Offline parsers for repository manifests and citation metadata.

- `yaml_util`     — shared fast PyYAML `CSafeLoader` / `SafeLoader` wrapper with safe fallbacks
- `lake`          — Lean 4 `lakefile.toml`, `lakefile.lean`, and `lake-manifest.json` parsers
- `citation_cff`  — `CITATION.cff` metadata, companion paper, and reference extraction
- `formalization` — `formalization.yaml` v0.4 metadata/references and Lean README formalization leads
- `software`      — `NOTICE`, `pyproject.toml`, git manifests, and `reproduction.yaml` parsers
"""

from __future__ import annotations

from delphi.manifests.citation_cff import (
    parse_citation_cff_companion_and_refs,
    parse_citation_cff_metadata,
    parse_citation_cff_refs,
)
from delphi.manifests.formalization import (
    SKIP_FORMALIZE_TARGETS,
    STATEMENT_ONLY_ROLES,
    _INLINE_HEXAGON_RE,
    extract_readme_formalizes,
    parse_formalization_yaml_meta,
    parse_formalization_yaml_refs,
)
from delphi.manifests.lake import (
    parse_lake_manifest,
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

__all__ = [
    "SKIP_FORMALIZE_TARGETS",
    "STATEMENT_ONLY_ROLES",
    "_INLINE_HEXAGON_RE",
    "extract_readme_formalizes",
    "parse_citation_cff_companion_and_refs",
    "parse_citation_cff_metadata",
    "parse_citation_cff_refs",
    "parse_formalization_yaml_meta",
    "parse_formalization_yaml_refs",
    "parse_git_manifest_urls",
    "parse_lake_manifest",
    "parse_lake_manifest_refs",
    "parse_lakefile_lean",
    "parse_lakefile_refs",
    "parse_lakefile_toml",
    "parse_notice_attributions",
    "parse_pyproject_deps",
    "parse_reproduction_manifest",
]
