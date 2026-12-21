"""Focused modules in `delphi.arxiv` behind `indexer/arxiv_citations.py`.

- `delphi.arxiv.discover`     — candidate arXiv paper discovery via OpenAlex, INSPIRE-HEP, and local indexed records
- `delphi.arxiv.source_parse` — arXiv HTML / e-print tarball parsing, direct AI URL detection, and per-paper extraction
- `delphi.arxiv.resolve`      — AI citation edge resolution, DB persistence, AI resolver loading, and summary stats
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


from delphi.arxiv.discover import (  # noqa: E402
    cmd_discover,
    discover_inspire_candidates,
    discover_local_arxiv_candidates,
    discover_openalex_candidates,
)
from delphi.arxiv.resolve import (  # noqa: E402
    cmd_stats,
    load_ai_resolver,
    resolve_arxiv_ai_citations,
    upsert_citations,
)
from delphi.arxiv.source_parse import (  # noqa: E402
    build_openai_folder_map,
    extract_one_arxiv,
    parse_arxiv_html,
    parse_arxiv_source_archive,
)

__all__ = [
    "build_openai_folder_map",
    "cmd_discover",
    "cmd_stats",
    "discover_inspire_candidates",
    "discover_local_arxiv_candidates",
    "discover_openalex_candidates",
    "extract_one_arxiv",
    "facade_attr",
    "facade_module",
    "load_ai_resolver",
    "parse_arxiv_html",
    "parse_arxiv_source_archive",
    "resolve_arxiv_ai_citations",
    "upsert_citations",
]
