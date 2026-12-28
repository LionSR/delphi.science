"""Experimental-realization indexing package for Delphi.

Submodules:
- `schema`: canonical platforms, scopes, frozen dataclasses, and normalized manifest loader.
- `extract`: DB-free LaTeXML HTML extraction, hardware inference, and multi-signal matching.
- `sync`: Postgres persistence for curated manifests, indexed DB scans, and arXiv API discovery.
"""

from __future__ import annotations

from delphi.experiments.extract import detect_hardware, extract_implementations, parse_bibitems
from delphi.experiments.schema import (
    AUTO_SYNC_TAG,
    CURATED_SYNC_TAG,
    EXPERIMENTAL_PLATFORMS,
    HardwareSpec,
    ImplementationMatch,
    ScaleSpec,
    expand_curated_manifest,
    load_curated_reports,
)
from delphi.experiments.sync import build_auto_report

__all__ = [
    "AUTO_SYNC_TAG",
    "CURATED_SYNC_TAG",
    "EXPERIMENTAL_PLATFORMS",
    "HardwareSpec",
    "ImplementationMatch",
    "ScaleSpec",
    "build_auto_report",
    "detect_hardware",
    "expand_curated_manifest",
    "extract_implementations",
    "load_curated_reports",
    "parse_bibitems",
]
