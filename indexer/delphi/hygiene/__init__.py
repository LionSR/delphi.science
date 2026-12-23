"""Modular graph-wide hygiene passes backing `indexer/hygiene.py`.

- `author_aliases` — pure author-profile indexing, candidate collection, and canonical alias selection
- `citations`      — citation-graph key/link normalization and citation count drift refresh
- `authors`        — DB-facing author resync, alias input fetching/application, and orphan pruning
- `crossref`       — Crossref authorship/ORCID and deposited reference ingestion
"""

from delphi.hygiene.author_aliases import (
    AuthorAliasEdge,
    build_author_aliases,
)
from delphi.hygiene.authors import (
    AI_CITATIONS_SOURCES,
    apply_author_aliases,
    fetch_author_alias_inputs,
    prune_orphan_authors,
    sync_author_hygiene,
)
from delphi.hygiene.citations import (
    sync_citation_counts,
    sync_citation_hygiene,
)
from delphi.hygiene.crossref import (
    CROSSREF_REF_BASE,
    crossref_url,
    fetch_crossref,
    parse_crossref_author,
    parse_crossref_reference,
    parse_crossref_work,
    sync_crossref,
)

__all__ = [
    "AI_CITATIONS_SOURCES",
    "AuthorAliasEdge",
    "CROSSREF_REF_BASE",
    "apply_author_aliases",
    "build_author_aliases",
    "crossref_url",
    "fetch_author_alias_inputs",
    "fetch_crossref",
    "parse_crossref_author",
    "parse_crossref_reference",
    "parse_crossref_work",
    "prune_orphan_authors",
    "sync_author_hygiene",
    "sync_citation_counts",
    "sync_citation_hygiene",
    "sync_crossref",
]
