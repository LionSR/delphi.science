"""Shared payload builders and local cache readers for non-arXiv AI acknowledgement extractors."""

from __future__ import annotations

import json
import sys
from typing import Any

from .cache import ai_cache as _default_ai_cache, cache_root as _default_cache_root


def reg_attr(name: str, default: Any) -> Any:
    """Resolves a patchable helper through `delphi.ai_ack.registries` when loaded."""
    mod = sys.modules.get("delphi.ai_ack.registries")
    return getattr(mod, name, default) if mod is not None else default


def ai_cache() -> Any:
    return reg_attr("ai_cache", _default_ai_cache)()


def cache_root() -> Any:
    return reg_attr("cache_root", _default_cache_root)()

ML_DOMAINS = frozenset({"cs.CL", "cs.AI", "cs.LG", "cs.IR", "cs.CV", "cs.MA", "cs.SE", "cs.HC", "stat.ML"})

_NONE_FOUND: dict[str, Any] = {
    "ai_disclosure": "none_found",
    "ai_providers": [],
    "ai_model_ids": [],
    "ai_models": [],
}


def _make_payload(
    *,
    disclosure: str,
    providers: list[str] | None = None,
    model_ids: list[str] | None = None,
    models: list[str] | None = None,
    source: str = "",
    section: str = "",
    quote: str = "",
    url: str = "",
    extracted_at: str = "",
    max_models: int = 16,
) -> dict[str, Any]:
    ack = {
        k: v
        for k, v in {
            "source": source,
            "section": section,
            "quote": quote,
            "url": url,
            "extracted_at": extracted_at,
        }.items()
        if v
    }
    payload: dict[str, Any] = {
        "ai_disclosure": disclosure,
        "ai_providers": list(providers or []),
        "ai_model_ids": list(model_ids or [])[:max_models],
        "ai_models": list(models or [])[:max_models],
    }
    if ack:
        payload["ai_acknowledgement"] = ack
    return payload


def _read_json_cache_dir(bucket: str) -> list[dict[str, Any]]:
    cache_dir = cache_root() / bucket
    if not cache_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for p in cache_dir.iterdir():
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_bytes())
        except Exception:
            continue
        if isinstance(data, dict):
            items.append(data)
    return items


def extract_hexagon_cached_map() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for data in _read_json_cache_dir("hexagon"):
        work = data.get("work")
        if isinstance(work, dict) and work.get("identifier"):
            out[str(work["identifier"])] = work
    return out


def extract_palomar_cached_map() -> dict[str, dict[str, Any]]:
    return {str(data["id"]): data for data in _read_json_cache_dir("palomar") if data.get("id")}
