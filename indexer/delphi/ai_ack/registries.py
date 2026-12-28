"""AI acknowledgement extraction for every source other than arXiv: picks the extractor for a record's source."""

from __future__ import annotations

from typing import Any

from delphi.sources.base import today as today_iso

from .lab_registries import (
    _extract_aixiv_online,
    _extract_anthropic_crypto_notes,
    _extract_anthropic_science,
    _extract_cogentic,
    _extract_hexagon,
    _extract_openai_math,
    _extract_yang_mills,
)
from .repo_registries import _extract_palomar, _extract_repo_record, _extract_zenodo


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
