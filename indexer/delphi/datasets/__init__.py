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
    ROOT,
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
    cmd_extract,
    cmd_sync,
    discover_candidates,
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
    "ROOT",
    "canonical_repository",
    "candidate_record_id",
    "cmd_extract",
    "cmd_sync",
    "discover_candidates",
    "enrich_repository_entry",
    "extract_repositories",
    "fetch_arxiv_html",
    "merge_repository_links",
    "repository_category",
    "repository_kind",
]
