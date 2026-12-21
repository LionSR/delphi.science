#!/usr/bin/env python3
"""Extracts bibliographic references and builds the citation graph in open_index.record_references and open_index.citations.

Focuses on Delphi's core non-arXiv research works (Hexagon, Palomar, OpenAI Math, APP, Cogentic, Yang–Mills group,
Anthropic Science, Zenodo), resolving citations against every record in open_index.records without re-parsing arXiv PDFs.

    python3 indexer/citations.py extract [--sources hexagon,palomar,openai-math,zenodo] [--fraction 0.2 | --limit N] [--dry-run]
    python3 indexer/citations.py resolve [--dry-run]
    python3 indexer/citations.py inspect-unresolved [--limit 40] [--out path.json]
    python3 indexer/citations.py stats
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.types.json import Jsonb

import citation_common as CC
import software_citations as SW
import sources as S
import store

# Re-export canonical primitives and delegated helpers for callers and unit tests.
from citation_common import (
    APP_RE,
    ARXIV_RE,
    BARE_YYMM_RE,
    CACHE,
    COMMUNITY_GH_ORGS,
    DEFAULT_SOURCES,
    DOI_RE,
    FC_LEAN_RE,
    GENERIC_AUTHORS,
    GH_REPO_RE,
    GH_SUBPATH_RE,
    HERE,
    HEX_RE,
    HOST_CONCURRENCY,
    OAI_FAMILY_RE,
    OWNER_REPO_RE,
    PALOMAR_RE,
    PROBLEM_LIST_SOURCES,
    ROOT,
    STOP,
    TWO_LETTER_NON_SURNAMES,
    URL_RE,
    VALID_RELATIONS,
    YEAR_RE,
    canonical_target,
    clean_url,
    extract_urls,
    fold_latex_text,
    full_names,
    github_repo,
    github_token,
    norm_title,
    parse_bibtex,
    parse_tex_bibitems,
    strip_ver,
    surnames,
    title_words,
)
from external_citations import (
    AI_CITED_SOURCES,
    citing_arxiv_id_from_key,
    cmd_backfill_formalized_arxiv,
    cmd_index_cited_ai,
    cmd_index_cited_arxiv,
    cmd_index_citing_arxiv,
    cmd_sync_openalex,
    cmd_verify_proposals,
    openalex_doi_for_record,
    parse_openalex_citing_work,
    parse_openalex_work,
    promotable_ai_target,
    verify_proposal_evidence,
)
from software_citations import (
    GENERIC_REPO_NAMES,
    LEAN_STDLIB_NAMES,
    LEAN_STDLIB_REPOS,
    cmd_sync_reproductions,
    extract_lean_deps_from_repo,
    parse_citation_cff_refs,
    parse_git_manifest_urls,
    parse_lake_manifest,
    parse_lakefile_lean,
    parse_lakefile_toml,
    parse_pyproject_deps,
    parse_reproduction_manifest,
)

RESOLVE_PROMPT = HERE / "prompts" / "resolve_citations.md"
GH_TOKEN: str | None = None


def cached_bytes(url: str, bucket: str, timeout: int = 15, retries: int = 4) -> bytes | None:
    """Fetches a URL with persistent disk caching under .cache/citations/<bucket>/, per-host concurrency cap, and retry."""
    return CC.cached_bytes(url, bucket, timeout=timeout, retries=retries, token=GH_TOKEN)


def cached_json(url: str, bucket: str, timeout: int = 12) -> Any:
    raw = cached_bytes(url, bucket, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None


def cached_text(url: str, bucket: str, timeout: int = 12) -> str | None:
    raw = cached_bytes(url, bucket, timeout=timeout)
    return raw.decode("utf-8", "replace") if raw else None


# ---- Source extractors ----


def extract_hexagon(rec: dict[str, Any]) -> list[dict[str, Any]]:
    key = rec["id"].split("/", 1)[1]
    version = (rec["record"] or {}).get("version")
    urls = [f"https://hexagonmath.org/api/v1/works/{key}v{version}"] if version else []
    urls += [f"https://hexagonmath.org/api/v1/works/{key}", f"https://hexagonmath.org/api/v1/works/{key}v1"]
    work = None
    for u in urls:
        data = cached_json(u, "hexagon")
        if data and isinstance(data.get("work"), dict):
            work = data["work"]
            break
    if not work:
        return []
    out = []
    for idx, b in enumerate(work.get("bibliography") or []):
        raw = (b.get("displayText") or "").strip()[:1200]
        if not raw:
            continue
        tid, turl, doi = canonical_target(
            arxiv_id=b.get("arxivId"),
            hex_id=b.get("mathlakeId"),
            doi=b.get("doi"),
            url=b.get("externalUrl"),
            raw_text=raw,
        )
        parsed = {k: b.get(k) for k in ("citationKey", "doi", "arxivId", "mathlakeId", "externalUrl") if b.get(k)}
        if doi and "doi" not in parsed:
            parsed["doi"] = doi
        out.append({
            "citing_id": rec["id"],
            "ref_index": idx,
            "raw_text": raw,
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": "cites",
            "extractor": "hexagon_api",
        })
    return out


def extract_palomar(rec: dict[str, Any]) -> list[dict[str, Any]]:
    json_url = (rec["record"] or {}).get("json")
    if not json_url:
        key = rec["id"].split("/", 1)[1]
        json_url = f"https://data.palomar-registry.org/entries/{key}.json"
    full = cached_json(json_url, "palomar")
    if not isinstance(full, dict):
        return []
    prov = full.get("provenance") or {}
    out = []
    ref_idx = 0
    for m in prov.get("mathematical_sources") or []:
        rel = m.get("relationship") or "cites"
        if rel not in VALID_RELATIONS:
            rel = "cites"
        ident = m.get("identifier") or m.get("location") or ""
        title = m.get("title") or ""
        raw = f"{title} ({ident})".strip()[:1200]
        tid, turl, doi = canonical_target(url=m.get("location") or ident, raw_text=f"{ident} {title}")
        parsed = {k: m.get(k) for k in ("title", "identifier", "location", "relationship", "type") if m.get(k)}
        if doi:
            parsed["doi"] = doi
        out.append({
            "citing_id": rec["id"],
            "ref_index": ref_idx,
            "raw_text": raw or ident or "(untitled source)",
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": rel,
            "extractor": "palomar_api",
        })
        ref_idx += 1
    for rf in prov.get("related_formalizations") or []:
        ident = rf.get("identifier") or ""
        note = (rf.get("note") or "")[:400]
        if not ident and not note:
            continue
        tid, turl, doi = canonical_target(url=ident, raw_text=f"{ident} {note}")
        parsed = {"identifier": ident, "note": note}
        if doi:
            parsed["doi"] = doi
        out.append({
            "citing_id": rec["id"],
            "ref_index": ref_idx,
            "raw_text": f"{ident}: {note}".strip(": ")[:1200],
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": "uses",
            "extractor": "palomar_api",
        })
        ref_idx += 1
    # Also extract direct Lean 4 project dependencies (lakefile.toml / lakefile.lean / lake-manifest.json) at the pinned commit.
    src_info = full.get("source") or {}
    repo = (src_info.get("repository") or "").strip()
    commit = (src_info.get("commit") or "").strip() or "main"
    proj_path = (src_info.get("project_path") or "").strip().strip("/")
    if repo and OWNER_REPO_RE.match(repo):
        for dep in extract_lean_deps_from_repo(rec["id"], repo, commit, subpath=proj_path):
            dep["ref_index"] = ref_idx
            out.append(dep)
            ref_idx += 1
    return out


@functools.lru_cache(maxsize=1)
def openai_math_tree() -> dict[str, list[str]]:
    root = cached_json("https://api.github.com/repos/openai/math/git/trees/main", "github-tree", timeout=20)
    if not root:
        return {}
    pre = next((x["sha"] for x in root.get("tree") or [] if x["path"] == "preprints"), None)
    if not pre:
        return {}
    tree = cached_json(f"https://api.github.com/repos/openai/math/git/trees/{pre}?recursive=1", "github-tree", timeout=25)
    by_folder: dict[str, list[str]] = defaultdict(list)
    for item in (tree or {}).get("tree") or []:
        if item.get("type") == "blob":
            p = item["path"]
            by_folder[p.split("/", 1)[0]].append(p)
    return dict(by_folder)


def extract_openai_math(rec: dict[str, Any]) -> list[dict[str, Any]]:
    tree = openai_math_tree()
    url = rec["url"] or ""
    m = re.search(r"/preprints/([^/?#]+)", url)
    folder = urllib.parse.unquote(m[1]) if m else ""
    if folder not in tree:
        # Match by undated key
        key = rec["id"].split("/", 1)[1]
        oai = S.OpenAIMath()
        hits = sorted(f for f in tree if oai.DATED.sub("", f) == key)
        folder = hits[-1] if hits else ""
    if not folder or folder not in tree:
        return []
    paths = tree[folder]
    bibs = sorted(p for p in paths if p.endswith(".bib"))
    out = []
    if bibs:
        text = cached_text(f"https://raw.githubusercontent.com/openai/math/main/preprints/{urllib.parse.quote(bibs[0])}", "openai-math")
        if not text:
            return []
        for idx, item in enumerate(parse_bibtex(text)):
            pf = item["parsed"]
            ep = pf.get("eprint", "")
            is_arxiv = "arxiv" in (pf.get("archiveprefix", "") + ep + pf.get("note", "")).lower() or bool(re.match(r"^\d{4}\.\d{4,5}", ep))
            tid, turl, doi = canonical_target(
                arxiv_id=ep if is_arxiv and ep else None,
                doi=pf.get("doi"),
                url=pf.get("url"),
                raw_text=item["raw_text"],
            )
            if doi and "doi" not in pf:
                pf["doi"] = doi
            out.append({
                "citing_id": rec["id"],
                "ref_index": idx,
                "raw_text": item["raw_text"],
                "parsed": pf,
                "target_id": tid,
                "target_url": turl,
                "relation": "cites",
                "extractor": "bibtex",
            })
        return out

    texs = [p for p in paths if p.endswith(".tex")]
    texs.sort(key=lambda x: (0 if "ref" in x.lower() else 1 if x.endswith(("paper.tex", "main.tex")) else 2, len(x)))
    for tp in texs[:4]:
        text = cached_text(f"https://raw.githubusercontent.com/openai/math/main/preprints/{urllib.parse.quote(tp)}", "openai-math")
        if not text:
            continue
        found = parse_tex_bibitems(text)
        if found:
            for idx, item in enumerate(found):
                tid, turl, doi = canonical_target(raw_text=item["raw_text"])
                pf = dict(item["parsed"])
                if doi:
                    pf["doi"] = doi
                out.append({
                    "citing_id": rec["id"],
                    "ref_index": idx,
                    "raw_text": item["raw_text"],
                    "parsed": pf,
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "cites",
                    "extractor": "tex_bibitem",
                })
            return out
    return []


def parse_reference_text(full: str) -> list[dict[str, Any]]:
    """Extracts bracketed or numbered entries from a plain-text bibliography."""
    matches = list(re.finditer(
        r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)(?:\s+and\s+(?:prior\s+art|related\s+work))?\s*$",
        full,
    ))
    ref_text = full[matches[-1].end():] if matches else full
    end = re.search(
        r"(?im)^\s*(?:contributions\s+and\s+review\s+status|acknowledg(?:e)?ments?|appendix(?:\s+[A-Z0-9]+)?)\s*$",
        ref_text,
    )
    if end:
        ref_text = ref_text[:end.start()]
    for _ in range(4):
        repaired = re.sub(
            r"(https?://[^\s]+)-\s+([A-Za-z0-9_.-]+)",
            r"\1-\2",
            ref_text,
        )
        if repaired == ref_text:
            break
        ref_text = repaired
    parts = re.split(r"(?m)^\s*(?:\[([^\]]{1,24})\]|(\d{1,3})[.)])\s+", ref_text)
    out = []
    for i in range(1, len(parts) - 2, 3):
        key = (parts[i] or parts[i + 1]).strip()
        txt = re.sub(r"\s+", " ", parts[i + 2]).strip()
        if len(txt) >= 15:
            out.append({"raw_text": txt[:1200], "parsed": {"citation_key": key}})
    return out if matches or len(out) >= 2 else []


def parse_pdf_references(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """Extracts numbered or bracketed reference entries from the References section of a PDF."""
    try:
        import io
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError:
        return []
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        # References live near the end of the paper; avoid decoding 100+ early pages.
        tail_pages = reader.pages[-18:] if len(reader.pages) > 18 else reader.pages
        pages = [p.extract_text() or "" for p in tail_pages]
    except Exception:
        return []
    full = "\n\n".join(pages)
    matches = list(re.finditer(
        r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)(?:\s+and\s+(?:prior\s+art|related\s+work))?\s*$",
        full,
    ))
    return parse_reference_text(full if matches else "\n\n".join(pages[-3:]))


def extract_zenodo(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts structured Zenodo references, or the bibliography in the primary manuscript PDF."""
    key = rec["id"].split("/", 1)[1]
    data = cached_json(f"https://zenodo.org/api/records/{key}", "zenodo", timeout=20)
    if not isinstance(data, dict):
        return []
    metadata = data.get("metadata") or {}
    out = []
    for item in metadata.get("references") or []:
        if isinstance(item, str):
            raw, parsed = item.strip(), {}
        elif isinstance(item, dict):
            identifier = str(item.get("identifier") or "").strip()
            raw = str(item.get("reference") or item.get("title") or identifier).strip()
            parsed = {k: item.get(k) for k in ("reference", "title", "identifier", "scheme") if item.get(k)}
            scheme = str(item.get("scheme") or "").lower()
            if identifier and scheme == "doi":
                parsed["doi"] = identifier
            elif identifier and scheme == "url":
                parsed["url"] = identifier
        else:
            continue
        if not raw:
            continue
        tid, turl, doi = canonical_target(doi=parsed.get("doi"), url=parsed.get("url"), raw_text=raw)
        if doi and "doi" not in parsed:
            parsed["doi"] = doi
        out.append({
            "citing_id": rec["id"],
            "ref_index": len(out),
            "raw_text": raw[:1200],
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": "cites",
            "extractor": "zenodo_api",
        })
    if out:
        return out

    def pdf_rank(f: dict[str, Any]) -> tuple[int, int, str]:
        name = str(f.get("key") or "").lower()
        supplementary = bool(re.search(r"supp(?:lement|lementary)|appendix", name))
        manuscript = bool(re.search(r"manuscript|preprint|paper|main", name))
        return supplementary, not manuscript, name

    pdfs = sorted(
        (f for f in data.get("files") or [] if str(f.get("key") or "").lower().endswith(".pdf")),
        key=pdf_rank,
    )
    for f in pdfs[:3]:
        pdf_url = (f.get("links") or {}).get("self") or ""
        if not pdf_url or not (pdf_bytes := cached_bytes(pdf_url, "pdf", timeout=30)):
            continue
        for item in parse_pdf_references(pdf_bytes):
            pf = dict(item["parsed"])
            tid, turl, doi = canonical_target(raw_text=item["raw_text"])
            if doi:
                pf["doi"] = doi
            out.append({
                "citing_id": rec["id"],
                "ref_index": len(out),
                "raw_text": item["raw_text"],
                "parsed": pf,
                "target_id": tid,
                "target_url": turl,
                "relation": "cites",
                "extractor": "pdf_refs",
            })
        if out:
            break
    return out


