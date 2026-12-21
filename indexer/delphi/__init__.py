"""Delphi.science scientific-indexing library.

Layered architecture:
  - `delphi.core`      — DB-free stdlib primitives (constants, cached HTTP client, identity &
    repository filters, BibTeX/TeX parsers, OpenAlex helpers, `UnionFind`).
  - `delphi.citations` — bibliographic extraction, in-memory resolution, repository dependent
    discovery, Zenodo citers, and citation-graph maintenance.
  - `delphi.index`     — DeepSeek classification, linked-response curation, problem/repo/paper
    consolidation, and static index build.
  - `delphi.db`        — Postgres persistence helpers for citations and reproductions.
"""

from __future__ import annotations

from delphi import core

__version__ = "0.1.0"
__all__ = ["__version__", "core"]
