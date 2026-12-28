"""Reads a paper's LaTeXML page from arxiv.org/html through the disk cache."""

from __future__ import annotations

from pathlib import Path

import delphi.sources.base as SB
from delphi.core.http import cached_bytes


def latexml_text(raw: bytes | None) -> str | None:
    """The page as text, or None when the reply is not a paper's LaTeXML page."""
    head = (raw or b"")[:12000]
    if raw and any(mark in head for mark in (b"ltx_", b"<article", b"<section")):
        return raw.decode("utf-8", "replace")
    return None


def fetch_arxiv_html(arxiv_id: str, *, cache_root: Path, refresh: bool = False, offline: bool = False) -> str | None:
    """The LaTeXML page of a paper, or None when arXiv has none. With `offline`, only the page in the cache."""
    url = f"https://arxiv.org/html/{arxiv_id}"
    return latexml_text(cached_bytes(
        url, "html", timeout=25, retries=2, refresh=refresh, offline=offline, cache_root=cache_root, user_agent=SB.USER_AGENT,
    ))
