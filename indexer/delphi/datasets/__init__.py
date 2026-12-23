"""Author-declared data and code repository extraction from arXiv HTML and Postgres linking.

- `extract` — DB-free HTML availability parser, canonical repository URL normalization, and classification helpers
- `sync`    — OpenAlex candidate discovery, artifact promotion, and `Entry.repositories` / `Record.repositories` sync
"""

from __future__ import annotations

from delphi.datasets.extract import (
    AVAILABILITY_RE,
    AVAILABLE_RE,
    CACHE,
    CODE_RE,
    DATA_RE,
    HEADINGS,
    IGNORED_GITHUB,
    INDEXABLE_SOURCES,
    PLATFORM_LABELS,
    REPO_SEARCH_TERMS,
    REPO_TEXT_RE,
    AvailabilityParser,
    canonical_repository,
    candidate_record_id,
    enrich_repository_entry,
    extract_repositories,
    fetch_arxiv_html,
    merge_repository_links,
    repository_category,
    repository_kind,
)
from delphi.datasets.sync import (
    discover_candidates,
    print_repositories,
    sync_repositories,
)

__all__ = [
    "AVAILABILITY_RE",
    "AVAILABLE_RE",
    "AvailabilityParser",
    "CACHE",
    "CODE_RE",
    "DATA_RE",
    "HEADINGS",
    "IGNORED_GITHUB",
    "INDEXABLE_SOURCES",
    "PLATFORM_LABELS",
    "REPO_SEARCH_TERMS",
    "REPO_TEXT_RE",
    "canonical_repository",
    "candidate_record_id",
    "discover_candidates",
    "enrich_repository_entry",
    "extract_repositories",
    "fetch_arxiv_html",
    "merge_repository_links",
    "print_repositories",
    "repository_category",
    "repository_kind",
    "sync_repositories",
]
