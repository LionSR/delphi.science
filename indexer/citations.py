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
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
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

import external_citations as EXT
import software_citations as SW
import sources as S
import store

# Re-export delegated helpers for callers and unit tests.
from external_citations import (
    AI_CITED_SOURCES,
    citing_arxiv_id_from_key,
    cmd_index_cited_ai,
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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".cache" / "citations"

DEFAULT_SOURCES = ("hexagon", "palomar", "openai-math", "app", "cogentic", "yang-mills-group", "anthropic-science", "zenodo", "github", "lean")
PROBLEM_LIST_SOURCES = frozenset({"open-problem-garden", "unsolvedmath", "formal-conjectures", "qiqc", "iqoqi-oqp"})
VALID_RELATIONS = ("cites", "formalizes", "adapts", "extends", "uses", "reproduces", "background")
GENERIC_AUTHORS = {"openai", "google", "anthropic", "deepmind", "google deepmind", "unknown", "anonymous", "et al", "et al."}
TWO_LETTER_NON_SURNAMES = frozenset({"jr", "sr", "ii", "iv", "vi", "et", "al", "dr", "mr", "ms", "of", "on", "in", "at", "by", "to", "an", "as", "or", "is", "it", "st"})
COMMUNITY_GH_ORGS = frozenset({"leanprover-community", "leanprover", "google-deepmind", "google-research", "facebookresearch", "huggingface", "pytorch", "jax-ml"})

ARXIV_RE = re.compile(
    r"\b(?:arXiv:\s*|arxiv\.org/(?:abs|pdf|html)/)((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?)\b",
    re.I,
)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s,;}\])>\"']+)", re.I)
URL_RE = re.compile(r"https?://[^\s<>\"'}\])]+")
HEX_RE = re.compile(r"\b(?:hexagon[:\s]+|hexagonmath\.org/(?:abs/|pdf/|src/)?)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
PALOMAR_RE = re.compile(r"\b(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})\b")
APP_RE = re.compile(r"\b(APP-\d{6}-\d{4})\b")
FC_LEAN_RE = re.compile(r"FormalConjectures/([A-Za-z0-9_./-]+?)\.lean")
GH_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/|$)", re.I)
GH_SUBPATH_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(?:tree|blob)/[^/\s]+/([A-Za-z0-9_.-]+)", re.I)
OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
BARE_YYMM_RE = re.compile(r"\b(26(?:10|11|12)\.\d{5})(?:v\d+)?\b")
OAI_FAMILY_RE = re.compile(r"(?:lean/docs/(\d{3})\.md|\b(?:family|project)\s+(\d{3})\b)", re.I)
YEAR_RE = re.compile(r"\b(19\d{2}|20[0-2]\d)\b")
RESOLVE_PROMPT = HERE / "prompts" / "resolve_citations.md"
STOP = set(
    "a an and are as at be by for from in into is it of on or our the this to via we with without new "
    "proof proofs paper note result results theorem conjecture problem problems open some two one via over".split()
)


def github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


GH_TOKEN: str | None = None
_HOST_LOCKS_GUARD = threading.Lock()
_HOST_SEMS: dict[str, threading.Semaphore] = {}
HOST_CONCURRENCY = {"hexagonmath.org": 4, "data.palomar-registry.org": 6, "api.github.com": 6, "api.openalex.org": 5}


def _host_sem(url: str) -> threading.Semaphore:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    with _HOST_LOCKS_GUARD:
        sem = _HOST_SEMS.get(host)
        if sem is None:
            sem = threading.Semaphore(HOST_CONCURRENCY.get(host, 8))
            _HOST_SEMS[host] = sem
        return sem


def cached_bytes(url: str, bucket: str, timeout: int = 15, retries: int = 4) -> bytes | None:
    """Fetches a URL with persistent disk caching under .cache/citations/<bucket>/, per-host concurrency cap, and retry."""
    key = hashlib.sha256(url.encode()).hexdigest()[:24]
    path = CACHE / bucket / key
    if path.exists():
        raw = path.read_bytes()
        return None if raw == b"__404__" else raw
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "delphi-citations/1.0"}
    if GH_TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {GH_TOKEN}"
    sem = _host_sem(url)
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with sem:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read()
            path.write_bytes(raw)
            return raw
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                path.write_bytes(b"__404__")
                return None
            if err.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                retry_after = err.headers.get("Retry-After") if err.headers else None
                delay = float(retry_after) if retry_after and retry_after.isdigit() else min(12.0, 1.0 * (2 ** attempt))
                time.sleep(delay)
                continue
            return None
        except (OSError, urllib.error.URLError, TimeoutError):
            if attempt + 1 < retries:
                time.sleep(min(8.0, 0.75 * (2 ** attempt)))
                continue
            return None
    return None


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


