"""Shared paths, constants, stance config, facade lookup, and entry persistence helpers for delphi.index."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Iterable

import delphi.db.store as store
from delphi.core.constants import HERE, ROOT
from delphi.db.store import Conflict, Ref

DIST = ROOT / "dist"
SITE = "https://agenticpapers.app"
APP_INDEX = f"{SITE}/papers/index.json"

# Display labels for the labeller's categories; they describe the entry, not who added it.
CATEGORIES = {
    "research": "Research",
    "library": "Library / code",
    "dataset": "Dataset",
    "non-research": "Not research",
    "fiction": "Fiction / creative work",
    "low-info": "Little information",
    "harmful": "Hidden: flagged content",
}
MAX_ADDS_PER_DAY = 20  # per GitHub login
BATCH = 20
RECEPTION_CHARS = 400

# Stances, which count as upvotes and which mark a record disputed; shared with the site.
_STANCES_PATH = ROOT / "site" / "lib" / "records" / "stances.json"
STANCE_FILE: dict[str, Any] = (
    json.loads(_STANCES_PATH.read_text())
    if _STANCES_PATH.exists()
    else {"stances": {}, "upvoting": [], "disputing": []}
)
STANCES: dict[str, str] = STANCE_FILE["stances"]
UPVOTING = set(STANCE_FILE["upvoting"])
DISPUTING = set(STANCE_FILE["disputing"])

load = store.load


def facade() -> Any:
    """Returns the loaded `index` facade module (including when `indexer/index.py` runs as `__main__`)."""
    mod = sys.modules.get("index")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    if main_file and Path(str(main_file)).name == "index.py":
        return main_mod
    return None


def _drop_empty(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def pick(d: dict[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    return {k: d[k] for k in keys if k in d}


def rid(e: dict[str, Any]) -> str:
    """A record's id: <source>/<key>."""
    return f"{e['source']}/{e['key']}"


def read_entry(record: str) -> tuple[Ref, dict[str, Any]] | None:
    if not (found := store.get(record)):
        print(f"no entry {record}")
    return found


def save(ref: Ref, entry: dict[str, Any]) -> Ref:
    return store.save(ref, _drop_empty(entry))


def saved(ref: Ref, entry: dict[str, Any]) -> bool:
    """Saves one entry during a bulk pass. An entry that changed since it was read is skipped and left for the next pass."""
    try:
        save(ref, entry)
        return True
    except Conflict as err:
        print(f"skipped  {err}", file=sys.stderr)
        return False
