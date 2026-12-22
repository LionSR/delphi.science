"""`CITATION.cff` metadata, companion paper info, and reference extraction."""

from __future__ import annotations

import re
from typing import Any

import delphi.core as CC
import delphi.sources.base as SB
from delphi.manifests.yaml_util import safe_yaml_dict

_BARE_ARXIV_ID_RE = re.compile(r"^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$", re.I)


def _cff_authors(items: Any) -> list[str]:
    authors: list[str] = []
    for a in items or []:
        if not isinstance(a, dict):
            continue
        if a.get("name"):
            full = SB.clean(str(a["name"]))
        else:
            parts = [str(a.get(k) or "").strip() for k in ("given-names", "name-particle", "family-names", "name-suffix")]
            full = SB.clean(" ".join(p for p in parts if p))
        if full:
            authors.append(full)
    return authors


def _extract_doc_doi(doc: dict[str, Any], *, include_preferred: bool = False) -> str:
    """Extracts the primary DOI from a CFF document (`doi`, `identifiers`, and optionally `preferred-citation`)."""
    doi = str(doc.get("doi") or "").strip()
    if not doi:
        for ident in doc.get("identifiers") or []:
            if isinstance(ident, dict) and str(ident.get("type") or "").lower() == "doi":
                val = str(ident.get("value") or "").strip()
                if val:
                    doi = val
                    break
    if not doi and include_preferred and isinstance(doc.get("preferred-citation"), dict):
        doi = str(doc["preferred-citation"].get("doi") or "").strip()
    return doi


def _extract_item_identifiers(item: dict[str, Any]) -> tuple[str, str, str]:
    """Extracts `(doi, url, arxiv_id)` from a single CFF `preferred-citation` or `references` entry."""
    doi = str(item.get("doi") or "").strip()
    url = str(item.get("repository-code") or item.get("url") or "").strip()
    arxiv_id = ""
    for ident in item.get("identifiers") or []:
        if not isinstance(ident, dict):
            continue
        it = str(ident.get("type") or "").lower()
        val = str(ident.get("value") or "").strip()
        if it == "doi" and val and not doi:
            doi = val
        elif it == "url" and val and not url:
            url = val
        elif not arxiv_id:
            if m := CC.ARXIV_RE.search(val):
                arxiv_id = m[1]
            elif _BARE_ARXIV_ID_RE.match(val):
                arxiv_id = re.sub(r"^arXiv:", "", val, flags=re.I)
    if not arxiv_id and url:
        if m := CC.ARXIV_RE.search(url):
            arxiv_id = m[1]
    return doi, url, arxiv_id


def _build_cff_reference(
    item: dict[str, Any],
    role: str,
    *,
    companion: dict[str, Any],
    citing_id: str,
    self_tid: str,
    evidence_url: str,
) -> dict[str, Any] | None:
    """Builds a normalized reference dict for one CFF item and populates `companion` for `preferred-citation`."""
    if not isinstance(item, dict):
        return None
    is_preferred = role == "preferred-citation"
    title = SB.clean(str(item.get("title") or ""))
    doi, url, arxiv_id = _extract_item_identifiers(item)

    if is_preferred:
        if arxiv_id:
            companion["paper_arxiv"] = CC.strip_ver(arxiv_id)
        if doi:
            companion["paper_doi"] = doi
        if title:
            companion["paper_title"] = title
    if not any((title, doi, url, arxiv_id)):
        return None

    authors = _cff_authors(item.get("authors"))
    year = str(item.get("year") or "")
    raw = " ".join(
        p
        for p in (
            ", ".join(authors[:4]),
            title,
            f"({year})" if year else "",
            f"arXiv:{arxiv_id}" if arxiv_id else "",
            doi,
            url,
        )
        if p
    ).strip()[:1200]
    tid, turl, norm_doi = CC.canonical_target(
        arxiv_id=arxiv_id or None,
        doi=doi or None,
        url=url or None,
        raw_text=raw,
    )
    if tid and ((citing_id and tid == citing_id) or (self_tid and tid.lower() == self_tid)):
        return None

    ref_type = str(item.get("type") or "").lower()
    relation = "uses" if ref_type == "software" and not is_preferred else "cites"
    parsed: dict[str, Any] = {"cff_role": role}
    if is_preferred:
        parsed["preferred_citation"] = True
    for k, v in (
        ("title", title),
        ("doi", norm_doi),
        ("arxivId", CC.strip_ver(arxiv_id) if arxiv_id else ""),
        ("url", url),
        ("type", ref_type),
        ("evidence_url", evidence_url),
    ):
        if v:
            parsed[k] = v

    out: dict[str, Any] = {
        "raw_text": raw or url or doi or title,
        "parsed": parsed,
        "target_id": tid,
        "target_url": turl,
        "relation": relation,
        "extractor": "citation_cff",
    }
    if citing_id:
        out["citing_id"] = citing_id
        out["ref_index"] = 0
    if evidence_url:
        out["evidence_url"] = evidence_url
    return out


def parse_citation_cff_metadata(text: str) -> dict[str, Any]:
    """Parses a `CITATION.cff` (YAML) file into clean title, authors, summary, doi, license, and keywords."""
    doc = safe_yaml_dict(text)
    if not doc:
        return {}
    doi = _extract_doc_doi(doc, include_preferred=True)
    if doi.lower().startswith("https://doi.org/"):
        doi = doi.split("doi.org/", 1)[1]
    keywords = [SB.clean(str(k)) for k in (doc.get("keywords") or []) if SB.clean(str(k))]
    return {
        "title": SB.clean(str(doc.get("title") or "")),
        "authors": _cff_authors(doc.get("authors")),
        "summary": SB.trim(str(doc.get("abstract") or "")),
        "doi": doi,
        "license": SB.clean(str(doc.get("license") or "")),
        "keywords": keywords,
    }


def parse_citation_cff_companion_and_refs(
    text: str,
    *,
    citing_id: str = "",
    self_repo: str = "",
    evidence_url: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parses `CITATION.cff` once and returns `(companion_info, reference_items)`."""
    doc = safe_yaml_dict(text)
    if not doc:
        return {}, []

    companion: dict[str, Any] = {}
    if doc_doi := _extract_doc_doi(doc, include_preferred=False):
        companion["doi"] = doc_doi
    self_tid = f"github/{self_repo.replace('/', '__').lower()}" if self_repo else ""

    refs: list[dict[str, Any]] = []
    if isinstance(doc.get("preferred-citation"), dict):
        if built := _build_cff_reference(
            doc["preferred-citation"],
            "preferred-citation",
            companion=companion,
            citing_id=citing_id,
            self_tid=self_tid,
            evidence_url=evidence_url,
        ):
            refs.append(built)
    for ref in doc.get("references") or []:
        if isinstance(ref, dict):
            if built := _build_cff_reference(
                ref,
                "reference",
                companion=companion,
                citing_id=citing_id,
                self_tid=self_tid,
                evidence_url=evidence_url,
            ):
                refs.append(built)
    return companion, refs


def parse_citation_cff_refs(text: str, citing_id: str, evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts `preferred-citation` and `references:` entries from `CITATION.cff` as reference dicts."""
    _, refs = parse_citation_cff_companion_and_refs(text, citing_id=citing_id, evidence_url=evidence_url)
    return refs
