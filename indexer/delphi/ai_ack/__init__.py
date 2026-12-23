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
from delphi.ai_ack.persist import ack_source_hash, persist_updates
from delphi.ai_ack.registries import extract_for_non_arxiv_record
from delphi.ai_ack.verify import (
    apply_verifications,
    build_review_item,
    parse_verification_items,
    promote_learned_aliases,
    review_reasons,
    summarize_candidates,
)

__all__ = [
    "DISCLOSURE_RANK",
    "MODELS",
    "PROVIDERS",
    "TAXONOMY",
    "TAXONOMY_PATH",
    "ack_source_hash",
    "apply_verifications",
    "build_review_item",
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
    "parse_verification_items",
    "persist_updates",
    "promote_learned_aliases",
    "review_reasons",
    "set_cache_root",
    "summarize_candidates",
    "tex_to_sections",
]