def strip_ver(s: str) -> str:
    return re.sub(r"v\d+$", "", s.strip())


def norm_title(text: str | None) -> str:
    t = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", text or "")
    t = re.sub(r"[^a-z0-9]+", " ", S.clean(t).lower())
    return re.sub(r"\s+", " ", t).strip()


def title_words(text: str | None) -> list[str]:
    found = re.findall(r"[a-z][a-z0-9-]+", norm_title(text))
    return [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in found if w not in STOP and len(w) > 2]


def clean_url(u: str | None) -> str | None:
    if not u:
        return None
    u = re.sub(r"\\(?:par|textbf|emph|textit|url)\b.*$", "", u.strip())
    u = u.rstrip(".,;:)>]}")
    return u if u.startswith(("http://", "https://")) else None


def canonical_target(
    *,
    arxiv_id: str | None = None,
    hex_id: str | None = None,
    doi: str | None = None,
    url: str | None = None,
    raw_text: str = "",
) -> tuple[str | None, str | None, str | None]:
    """Extracts deterministic (target_id, target_url, doi) from structured fields and raw text."""
    norm_doi = (doi or "").strip().rstrip(".,;)") or None
    if norm_doi and norm_doi.lower().startswith("https://doi.org/"):
        norm_doi = norm_doi.split("doi.org/", 1)[1]
    if hex_id:
        hid = strip_ver(hex_id)
        return f"hexagon/{hid}", f"https://hexagonmath.org/abs/{hid}", norm_doi
    if arxiv_id:
        aid = strip_ver(re.sub(r"^arXiv:\s*", "", arxiv_id, flags=re.I))
        return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
    if m := FC_LEAN_RE.search(f"{url or ''} {raw_text}"):
        fc_key = m[1].replace("/", "__")
        return f"formal-conjectures/{fc_key}", f"https://github.com/google-deepmind/formal-conjectures/blob/main/FormalConjectures/{m[1]}.lean", norm_doi
    if m := PALOMAR_RE.search(raw_text):
        return f"palomar/{m[1]}", f"https://data.palomar-registry.org/entries/{m[1]}", norm_doi
    if m := APP_RE.search(raw_text):
        return f"app/{m[1]}", f"https://agenticpapers.app/papers/{m[1]}/", norm_doi

    urls = [u for u in (clean_url(url),) if u] or [u for u in (clean_url(x) for x in URL_RE.findall(raw_text)) if u]
    for u in urls:
        try:
            src, key = S.detect(u)
            if src.name != "web":
                return f"{src.name}/{key}", u, norm_doi
        except ValueError:
            pass

    if m := HEX_RE.search(raw_text):
        hid = strip_ver(m[1])
        return f"hexagon/{hid}", f"https://hexagonmath.org/abs/{hid}", norm_doi
    if m := ARXIV_RE.search(raw_text):
        aid = strip_ver(m[1])
        return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
    if norm_doi:
        if norm_doi.lower().startswith("10.48550/arxiv."):
            aid = strip_ver(norm_doi.lower().split("arxiv.", 1)[1])
            return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
        return f"doi/{norm_doi.replace('/', '__')}", f"https://doi.org/{norm_doi}", norm_doi
    if m := DOI_RE.search(raw_text):
        d = m[1].rstrip(".,;)")
        if d.lower().startswith("10.48550/arxiv."):
            aid = strip_ver(d.lower().split("arxiv.", 1)[1])
            return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", d
        return f"doi/{d.replace('/', '__')}", f"https://doi.org/{d}", d

    return None, (urls[0] if urls else None), norm_doi


# ---- Parsers ----


def parse_bibtex(bib_text: str) -> list[dict[str, Any]]:
    entries = []
    starts = [m.start() for m in re.finditer(r"(?m)^\s*@\w+\s*\{", bib_text)]
    for i, st in enumerate(starts):
        chunk = bib_text[st : starts[i + 1] if i + 1 < len(starts) else len(bib_text)].strip()
        if chunk.lower().startswith(("@comment", "@preamble", "@string")):
            continue
        hdr = re.match(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", chunk)
        if not hdr:
            continue
        fields: dict[str, Any] = {"entry_type": hdr[1].lower(), "citation_key": hdr[2]}
        for fm in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))", chunk, re.S):
            k = fm[1].lower()
            v = re.sub(r"\s+", " ", (fm[2] if fm[2] is not None else fm[3] if fm[3] is not None else fm[4])).strip()
            fields[k] = v
        entries.append({"raw_text": chunk[:1200], "parsed": fields})
    return entries


