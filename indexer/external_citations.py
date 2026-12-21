#!/usr/bin/env python3
"""External scholarly citations (OpenAlex), community proposal verification, and bidirectional arXiv<->AI record promotion.

Separated from indexer/citations.py so core citation extraction and resolution stay compact and maintainable.

Core modules live in `indexer/delphi/citations/external/`:
  - `delphi.citations.external.openalex`      — OpenAlex scholarly citation sync
  - `delphi.citations.external.proposals`     — deterministic community citation proposal verification & DB persistence
  - `delphi.citations.external.arxiv_promote` — bidirectional arXiv/AI target identification, arXiv API batch metadata, and idempotent promotion
  - `delphi.citations.external.backfill`      — formalization backlinking & automatic indexing of citing/cited arXiv and AI records
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

import citation_common as CC
import repo_parsers as RP
import software_citations as SW
import sources as S
import store

from delphi.citations.external.arxiv_promote import (  # noqa: E402
    AI_CITED_SOURCES,
    ARXIV_ID_RE,
    ARXIV_META_CACHE,
    MONOREPO_ROOTS,
    _PROMOTABLE_AI_SOURCES,
    _append_formalized_by_entry,
    _collect_unlinked_formalizes,
    _load_arxiv_meta_cache,
    _resolve_arxiv_targets,
    _save_arxiv_meta_cache,
    _upsert_promoted_entry,
    citing_arxiv_id_from_key,
    fetch_arxiv_batch,
    fetch_arxiv_metadata_batch,
    promotable_ai_target,
    promote_arxiv_targets,
    promote_missing_arxiv_targets,
)
from delphi.citations.external.backfill import (  # noqa: E402
    _build_backfill_repro_row,
    cmd_backfill_formalized_arxiv,
    cmd_index_cited_ai,
    cmd_index_cited_arxiv,
    cmd_index_citing_arxiv,
)
from delphi.citations.external.openalex import (  # noqa: E402
    cmd_sync_openalex,
    openalex_doi_for_record,
    parse_openalex_citing_work,
    parse_openalex_work,
)
from delphi.citations.external.proposals import (  # noqa: E402
    cmd_verify_proposals,
    verify_proposal_evidence,
)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    oa = sub.add_parser("sync-openalex", help="sync external scholarly citations from OpenAlex for human-indexable papers")
    oa.add_argument("--sources", default="arxiv,doi,zenodo,github,app")
    oa.add_argument("--limit", type=int, default=500)
    oa.add_argument("--ingest-citing", action="store_true", help="also pull citing papers from OpenAlex into open_index.citations")
    oa.add_argument("--max-citing-per-work", type=int, default=25)
    oa.add_argument("--dry-run", action="store_true")

    vp = sub.add_parser("verify-proposals", help="verify pending community citation proposals against upstream evidence")
    vp.add_argument("--limit", type=int, default=50)
    vp.add_argument("--dry-run", action="store_true")

    bf = sub.add_parser("backfill-formalized-arxiv", help="promote unindexed arXiv papers named in formalizes[] and cross-link both directions")
    bf.add_argument("--limit", type=int, default=500)
    bf.add_argument("--dry-run", action="store_true")

    ic = sub.add_parser("index-citing-arxiv", help="auto-index human arXiv papers (any category) that cite indexed AI/formal/code works")
    ic.add_argument("--sources", default=",".join(AI_CITED_SOURCES))
    ic.add_argument("--limit", type=int, default=100)
    ic.add_argument("--dry-run", action="store_true")

    ia = sub.add_parser("index-cited-ai", help="auto-index unindexed AI/formal/software works cited by normal or indexed papers")
    ia.add_argument("--min-citations", type=int, default=1)
    ia.add_argument("--limit", type=int, default=100)
    ia.add_argument("--dry-run", action="store_true")

    iar = sub.add_parser("index-cited-arxiv", help="auto-index unindexed arXiv papers heavily cited by indexed works")
    iar.add_argument("--min-citations", type=int, default=5)
    iar.add_argument("--limit", type=int, default=500)
    iar.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    dispatch = {
        "sync-openalex": cmd_sync_openalex,
        "verify-proposals": cmd_verify_proposals,
        "backfill-formalized-arxiv": cmd_backfill_formalized_arxiv,
        "index-citing-arxiv": cmd_index_citing_arxiv,
        "index-cited-ai": cmd_index_cited_ai,
        "index-cited-arxiv": cmd_index_cited_arxiv,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.modules.setdefault("external_citations", sys.modules[__name__])
    sys.exit(main())
