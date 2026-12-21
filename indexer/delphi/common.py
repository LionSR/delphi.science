"""Canonical shared namespace re-exporting `delphi.core` primitives and `delphi.db.citations` helpers.

New code can import directly from `delphi.core` (DB-free stdlib primitives) or `delphi.db.citations`
(Postgres persistence); `indexer/citation_common.py` aliases this module for backwards compatibility.
"""

from __future__ import annotations

import sys
from typing import Any

from delphi.core.bib import (
    parse_bibtex,
    parse_tex_bibitems,
)
from delphi.core.constants import (
    AI_CITED_SOURCES,
    AI_TARGET_SOURCES,
    AIXIV_ONLINE_RE,
    ALL_PAPER_SOURCES,
    APP_RE,
    ARXIV_DOI_RE,
    ARXIV_RE,
    ARXIV_URL_RE,
    BARE_YYMM_RE,
    CACHE,
    CATALOG_PATH_RE,
    CATALOG_REPO_RE,
    COMMUNITY_GH_ORGS,
    CYRILLIC_RE,
    DEDICATED_MONOREPOS,
    DEFAULT_SOURCES,
    DEV_INFRA_OWNERS,
    DEV_INFRA_REPOS,
    DEV_OPTIONAL_GROUPS,
    DEV_TOOL_DESC_RE,
    DEV_TOOL_NAME_RE,
    DEV_TOOL_TOPICS,
    DOI_RE,
    FC_LEAN_RE,
    GENERIC_AUTHORS,
    GENERIC_REPO_NAMES,
    GH_REPO_RE,
    GH_SUBPATH_RE,
    GH_URL_RE,
    HERE,
    HEX_RE,
    LEAN_INFRA_REPOS,
    LEAN_STDLIB_NAMES,
    LEAN_STDLIB_REPOS,
    MAX_BENCH_READMES,
    MAX_BIB_ENTRIES,
    MONOREPO_ROOTS,
    NON_REPO_GH_OWNERS,
    OAI_FAMILY_RE,
    OWNER_REPO_RE,
    PALOMAR_RE,
    PAPER_SOURCES,
    PROBLEM_LIST_SOURCES,
    PYTHON_STD_ECOSYSTEM_PKGS,
    RESEARCH_REPO_DESC_RE,
    RESEARCH_REPO_TOPICS,
    ROOT,
    SKIP_README_HOSTS,
    SPAM_TITLE_RE,
    STOP,
    TWO_LETTER_NON_SURNAMES,
    URL_RE,
    VALID_OUTCOMES,
    VALID_RELATIONS,
    YEAR_RE,
    ZENODO_BLOCKED_VENUE_RE,
    ZENODO_EXCLUDED_LANGUAGES,
    ZENODO_SUSPICIOUS_RE,
    _BLOCKLIST,
)
from delphi.core.http import (
    GH_TOKEN,
    HOST_CONCURRENCY,
    HOST_DELAY,
    _HOST_LAST,
    _HOST_LOCKS_GUARD,
    _HOST_RATE_LOCKS,
    _HOST_SEMS,
    _host_sem,
    _throttle_host,
    cached_bytes,
    cached_json,
    cached_text,
    github_token,
)
from delphi.core.identity import (
    UnionFind,
    _fold_ascii,
    _is_latin_diacritic_fragment,
    authors_overlap,
    canonical_target,
    clean_html_text,
    clean_text,
    clean_url,
    extract_urls,
    fold_latex_text,
    full_names,
    github_repo,
    is_catalog_repo,
    is_dev_infra_repo,
    is_distinctive_repo_name,
    is_lean_infra,
    is_lean_stdlib_dep,
    is_non_research_github_repo,
    is_non_research_infra,
    is_suspicious_zenodo_record,
    norm_gh_repo,
    norm_title,
    normalize_doi,
    normalize_orcid,
    strip_arxiv_version,
    strip_ver,
    surnames,
    title_words,
)
from delphi.core.openalex import (
    OPENALEX_ARXIV_SOURCE,
    OPENALEX_WORKS,
    OPENALEX_ZENODO_SOURCE,
    oa_short,
    openalex_abstract,
    openalex_arxiv_id,
    openalex_authors,
    openalex_citing_key,
    openalex_doi_for_record,
    openalex_work_url,
    openalex_works_url,
    parse_openalex_citing_work,
    parse_openalex_work,
)
from delphi.db.citations import (
    _CIT_CONFLICT_SQL,
    _CIT_SQL_BASE,
    _REPRO_UPSERT_BATCH_SQL,
    _REPRO_UPSERT_SQL,
    _normalize_citation_row,
    _normalize_repro_row,
    existing_rich_formal_pairs,
    prune_manifest_reproductions,
    unresolved_cited_github_repos,
    upsert_citations,
    upsert_reproductions,
)


def facade_attr(module_name: str, attr_name: str, default: Any) -> Any:
    """Returns `getattr(sys.modules[module_name], attr_name)` if a legacy facade is loaded, else `default`."""
    mod = sys.modules.get(module_name)
    if mod is not None and hasattr(mod, attr_name):
        return getattr(mod, attr_name)
    return default
