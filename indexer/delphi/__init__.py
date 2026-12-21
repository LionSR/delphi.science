"""Delphi.science scientific-indexing library.

Layered architecture:
  - `delphi.core`      — DB-free stdlib primitives (constants, cached HTTP client, identity &
    repository filters, BibTeX/TeX parsers, OpenAlex helpers, `UnionFind`).
  - `delphi.db`        — Postgres persistence helpers for citations, reproductions, and store.
  - `delphi.common`    — shared facade re-exporting `delphi.core` + `delphi.db.citations`.
  - `delphi.sources`   — source adapters (arXiv, GitHub, Zenodo, Hexagon, Palomar, aiXiv, physics/math catalogs).
  - `delphi.citations` — bibliographic extraction, in-memory resolution, repository dependent
    discovery, Zenodo citers, arXiv-to-AI citation discovery (`arxiv`), OpenAlex/proposal
    external citation sync (`external`), software/reproduction sync (`software`), and graph maintenance.
  - `delphi.manifests` — offline repository manifest and citation metadata parsers
    (`CITATION.cff`, `lakefile`, `formalization.yaml`, `pyproject.toml`, `NOTICE`, `reproduction.yaml`).
  - `delphi.missions`  — declarative `mission.yaml` / `reproduction.yaml` and native benchmark/leaderboard adapters.
  - `delphi.formal`    — curated Lean 4 formalization manifests and monorepo corpus sync (`formal-papers`, `lean-pool`).
  - `delphi.datasets`  — author-declared paper data/code repository extraction and linking.
  - `delphi.experiments` — experimental realizations of theoretical proposals.
  - `delphi.works`     — canonical multi-representation work grouping and equivalence edges.
  - `delphi.hygiene`   — graph-wide citation/count drift repair, canonical author aliasing, and Crossref ingestion.
  - `delphi.index`     — DeepSeek classification, linked-response curation, problem/repo/paper
    consolidation, and static index build.
  - `delphi.ai_ack`    — llm-zoo AI model catalog and 3-state AI disclosure extraction.
  - `delphi.prove2me`  — Prove2Me Lean 4 formal-verification mission sync.
  - `delphi.responses` — response discovery strategies (blogs, hubs, citations, preprints, X).
"""

from __future__ import annotations

from delphi import core

__version__ = "0.1.0"
__all__ = ["__version__", "core"]