def parse_tex_bibitems(tex_text: str) -> list[dict[str, Any]]:
    idx = tex_text.find("\\begin{thebibliography}")
    if idx == -1:
        return []
    end = tex_text.find("\\end{thebibliography}", idx)
    body = tex_text[idx : end if end != -1 else len(tex_text)]
    parts = re.split(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", body)
    out = []
    for i in range(1, len(parts), 2):
        key = parts[i].strip()
        txt = re.sub(r"\s+", " ", parts[i + 1]).strip()
        if txt:
            out.append({"raw_text": txt[:1200], "parsed": {"citation_key": key}})
    return out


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
    """Combines software_citations (Lake/pyproject/CITATION.cff/reproduction/fork gating) with repo_citations (formalization.yaml/NOTICE/blueprint)."""
    import repo_citations

    primary = SW.extract_github_repo_refs(rec)
    extras = repo_citations.extract_repo_references(rec)
    if not extras:
        return primary
    out = list(primary)
    seen = {(r.get("target_id"), r.get("relation")) for r in primary if r.get("target_id")}
    # Inherit fork eligibility from software_citations if this repo is an unmodified mirror fork.
    fork_ineligible = bool(primary) and all(not bool(r.get("eligible", True)) for r in primary)
    for r in extras:
        key = (r.get("target_id"), r.get("relation"))
        if r.get("target_id") and key in seen:
            continue
        item = dict(r)
        if fork_ineligible:
            item["eligible"] = False
        item["ref_index"] = len(out)
        out.append(item)
        if r.get("target_id"):
            seen.add(key)
    return out


EXTRACTORS = {
    "hexagon": extract_hexagon,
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


def surnames(authors_str: str) -> set[str]:
    out = set()
    for part in (authors_str or "").split(";"):
        name = part.strip()
        if not name or name.lower() in GENERIC_AUTHORS:
            continue
        last = name.split(",", 1)[0].strip() if "," in name else name.split()[-1]
        last = re.sub(r"[^a-zA-Z-]", "", last).lower()
        if len(last) >= 2 and last not in GENERIC_AUTHORS and last not in TWO_LETTER_NON_SURNAMES:
            out.add(last)
    return out


def full_names(authors_str: str) -> set[str]:
    """Normalized full author names ('first last'), so 2-letter surnames like 'Sirui Lu' or 'Xi He' match accurately."""
    out = set()
    for part in (authors_str or "").split(";"):
        name = part.strip()
        if not name or name.lower() in GENERIC_AUTHORS:
            continue
        if "," in name:
            last, first = [x.strip() for x in name.split(",", 1)]
            name = f"{first} {last}".strip()
        norm = re.sub(r"[^a-z]+", " ", name.lower()).strip()
        if len(norm.split()) >= 2 and norm not in GENERIC_AUTHORS:
            out.add(norm)
    return out


def github_repo(url: str | None) -> str | None:
    if not url:
        return None
    m = GH_REPO_RE.search(url)
    return m[1].lower() if m else None


class Resolver:
    """Resolves extracted references against all live open_index.records."""

    def __init__(self, rows: list[tuple[Any, ...]], people_surnames: dict[str, set[str]] | None = None):
        self.by_id: dict[str, dict[str, Any]] = {}
        self.by_url: dict[str, str] = {}
        self.by_gh_subpath: dict[tuple[str, str, str], str] = {}
        self.by_doi: dict[str, str] = {}
        self.by_package: dict[str, str] = {}
        self.by_norm_title: dict[str, list[str]] = defaultdict(list)
        self.oai_by_family: dict[str, list[str]] = defaultdict(list)
        self.people_surnames: dict[str, set[str]] = {k.lower(): set(v) for k, v in (people_surnames or {}).items()}
        # Non-arXiv IDF title index (for repo-root citations like github.com/openai/math + title)
        non_arxiv: list[tuple[str, str, set[str]]] = []

        url_counts: Counter[str] = Counter()
        repo_counts: Counter[str] = Counter()
        gh_repo_members: dict[str, list[tuple[str, str, Any]]] = defaultdict(list)
        pkg_candidates: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            rid, source, url = row[0], row[1], row[2]
            published, repo = row[6], row[8]
            if url:
                url_counts[S.identity(url)] += 1
            if repo:
                repo_counts[S.identity(repo)] += 1
            # Count distinct records pointing anywhere inside the same GitHub owner/repo.
            seen_gh = {g for g in (github_repo(url), github_repo(repo)) if g}
            for g in seen_gh:
                gh_repo_members[g].append((rid, source, published))
            if source == "github" and (gh := github_repo(url) or github_repo(repo)):
                rname = gh.split("/", 1)[1].lower().replace("_", "-")
                if len(rname) >= 4 and rname not in GENERIC_REPO_NAMES:
                    pkg_candidates[rname].append(rid)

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
            # Only index a canonical URL / repo when it uniquely identifies one record (or a single-project in-place APP family).
            if url and url_counts[S.identity(url)] == 1 and repo_counts[S.identity(url)] <= 1:
                self.by_url[S.identity(url)] = rid
            if repo and repo_counts[S.identity(repo)] == 1 and url_counts[S.identity(repo)] <= 1:
                self.by_url.setdefault(S.identity(repo), rid)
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
                source in ("openai-math", "hexagon", "palomar", "cogentic", "app", "yang-mills-group", "anthropic-science", "lean", "github", "web")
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

        df = Counter(w for _, _, ws in non_arxiv for w in ws)
        n_docs = len(non_arxiv) + 1
        self.idf = {w: math.log(n_docs / (1 + c)) + 1.0 for w, c in df.items()}
        self.non_arxiv_index = [(rid, src, ws, sum(self.idf[w] for w in ws)) for rid, src, ws in non_arxiv]
        self.word_postings: dict[str, list[int]] = defaultdict(list)
        for i, (_, _, ws, _) in enumerate(self.non_arxiv_index):
            for w in ws:
                self.word_postings[w].append(i)

    def resolve_one(self, ref: dict[str, Any]) -> tuple[str | None, str | None, float]:
        citing = ref["citing_id"]
        tid = ref.get("target_id")
        turl = ref.get("target_url")
        parsed = ref.get("parsed") or {}
        raw = ref.get("raw_text") or ""

        # 1. Exact record ID match (or re-detected ID from raw_text for improved patterns like "Hexagon 2612.02490v1")
        if tid and tid != citing and tid in self.by_id:
            return tid, "id", 1.0
        if raw:
            redetected, _, redetected_doi = canonical_target(raw_text=raw)
            if redetected and redetected != citing and redetected in self.by_id:
                return redetected, "id", 1.0
            if redetected_doi and (hit := self.by_doi.get(redetected_doi.lower())) and hit != citing:
                return hit, "doi", 1.0

        # 2. Canonical URL & branch/commit-agnostic GitHub subpath match (e.g. anthropics/formal-math/blob/<sha>/lattices)
        if turl:
            hit = self.by_url.get(S.identity(turl))
            if hit and hit != citing:
                return hit, "url", 1.0
            # Case-insensitive GitHub repo-root lookup (handles LionSR/CertifiedGaps vs lionsr/certifiedgaps and in-place APP releases).
            if not GH_SUBPATH_RE.search(turl) and (gh := github_repo(turl)):
                hit = self.by_gh_repo.get(gh)
                if hit and hit != citing:
                    return hit, "url", 1.0
        for text_chunk in (turl or "", raw):
            if text_chunk and (sm := GH_SUBPATH_RE.search(text_chunk)):
                hit = self.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower()))
                if hit and hit != citing:
                    return hit, "url", 1.0

        # 3. DOI match (catches arXiv / Hexagon / Zenodo records indexed with a DOI field)
        doi = (parsed.get("doi") or "").lower().strip()
        if doi and (hit := self.by_doi.get(doi)) and hit != citing:
            return hit, "doi", 1.0

        # 3b. Unique indexed scientific software package name (from pyproject.toml dependencies)
        pkg_name = (parsed.get("package_name") or "").strip().lower().replace("_", "-")
        if pkg_name and (hit := self.by_package.get(pkg_name)) and hit != citing:
            return hit, "package", 0.92

        # 4. Exact normalized title match (for structured titles; never auto-match an old paper to a Palomar formalization)
        raw_years = [int(y) for y in YEAR_RE.findall(raw)]
        latest_raw_year = max(raw_years) if raw_years else None
        cand_title = parsed.get("title") or ""
        if cand_title:
            nt = norm_title(cand_title)
            hits = [
                h for h in self.by_norm_title.get(nt, [])
                if h != citing and self._year_compatible(latest_raw_year, h)
                and not (self.by_id[h]["source"] in ("palomar", "lean") and "palomar" not in raw.lower() and "lean" not in raw.lower())
            ]
            if len(hits) == 1:
                return hits[0], "title_exact", 0.95

        # 5. Repo-root / AI-source high-confidence match (OpenAI Math slug/family/title, Hexagon, Palomar, Cogentic)
        raw_low = raw.lower()
        if tid == "github/openai__math" or "openai" in raw_low:
            # Direct hyphenated slug match (e.g. "OpenAI, The-Mumford-Tate-conjecture-for-abelian-varieties")
            for tok in re.findall(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b", raw):
                cand_id = f"openai-math/{tok}"
                if cand_id in self.by_id and cand_id != citing:
                    return cand_id, "slug", 0.98
            # OpenAI Math family/project number (e.g. lean/docs/385.md or "family 385")
            if fm := OAI_FAMILY_RE.search(raw):
                fam = fm[1] or fm[2]
                fam_hits = [h for h in self.oai_by_family.get(fam, []) if h != citing]
                if len(fam_hits) == 1:
                    return fam_hits[0], "family", 0.95
                if len(fam_hits) > 1:
                    # Multi-paper family: require strong IDF title coverage + clear margin so we never pick an arbitrary sibling.
                    have = set(title_words(f"{cand_title} {raw}"))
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

        return None, None, 1.0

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


def load_resolver() -> Resolver:
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, url, title, authors, family, published,
               coalesce(record->>'doi', ''), coalesce(record->>'repo', ''),
               coalesce(left(abstract, 240), ''), coalesce(record->>'repo_owner', '')
        FROM open_index.records
        """
    ).fetchall()
    people_surnames: dict[str, set[str]] = {}
    try:
        for login, name in c.execute("SELECT login, name FROM open_index.people WHERE coalesce(name, '') <> ''").fetchall():
            if ss := surnames(name):
                people_surnames[login.lower()] = ss
    except Exception:
        pass
    return Resolver(rows, people_surnames=people_surnames)


def upsert_batch(refs: list[dict[str, Any]], resolver: Resolver, dry_run: bool) -> tuple[int, int]:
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
        resolved_id, match_method, conf = resolver.resolve_one(r)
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
        if resolved_id and resolved_id != r["citing_id"]:
            key = (r["citing_id"], resolved_id, r["relation"])
            if key not in seen_cits:
                seen_cits.add(key)
                cinfo = resolver.by_id.get(r["citing_id"]) or {}
                pub = cinfo.get("published")
                cit_payload.append({
                    "citing_key": r["citing_id"],
                    "citing_id": r["citing_id"],
                    "citing_source": cinfo.get("source") or r["citing_id"].split("/", 1)[0],
                    "cited_id": resolved_id,
                    "relation": r["relation"],
                    "same_group": resolver.same_group(r["citing_id"], resolved_id),
                    "eligible": bool(r.get("eligible", True)),
                    "evidence_url": str(r.get("evidence_url") or (r.get("parsed") or {}).get("evidence_url") or ""),
                    "extractor": r["extractor"],
                    "confidence": conf,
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
                    cur.execute(
                        """
                        INSERT INTO open_index.citations
                          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at)
                        SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at
                        FROM jsonb_to_recordset(%s::jsonb) AS x(
                          citing_key text, citing_id text, citing_source text, cited_id text, relation text,
                          same_group boolean, eligible boolean, evidence_url text, extractor text, confidence real, context text, cited_at date
                        )
                        ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
                          citing_id = excluded.citing_id,
                          same_group = excluded.same_group,
                          eligible = excluded.eligible,
                          evidence_url = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url),
                          confidence = greatest(open_index.citations.confidence, excluded.confidence),
                          cited_at = coalesce(excluded.cited_at, open_index.citations.cited_at)
                        """,
                        [Jsonb(cit_payload)],
                    )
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
                nr, nc = upsert_batch(batch_refs, resolver, args.dry_run)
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
        with c.cursor() as cur:
            cur.execute(
                """
                INSERT INTO open_index.citations
                  (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, confidence, context, cited_at)
                SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, confidence, context, cited_at
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_key text, citing_id text, citing_source text, cited_id text, relation text,
                  same_group boolean, extractor text, confidence real, context text, cited_at date
                )
                ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                """,
                [Jsonb(cit_rows)],
            )
    return len(cit_rows)


def cmd_resolve(args: argparse.Namespace) -> int:
    print("Loading record index...", flush=True)
    resolver = load_resolver()
    internal_n = sync_internal_links(resolver, args.dry_run)
    print(f"Synced {internal_n} curated discussion/formalizes citation edges.", flush=True)
    rows = store.conn().execute(
        """
        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), coalesce(parsed->>'doi', ''),
               target_id, target_url, relation, extractor
        FROM open_index.record_references
        WHERE resolved_id IS NULL
        """
    ).fetchall()
    print(f"Checking {len(rows):,} unresolved references...", flush=True)
    updates = []
    cit_rows = []
    seen: set[tuple[str, str, str]] = set()
    by_method: Counter[str] = Counter()
    for citing_id, ref_index, raw_text, p_title, p_doi, target_id, target_url, relation, extractor in rows:
        parsed = {k: v for k, v in (("title", p_title), ("doi", p_doi)) if v}
        ref = {"citing_id": citing_id, "raw_text": raw_text, "parsed": parsed, "target_id": target_id, "target_url": target_url}
        resolved_id, method, conf = resolver.resolve_one(ref)
        if not resolved_id or resolved_id == citing_id:
            continue
        by_method[method or "unknown"] += 1
        updates.append({"resolved_id": resolved_id, "match_method": method, "confidence": conf, "citing_id": citing_id, "ref_index": ref_index})
        key = (citing_id, resolved_id, relation)
        if key not in seen:
            seen.add(key)
            cinfo = resolver.by_id.get(citing_id) or {}
            pub = cinfo.get("published")
            cit_rows.append({
                "citing_key": citing_id,
                "citing_id": citing_id,
                "citing_source": cinfo.get("source") or citing_id.split("/", 1)[0],
                "cited_id": resolved_id,
                "relation": relation,
                "same_group": resolver.same_group(citing_id, resolved_id),
                "extractor": extractor,
                "confidence": conf,
                "context": "",
                "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
            })
    print(f"Newly resolved: {len(updates):,} refs -> {len(cit_rows):,} citation edges ({dict(by_method)})")
    if args.dry_run or not updates:
        return 0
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
            [Jsonb(updates)],
        )
        if cit_rows:
            cur.execute(
                """
                INSERT INTO open_index.citations
                  (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, confidence, context, cited_at)
                SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, confidence, context, cited_at
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_key text, citing_id text, citing_source text, cited_id text, relation text,
                  same_group boolean, extractor text, confidence real, context text, cited_at date
                )
                ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                """,
                [Jsonb(cit_rows)],
            )
    print("Applied updates to database.")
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
            cur.execute(
                """
                INSERT INTO open_index.citations
                  (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, confidence, context, cited_at)
                SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, confidence, context, cited_at
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_key text, citing_id text, citing_source text, cited_id text, relation text,
                  same_group boolean, extractor text, confidence real, context text, cited_at date
                )
                ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                """,
                [Jsonb(cit_rows)],
            )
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

    sr = sub.add_parser("sync-reproductions", help="harvest reproduction.yaml / mission.yaml manifests into open_index.reproductions")
    sr.add_argument("--limit", type=int, default=200)
    sr.add_argument("--dry-run", action="store_true")

    ic = sub.add_parser("index-citing-arxiv", help="auto-index human arXiv papers (any category) that cite indexed AI/formal/code works")
    ic.add_argument("--sources", default=",".join(AI_CITED_SOURCES))
    ic.add_argument("--limit", type=int, default=100)
    ic.add_argument("--dry-run", action="store_true")

    ia = sub.add_parser("index-cited-ai", help="auto-index unindexed AI/formal/software works cited by normal or indexed papers")
    ia.add_argument("--min-citations", type=int, default=1)
    ia.add_argument("--limit", type=int, default=100)
    ia.add_argument("--dry-run", action="store_true")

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
    if args.cmd == "index-citing-arxiv":
        return cmd_index_citing_arxiv(args)
    if args.cmd == "index-cited-ai":
        return cmd_index_cited_ai(args)
    return cmd_stats(args)


if __name__ == "__main__":
    sys.exit(main())
