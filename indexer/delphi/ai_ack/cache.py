"""Shared cache paths, disclosure state ranking, and date utilities."""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path
from typing import Any

import citation_common as CC
from delphi.core.constants import ROOT

TAXONOMY_PATH = ROOT / "site" / "lib" / "records" / "ai-models.json"
INSPIRE_LIT = "https://inspirehep.net/api/literature"

DISCLOSURE_RANK: dict[str, int] = {"": 0, "none_found": 1, "explicit_none": 2, "declared": 3}

_CACHE_OVERRIDE: Path | None = (
    Path(os.environ["ORI_CACHE_DIR"]) if os.environ.get("ORI_CACHE_DIR") else None
)


def _facade() -> Any:
    mod = sys.modules.get("ai_acknowledgements")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    if main_file and Path(str(main_file)).name == "ai_acknowledgements.py":
        return main_mod
    return None


def cache_root() -> Path:
    """Returns active cache root, honoring CLI overrides and test monkeypatches on either `ai_acknowledgements` or `delphi.ai_ack.cache`."""
    facade = _facade()
    if facade is not None and hasattr(facade, "_CACHE_OVERRIDE"):
        override = getattr(facade, "_CACHE_OVERRIDE")
        if override is not None:
            return override
    return _CACHE_OVERRIDE if _CACHE_OVERRIDE is not None else CC.CACHE


def ai_cache() -> Path:
    return cache_root() / "ai-ack"


def arxiv_cit_cache() -> Path:
    return cache_root() / "arxiv-ai"


def set_cache_root(path: Path | None) -> None:
    global _CACHE_OVERRIDE
    _CACHE_OVERRIDE = path
    facade = _facade()
    if facade is not None:
        setattr(facade, "_CACHE_OVERRIDE", path)


def effective_disclosure(rec: dict[str, Any]) -> str:
    raw = str(rec.get("ai_disclosure") or "").strip()
    if raw == "declared" or rec.get("ai_providers"):
        return "declared"
    if raw in ("explicit_none", "none_found"):
        return raw
    return ""


def today() -> str:
    return dt.date.today().isoformat()
