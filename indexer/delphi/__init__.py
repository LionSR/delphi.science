"""Delphi.science scientific-indexing library.

Layered architecture:
  - `delphi.core`      — DB-free stdlib primitives (constants, cached HTTP client, identity &
    repository filters, BibTeX/TeX parsers, OpenAlex helpers, `UnionFind`).
  - `delphi.db`        — Postgres persistence helpers for citations and reproductions.
  - `delphi.sources`   — source adapters (arXiv, GitHub, Zenodo, Hexagon, Palomar, aiXiv, physics/math catalogs).
  - `delphi.citations` — bibliographic extraction, in-memory resolution, repository dependent
    discovery, Zenodo citers, and citation-graph maintenance.
  - `delphi.works`     — canonical multi-representation work grouping and equivalence edges.
  - `delphi.hygiene`   — graph-wide citation/count drift repair and canonical author aliasing.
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
