"""Shared cache paths, disclosure state ranking, and date utilities."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

import delphi.core as CC
from delphi.core.constants import ROOT

TAXONOMY_PATH = ROOT / "site" / "lib" / "records" / "ai-models.json"
INSPIRE_LIT = "https://inspirehep.net/api/literature"

DISCLOSURE_RANK: dict[str, int] = {"": 0, "none_found": 1, "explicit_none": 2, "declared": 3}

_CACHE_OVERRIDE: Path | None = (
    Path(os.environ["ORI_CACHE_DIR"]) if os.environ.get("ORI_CACHE_DIR") else None
)


def cache_root() -> Path:
    """The cache root: ORI_CACHE_DIR or `set_cache_root()`, else the shared citations cache."""
    return _CACHE_OVERRIDE if _CACHE_OVERRIDE is not None else CC.CACHE


def ai_cache() -> Path:
    return cache_root() / "ai-ack"


def arxiv_cit_cache() -> Path:
    return cache_root() / "arxiv-ai"


def set_cache_root(path: Path | None) -> None:
    global _CACHE_OVERRIDE
    _CACHE_OVERRIDE = path


def effective_disclosure(rec: dict[str, Any]) -> str:
    raw = str(rec.get("ai_disclosure") or "").strip()
    if raw == "declared" or rec.get("ai_providers"):
        return "declared"
    if raw in ("explicit_none", "none_found"):
        return raw
    return ""


def today() -> str:
    return dt.date.today().isoformat()
