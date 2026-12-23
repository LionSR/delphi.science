"""Experimental-realization indexing package for Delphi.

Submodules:
- `schema`: canonical platforms, scopes, frozen dataclasses, and normalized manifest loader.
- `extract`: DB-free LaTeXML HTML extraction, hardware inference, and multi-signal matching.
- `sync`: Postgres persistence for curated manifests, indexed DB scans, and arXiv API discovery.
"""

from __future__ import annotations

from delphi.experiments.extract import (
    CANDIDATE_ABSTRACT_RE,
    CANDIDATE_TITLE_RE,
    NON_EXPERIMENTAL_SENT_RE,
    NON_EXPERIMENTAL_TITLE_RE,
    detect_hardware,
    extract_implementations,
    fetch_arxiv_html,
    parse_bibitems,
)
from delphi.experiments.schema import (
    AUTO_SYNC_TAG,
    CURATED_MANIFEST,
    CURATED_SYNC_TAG,
    EXPERIMENTAL_PLATFORMS,
    EXPERIMENTAL_SCOPES,
    EXPERIMENTAL_SUBJECTS,
    BibEntry,
    ExperimentSpec,
    HardwareSpec,
    ImplementationMatch,
    ScaleSpec,
    expand_curated_manifest,
    load_curated_reports,
)
from delphi.experiments.sync import (
    arxiv_experiment_query,
    build_auto_report,
    discover_arxiv,
    fetch_arxiv_experiments,
    promote_doi_targets,
    sync_curated,
    sync_db_candidates,
)

__all__ = [
    "AUTO_SYNC_TAG",
    "BibEntry",
    "CANDIDATE_ABSTRACT_RE",
    "CANDIDATE_TITLE_RE",
    "CURATED_MANIFEST",
    "CURATED_SYNC_TAG",
    "EXPERIMENTAL_PLATFORMS",
    "EXPERIMENTAL_SCOPES",
    "EXPERIMENTAL_SUBJECTS",
    "ExperimentSpec",
    "HardwareSpec",
    "ImplementationMatch",
    "NON_EXPERIMENTAL_SENT_RE",
    "NON_EXPERIMENTAL_TITLE_RE",
    "ScaleSpec",
    "arxiv_experiment_query",
    "build_auto_report",
    "detect_hardware",
    "discover_arxiv",
    "expand_curated_manifest",
    "extract_implementations",
    "fetch_arxiv_experiments",
    "fetch_arxiv_html",
    "load_curated_reports",
    "parse_bibitems",
    "promote_doi_targets",
    "sync_curated",
    "sync_db_candidates",
]
