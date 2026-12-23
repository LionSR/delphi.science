"""Prove2Me Lean 4 formal-verification mission sync, run by `indexer/citations.py sync-prove2me`."""

from __future__ import annotations

from delphi.prove2me.client import Prove2meClient, fetch_public_catalog
from delphi.prove2me.matching import build_record_index, find_candidates, verify_match
from delphi.prove2me.parse import parse_catalog_page, parse_mission_detail, parse_theorem_detail
from delphi.prove2me.reports import mission_to_reproduction_reports, public_match_to_reproduction_report

__all__ = [
    "Prove2meClient",
    "build_record_index",
    "fetch_public_catalog",
    "find_candidates",
    "mission_to_reproduction_reports",
    "parse_catalog_page",
    "parse_mission_detail",
    "parse_theorem_detail",
    "public_match_to_reproduction_report",
    "verify_match",
]