def extract_github_like(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts references from Anthropic Science, Cogentic PDFs, or GitHub/Lean/APP/Yang–Mills repos."""
    src = rec["source"]
    if src == "anthropic-science":
        html_text = cached_text(rec["url"], "web")
        if not html_text:
            return []
        urls = list(dict.fromkeys(clean_url(m[1]) for m in re.finditer(r'href=["\']?(https?://[^"\'\s>]+)', html_text)))
        out = []
        for u in urls:
            if not u:
                continue
            tid, turl, doi = canonical_target(url=u, raw_text=u)
            if tid and tid != rec["id"]:
                out.append({
                    "citing_id": rec["id"], "ref_index": len(out), "raw_text": u,
                    "parsed": {"url": u, **({"doi": doi} if doi else {})},
                    "target_id": tid, "target_url": turl, "relation": "cites", "extractor": "html_href",
                })
        return out

    # Cogentic lives inside the huge google-research monorepo: fetch its PDF directly instead of the monorepo tree.
    if src == "cogentic":
        pdf_url = (rec["record"] or {}).get("pdf") or ""
        raw_pdf = pdf_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
        if raw_pdf and (pdf_bytes := cached_bytes(raw_pdf, "pdf", timeout=25)):
            out = []
            for idx, item in enumerate(parse_pdf_references(pdf_bytes)):
                tid, turl, doi = canonical_target(raw_text=item["raw_text"])
                pf = {**item["parsed"], **({"doi": doi} if doi else {})}
                out.append({
                    "citing_id": rec["id"], "ref_index": idx, "raw_text": item["raw_text"], "parsed": pf,
                    "target_id": tid, "target_url": turl, "relation": "cites", "extractor": "pdf_refs",
                })
            if out:
                return out
        return []

    return SW.extract_github_repo_refs(rec)


def extract_repo(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Single-pass repository extractor (Lake, CITATION.cff, formalization.yaml, NOTICE, pyproject, bibliographies, forks)."""
    return SW.extract_github_repo_refs(rec)


def extract_aixiv_online(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts references from an aixiv-online packet's verified GitHub repo and (if no bib/tex found) its PDF bibliography."""
    refs = SW.extract_github_repo_refs(rec)
    has_bib = any(r.get("extractor") in ("bibtex", "tex_bibitem", "pdf_refs") for r in refs)
    if has_bib:
        return refs
    pdf_url = str((rec["record"] or {}).get("pdf") or "").strip()
    if pdf_url and (pdf_bytes := cached_bytes(pdf_url, "pdf", timeout=25)):
        seen = {(r.get("target_id"), r.get("target_url")) for r in refs if r.get("target_id") or r.get("target_url")}
        out = list(refs)
        for item in parse_pdf_references(pdf_bytes):
            tid, turl, doi = canonical_target(raw_text=item["raw_text"])
            if (tid or turl) and (tid, turl) in seen:
                continue
            if tid or turl:
                seen.add((tid, turl))
            pf = {**item["parsed"], **({"doi": doi} if doi else {})}
            out.append({
                "citing_id": rec["id"], "ref_index": len(out), "raw_text": item["raw_text"], "parsed": pf,
                "target_id": tid, "target_url": turl, "relation": "cites", "extractor": "pdf_refs",
            })
        return out
    return refs


EXTRACTORS = {
    "hexagon": extract_hexagon,
    "aixiv-online": extract_aixiv_online,
    "palomar": extract_palomar,
    "openai-math": extract_openai_math,
    "app": extract_github_like,
    "cogentic": extract_github_like,
    "yang-mills-group": extract_github_like,
    "anthropic-science": extract_github_like,
    "zenodo": extract_zenodo,
    "github": extract_repo,
    "lean": extract_repo,
}


# ---- Resolution index ----


_BARE_URL_SKIP_HOSTS = frozenset({
    "github.com", "arxiv.org", "doi.org", "dx.doi.org", "x.com", "twitter.com",
    "zenodo.org", "hexagonmath.org", "aixiv.online", "youtube.com", "youtu.be",
    "data.palomar-registry.org", "agenticpapers.app",
})

# Deterministic 1-to-1 OpenAI Math Lean module / ComparatorChallenge path segments -> canonical openai-math record IDs.
_OAI_LEAN_MODULE_MAP: dict[str, str] = {
    "extendedriemannhypothesis": "openai-math/The-extended-Riemann-hypothesis-for-Dedekind-zeta-functions",
    "beal": "openai-math/Beals-conjecture-and-primes-of-order-three",
    "vojta": "openai-math/Vojtas-conjecture-and-strong-Bombieri-Lang",
    "effectivevojta": "openai-math/Vojtas-conjecture-and-strong-Bombieri-Lang",
    "abc": "openai-math/The-abc-conjecture",
    "sharphigherabc": "openai-math/The-abc-conjecture",
    "schanuel": "openai-math/Schanuels-conjecture",
    "vpvnp": "openai-math/VP-and-VNP-are-different",
    "sunflower": "openai-math/An-exponential-bound-for-sunflowers",
    "matrixexponent": "openai-math/The-matrix-multiplication-exponent-is-nine-fourths",
    "euclideanramsey": "openai-math/A-classification-of-finite-Euclidean-Ramsey-configurations",
    "progressions": "openai-math/Quasipolynomial-Bounds-for-Arithmetic-Progressions",
}
_OAI_LEAN_PATH_RE = re.compile(
    r"(?:github\.com/openai/math/(?:blob|tree)/[^/\s]+/lean/(?:OAI|ComparatorChallenges)/([A-Za-z0-9_./-]+)"
    r"|\bOAI\.([A-Za-z0-9_.]+))",
    re.I,
)


def _split_camel(text: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)


def _url_lookup_keys(url: str | None) -> list[str]:
    """Canonical identity keys for URL lookup, cleaning LaTeX tails and tolerating www. prefixes."""
    cleaned = clean_url(url)
    if not cleaned:
        return []
    try:
        ident = S.identity(cleaned)
    except ValueError:
        return []
    keys = [ident]
    if ident.startswith("https://www."):
        keys.append("https://" + ident[len("https://www."):])
    return keys


def _bare_host_path(url: str | None) -> str | None:
    """Lowercased 'host/path' for direct non-aggregator web/PDF URLs, for scheme-less text matching."""
    cleaned = clean_url(url)
    if not cleaned:
        return None
    try:
        parts = urllib.parse.urlsplit(cleaned)
    except ValueError:
        return None
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if not host or host in _BARE_URL_SKIP_HOSTS or not path or path == "/":
        return None
    return f"{host}{path}"


class Resolver:
    """Resolves extracted references against all live open_index.records."""

    def __init__(
        self,
        rows: list[tuple[Any, ...]],
        people_surnames: dict[str, set[str]] | None = None,
        aliases: dict[str, str] | None = None,
    ):
        self.by_id: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, str] = {}
        self.by_url: dict[str, str] = {}
        self.by_bare_url: dict[str, str] = {}
        self.by_gh_subpath: dict[tuple[str, str, str], str] = {}
        self.by_doi: dict[str, str] = {}
        self.by_package: dict[str, str] = {}
        self.by_norm_title: dict[str, list[str]] = defaultdict(list)
        self.oai_by_family: dict[str, list[str]] = defaultdict(list)
        self.people_surnames: dict[str, set[str]] = {k.lower(): set(v) for k, v in (people_surnames or {}).items()}
        raw_aliases = dict(aliases or {})
        # Non-arXiv IDF title index (for repo-root citations like github.com/openai/math + title)
        non_arxiv: list[tuple[str, str, set[str]]] = []

        url_counts: Counter[str] = Counter()
        repo_counts: Counter[str] = Counter()
        pdf_counts: Counter[str] = Counter()
        bare_candidates: dict[str, set[str]] = defaultdict(set)
        gh_repo_members: dict[str, list[tuple[str, str, Any]]] = defaultdict(list)
        pkg_candidates: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            rid, source, url = row[0], row[1], row[2]
            published, repo = row[6], row[8]
            pdf = (row[11] if len(row) > 11 else "") or ""
            for k in _url_lookup_keys(url):
                url_counts[k] += 1
            for k in _url_lookup_keys(repo):
                repo_counts[k] += 1
            for k in _url_lookup_keys(pdf):
                pdf_counts[k] += 1
            if source == "web":
                for u in (url, pdf):
                    if bp := _bare_host_path(u):
                        bare_candidates[bp].add(rid)
            # Count distinct records pointing anywhere inside the same GitHub owner/repo.
            seen_gh = {g for g in (github_repo(url), github_repo(repo)) if g}
            for g in seen_gh:
                gh_repo_members[g].append((rid, source, published))
            if source == "github" and (gh := github_repo(url) or github_repo(repo)):
                rname = gh.split("/", 1)[1].lower().replace("_", "-")
                if len(rname) >= 4 and rname not in GENERIC_REPO_NAMES:
                    pkg_candidates[rname].append(rid)

        for bp, rids in bare_candidates.items():
            if len(rids) == 1:
                self.by_bare_url[bp] = next(iter(rids))
        if self.by_bare_url:
            ordered_bare = sorted(self.by_bare_url, key=len, reverse=True)
            self._bare_url_re: re.Pattern[str] | None = re.compile(
                r"(?<![A-Za-z0-9_.-])(?:" + "|".join(re.escape(k) for k in ordered_bare) + r")(?![A-Za-z0-9_./-])",
                re.I,
            )
        else:
            self._bare_url_re = None

        # Single-project repos with in-place APP releases (only github/app records sharing the repo root)
        # are NOT shared monorepos: pick a canonical target (github/ if present, else newest app/ release).
        self.shared_gh_repos: set[str] = set()
        self.canonical_gh_repo: dict[str, str] = {}
        for g, members in gh_repo_members.items():
            if len(members) <= 1:
                continue
            sources_here = {src for _, src, _ in members}
            if sources_here <= {"github", "app"}:
                gh_rec = next((rid for rid, src, _ in members if src == "github"), None)
                if gh_rec:
                    self.canonical_gh_repo[g] = gh_rec
                else:
                    newest = sorted(members, key=lambda x: (str(x[2] or ""), x[0]), reverse=True)[0][0]
                    self.canonical_gh_repo[g] = newest
            else:
                self.shared_gh_repos.add(g)

        for pkg, rids in pkg_candidates.items():
            if len(rids) == 1:
                self.by_package[pkg] = rids[0]

        for row in rows:
            rid, source, url, title, authors, family, published, doi, repo = row[:9]
            abstract = row[9] if len(row) > 9 else ""
            explicit_owner = (row[10] if len(row) > 10 else "") or ""
            pdf = (row[11] if len(row) > 11 else "") or ""
            gh = github_repo(repo) or github_repo(url)
            repo_owner = explicit_owner.strip().lower() or (gh.split("/", 1)[0] if gh else "")
            # Records whose title is literally a shared monorepo slug (e.g. "google-deepmind/formal-conjectures")
            # must never act as title-match magnets for unrelated PRs or general repo citations.
            title_stripped = (title or "").strip()
            generic_repo_title = bool(OWNER_REPO_RE.match(title_stripped) and title_stripped.lower() in self.shared_gh_repos)
            rec_surnames = surnames(authors or "")
            if repo_owner and repo_owner in self.people_surnames:
                rec_surnames |= self.people_surnames[repo_owner]
            info = {
                "id": rid,
                "source": source,
                "url": url,
                "title": title,
                "authors": authors or "",
                "surnames": rec_surnames,
                "full_names": full_names(authors or ""),
                "family": family or "",
                "published": published,
                "abstract": abstract or "",
                "generic_repo_title": generic_repo_title,
                "gh_repo": gh or "",
                "repo_owner": repo_owner,
            }
            self.by_id[rid] = info
            # Only index a canonical URL / repo / pdf when it uniquely identifies one record (or a single-project in-place APP family).
            for k in _url_lookup_keys(url):
                if url_counts[k] == 1 and repo_counts[k] <= 1:
                    self.by_url[k] = rid
            for k in _url_lookup_keys(repo):
                if repo_counts[k] == 1 and url_counts[k] <= 1:
                    self.by_url.setdefault(k, rid)
            for k in _url_lookup_keys(pdf):
                if pdf_counts[k] == 1 and url_counts[k] <= 1 and repo_counts[k] <= 1:
                    self.by_url.setdefault(k, rid)
            # Index branch/commit-agnostic GitHub subpaths (e.g. lean/anthropics__formal-math__lattices)
            if url and (sm := GH_SUBPATH_RE.search(url)) and source in ("lean", "github"):
                self.by_gh_subpath.setdefault((sm[1].lower(), sm[2].lower(), sm[3].lower()), rid)
            if doi:
                self.by_doi[doi.lower().strip()] = rid
            nt = norm_title(title)
            if len(nt) >= 18 and source not in PROBLEM_LIST_SOURCES and not generic_repo_title:
                self.by_norm_title[nt].append(rid)
            if source == "openai-math" and family:
                self.oai_by_family[family].append(rid)
            if (
                source in ("openai-math", "hexagon", "aixiv-online", "palomar", "cogentic", "app", "yang-mills-group", "anthropic-science", "lean", "github", "web")
                and not generic_repo_title
            ):
                ws = set(title_words(title))
                if len(ws) >= 3:
                    non_arxiv.append((rid, source, ws))

        for g, canon_rid in self.canonical_gh_repo.items():
            self.by_url.setdefault(S.identity(f"https://github.com/{g}"), canon_rid)
        # Case-insensitive GitHub repo-root lookup for unique and single-project in-place APP repos (never shared monorepos).
        self.by_gh_repo: dict[str, str] = dict(self.canonical_gh_repo)
        for g, members in gh_repo_members.items():
            if len(members) == 1 and g not in self.shared_gh_repos:
                self.by_gh_repo.setdefault(g, members[0][0])

        # Resolve merged_into / same_as alias chains to live canonical record IDs in self.by_id.
        for old_id, target_id in raw_aliases.items():
            cur = target_id
            visited = {old_id}
            while cur in raw_aliases and cur not in visited:
                visited.add(cur)
                cur = raw_aliases[cur]
            if cur in self.by_id and old_id != cur:
                self.aliases[old_id] = cur

        df = Counter(w for _, _, ws in non_arxiv for w in ws)
        n_docs = len(non_arxiv) + 1
        self.idf = {w: math.log(n_docs / (1 + c)) + 1.0 for w, c in df.items()}
        self.non_arxiv_index = [(rid, src, ws, sum(self.idf[w] for w in ws)) for rid, src, ws in non_arxiv]
        self.word_postings: dict[str, list[int]] = defaultdict(list)
        for i, (_, _, ws, _) in enumerate(self.non_arxiv_index):
            for w in ws:
                self.word_postings[w].append(i)

        # Single-rarest-token posting index for verbatim distinctive title matches inside plain-text bibliographies.
        title_tok_sets: list[tuple[str, list[str], set[str]]] = []
        title_df: Counter[str] = Counter()
        for nt, rids in self.by_norm_title.items():
            if len(nt) < 28:
                continue
            ws = {
                (w[:-1] if w.endswith("s") and not w.endswith("ss") else w)
                for w in nt.split()
                if len(w) > 2 and w[0].isalpha() and w not in STOP
            }
            if len(ws) < 4:
                continue
            title_tok_sets.append((nt, rids, ws))
            for w in ws:
                title_df[w] += 1
        self.title_phrase_postings: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
        for nt, rids, ws in title_tok_sets:
            anchor = min(ws, key=lambda w: (title_df[w], -len(w), w))
            self.title_phrase_postings[anchor].append((nt, rids))

    def canonical_id(self, rid: str | None) -> str | None:
        if not rid:
            return None
        if rid in self.by_id:
            return rid
        return self.aliases.get(rid)

    def _resolve_url(self, url: str | None, citing: str) -> str | None:
        cleaned = clean_url(url)
        if not cleaned:
            return None
        for k in _url_lookup_keys(cleaned):
            hit = self.by_url.get(k)
            if hit and hit != citing:
                return hit
        if sm := GH_SUBPATH_RE.search(cleaned):
            hit = self.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower()))
            if hit and hit != citing:
                return hit
        if not GH_SUBPATH_RE.search(cleaned) and (gh := github_repo(cleaned)):
            hit = self.by_gh_repo.get(gh)
            if hit and hit != citing:
                return hit
        try:
            src, key = S.detect(cleaned)
            if src.name != "web":
                hit = self.canonical_id(f"{src.name}/{key}")
                if hit and hit != citing:
                    return hit
        except ValueError:
            pass
        return None

    def _match_raw_title_phrase(self, raw_folded_low: str, raw_nt: str, latest_raw_year: int | None, citing: str) -> str | None:
        raw_ws = set(title_words(raw_folded_low))
        if len(raw_ws) < 4:
            return None
        padded = f" {raw_nt} "
        hits: set[str] = set()
        for w in raw_ws:
            for nt, rids in self.title_phrase_postings.get(w, ()):
                if f" {nt} " not in padded:
                    continue
                for h in rids:
                    if h == citing or not self._year_compatible(latest_raw_year, h):
                        continue
                    info = self.by_id[h]
                    if info["source"] in ("palomar", "lean") and "palomar" not in raw_folded_low and "lean" not in raw_folded_low:
                        continue
                    # Require at least one author surname match (whole-word) so verbatim generic phrases cannot false-match.
                    if not info["surnames"] or not any(re.search(rf"\b{re.escape(s)}\b", raw_folded_low) for s in info["surnames"]):
                        continue
                    hits.add(h)
        return next(iter(hits)) if len(hits) == 1 else None

    @staticmethod
    def _clean_raw_for_match(raw: str) -> str:
        # Strip full-line BibTeX comments (e.g. trailing `% NOTE: ...` attached after a BibTeX entry's closing brace).
        if raw.lstrip().startswith("@") and "%" in raw:
            return re.sub(r"(?m)^\s*%.*$", "", raw)
        return raw

    def _resolve_openai_math_lean(self, raw: str, urls: list[str], citing: str) -> str | None:
        blob = " ".join([*urls, raw])
        blob_low = blob.lower()
        found_ids: set[str] = set()
        for m in _OAI_LEAN_PATH_RE.finditer(blob):
            path_part = (m[1] or m[2] or "").strip()
            for seg in re.split(r"[/.]+", path_part):
                tok = seg.removesuffix(".lean").lower()
                if tok == "schanuel" and ("p-adic" in blob_low or "padic" in blob_low):
                    cand = self.canonical_id("openai-math/The-p-adic-Schanuel-conjecture")
                else:
                    cand = self.canonical_id(_OAI_LEAN_MODULE_MAP.get(tok))
                if cand and cand != citing:
                    found_ids.add(cand)
        return next(iter(found_ids)) if len(found_ids) == 1 else None

    def resolve_one(self, ref: dict[str, Any]) -> tuple[str | None, str | None, float]:
        citing = ref["citing_id"]
        tid = ref.get("target_id")
        turl = ref.get("target_url")
        parsed = ref.get("parsed") or {}
        raw = self._clean_raw_for_match(ref.get("raw_text") or "")

        # 1. Exact record ID (or merged_into / same_as alias) match
        if (hit := self.canonical_id(tid)) and hit != citing:
            return hit, "id", 1.0
        if raw:
            redetected, _, redetected_doi = canonical_target(raw_text=raw)
            if (hit := self.canonical_id(redetected)) and hit != citing:
                return hit, "id", 1.0
            if redetected_doi and (hit := self.by_doi.get(redetected_doi.lower())) and hit != citing:
                return hit, "doi", 1.0

        # 2. Canonical URL & branch/commit-agnostic GitHub subpath match (turl, any secondary URL in raw_text, or bare web host/path)
        all_urls: list[str] = []
        if cu := clean_url(turl):
            all_urls.append(cu)
        for u in extract_urls(raw):
            if u not in all_urls:
                all_urls.append(u)
        for u in all_urls:
            if hit := self._resolve_url(u, citing):
                return hit, "url", 1.0
        for text_chunk in (turl or "", raw):
            if text_chunk and (sm := GH_SUBPATH_RE.search(text_chunk)):
                hit = self.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower()))
                if hit and hit != citing:
                    return hit, "url", 1.0
        if raw and self._bare_url_re:
            if bm := self._bare_url_re.search(raw):
                hit = self.by_bare_url.get(bm[0].lower())
                if hit and hit != citing:
                    return hit, "url", 0.98

        # 3. DOI match (catches arXiv / Hexagon / Zenodo records indexed with a DOI field)
        doi = (parsed.get("doi") or "").lower().strip()
        if doi and (hit := self.by_doi.get(doi)) and hit != citing:
            return hit, "doi", 1.0

        # 3b. Unique indexed scientific software package name (from pyproject.toml dependencies)
        pkg_name = (parsed.get("package_name") or "").strip().lower().replace("_", "-")
        if pkg_name and (hit := self.by_package.get(pkg_name)) and hit != citing:
            return hit, "package", 0.92

        # 4. Exact normalized title match (for structured titles; never auto-match an old paper to a Palomar formalization)
        raw_folded_low = fold_latex_text(raw).lower()
        raw_years = [int(y) for y in YEAR_RE.findall(raw)]
        latest_raw_year = max(raw_years) if raw_years else None
        cand_title = parsed.get("title") or ""
        if cand_title:
            nt = norm_title(cand_title)
            hits = [
                h for h in self.by_norm_title.get(nt, [])
                if h != citing and self._year_compatible(latest_raw_year, h)
                and not (self.by_id[h]["source"] in ("palomar", "lean") and "palomar" not in raw_folded_low and "lean" not in raw_folded_low)
            ]
            if len(hits) == 1:
                return hits[0], "title_exact", 0.95

        # 5. Repo-root / AI-source high-confidence match (OpenAI Math slug/Lean-module/family/title, Hexagon, Palomar, Cogentic)
        raw_low = raw_folded_low
        if tid == "github/openai__math" or "openai" in raw_low:
            # Direct hyphenated slug match (e.g. "OpenAI, The-Mumford-Tate-conjecture-for-abelian-varieties")
            for tok in re.findall(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b", raw):
                cand_id = f"openai-math/{tok}"
                if cand_id in self.by_id and cand_id != citing:
                    return cand_id, "slug", 0.98
            # Commit-pinned openai/math Lean module or ComparatorChallenge file path
            if lean_hit := self._resolve_openai_math_lean(raw, all_urls, citing):
                return lean_hit, "url", 0.96
            # OpenAI Math family/project number (e.g. lean/docs/385.md or "family 385")
            if fm := OAI_FAMILY_RE.search(raw):
                fam = fm[1] or fm[2]
                fam_hits = [h for h in self.oai_by_family.get(fam, []) if h != citing]
                if len(fam_hits) == 1:
                    return fam_hits[0], "family", 0.95
                if len(fam_hits) > 1:
                    # Multi-paper family: require strong IDF title coverage + clear margin so we never pick an arbitrary sibling.
                    expanded = _split_camel(f"{cand_title} {raw} {' '.join(all_urls)}")
                    have = set(title_words(expanded))
                    scored = []
                    for h in fam_hits:
                        ws = set(title_words(self.by_id[h]["title"]))
                        if not ws:
                            continue
                        tot_idf = sum(self.idf.get(w, 1.0) for w in ws)
                        cov = sum(self.idf.get(w, 1.0) for w in (ws & have)) / tot_idf if tot_idf else 0.0
                        scored.append((cov, len(ws & have), h))
                    scored.sort(reverse=True)
                    if scored and scored[0][0] >= 0.65 and scored[0][1] >= 2 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.20):
                        return scored[0][2], "family", 0.92

        # 5b. Bare 2610/2611/2612.NNNNN IDs without prefix: verify with title-word or author-surname overlap
        if not (tid and tid.startswith(("arxiv/", "hexagon/"))):
            for bm in BARE_YYMM_RE.finditer(raw):
                num = bm[1]
                have = set(title_words(f"{cand_title} {raw}"))
                cands = []
                for pref in ("hexagon", "arxiv"):
                    cid = f"{pref}/{num}"
                    if cid in self.by_id and cid != citing:
                        info = self.by_id[cid]
                        overlap = len(set(title_words(info["title"])) & have)
                        author_hit = any(s in raw_low for s in info["surnames"])
                        if overlap >= 2 or (overlap >= 1 and author_hit):
                            cands.append((overlap + (2 if author_hit else 0), cid))
                if len(cands) == 1 or (len(cands) > 1 and cands[0][0] > cands[1][0]):
                    cands.sort(reverse=True)
                    return cands[0][1], "bare_id", 0.95

        allowed_sources: set[str] | None = None
        if tid == "github/openai__math" or "openai" in raw_low:
            allowed_sources = {"openai-math"}
        elif "hexagon" in raw_low:
            allowed_sources = {"hexagon"}
        elif "palomar" in raw_low:
            allowed_sources = {"palomar"}
        elif "cogentic" in raw_low:
            allowed_sources = {"cogentic"}

        if allowed_sources:
            matches = self.title_candidates(f"{cand_title} {raw}", allowed_sources=allowed_sources, raw_year=latest_raw_year, top=2)
            if matches and matches[0][0] >= 0.82 and (len(matches) == 1 or matches[0][0] - matches[1][0] >= 0.12):
                best_score, best_id = matches[0]
                if best_id != citing:
                    return best_id, "title_fuzzy", round(min(0.95, best_score), 3)

        # 6. Plain-text URL-less bibliography fallback: verbatim distinctive title (>=28 chars) + author surname match
        if not cand_title and raw:
            raw_nt = norm_title(raw_folded_low)
            if hit := self._match_raw_title_phrase(raw_folded_low, raw_nt, latest_raw_year, citing):
                return hit, "title_exact", 0.95

        return None, None, 1.0

    def resolve_all(self, ref: dict[str, Any]) -> list[tuple[str, str, float]]:
        """Returns all distinct indexed targets cited by a single reference (primary match first, plus secondary URLs/IDs)."""
        citing = ref["citing_id"]
        raw = self._clean_raw_for_match(ref.get("raw_text") or "")
        turl = ref.get("target_url")
        out: list[tuple[str, str, float]] = []
        seen: set[str] = set()

        def _push(rid: str | None, method: str | None, conf: float) -> None:
            if rid and rid != citing and rid not in seen:
                seen.add(rid)
                out.append((rid, method or "url", conf))

        primary, method, conf = self.resolve_one(ref)
        _push(primary, method, conf)

        # Scan secondary URLs, bare web URLs, and explicit IDs in combined bibliography items
        # (e.g. an entry citing both alpo.ge/s6.pdf and arxiv.org/abs/2609.38442, or remark.pdf and lsernau/grh-lean).
        urls: list[str] = []
        if cu := clean_url(turl):
            urls.append(cu)
        for u in extract_urls(raw):
            if u not in urls:
                urls.append(u)
        for u in urls:
            _push(self._resolve_url(u, citing), "url", 1.0)
        if raw and self._bare_url_re:
            for bm in self._bare_url_re.finditer(raw):
                _push(self.by_bare_url.get(bm[0].lower()), "url", 0.98)
        if raw:
            for hm in HEX_RE.finditer(raw):
                _push(self.canonical_id(f"hexagon/{strip_ver(hm[1])}"), "id", 1.0)
            for am in ARXIV_RE.finditer(raw):
                _push(self.canonical_id(f"arxiv/{strip_ver(am[1])}"), "id", 1.0)
            for pm in PALOMAR_RE.finditer(raw):
                _push(self.canonical_id(f"palomar/{pm[1]}"), "id", 1.0)
            for dm in DOI_RE.finditer(raw):
                d = dm[1].rstrip(".,;)").lower()
                if d.startswith("10.48550/arxiv."):
                    _push(self.canonical_id(f"arxiv/{strip_ver(d.split('arxiv.', 1)[1])}"), "doi", 1.0)
                else:
                    _push(self.by_doi.get(d), "doi", 1.0)
        return out

    def _year_compatible(self, raw_year: int | None, rid: str) -> bool:
        if raw_year is None:
            return True
        pub = self.by_id[rid].get("published")
        if not pub:
            return True
        pub_year = pub.year if hasattr(pub, "year") else int(str(pub)[:4])
        return abs(raw_year - pub_year) <= 1

    def title_candidates(
        self,
        text: str,
        *,
        allowed_sources: set[str] | None = None,
        raw_year: int | None = None,
        top: int = 3,
    ) -> list[tuple[float, str]]:
        have = set(title_words(text))
        if len(have) < 3:
            return []
        text_low = text.lower()
        cand_idxs: Counter[int] = Counter()
        for w in have:
            for idx in self.word_postings.get(w, ()):
                cand_idxs[idx] += 1
        scored: list[tuple[float, str]] = []
        for idx, shared_n in cand_idxs.items():
            if shared_n < 3:
                continue
            rid, src, ws, total = self.non_arxiv_index[idx]
            if allowed_sources and src not in allowed_sources:
                continue
            if not self._year_compatible(raw_year, rid):
                continue
            # Avoid pairing classic papers to Palomar Lean formalizations unless the reference mentions Lean/Palomar/formalizer.
            if src in ("palomar", "lean") and "palomar" not in text_low and "lean" not in text_low and "formaliz" not in text_low:
                if not (self.by_id[rid]["surnames"] and any(s in text_low for s in self.by_id[rid]["surnames"])):
                    continue
            shared = ws & have
            if len(shared) < min(3, len(ws)):
                continue
            score = sum(self.idf[w] for w in shared) / total
            if score >= 0.55:
                scored.append((score, rid))
        scored.sort(key=lambda x: -x[0])
        return scored[:top]

    def same_group(self, citing_id: str, cited_id: str) -> bool:
        a = self.by_id.get(citing_id)
        b = self.by_id.get(cited_id)
        if not a or not b:
            return False
        if a["source"] == "openai-math" and b["source"] == "openai-math":
            return True
        if a["family"] and a["family"] == b["family"] and a["source"] == b["source"]:
            return True
        # Same single-project GitHub repo (e.g. a repo and its own in-place APP release tag).
        if a["gh_repo"] and a["gh_repo"] == b["gh_repo"] and a["gh_repo"] not in self.shared_gh_repos:
            return True
        # Same personal/lab GitHub owner (excluding large community/platform orgs where independent teams publish).
        if (
            a["repo_owner"]
            and a["repo_owner"] == b["repo_owner"]
            and a["repo_owner"] not in COMMUNITY_GH_ORGS
        ):
            return True
        if a["surnames"] and b["surnames"] and (a["surnames"] & b["surnames"]):
            return True
        if a["full_names"] and b["full_names"] and (a["full_names"] & b["full_names"]):
            return True
        return False


