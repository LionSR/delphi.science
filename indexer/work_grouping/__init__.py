"""Modular canonical work identity grouping backing `indexer/works.py`.

- `matching` — pure title, slug, and person-level author matching + `LinkEvidence`/`WorkGroup`
- `edges`    — live-record normalization, umbrella/citation detection, and edge-building passes
- `graph`    — Union-Find component assembly (`build_work_groups`) and Postgres I/O
"""

from work_grouping.edges import (
    PAPER_SOURCES,
    SAME_SOURCE_DUP_SOURCES,
)
from work_grouping.graph import (
    WORK_PRIMARY_PRIORITY,
    apply_work_groups,
    build_work_groups,
    fetch_inputs,
)
from work_grouping.matching import (
    LinkEvidence,
    WorkGroup,
    count_shared_person_authors,
    norm_gh_slug,
    norm_summary_prefix,
    norm_title,
    person_author_match,
    record_gh_slug_and_owner,
)

__all__ = [
    "LinkEvidence",
    "PAPER_SOURCES",
    "SAME_SOURCE_DUP_SOURCES",
    "WORK_PRIMARY_PRIORITY",
    "WorkGroup",
    "apply_work_groups",
    "build_work_groups",
    "count_shared_person_authors",
    "fetch_inputs",
    "norm_gh_slug",
    "norm_summary_prefix",
    "norm_title",
    "person_author_match",
    "record_gh_slug_and_owner",
]
