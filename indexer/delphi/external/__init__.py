"""Focused modules in `delphi.external` behind `indexer/external_citations.py`.

- `delphi.external.openalex`      — OpenAlex scholarly citation count & citing-edge sync
- `delphi.external.proposals`     — deterministic community citation proposal verification & DB persistence
- `delphi.external.arxiv_promote` — bidirectional arXiv/AI target identification, arXiv API batch metadata, and idempotent promotion
- `delphi.external.backfill`      — formalization backlinking & automatic indexing of citing/cited arXiv and AI records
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


from delphi.external.arxiv_promote import (  # noqa: E402
    citing_arxiv_id_from_key,
    fetch_arxiv_batch,
    fetch_arxiv_metadata_batch,
    promotable_ai_target,
    promote_arxiv_targets,
    promote_missing_arxiv_targets,
)
from delphi.external.backfill import (  # noqa: E402
    cmd_backfill_formalized_arxiv,
    cmd_index_cited_ai,
    cmd_index_cited_arxiv,
    cmd_index_citing_arxiv,
)
from delphi.external.openalex import cmd_sync_openalex  # noqa: E402
from delphi.external.proposals import cmd_verify_proposals, verify_proposal_evidence  # noqa: E402

__all__ = [
    "citing_arxiv_id_from_key",
    "cmd_backfill_formalized_arxiv",
    "cmd_index_cited_ai",
    "cmd_index_cited_arxiv",
    "cmd_index_citing_arxiv",
    "cmd_sync_openalex",
    "cmd_verify_proposals",
    "facade_attr",
    "facade_module",
    "fetch_arxiv_batch",
    "fetch_arxiv_metadata_batch",
    "promotable_ai_target",
    "promote_arxiv_targets",
    "promote_missing_arxiv_targets",
    "verify_proposal_evidence",
]