def load_resolver(sources: Iterable[str] | None = None) -> Resolver:
    # Query per source via the `records_source` B-tree index and avoid detoasting wide `record` JSONB /
    # `abstract` columns on bulk arXiv / problem-list sources so Supabase's pooler stays fast and reliable.
    rich_sources = frozenset({
        "github", "lean", "app", "doi", "zenodo", "palomar", "openai-math",
        "hexagon", "aixiv-online", "cogentic", "yang-mills-group", "anthropic-science", "web",
    })
    if sources is not None:
        src_list = list(dict.fromkeys(sources))
    else:
        src_list = [
            row[0]
            for row in store.conn().execute("SELECT DISTINCT source FROM open_index.records").fetchall()
            if row[0]
        ]

    rows: list[tuple[Any, ...]] = []
    for src in src_list:
        for attempt in range(3):
            try:
                c = store.conn()
                if src in rich_sources:
                    batch = c.execute(
                        """
                        SELECT id, source, url, title, authors, family, published,
                               coalesce(record->>'doi', ''), coalesce(record->>'repo', ''),
                               CASE WHEN source IN ('github', 'lean', 'app', 'openai-math', 'web')
                                    THEN coalesce(left(abstract, 240), '') ELSE '' END,
                               coalesce(record->>'repo_owner', ''),
                               coalesce(record->>'pdf', '')
                        FROM open_index.records
                        WHERE source = %s
                        """,
                        [src],
                    ).fetchall()
                else:
                    batch = c.execute(
                        """
                        SELECT id, source, url, title, authors, family, published,
                               '', '', '', '', ''
                        FROM open_index.records
                        WHERE source = %s
                        """,
                        [src],
                    ).fetchall()
                rows.extend(batch)
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
    people_surnames: dict[str, set[str]] = {}
    try:
        for login, name in store.conn().execute("SELECT login, name FROM open_index.people WHERE coalesce(name, '') <> ''").fetchall():
            if ss := surnames(name):
                people_surnames[login.lower()] = ss
    except Exception:
        pass
    aliases: dict[str, str] = {}
    try:
        for old_id, target_id in store.conn().execute(
            "SELECT id, entry->>'merged_into' FROM open_index.entries WHERE entry ? 'merged_into' AND coalesce(entry->>'merged_into', '') <> ''"
        ).fetchall():
            aliases[old_id] = target_id
        for canon_id, same_as in store.conn().execute(
            "SELECT id, record->'same_as' FROM open_index.records WHERE record ? 'same_as'"
        ).fetchall():
            if isinstance(same_as, list):
                for sid in same_as:
                    if isinstance(sid, str) and sid and sid != canon_id:
                        aliases.setdefault(sid, canon_id)
    except Exception:
        pass
    return Resolver(rows, people_surnames=people_surnames, aliases=aliases)


