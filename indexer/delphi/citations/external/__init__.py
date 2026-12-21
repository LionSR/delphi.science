"""OpenAlex sync, community proposal verification, and arXiv/AI promotion backing `indexer/external_citations.py`.

- `openalex`      — OpenAlex scholarly citation count & citing-edge sync
- `proposals`     — deterministic community citation proposal verification & DB persistence
- `arxiv_promote` — bidirectional arXiv/AI target identification, arXiv API batch metadata, and idempotent promotion
- `backfill`      — formalization backlinking & automatic indexing of citing/cited arXiv and AI records
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


def facade_module() -> Any:
    """Returns the loaded `external_citations` facade module (or `__main__` when run as a script)."""
    mod = sys.modules.get("external_citations")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    if main_file and Path(str(main_file)).name == "external_citations.py":
        return main_mod
    return None


def facade_attr(name: str, default: Any) -> Any:
    """Resolves `name` on the `external_citations` facade when present so monkeypatches stay effective."""
    fac = facade_module()
    if fac is not None and hasattr(fac, name):
        return getattr(fac, name)
    return default
