"""Text of a PDF's pages, by pypdf when it is installed."""

from __future__ import annotations

import io
import logging
from typing import Callable, Iterable

log = logging.getLogger(__name__)


def pdf_pages_text(pdf_bytes: bytes, select: Callable[[int], Iterable[int]]) -> list[str]:
    """The text of the pages `select` picks, given the page count; [] when the file cannot be read."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return []
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        pages = PdfReader(io.BytesIO(pdf_bytes)).pages
        return [pages[i].extract_text() or "" for i in select(len(pages))]
    except Exception as err:  # pypdf raises errors of many types, its own and Python's, on malformed files
        log.warning("unreadable PDF: %s: %s", type(err).__name__, err)
        return []
