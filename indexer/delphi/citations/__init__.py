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
"""

from __future__ import annotations

from delphi.citations.extractors import (
    EXTRACTORS,
    extract_aixiv_online,
    extract_github_like,
    extract_hexagon,
    extract_openai_math,
    extract_palomar,
    extract_repo,
    extract_zenodo,
    parse_pdf_references,
    parse_reference_text,
)
from delphi.citations.repo_discover import (
    discover_github_dependents,
    discover_openalex_and_zenodo,
    gh_code_search,
    upsert_external_citations,
)
from delphi.citations.repo_extract import extract_repo_references, is_notice_path
from delphi.citations.resolver import Resolver, load_resolver
from delphi.citations.storage import (
    build_citation_row,
    is_shared_readme_ref,
    load_shared_github_repos,
    prune_shared_readme_citations,
    upsert_batch,
)

__all__ = [
    "EXTRACTORS",
    "Resolver",
    "build_citation_row",
    "discover_github_dependents",
    "discover_openalex_and_zenodo",
    "extract_aixiv_online",
    "extract_github_like",
    "extract_hexagon",
    "extract_openai_math",
    "extract_palomar",
    "extract_repo",
    "extract_repo_references",
    "extract_zenodo",
    "gh_code_search",
    "is_notice_path",
    "is_shared_readme_ref",
    "load_resolver",
    "load_shared_github_repos",
    "parse_pdf_references",
    "parse_reference_text",
    "prune_shared_readme_citations",
    "upsert_batch",
    "upsert_external_citations",
]
