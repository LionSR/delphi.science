"""AI model catalogue (`llm-zoo`) and 3-state AI disclosure extraction across registries and arXiv."""

from __future__ import annotations

from delphi.ai_ack.arxiv import inspect_arxiv_paper
from delphi.ai_ack.cache import DISCLOSURE_RANK, TAXONOMY_PATH, cache_root, effective_disclosure, set_cache_root
from delphi.ai_ack.catalog import (
    MODELS,
    PROVIDERS,
    TAXONOMY,
    ids_to_providers_and_labels,
    match_free_text_models,
    normalize_declared_models,
)
from delphi.ai_ack.extract import (
    extract_disclosure_from_sections,
    extract_from_plain_text,
    extract_from_sections,
    extract_pdf_ack,
    html_to_sections,
    markdown_to_sections,
    tex_to_sections,
)
from delphi.ai_ack.persist import persist_updates
from delphi.ai_ack.registries import extract_for_non_arxiv_record

__all__ = [
    "DISCLOSURE_RANK",
    "MODELS",
    "PROVIDERS",
    "TAXONOMY",
    "TAXONOMY_PATH",
    "cache_root",
    "effective_disclosure",
    "extract_disclosure_from_sections",
    "extract_for_non_arxiv_record",
    "extract_from_plain_text",
    "extract_from_sections",
    "extract_pdf_ack",
    "html_to_sections",
    "ids_to_providers_and_labels",
    "inspect_arxiv_paper",
    "markdown_to_sections",
    "match_free_text_models",
    "normalize_declared_models",
    "persist_updates",
    "set_cache_root",
    "tex_to_sections",
]
