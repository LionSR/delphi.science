"""Author-declared data and code repository extraction from arXiv HTML and Postgres linking.

- `extract` — DB-free HTML availability parser, canonical repository URL normalization, and classification helpers
- `sync`    — OpenAlex candidate discovery, artifact promotion, and `Entry.repositories` / `Record.repositories` sync
"""

from __future__ import annotations

from delphi.datasets.extract import (
    canonical_repository,
    candidate_record_id,
    enrich_repository_entry,
    extract_repositories,
    merge_repository_links,
    repository_category,
)

__all__ = [
    "candidate_record_id",
    "canonical_repository",
    "enrich_repository_entry",
    "extract_repositories",
    "merge_repository_links",
    "repository_category",
]