def is_shared_readme_ref(ref: dict[str, Any], shared_repos: set[str] | frozenset[str]) -> bool:
    """True when a readme_url edge comes from a GitHub repo shared by multiple records (umbrella/index repo)."""
    if not shared_repos or ref.get("extractor") != "readme_url":
        return False
    ev = str(ref.get("evidence_url") or (ref.get("parsed") or {}).get("evidence_url") or "")
    gh = CC.norm_gh_repo(ev)
    return bool(gh and gh.lower() in shared_repos)


def load_shared_github_repos(dry_run: bool = False) -> set[str]:
    """Normalized owner/repo strings (lowercase) referenced as the repo/url of 2+ live records."""
    rows = store.conn().execute(
        """
        SELECT coalesce(record->>'repo', '') AS repo, coalesce(url, '') AS url
        FROM open_index.records
        WHERE NOT gone
        """
    ).fetchall()
    counts: Counter[str] = Counter()
    for repo, url in rows:
        gh = CC.norm_gh_repo(repo or url)
        if gh:
            counts[gh.lower()] += 1
    return {gh for gh, n in counts.items() if n >= 2}


def prune_shared_readme_citations(dry_run: bool) -> int:
    """Removes bogus readme_url citation edges emitted from a single README shared by 2+ citing records."""
    c = store.conn()
    if dry_run:
        return int(
            c.execute(
                """
                WITH shared AS (
                  SELECT evidence_url
                  FROM open_index.citations
                  WHERE extractor = 'readme_url' AND evidence_url <> ''
                  GROUP BY evidence_url
                  HAVING count(DISTINCT citing_id) >= 2
                )
                SELECT count(*)::int
                FROM open_index.citations ci
                JOIN shared s ON s.evidence_url = ci.evidence_url
                WHERE ci.extractor = 'readme_url'
                """
            ).fetchone()[0]
        )
    row = c.execute(
        """
        WITH shared AS (
          SELECT evidence_url
          FROM open_index.citations
          WHERE extractor = 'readme_url' AND evidence_url <> ''
          GROUP BY evidence_url
          HAVING count(DISTINCT citing_id) >= 2
        ),
        deleted AS (
          DELETE FROM open_index.citations ci
          USING shared s
          WHERE ci.extractor = 'readme_url' AND ci.evidence_url = s.evidence_url
          RETURNING 1
        )
        SELECT count(*)::int FROM deleted
        """
    ).fetchone()
    return int(row[0] if row else 0)


