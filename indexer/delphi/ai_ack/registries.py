"""Per-registry AI acknowledgement extractors across all non-arXiv sources.

This module acts as the public dispatcher and stable compatibility facade over:
  - `registry_common` — shared payload builders and local cache map readers
  - `github_signals`  — GitHub README/YAML/commit/bot-contributor extraction
  - `lab_registries`  — Hexagon, aiXiv.online, OpenAI Math, Yang–Mills, Anthropic, Cogentic
  - `repo_registries` — Palomar, Lean/GitHub/APP repositories, and Zenodo
"""

from __future__ import annotations

from typing import Any

import delphi.core as CC
import delphi.sources as S

from .cache import ai_cache, cache_root, today as today_iso
from .github_signals import (
    GH_CASE_RE,
    GITHUB_AI_BOT_MODELS,
    _cached_github_api_json,
    cached_github_texts,
    extract_commit_message_ai_models,
    extract_formalization_yaml_ai,
    github_ai_coauthors,
    github_ai_commit_models,
    github_repo_exact_case,
)
from .lab_registries import (
    _extract_aixiv_online,
    _extract_anthropic_crypto_notes,
    _extract_anthropic_science,
    _extract_cogentic,
    _extract_hexagon,
    _extract_openai_math,
    _extract_yang_mills,
    hexagon_tool_strings,
)
from .registry_common import (
    ML_DOMAINS,
    _NONE_FOUND,
    _make_payload,
    _read_json_cache_dir,
    extract_hexagon_cached_map,
    extract_palomar_cached_map,
)
from .repo_registries import (
    CURATED_REPO_AI_DISCLOSURES,
    _extract_palomar,
    _extract_repo_record,
    _extract_zenodo,
)


def extract_for_non_arxiv_record(
    rec: dict[str, Any],
    *,
    hex_cache: dict[str, dict[str, Any]],
    pal_cache: dict[str, dict[str, Any]],
    allow_network: bool = True,
    fetch_readmes: bool = False,
) -> dict[str, Any] | None:
    """Computes {ai_disclosure, ai_providers, ai_model_ids, ai_models, ai_acknowledgement} for any non-arXiv registry."""
    rid = str(rec["id"])
    src = str(rec["source"])
    key = rid.split("/", 1)[1] if "/" in rid else rid
    today = today_iso()

    if src == "hexagon":
        return _extract_hexagon(rec, key, hex_cache=hex_cache, allow_network=allow_network, today=today)
    if src == "aixiv-online":
        return _extract_aixiv_online(rec, key, allow_network=allow_network, fetch_readmes=fetch_readmes, today=today)
    if src == "openai-math":
        return _extract_openai_math(rec, today=today)
    if src == "yang-mills-group":
        return _extract_yang_mills(rec, key, today=today)
    if src == "anthropic-science":
        return _extract_anthropic_science(rec, key, allow_network=allow_network, today=today)
    if src == "anthropic-crypto-notes":
        return _extract_anthropic_crypto_notes(rec, today=today)
    if src == "cogentic":
        return _extract_cogentic(rec, today=today)
    if src == "palomar":
        return _extract_palomar(
            rec, key, pal_cache=pal_cache, allow_network=allow_network, fetch_readmes=fetch_readmes, today=today
        )
    if src in ("lean", "github", "app"):
        return _extract_repo_record(rec, src, allow_network=allow_network, fetch_readmes=fetch_readmes, today=today)
    if src == "zenodo":
        return _extract_zenodo(rec, key, allow_network=allow_network, today=today)
    return None


__all__ = [
    "CC",
    "CURATED_REPO_AI_DISCLOSURES",
    "GH_CASE_RE",
    "GITHUB_AI_BOT_MODELS",
    "ML_DOMAINS",
    "S",
    "cached_github_texts",
    "extract_commit_message_ai_models",
    "extract_for_non_arxiv_record",
    "extract_formalization_yaml_ai",
    "extract_hexagon_cached_map",
    "extract_palomar_cached_map",
    "github_ai_coauthors",
    "github_ai_commit_models",
    "github_repo_exact_case",
    "hexagon_tool_strings",
]
