"""OpenAlex URL builders, identifier extractors, and work/citing-work payload parsers."""

from __future__ import annotations

import os
import re
import urllib.parse
from datetime import date as dt_date
from typing import Any

from delphi.core.constants import ARXIV_DOI_RE, ARXIV_RE, ARXIV_URL_RE
from delphi.core.identity import clean_html_text, normalize_doi, strip_ver

OPENALEX_WORKS = "https://api.openalex.org/works"
OPENALEX_ARXIV_SOURCE = "S4306400194"
OPENALEX_ZENODO_SOURCE = "s4306400562"


def oa_short(oa_id: str) -> str:
    return (oa_id or "").rstrip("/").rsplit("/", 1)[-1]


def openalex_works_url(params: dict[str, Any]) -> str:
    q = dict(params)
    if mail := os.environ.get("OPENALEX_MAILTO", "").strip():
        q.setdefault("mailto", mail)
    if key := os.environ.get("OPENALEX_API_KEY", "").strip():
        q.setdefault("api_key", key)
    return f"{OPENALEX_WORKS}?" + urllib.parse.urlencode(q, safe=":,|*/")


def openalex_work_url(doi: str) -> str:
    """Builds a single-work OpenAlex DOI lookup URL with mailto/api_key parameters attached."""
    base = f"{OPENALEX_WORKS}/https://doi.org/{urllib.parse.quote(doi)}"
    q: dict[str, str] = {}
    if mail := os.environ.get("OPENALEX_MAILTO", "").strip():
        q["mailto"] = mail
    if key := os.environ.get("OPENALEX_API_KEY", "").strip():
        q["api_key"] = key
    return f"{base}?{urllib.parse.urlencode(q)}" if q else base


def openalex_doi_for_record(rid: str, source: str, doi: str = "") -> str | None:
    """Derives the canonical DOI used to look up a human-indexable Delphi record in OpenAlex."""
    if d := normalize_doi(doi):
        return d
    if source == "doi" and "/" in rid:
        return rid.split("/", 1)[1].replace("__", "/").lower()
    if source == "arxiv" and "/" in rid:
        aid = strip_ver(rid.split("/", 1)[1])
        if re.match(r"^\d{4}\.\d{4,5}$", aid):
            return f"10.48550/arxiv.{aid}".lower()
    if source == "zenodo" and "/" in rid:
        zid = rid.split("/", 1)[1]
        if zid.isdigit():
            return f"10.5281/zenodo.{zid}"
    return None


def openalex_arxiv_id(work: dict[str, Any]) -> str | None:
    """Extracts a canonical arXiv ID (without version suffix) from an OpenAlex work."""
    ids = work.get("ids") or {}
    doi = str(work.get("doi") or (ids.get("doi") if isinstance(ids, dict) else "") or "")
    if m := ARXIV_DOI_RE.search(doi):
        return m[1]
    if isinstance(ids, dict) and isinstance(ids.get("arxiv"), str):
        if m := ARXIV_RE.search(ids["arxiv"]):
            return strip_ver(m[1])
    for loc in (work.get("primary_location"), *(work.get("locations") or [])):
        if not isinstance(loc, dict):
            continue
        if m := ARXIV_URL_RE.search((loc.get("landing_page_url") or "") + " " + (loc.get("pdf_url") or "")):
            return m[1]
    return None


def openalex_authors(work: dict[str, Any], max_authors: int = 10) -> str:
    names = [
        clean_html_text(str((a.get("author") or {}).get("display_name") or ""))
        for a in (work.get("authorships") or [])[:max_authors]
        if isinstance(a, dict)
    ]
    return "; ".join(n for n in names if n)


def openalex_abstract(work: dict[str, Any]) -> str:
    inv = work.get("abstract_inverted_index")
    if not isinstance(inv, dict) or not inv:
        return ""
    pos_to_word: dict[int, str] = {}
    for word, positions in inv.items():
        for p in positions or ():
            if isinstance(p, int):
                pos_to_word[p] = word
    return " ".join(pos_to_word[i] for i in sorted(pos_to_word))


def openalex_citing_key(work: dict[str, Any]) -> tuple[str | None, str, str]:
    """Maps an OpenAlex work to (citing_key, citing_source, citing_url)."""
    ids = work.get("ids") or {}
    doi = str(work.get("doi") or (ids.get("doi") if isinstance(ids, dict) else "") or "").strip()
    if doi.lower().startswith(("https://doi.org/", "http://doi.org/")):
        doi = doi.split("doi.org/", 1)[1]
    if aid := openalex_arxiv_id(work):
        return f"arxiv/{aid}", "arxiv", f"https://arxiv.org/abs/{aid}"
    if doi:
        low = doi.lower()
        if low.startswith("10.5281/zenodo."):
            zid = low.split("zenodo.", 1)[1].split("/")[0]
            if zid.isdigit():
                return f"zenodo/{zid}", "zenodo", f"https://zenodo.org/records/{zid}"
        return f"doi/{doi.replace('/', '__')}", "doi", f"https://doi.org/{doi}"
    oa_url = str(work.get("id") or "").strip()
    short_id = oa_short(oa_url)
    if short_id:
        return f"openalex/{short_id}", "doi", oa_url
    return None, "", ""


def parse_openalex_work(work: dict[str, Any], synced_at: str | None = None) -> dict[str, Any] | None:
    """Extracts a compact external_citations summary from an OpenAlex work payload."""
    if not isinstance(work, dict):
        return None
    short_id = oa_short(str(work.get("id") or ""))
    if not short_id.startswith("W"):
        return None
    return {
        "source": "openalex",
        "id": short_id,
        "count": int(work.get("cited_by_count") or 0),
        "url": f"https://openalex.org/works?filter=cites:{short_id}",
        "synced_at": synced_at or dt_date.today().isoformat(),
    }


def parse_openalex_citing_work(work: dict[str, Any], *, max_authors: int = 8) -> dict[str, Any] | None:
    """Maps an OpenAlex citing work into a Delphi citation-edge payload."""
    if not isinstance(work, dict):
        return None
    citing_key, citing_source, citing_url = openalex_citing_key(work)
    if not citing_key:
        return None
    pub_date = str(work.get("publication_date") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub_date):
        yr = work.get("publication_year")
        pub_date = f"{yr}-01-01" if isinstance(yr, int) else ""
    return {
        "citing_key": citing_key,
        "citing_source": citing_source,
        "citing_title": clean_html_text(str(work.get("display_name") or work.get("title") or ""))[:300],
        "citing_authors": openalex_authors(work, max_authors=max_authors),
        "citing_url": citing_url,
        "cited_at": pub_date or None,
    }
