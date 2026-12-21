"""Focused offline parsers for repository manifests and citation metadata backing `indexer/repo_parsers.py`.

- `yaml_util`     — shared fast PyYAML `CSafeLoader` / `SafeLoader` wrapper with safe fallbacks
- `lake`          — Lean 4 `lakefile.toml`, `lakefile.lean`, and `lake-manifest.json` parsers
- `citation_cff`  — `CITATION.cff` metadata, companion paper, and reference extraction
- `formalization` — `formalization.yaml` v0.4 metadata/references and Lean README formalization leads
- `software`      — `NOTICE`, `pyproject.toml`, git manifests, and `reproduction.yaml` parsers
"""
