"""arXiv-to-AI citation discovery, source parsing, and resolution backing `indexer/arxiv_citations.py`.

- `discover`     — candidate arXiv paper discovery via OpenAlex, INSPIRE-HEP, and local indexed records
- `source_parse` — arXiv HTML / e-print tarball parsing, direct AI URL detection, and per-paper extraction
- `resolve`      — AI citation edge resolution, DB persistence, AI resolver loading, and summary stats
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


def facade_module() -> Any:
    """Returns the loaded `arxiv_citations` facade module (or `__main__` when run as a script)."""
    mod = sys.modules.get("arxiv_citations")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    if main_file and Path(str(main_file)).name == "arxiv_citations.py":
        return main_mod
    return None


def facade_attr(name: str, default: Any) -> Any:
    """Resolves `name` on the `arxiv_citations` facade when present so monkeypatches stay effective."""
    fac = facade_module()
    if fac is not None and hasattr(fac, name):
        return getattr(fac, name)
    return default
