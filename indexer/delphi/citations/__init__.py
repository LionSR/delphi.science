"""Citation extraction, in-memory resolution, repository dependent discovery, and graph maintenance.

Submodules:
  - `extractors`    — per-source bibliographic reference extractors (Hexagon, Palomar, OpenAI Math, Zenodo, aiXiv.online, PDFs, repos)
  - `resolver`      — `Resolver` in-memory matching index and `load_resolver`
  - `storage`       — shared-README guards, citation edge builders, and batch upserts
  - `llm_resolve`   — unresolved reference inspection and DeepSeek Flash disambiguation
  - `repo_extract`  — single-pass forward reference extraction for GitHub, Lean, and app repositories
  - `repo_discover` — reverse dependent & citation discovery (GitHub Code Search, OpenAlex, Zenodo)
  - `zenodo_citers` — OpenAlex Zenodo-citer discovery and upstream deposit ingestion
  - `maintenance`   — GraphQL star count sync and idempotent graph/record consolidation
  - `software`      — fork-divergence gating, Lean Lake dep extraction, and reproduction sync
  - `arxiv`         — arXiv-to-AI candidate discovery, HTML/source parsing, and citation resolution
  - `external`      — OpenAlex sync, community proposal verification, and arXiv/AI promotion & backfill
"""
