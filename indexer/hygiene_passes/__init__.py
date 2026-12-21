"""Modular graph-wide hygiene passes backing `indexer/hygiene.py`.

- `author_aliases` — pure author-profile indexing, candidate collection, and canonical alias selection
- `citations`      — citation-graph key/link normalization and citation count drift refresh
- `authors`        — DB-facing author resync, alias input fetching/application, and orphan pruning
"""

from hygiene_passes.author_aliases import (
    AuthorAliasEdge,
    build_author_aliases,
)
from hygiene_passes.authors import (
    AI_CITATIONS_SOURCES,
    apply_author_aliases,
    fetch_author_alias_inputs,
    prune_orphan_authors,
    sync_author_hygiene,
)
from hygiene_passes.citations import (
    sync_citation_counts,
    sync_citation_hygiene,
)

__all__ = [
    "AI_CITATIONS_SOURCES",
    "AuthorAliasEdge",
    "apply_author_aliases",
    "build_author_aliases",
    "fetch_author_alias_inputs",
    "prune_orphan_authors",
    "sync_author_hygiene",
    "sync_citation_counts",
    "sync_citation_hygiene",
]
