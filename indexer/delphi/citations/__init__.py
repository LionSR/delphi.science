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

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "EXTRACTORS": ("extractors", "EXTRACTORS"),
    "extract_aixiv_online": ("extractors", "extract_aixiv_online"),
    "extract_github_like": ("extractors", "extract_github_like"),
    "extract_hexagon": ("extractors", "extract_hexagon"),
    "extract_openai_math": ("extractors", "extract_openai_math"),
    "extract_palomar": ("extractors", "extract_palomar"),
    "extract_repo": ("extractors", "extract_repo"),
    "extract_zenodo": ("extractors", "extract_zenodo"),
    "parse_pdf_references": ("extractors", "parse_pdf_references"),
    "parse_reference_text": ("extractors", "parse_reference_text"),
    "discover_github_dependents": ("repo_discover", "discover_github_dependents"),
    "discover_openalex_and_zenodo": ("repo_discover", "discover_openalex_and_zenodo"),
    "gh_code_search": ("repo_discover", "gh_code_search"),
    "upsert_external_citations": ("repo_discover", "upsert_external_citations"),
    "extract_repo_references": ("repo_extract", "extract_repo_references"),
    "is_notice_path": ("repo_extract", "is_notice_path"),
    "Resolver": ("resolver", "Resolver"),
    "load_resolver": ("resolver", "load_resolver"),
    "build_citation_row": ("storage", "build_citation_row"),
    "is_shared_readme_ref": ("storage", "is_shared_readme_ref"),
    "load_shared_github_repos": ("storage", "load_shared_github_repos"),
    "prune_shared_readme_citations": ("storage", "prune_shared_readme_citations"),
    "sync_internal_links": ("storage", "sync_internal_links"),
    "resolve_references": ("storage", "resolve_references"),
    "upsert_batch": ("storage", "upsert_batch"),
    "sync_reproductions": ("software", "sync_reproductions"),
    "extract_github_repo_refs": ("software", "extract_github_repo_refs"),
    "extract_lean_deps_from_repo": ("software", "extract_lean_deps_from_repo"),
    "is_diverged_fork": ("software", "is_diverged_fork"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    submod_name, attr_name = target
    mod = importlib.import_module(f"{__name__}.{submod_name}")
    value = getattr(mod, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