def upsert_batch(
    refs: list[dict[str, Any]],
    resolver: Resolver,
    dry_run: bool,
    *,
    shared_repos: set[str] | frozenset[str] = frozenset(),
) -> tuple[int, int]:
    if not refs:
        return 0, 0
    ref_payload: list[dict[str, Any]] = []
    cit_payload: list[dict[str, Any]] = []
    seen_refs: set[tuple[str, int]] = set()
    seen_cits: set[tuple[str, str, str]] = set()
    for r in refs:
        rk = (r["citing_id"], r["ref_index"])
        if rk in seen_refs:
            continue
        seen_refs.add(rk)
        resolved_targets = resolver.resolve_all(r)
        resolved_id, match_method, conf = resolved_targets[0] if resolved_targets else (None, None, 1.0)
        ref_payload.append({
            "citing_id": r["citing_id"],
            "ref_index": r["ref_index"],
            "raw_text": r["raw_text"],
            "parsed": r.get("parsed") or {},
            "target_id": r.get("target_id"),
            "target_url": r.get("target_url"),
            "resolved_id": resolved_id,
            "relation": r["relation"],
            "extractor": r["extractor"],
            "match_method": match_method,
            "confidence": conf,
        })
        cinfo = resolver.by_id.get(r["citing_id"]) or {}
        pub = cinfo.get("published")
        skip_shared = is_shared_readme_ref(r, shared_repos)
        for target_rid, _t_method, t_conf in resolved_targets:
            if target_rid and target_rid != r["citing_id"] and not skip_shared:
                key = (r["citing_id"], target_rid, r["relation"])
                if key not in seen_cits:
                    seen_cits.add(key)
                    cit_payload.append({
                        "citing_key": r["citing_id"],
                        "citing_id": r["citing_id"],
                        "citing_source": cinfo.get("source") or r["citing_id"].split("/", 1)[0],
                        "cited_id": target_rid,
                        "relation": r["relation"],
                        "same_group": resolver.same_group(r["citing_id"], target_rid),
                        "eligible": bool(r.get("eligible", True)),
                        "evidence_url": str(r.get("evidence_url") or (r.get("parsed") or {}).get("evidence_url") or ""),
                        "extractor": r["extractor"],
                        "confidence": t_conf,
                        "context": "",
                        "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                    })
    if dry_run:
        return len(ref_payload), len(cit_payload)

    for attempt in range(3):
        try:
            with store.conn().cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO open_index.record_references
                      (citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence)
                    SELECT citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence
                    FROM jsonb_to_recordset(%s::jsonb) AS x(
                      citing_id text, ref_index integer, raw_text text, parsed jsonb, target_id text, target_url text,
                      resolved_id text, relation text, extractor text, match_method text, confidence real
                    )
                    ON CONFLICT (citing_id, ref_index) DO UPDATE SET
                      raw_text = excluded.raw_text,
                      parsed = excluded.parsed,
                      target_id = excluded.target_id,
                      target_url = excluded.target_url,
                      resolved_id = coalesce(excluded.resolved_id, open_index.record_references.resolved_id),
                      relation = excluded.relation,
                      extractor = excluded.extractor,
                      match_method = coalesce(excluded.match_method, open_index.record_references.match_method),
                      confidence = excluded.confidence,
                      extracted_at = now()
                    """,
                    [Jsonb(ref_payload)],
                )
                if cit_payload:
                    CC.upsert_citations(cit_payload, mode="enrich", cursor=cur)
            break
        except (psycopg.OperationalError, psycopg.errors.ReadOnlySqlTransaction):
            store.reset()
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    return len(ref_payload), len(cit_payload)


# ---- CLI commands ----


def cmd_extract(args: argparse.Namespace) -> int:
    global GH_TOKEN
    GH_TOKEN = github_token()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    unknown = [s for s in sources if s not in EXTRACTORS]
    if unknown:
        raise SystemExit(f"unknown source(s): {', '.join(unknown)}; choose from {', '.join(EXTRACTORS)}")

    print("Loading record index for resolution...", flush=True)
    resolver = load_resolver()
    print(f"Loaded {len(resolver.by_id):,} records ({len(resolver.non_arxiv_index):,} core AI/formal records for title matching).", flush=True)

    already = set()
    if not args.force:
        already = {r[0] for r in store.conn().execute("SELECT DISTINCT citing_id FROM open_index.record_references").fetchall()}
        if already:
            print(f"Skipping {len(already):,} records already in record_references (use --force to re-extract).", flush=True)

    # Fetch candidate records per source, newest first so a partial fraction tests recent active works.
    targets: list[dict[str, Any]] = []
    for src in sources:
        rows = store.conn().execute(
            """
            SELECT id, source, url, record
            FROM open_index.records
            WHERE source = %s AND NOT gone
            ORDER BY published DESC NULLS LAST, id
            """,
            [src],
        ).fetchall()
        total_src = len(rows)
        if args.limit is not None:
            want = min(args.limit, total_src)
        elif args.fraction is not None:
            want = max(1, math.ceil(total_src * args.fraction)) if total_src else 0
        else:
            want = total_src
        # Count already-extracted toward the fraction cap so re-runs stay idempotent.
        picked = []
        done_in_src = 0
        for rid, s, url, rec_json in rows:
            if rid in already:
                done_in_src += 1
                continue
            if done_in_src + len(picked) >= want:
                break
            picked.append({"id": rid, "source": s, "url": url, "record": rec_json})
        print(f"  {src}: {total_src} live, {done_in_src} already extracted, {len(picked)} queued (target {want})", flush=True)
        targets.extend(picked)

    if not targets:
        print("Nothing to extract.")
        return 0

    # Warm GitHub tree once before threading if openai-math is included.
    if any(t["source"] == "openai-math" for t in targets):
        print("Loading openai/math GitHub tree...", flush=True)
        openai_math_tree()

    shared_repos = load_shared_github_repos(args.dry_run)
    if shared_repos:
        print(f"Guarding {len(shared_repos):,} shared umbrella GitHub repos from readme_url fan-out.", flush=True)

    total_refs = total_cits = done = empty = 0
    batch_refs: list[dict[str, Any]] = []
    CHUNK = 100

    def extract_one(rec: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        return rec["id"], EXTRACTORS[rec["source"]](rec)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for rid, refs in pool.map(extract_one, targets):
            done += 1
            if not refs:
                empty += 1
            else:
                batch_refs.extend(refs)
            if done % CHUNK == 0 or done == len(targets):
                nr, nc = upsert_batch(batch_refs, resolver, args.dry_run, shared_repos=shared_repos)
                total_refs += nr
                total_cits += nc
                batch_refs.clear()
                print(
                    f"  progress {done}/{len(targets)} records "
                    f"(empty={empty}, refs={total_refs:,}, resolved_edges={total_cits:,})",
                    flush=True,
                )

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {done} records processed, {total_refs:,} references, {total_cits:,} resolved citation edges.")
    return 0


def sync_internal_links(resolver: Resolver, dry_run: bool) -> int:
    """Syncs curated record.discussion[] (indexed follow-up papers) and record.formalizes[] into open_index.citations."""
    c = store.conn()
    cit_rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    # 1. Curated discussion[] links whose citing work is itself an indexed record (e.g. arXiv follow-up -> openai-math).
    disc_rows = c.execute(
        """
        SELECT r.id AS cited_id, d->>'record' AS citing_id, coalesce(d->>'stance', '') AS stance,
               coalesce(d->>'date', '') AS d_date, left(coalesce(d->>'text', ''), 280) AS snippet
        FROM open_index.records r, jsonb_array_elements(r.record->'discussion') d
        WHERE r.discussed > 0 AND coalesce(d->>'record', '') <> ''
        """
    ).fetchall()
    stance_to_rel = {"extends": "extends", "simplifies": "extends", "confirms": "cites", "solves": "cites"}
    for cited_id, citing_id, stance, d_date, snippet in disc_rows:
        if citing_id == cited_id or citing_id not in resolver.by_id or cited_id not in resolver.by_id:
            continue
        rel = stance_to_rel.get(stance, "cites")
        key = (citing_id, cited_id, rel)
        if key in seen:
            continue
        seen.add(key)
        cinfo = resolver.by_id[citing_id]
        pub = cinfo.get("published")
        cited_at = d_date if re.match(r"^\d{4}-\d{2}-\d{2}$", d_date) else (pub.isoformat() if hasattr(pub, "isoformat") else None)
        cit_rows.append({
            "citing_key": citing_id,
            "citing_id": citing_id,
            "citing_source": cinfo["source"],
            "cited_id": cited_id,
            "relation": rel,
            "same_group": resolver.same_group(citing_id, cited_id),
            "extractor": "discussion",
            "confidence": 1.0,
            "context": snippet,
            "cited_at": cited_at,
        })

    # 2. record.formalizes[] links on non-Palomar records (formal-conjectures, lean).
    form_rows = c.execute(
        """
        SELECT r.id AS citing_id, f->>'record' AS cited_id, coalesce(f->>'relationship', 'formalizes') AS rel
        FROM open_index.records r, jsonb_array_elements(r.record->'formalizes') f
        WHERE r.source IN ('formal-conjectures', 'lean')
          AND jsonb_typeof(r.record->'formalizes') = 'array'
          AND coalesce(f->>'record', '') <> ''
        """
    ).fetchall()
    for citing_id, cited_id, rel in form_rows:
        if citing_id == cited_id or citing_id not in resolver.by_id or cited_id not in resolver.by_id:
            continue
        if rel not in VALID_RELATIONS:
            rel = "formalizes"
        key = (citing_id, cited_id, rel)
        if key in seen:
            continue
        seen.add(key)
        cinfo = resolver.by_id[citing_id]
        pub = cinfo.get("published")
        cit_rows.append({
            "citing_key": citing_id,
            "citing_id": citing_id,
            "citing_source": cinfo["source"],
            "cited_id": cited_id,
            "relation": rel,
            "same_group": resolver.same_group(citing_id, cited_id),
            "extractor": "formalizes",
            "confidence": 1.0,
            "context": "",
            "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else None,
        })

    if cit_rows and not dry_run:
        CC.upsert_citations(cit_rows, mode="ignore")
    return len(cit_rows)


def cmd_resolve(args: argparse.Namespace) -> int:
    print("Loading record index...", flush=True)
    resolver = load_resolver()
    internal_n = sync_internal_links(resolver, args.dry_run)
    print(f"Synced {internal_n} curated discussion/formalizes citation edges.", flush=True)
    # Paginate unresolved references by primary key (citing_id, ref_index) to avoid pooler SSL timeouts.
    rows: list[tuple[Any, ...]] = []
    last_key: tuple[str, int] | None = None
    batch_size = 25000
    while True:
        batch = None
        for attempt in range(3):
            try:
                c = store.conn()
                if last_key is None:
                    batch = c.execute(
                        """
                        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
                               target_id, target_url, relation, extractor
                        FROM open_index.record_references
                        WHERE resolved_id IS NULL
                        ORDER BY citing_id, ref_index
                        LIMIT %s
                        """,
                        [batch_size],
                    ).fetchall()
                else:
                    batch = c.execute(
                        """
                        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
                               target_id, target_url, relation, extractor
                        FROM open_index.record_references
                        WHERE resolved_id IS NULL AND (citing_id, ref_index) > (%s, %s)
                        ORDER BY citing_id, ref_index
                        LIMIT %s
                        """,
                        [last_key[0], last_key[1], batch_size],
                    ).fetchall()
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < batch_size:
            break
        last_key = (batch[-1][0], batch[-1][1])
    print(f"Checking {len(rows):,} unresolved references...", flush=True)
    updates = []
    cit_rows = []
    seen: set[tuple[str, str, str]] = set()
    by_method: Counter[str] = Counter()
    for citing_id, ref_index, raw_text, p_title, p_doi, target_id, target_url, relation, extractor in rows:
        parsed = {k: v for k, v in (("title", p_title), ("doi", p_doi)) if v}
        ref = {"citing_id": citing_id, "raw_text": raw_text, "parsed": parsed, "target_id": target_id, "target_url": target_url}
        targets = resolver.resolve_all(ref)
        if not targets:
            continue
        resolved_id, method, conf = targets[0]
        by_method[method or "unknown"] += 1
        updates.append({"resolved_id": resolved_id, "match_method": method, "confidence": conf, "citing_id": citing_id, "ref_index": ref_index})
        cinfo = resolver.by_id.get(citing_id) or {}
        pub = cinfo.get("published")
        for target_rid, _t_method, t_conf in targets:
            key = (citing_id, target_rid, relation)
            if key not in seen:
                seen.add(key)
                cit_rows.append({
                    "citing_key": citing_id,
                    "citing_id": citing_id,
                    "citing_source": cinfo.get("source") or citing_id.split("/", 1)[0],
                    "cited_id": target_rid,
                    "relation": relation,
                    "same_group": resolver.same_group(citing_id, target_rid),
                    "extractor": extractor,
                    "confidence": t_conf,
                    "context": "",
                    "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                })
    # Also scan already-resolved multi-URL bibliography entries so combined items (e.g. a preprint URL
    # alongside a companion arXiv/GitHub link) emit edges for every indexed target they cite.
    multi_url_rows: list[tuple[Any, ...]] = []
    for attempt in range(3):
        try:
            multi_url_rows = store.conn().execute(
                """
                SELECT citing_id, raw_text, target_url, resolved_id, relation, extractor
                FROM open_index.record_references
                WHERE resolved_id IS NOT NULL
                  AND raw_text LIKE '%http%http%'
                """
            ).fetchall()
            break
        except Exception:
            store.reset()
            if attempt == 2:
                raise
    extra_multi = 0
    for citing_id, raw_text, target_url, primary_resolved, relation, extractor in multi_url_rows:
        cinfo = resolver.by_id.get(citing_id) or {}
        pub = cinfo.get("published")
        for target_rid, _t_method, t_conf in resolver.resolve_all({
            "citing_id": citing_id,
            "raw_text": raw_text,
            "target_url": target_url,
            "target_id": primary_resolved,
            "parsed": {},
        }):
            if target_rid == primary_resolved:
                continue
            key = (citing_id, target_rid, relation)
            if key not in seen:
                seen.add(key)
                extra_multi += 1
                cit_rows.append({
                    "citing_key": citing_id,
                    "citing_id": citing_id,
                    "citing_source": cinfo.get("source") or citing_id.split("/", 1)[0],
                    "cited_id": target_rid,
                    "relation": relation,
                    "same_group": resolver.same_group(citing_id, target_rid),
                    "extractor": extractor,
                    "confidence": t_conf,
                    "context": "",
                    "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                })
    print(
        f"Newly resolved: {len(updates):,} refs (+{extra_multi:,} secondary multi-URL targets) "
        f"-> {len(cit_rows):,} citation edges ({dict(by_method)})",
        flush=True,
    )
    if args.dry_run:
        pruned = prune_shared_readme_citations(True)
        if pruned:
            print(f"[dry-run] Would prune {pruned:,} shared umbrella readme_url citation edges.", flush=True)
        return 0
    if not updates and not cit_rows:
        pruned = prune_shared_readme_citations(False)
        if pruned:
            print(f"Pruned {pruned:,} shared umbrella readme_url citation edges.", flush=True)
        return 0
    for i in range(0, len(updates), 1000):
        chunk = updates[i:i + 1000]
        for attempt in range(3):
            try:
                with store.conn().cursor() as cur:
                    cur.execute(
                        """
                        UPDATE open_index.record_references r
                        SET resolved_id = x.resolved_id, match_method = x.match_method, confidence = x.confidence
                        FROM jsonb_to_recordset(%s::jsonb) AS x(
                          citing_id text, ref_index integer, resolved_id text, match_method text, confidence real
                        )
                        WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index
                        """,
                        [Jsonb(chunk)],
                    )
                break
            except Exception:
                store.reset()
                if attempt == 2:
                    raise
    for i in range(0, len(cit_rows), 1000):
        CC.upsert_citations(cit_rows[i:i + 1000], mode="ignore")
    print("Applied updates to database.", flush=True)
    pruned = prune_shared_readme_citations(args.dry_run)
    if pruned:
        print(f"Pruned {pruned:,} shared umbrella readme_url citation edges.", flush=True)
    return 0


def cmd_inspect_unresolved(args: argparse.Namespace) -> int:
    resolver = load_resolver()
    rows = store.conn().execute(
        """
        SELECT citing_id, ref_index, raw_text, parsed, target_id, target_url, extractor
        FROM open_index.record_references
        WHERE resolved_id IS NULL
        """
    ).fetchall()

    # 1. Top unindexed deterministic targets (discovery feed)
    unindexed = Counter(r[4] for r in rows if r[4] and not r[4].startswith(("doi/", "arxiv/")))
    # 2. Ambiguous fuzzy candidates against core AI/formal records (best targets for DeepSeek Flash)
    ambiguous = []
    for citing_id, ref_index, raw_text, parsed, target_id, target_url, extractor in rows:
        # Unresolved arXiv IDs and publisher DOIs (other than Zenodo cross-posts) point to unindexed external papers, not AI works.
        if target_id and (target_id.startswith("arxiv/") or (target_id.startswith("doi/") and not target_id.startswith("doi/10.5281__zenodo."))):
            continue
        title_str = (parsed or {}).get("title") or ""
        raw_years = [int(y) for y in YEAR_RE.findall(raw_text or "")]
        latest_year = max(raw_years) if raw_years else None
        cands = resolver.title_candidates(f"{title_str} {raw_text}", raw_year=latest_year, top=3)
        cands = [(s, rid) for s, rid in cands if rid != citing_id]
        if cands:
            ambiguous.append({
                "key": f"{citing_id}#{ref_index}",
                "citing_id": citing_id,
                "ref_index": ref_index,
                "extractor": extractor,
                "target_id": target_id,
                "target_url": target_url,
                "raw_text": raw_text[:400],
                "candidates": [
                    {
                        "score": round(s, 3),
                        "id": rid,
                        "source": resolver.by_id[rid]["source"],
                        "title": resolver.by_id[rid]["title"],
                        "authors": resolver.by_id[rid]["authors"][:100],
                        "published": str(resolver.by_id[rid]["published"] or ""),
                    }
                    for s, rid in cands
                ],
            })
    ambiguous.sort(key=lambda x: -x["candidates"][0]["score"])

    print(f"Total unresolved references: {len(rows):,}")
    print("\nTop 20 unindexed non-arXiv/non-DOI targets (discovery feed):")
    for tid, n in unindexed.most_common(20):
        print(f"  {n:4d}  {tid}")
    print(f"\nAmbiguous title-overlap candidates against core AI/formal records: {len(ambiguous)}")
    for item in ambiguous[: args.limit]:
        top = item["candidates"][0]
        print(f"  [{top['score']:.2f}] {item['citing_id']} -> {top['id']} ({top['title'][:65]})")
        print(f"         raw: {item['raw_text'][:130]}")
    if args.out:
        Path(args.out).write_text(json.dumps({"unindexed": unindexed.most_common(100), "ambiguous": ambiguous[:200]}, indent=2, ensure_ascii=False))
        print(f"\nWrote inspection report to {args.out}")
    return 0


def cmd_resolve_llm(args: argparse.Namespace) -> int:
    """Resolves pre-filtered ambiguous title candidates in batches using DeepSeek Flash (gated by GenerationBudget)."""
    import index as I  # reuse GenerationBudget + deepseek chat() + Vault key lookup

    resolver = load_resolver()
    rows = store.conn().execute(
        """
        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), target_id, relation, extractor
        FROM open_index.record_references
        WHERE resolved_id IS NULL AND coalesce(match_method, '') <> 'llm_none'
        ORDER BY citing_id, ref_index
        """
    ).fetchall()

    # Deduplicate by normalized (target_id / title-signature, candidate IDs) so repeated citations
    # across papers (e.g. 50 papers citing the same Zenodo DOI or companion preprint) cost 1 LLM check instead of 50.
    clusters: dict[tuple[str, tuple[str, ...]], list[tuple[str, int, str, str]]] = defaultdict(list)
    cluster_rep: dict[tuple[str, tuple[str, ...]], tuple[str, str, list[tuple[float, str]]]] = {}
    for citing_id, ref_index, raw_text, title_str, target_id, relation, extractor in rows:
        if target_id and (target_id.startswith("arxiv/") or (target_id.startswith("doi/") and not target_id.startswith("doi/10.5281__zenodo."))):
            continue
        raw_years = [int(y) for y in YEAR_RE.findall(raw_text or "")]
        latest_year = max(raw_years) if raw_years else None
        cands = [(s, rid) for s, rid in resolver.title_candidates(f"{title_str} {raw_text}", raw_year=latest_year, top=3) if rid != citing_id]
        # For ambiguous multi-paper OpenAI Math family references (e.g. lean/docs/385.md), include family siblings as candidates.
        if (target_id == "github/openai__math" or "openai" in (raw_text or "").lower()) and (fm := OAI_FAMILY_RE.search(raw_text or "")):
            fam = fm[1] or fm[2]
            existing = {rid for _, rid in cands}
            for h in resolver.oai_by_family.get(fam, []):
                if h != citing_id and h not in existing and len(cands) < 5:
                    cands.append((0.60, h))
                    existing.add(h)
        if not cands:
            continue
        # Never collapse distinct citations inside a multi-project GitHub repo purely on target_id.
        use_tid = bool(target_id and not target_id.startswith("github/"))
        sig = target_id if use_tid else norm_title(title_str or raw_text[:160])[:90]
        ckey = (sig, tuple(rid for _, rid in cands))
        clusters[ckey].append((citing_id, ref_index, relation, extractor))
        cluster_rep.setdefault(ckey, (citing_id, raw_text, cands))

    # Prioritize highest-multiplicity clusters first so 1 LLM decision resolves the most citation edges.
    ordered_keys = sorted(clusters, key=lambda k: (-len(clusters[k]), k))
    if args.limit:
        ordered_keys = ordered_keys[: args.limit]

    items: list[dict[str, Any]] = []
    meta_by_key: dict[str, tuple[list[tuple[str, int, str, str]], set[str]]] = {}
    for idx_k, ckey in enumerate(ordered_keys):
        rep_citing, rep_raw, cands = cluster_rep[ckey]
        members = clusters[ckey]
        key = f"c{idx_k}:{rep_citing}"
        meta_by_key[key] = (members, {rid for _, rid in cands})
        cand_objs = []
        for _, rid in cands:
            info = resolver.by_id[rid]
            obj = {
                "id": rid,
                "source": info["source"],
                "title": info["title"],
                "authors": info["authors"][:120],
                "published": str(info["published"] or ""),
            }
            if info["abstract"] and (OWNER_REPO_RE.match((info["title"] or "").strip()) or len((info["title"] or "").split()) <= 4):
                obj["abstract"] = info["abstract"][:180]
            cand_objs.append(obj)
        items.append({
            "key": key,
            "citing_id": rep_citing,
            "raw_text": rep_raw[:450],
            "candidates": cand_objs,
        })

    total_member_refs = sum(len(clusters[k]) for k in ordered_keys)
    print(f"Prepared {len(items)} deduplicated clusters covering {total_member_refs:,} ambiguous references for DeepSeek Flash.", flush=True)
    if not items:
        return 0

    enabled, limit = I.generation_settings()
    cap = limit if args.max_cost_usd is None else I.parse_usd(str(args.max_cost_usd), "max-cost-usd must be a finite nonnegative number")
    I.GENERATION_BUDGET = I.GenerationBudget(enabled or args.allow_paid_deepseek, cap)
    system = RESOLVE_PROMPT.read_text()

    matched_updates = []
    rejected_updates = []
    cit_rows = []
    seen_cits: set[tuple[str, str, str]] = set()
    accepted = rejected = 0

    try:
        for i in range(0, len(items), args.batch_size):
            batch = items[i : i + args.batch_size]
            user = "BEGIN_REFS\n" + json.dumps(batch, ensure_ascii=False) + "\nEND_REFS"
            reply = json.loads(I.chat(system, user))
            for entry in reply.get("results") or []:
                key = entry.get("key")
                if key not in meta_by_key:
                    continue
                members, allowed_ids = meta_by_key[key]
                rid = entry.get("resolved_id")
                conf = float(entry.get("confidence") or 0.85)
                reason = entry.get("reason") or ""
                if rid and rid in allowed_ids and conf >= args.min_confidence:
                    applied = 0
                    for citing_id, ref_index, relation, extractor in members:
                        if rid == citing_id:
                            continue
                        applied += 1
                        matched_updates.append({
                            "resolved_id": rid, "match_method": "llm",
                            "confidence": round(min(1.0, max(0.0, conf)), 3),
                            "citing_id": citing_id, "ref_index": ref_index,
                        })
                        ck = (citing_id, rid, relation)
                        if ck not in seen_cits:
                            seen_cits.add(ck)
                            cinfo = resolver.by_id.get(citing_id) or {}
                            pub = cinfo.get("published")
                            cit_rows.append({
                                "citing_key": citing_id,
                                "citing_id": citing_id,
                                "citing_source": cinfo.get("source") or citing_id.split("/", 1)[0],
                                "cited_id": rid,
                                "relation": relation,
                                "same_group": resolver.same_group(citing_id, rid),
                                "extractor": f"{extractor}+llm",
                                "confidence": round(min(1.0, max(0.0, conf)), 3),
                                "context": "",
                                "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                            })
                    accepted += applied
                    if applied:
                        print(f"  + [{conf:.2f}] x{applied:<2d} -> {rid}  ({reason})")
                else:
                    for citing_id, ref_index, _, _ in members:
                        rejected += 1
                        rejected_updates.append({"match_method": "llm_none", "citing_id": citing_id, "ref_index": ref_index})
                    if args.verbose:
                        print(f"  - [skip] x{len(members):<2d} {key}  ({reason})")
    finally:
        if I.GENERATION_BUDGET.calls:
            print(
                f"DeepSeek budget: ${I.GENERATION_BUDGET.used} of ${I.GENERATION_BUDGET.limit} "
                f"across {len(I.GENERATION_BUDGET.calls)} calls",
                file=sys.stderr,
            )

    print(f"LLM resolution summary: {accepted} matched, {rejected} rejected.")
    if args.dry_run or (not matched_updates and not rejected_updates):
        return 0

    with store.conn().cursor() as cur:
        if matched_updates:
            cur.execute(
                """
                UPDATE open_index.record_references r
                SET resolved_id = x.resolved_id, match_method = x.match_method, confidence = x.confidence
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_id text, ref_index integer, resolved_id text, match_method text, confidence real
                )
                WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index
                """,
                [Jsonb(matched_updates)],
            )
        if rejected_updates:
            cur.execute(
                """
                UPDATE open_index.record_references r
                SET match_method = x.match_method
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_id text, ref_index integer, match_method text
                )
                WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index AND r.resolved_id IS NULL
                """,
                [Jsonb(rejected_updates)],
            )
        if cit_rows:
            CC.upsert_citations(cit_rows, mode="ignore", cursor=cur)
    print(f"Stored {len(matched_updates)} LLM-resolved references and {len(cit_rows)} citation edges.")
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    c = store.conn()
    ref_tot, ref_res = c.execute("SELECT count(*), count(resolved_id) FROM open_index.record_references").fetchone()
    cit_tot, cit_indep = c.execute("SELECT count(*), count(*) FILTER (WHERE NOT same_group) FROM open_index.citations").fetchone()
    cited_recs = c.execute("SELECT count(*) FROM open_index.records WHERE citations_count > 0").fetchone()[0]
    print(f"record_references: {ref_tot:,} total, {ref_res:,} resolved ({(100*ref_res/ref_tot) if ref_tot else 0:.1f}%)")
    print(f"citations:         {cit_tot:,} total edges, {cit_indep:,} independent edges across {cited_recs:,} cited records")

    print("\nBy citing source:")
    for src, n_rec, n_ref, n_res in c.execute(
        """
        SELECT split_part(citing_id, '/', 1) AS src, count(distinct citing_id), count(*), count(resolved_id)
        FROM open_index.record_references GROUP BY 1 ORDER BY 2 DESC
        """
    ).fetchall():
        print(f"  {src:18s} {n_rec:5d} records  {n_ref:6d} refs  {n_res:5d} resolved")

    print("\nBy match method:")
    for m, n in c.execute("SELECT coalesce(match_method, '(unresolved)'), count(*) FROM open_index.record_references GROUP BY 1 ORDER BY 2 DESC").fetchall():
        print(f"  {m:16s} {n:6d}")

    print("\nTop 15 cited non-arXiv records (independent citations_count):")
    for rid, cit, tot, title in c.execute(
        """
        SELECT id, citations_count, total_citations_count, title
        FROM open_index.records
        WHERE citations_count > 0 AND source NOT IN ('arxiv', 'doi')
        ORDER BY citations_count DESC, total_citations_count DESC, published DESC NULLS LAST
        LIMIT 15
        """
    ).fetchall():
        print(f"  [{cit:3d} indep / {tot:3d} tot] {rid} — {title[:75]}")

    print("\nTop 10 cited arXiv records (cited by core AI/formal works):")
    for rid, cit, title in c.execute(
        """
        SELECT id, citations_count, title
        FROM open_index.records
        WHERE citations_count > 0 AND source = 'arxiv'
        ORDER BY citations_count DESC, published DESC NULLS LAST
        LIMIT 10
        """
    ).fetchall():
        print(f"  [{cit:3d}] {rid} — {title[:80]}")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract", help="extract references from core records and resolve into citations")
    ex.add_argument("--sources", default=",".join(DEFAULT_SOURCES))
    ex.add_argument("--fraction", type=float, help="fraction of each source to extract (e.g. 0.2 for 20%%)")
    ex.add_argument("--limit", type=int, help="max records per source to extract")
    ex.add_argument("--workers", type=int, default=12)
    ex.add_argument("--force", action="store_true")
    ex.add_argument("--dry-run", action="store_true")

    rs = sub.add_parser("resolve", help="re-run resolution on unresolved record_references")
    rs.add_argument("--dry-run", action="store_true")

    iu = sub.add_parser("inspect-unresolved", help="inspect unresolved references and DeepSeek candidates")
    iu.add_argument("--limit", type=int, default=25)
    iu.add_argument("--out", help="optional JSON output path")

    rl = sub.add_parser("resolve-llm", help="resolve pre-filtered ambiguous references with DeepSeek Flash")
    rl.add_argument("--limit", type=int, default=50)
    rl.add_argument("--batch-size", type=int, default=25)
    rl.add_argument("--min-confidence", type=float, default=0.80)
    rl.add_argument("--allow-paid-deepseek", action="store_true")
    rl.add_argument("--max-cost-usd", type=float)
    rl.add_argument("--dry-run", action="store_true")
    rl.add_argument("--verbose", action="store_true")

    oa = sub.add_parser("sync-openalex", help="sync external scholarly citations from OpenAlex for human-indexable papers")
    oa.add_argument("--sources", default="arxiv,doi,zenodo,github,app")
    oa.add_argument("--limit", type=int, default=500)
    oa.add_argument("--ingest-citing", action="store_true", help="also pull citing papers from OpenAlex into open_index.citations")
    oa.add_argument("--max-citing-per-work", type=int, default=25)
    oa.add_argument("--dry-run", action="store_true")

    vp = sub.add_parser("verify-proposals", help="verify pending community citation proposals against upstream evidence")
    vp.add_argument("--limit", type=int, default=50)
    vp.add_argument("--dry-run", action="store_true")

    sr = sub.add_parser("sync-reproductions", help="harvest missions and structured reproductions (mission.yaml, gaussianx, CertifiedGaps)")
    sr.add_argument("--sources", default="github,app,lean")
    sr.add_argument("--ids", help="comma-separated record IDs to sync specifically (e.g. github/LionSR__gaussianx,app/APP-261217-0000)")
    sr.add_argument("--limit", type=int, default=200)
    sr.add_argument("--index-targets", action="store_true", help="also promote unindexed arXiv target papers referenced by reproductions")
    sr.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("sync-prove2me", help="sync public Prove2Me Lean 4 formal-verification missions into open_index.reproductions")
    sp.add_argument("--mode", choices=("auto", "public", "api"), default="auto", help="sync source: public web catalog, authenticated API, or both (default: auto)")
    sp.add_argument("--types", default="ResearchPaper,OpenProblem", help="comma-separated public Prove2Me mission types to scan")
    sp.add_argument("--workers", type=int, default=6, help="concurrent HTTP workers for public catalog sync")
    sp.add_argument("--limit-pages", type=int, default=0, help="max catalog pages per mission type (0 = all)")
    sp.add_argument("--refresh", action="store_true", help="bypass local Prove2Me HTML cache")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--with-history", action="store_true", help="also fetch milestone edit histories for statement-mismatch notes")
    sp.add_argument("--index-targets", action="store_true", help="also promote verified unindexed arXiv target papers referenced by Prove2Me missions")
    sp.add_argument("--backfill-limit", type=int, default=0, help="max unmatched Prove2Me ResearchPaper missions to scan for arXiv backfilling (0 = all)")
    sp.add_argument("--dry-run", action="store_true")

    bf = sub.add_parser("backfill-formalized-arxiv", help="promote unindexed arXiv papers named in formalizes[] (Palomar, Lean repos, Formal Conjectures) and cross-link both directions")
    bf.add_argument("--limit", type=int, default=500)
    bf.add_argument("--dry-run", action="store_true")

    ic = sub.add_parser("index-citing-arxiv", help="auto-index human arXiv papers (any category) that cite indexed AI/formal/code works")
    ic.add_argument("--sources", default=",".join(AI_CITED_SOURCES))
    ic.add_argument("--limit", type=int, default=100)
    ic.add_argument("--dry-run", action="store_true")

    ia = sub.add_parser("index-cited-ai", help="auto-index unindexed AI/formal/software works cited by normal or indexed papers")
    ia.add_argument("--min-citations", type=int, default=1)
    ia.add_argument("--limit", type=int, default=100)
    ia.add_argument("--dry-run", action="store_true")

    iar = sub.add_parser("index-cited-arxiv", help="auto-index unindexed arXiv papers heavily cited by indexed works")
    iar.add_argument("--min-citations", type=int, default=5)
    iar.add_argument("--limit", type=int, default=500)
    iar.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="summarize citation graph and top cited records")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    if args.cmd == "extract":
        return cmd_extract(args)
    if args.cmd == "resolve":
        return cmd_resolve(args)
    if args.cmd == "inspect-unresolved":
        return cmd_inspect_unresolved(args)
    if args.cmd == "resolve-llm":
        return cmd_resolve_llm(args)
    if args.cmd == "sync-openalex":
        return cmd_sync_openalex(args)
    if args.cmd == "verify-proposals":
        return cmd_verify_proposals(args)
    if args.cmd == "sync-reproductions":
        return cmd_sync_reproductions(args)
    if args.cmd == "sync-prove2me":
        import prove2me as P
        return P.cmd_sync_prove2me(args)
    if args.cmd == "backfill-formalized-arxiv":
        return cmd_backfill_formalized_arxiv(args)
    if args.cmd == "index-citing-arxiv":
        return cmd_index_citing_arxiv(args)
    if args.cmd == "index-cited-ai":
        return cmd_index_cited_ai(args)
    if args.cmd == "index-cited-arxiv":
        return cmd_index_cited_arxiv(args)
    if args.cmd == "index-cited-ai":
        return cmd_index_cited_ai(args)
    return cmd_stats(args)


if __name__ == "__main__":
    sys.exit(main())
