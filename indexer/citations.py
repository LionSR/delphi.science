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
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date as dt_date
from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.types.json import Jsonb

import sources as S
import store

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".cache" / "citations"

DEFAULT_SOURCES = ("hexagon", "palomar", "openai-math", "app", "cogentic", "yang-mills-group", "anthropic-science", "zenodo", "github", "lean")
PROBLEM_LIST_SOURCES = frozenset({"open-problem-garden", "unsolvedmath", "formal-conjectures", "qiqc", "iqoqi-oqp"})
VALID_RELATIONS = ("cites", "formalizes", "adapts", "extends", "uses", "reproduces", "background")
GENERIC_AUTHORS = {"openai", "google", "anthropic", "deepmind", "google deepmind", "unknown", "anonymous", "et al", "et al."}
TWO_LETTER_NON_SURNAMES = frozenset({"jr", "sr", "ii", "iv", "vi", "et", "al", "dr", "mr", "ms", "of", "on", "in", "at", "by", "to", "an", "as", "or", "is", "it", "st"})
COMMUNITY_GH_ORGS = frozenset({"leanprover-community", "leanprover", "google-deepmind", "google-research", "facebookresearch", "huggingface", "pytorch", "jax-ml"})
GENERIC_REPO_NAMES = frozenset({"code", "paper", "papers", "data", "docs", "math", "lean", "proof", "proofs", "test", "tests", "scripts", "examples", "benchmarks", "notes", "formalization", "formalizations"})
LEAN_STDLIB_NAMES = frozenset({
    "lean4", "mathlib", "mathlib4", "batteries", "std", "std4", "aesop", "proofwidgets", "proofwidgets4",
    "qq", "quote4", "importgraph", "import-graph", "leansearchclient", "plausible", "cli", "lean4-cli",
    "doc-gen4", "docgen4", "unicodebasic", "md4lean", "bibtexquery", "subverso", "verso", "checkdecls", "lake",
})
LEAN_STDLIB_REPOS = frozenset({
    "leanprover/lean4", "leanprover-community/mathlib4", "leanprover-community/batteries",
    "leanprover-community/aesop", "leanprover-community/proofwidgets4", "leanprover-community/quote4",
    "leanprover-community/import-graph", "leanprover-community/leansearchclient", "leanprover-community/plausible",
    "leanprover/lean4-cli", "leanprover/doc-gen4", "leanprover/verso", "leanprover/subverso",
    "leanprover/std4", "leanprover-community/mathlib", "fgdorais/lean4-unicode-basic",
    "acmepjz/md4lean", "dupuisf/bibtexquery", "patrickmassot/checkdecls",
})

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
            r"(https?://[^\s]+)-[ \t]*\n[ \t]*([A-Za-z0-9_.-]+)",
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


# ---- Lean & software dependency / CITATION.cff / reproduction manifest parsers ----


def _is_lean_stdlib_dep(name: str, url: str) -> bool:
    if name.strip().lower() in LEAN_STDLIB_NAMES:
        return True
    gh = github_repo(url)
    return bool(gh and gh in LEAN_STDLIB_REPOS)


def parse_lakefile_toml(text: str) -> list[dict[str, str]]:
    """Parses direct [[require]] dependencies from a Lean 4 lakefile.toml."""
    try:
        doc = tomllib.loads(text)
    except Exception:
        return []
    reqs = doc.get("require") or []
    if not isinstance(reqs, list):
        return []
    out: list[dict[str, str]] = []
    for r in reqs:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "").strip()
        git_url = str(r.get("git") or "").strip()
        scope = str(r.get("scope") or "").strip()
        rev = str(r.get("rev") or "").strip()
        if not git_url and scope and name:
            git_url = f"https://github.com/{scope}/{name}"
        if not git_url or _is_lean_stdlib_dep(name, git_url):
            continue
        out.append({"name": name or (github_repo(git_url) or git_url), "url": git_url.rstrip("/").removesuffix(".git"), "rev": rev, "source": "lakefile.toml"})
    return out


def parse_lakefile_lean(text: str) -> list[dict[str, str]]:
    """Parses direct `require ... from git "..."` dependencies from a Lean 4 lakefile.lean."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    # require foo from git "https://github.com/org/repo" @ "main"
    for m in re.finditer(
        r"""(?m)^\s*require\s+(?:"([^"]+)"|([A-Za-z0-9_.-]+))\s+from\s+git\s+"([^"]+)"(?:\s*@\s*"([^"]+)")?""",
        text,
    ):
        name = (m[1] or m[2] or "").strip()
        git_url = m[3].strip().rstrip("/").removesuffix(".git")
        rev = (m[4] or "").strip()
        if not git_url or _is_lean_stdlib_dep(name, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": name, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    # Reservoir syntax: require "scope" / "pkg"
    for m in re.finditer(r"""(?m)^\s*require\s+"([A-Za-z0-9_.-]+)"\s*/\s*"([A-Za-z0-9_.-]+)"(?:\s*@\s*(?:git\s+)?"([^"]+)")?""", text):
        scope, pkg, rev = m[1].strip(), m[2].strip(), (m[3] or "").strip()
        git_url = f"https://github.com/{scope}/{pkg}"
        if _is_lean_stdlib_dep(pkg, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": pkg, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    return out


def parse_lake_manifest(text: str, direct_names: set[str] | None = None) -> list[dict[str, str]]:
    """Parses direct (non-inherited) git dependencies from a Lean 4 lake-manifest.json."""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return []
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return []
    out: list[dict[str, str]] = []
    for p in pkgs:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        url = str(p.get("url") or "").strip().rstrip("/").removesuffix(".git")
        rev = str(p.get("rev") or "").strip()
        inherited = p.get("inherited")
        # Keep only direct dependencies (inherited is False, or explicitly named in lakefile.*).
        if inherited is True and (not direct_names or name.lower() not in direct_names):
            continue
        if not url or _is_lean_stdlib_dep(name, url):
            continue
        out.append({"name": name, "url": url, "rev": rev, "source": "lake-manifest.json"})
    return out


def extract_lean_deps_from_repo(
    citing_id: str,
    owner_repo: str,
    ref: str,
    *,
    subpath: str = "",
    blobs: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetches Lake files (lakefile.toml, lakefile.lean, lake-manifest.json) from a repo and emits `uses` references."""
    prefixes = [f"{subpath.strip('/')}/"] if subpath.strip("/") else []
    prefixes.append("")
    blob_set = set(blobs) if blobs is not None else None
    self_repo = owner_repo.lower()

    def fetch_rel(rel_path: str) -> tuple[str | None, str]:
        if blob_set is not None and rel_path not in blob_set:
            return None, ""
        raw_url = f"https://raw.githubusercontent.com/{owner_repo}/{ref}/{urllib.parse.quote(rel_path)}"
        ev_url = f"https://github.com/{owner_repo}/blob/{ref}/{rel_path}"
        return cached_text(raw_url, "github-files"), ev_url

    deps_by_url: dict[str, tuple[dict[str, str], str]] = {}
    for pref in prefixes:
        direct_names: set[str] = set()
        found_any = False
        for fname, fn in (("lakefile.toml", parse_lakefile_toml), ("lakefile.lean", parse_lakefile_lean)):
            txt, ev = fetch_rel(f"{pref}{fname}")
            if txt:
                found_any = True
                for dep in fn(txt):
                    direct_names.add(dep["name"].lower())
                    deps_by_url.setdefault(dep["url"].lower(), (dep, ev))
        m_txt, m_ev = fetch_rel(f"{pref}lake-manifest.json")
        if m_txt:
            found_any = True
            for dep in parse_lake_manifest(m_txt, direct_names=direct_names or None):
                deps_by_url.setdefault(dep["url"].lower(), (dep, m_ev))
        if found_any:
            break

    out: list[dict[str, Any]] = []
    for dep, ev_url in deps_by_url.values():
        gh = github_repo(dep["url"])
        if gh and gh == self_repo:
            continue
        tid, turl, doi = canonical_target(url=dep["url"], raw_text=dep["url"])
        if tid == citing_id:
            continue
        parsed: dict[str, Any] = {"lean_dep": dep["name"], "url": dep["url"], "manifest": dep["source"]}
        if dep.get("rev"):
            parsed["rev"] = dep["rev"]
        if ev_url:
            parsed["evidence_url"] = ev_url
        if doi:
            parsed["doi"] = doi
        out.append({
            "citing_id": citing_id,
            "ref_index": len(out),
            "raw_text": f"Lean dependency {dep['name']}: {dep['url']}"[:1200],
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl or dep["url"],
            "relation": "uses",
            "extractor": "lean_deps",
            "evidence_url": ev_url,
        })
    return out


def parse_citation_cff_refs(text: str, citing_id: str, evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts `preferred-citation` and `references:` entries from a CITATION.cff (CFF 1.2) file."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return []
    if not isinstance(doc, dict):
        return []

    def build_ref(item: dict[str, Any], role: str) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        title = S.clean(str(item.get("title") or ""))
        doi = str(item.get("doi") or "").strip()
        arxiv_id = ""
        url = str(item.get("repository-code") or item.get("url") or "").strip()
        for ident in item.get("identifiers") or []:
            if not isinstance(ident, dict):
                continue
            it = str(ident.get("type") or "").lower()
            val = str(ident.get("value") or "").strip()
            if it == "doi" and val and not doi:
                doi = val
            elif it == "url" and val and not url:
                url = val
            elif "arxiv" in val.lower() and not arxiv_id:
                arxiv_id = val
        if not any((title, doi, url, arxiv_id)):
            return None
        authors = []
        for a in item.get("authors") or []:
            if isinstance(a, dict):
                full = a.get("name") or " ".join(str(a.get(k) or "").strip() for k in ("given-names", "family-names") if a.get(k))
                if full:
                    authors.append(S.clean(str(full)))
        year = str(item.get("year") or "")
        raw_parts = [", ".join(authors[:4]), title, f"({year})" if year else "", doi, url]
        raw = " ".join(p for p in raw_parts if p).strip()[:1200]
        tid, turl, norm_doi = canonical_target(arxiv_id=arxiv_id or None, doi=doi or None, url=url or None, raw_text=raw)
        if tid == citing_id:
            return None
        ref_type = str(item.get("type") or "").lower()
        relation = "uses" if ref_type == "software" and role != "preferred-citation" else "cites"
        parsed: dict[str, Any] = {"cff_role": role}
        if title:
            parsed["title"] = title
        if norm_doi:
            parsed["doi"] = norm_doi
        if url:
            parsed["url"] = url
        if ref_type:
            parsed["type"] = ref_type
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        return {
            "citing_id": citing_id,
            "ref_index": 0,
            "raw_text": raw or url or doi or title,
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": relation,
            "extractor": "citation_cff",
            "evidence_url": evidence_url,
        }

    out: list[dict[str, Any]] = []
    if isinstance(doc.get("preferred-citation"), dict):
        if built := build_ref(doc["preferred-citation"], "preferred-citation"):
            out.append(built)
    for ref in doc.get("references") or []:
        if isinstance(ref, dict):
            if built := build_ref(ref, "reference"):
                out.append(built)
    return out


def parse_pyproject_deps(text: str, citing_id: str, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts git URL dependencies and named packages from pyproject.toml."""
    try:
        doc = tomllib.loads(text)
    except Exception:
        return []
    if not isinstance(doc, dict):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_url(url: str, pkg: str = "") -> None:
        clean_u = url.strip().removeprefix("git+").split("@", 1)[0].split("#", 1)[0].rstrip("/").removesuffix(".git")
        gh = github_repo(clean_u)
        if not gh or gh == self_repo.lower() or gh in seen:
            return
        seen.add(gh)
        tid, turl, _ = canonical_target(url=clean_u, raw_text=clean_u)
        if tid == citing_id:
            return
        out.append({
            "citing_id": citing_id,
            "ref_index": len(out),
            "raw_text": f"pyproject.toml dependency {pkg or gh}: {clean_u}"[:1200],
            "parsed": {"package_name": pkg.lower(), "url": clean_u, "manifest": "pyproject.toml", **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": tid,
            "target_url": turl or clean_u,
            "relation": "uses",
            "extractor": "manifest_dep",
            "evidence_url": evidence_url,
        })

    def add_pkg(spec: str) -> None:
        if "github.com/" in spec:
            if gm := re.search(r"(?:git\+)?(https?://github\.com/[^\s;,\"']+)", spec):
                pkg = re.split(r"[\s@\[<>=!~;]", spec, maxsplit=1)[0].strip()
                add_url(gm[1], pkg)
                return
        name = re.split(r"[\s\[<>=!~;@]", spec.strip(), maxsplit=1)[0].strip().lower().replace("_", "-")
        if not name or len(name) < 4 or name in GENERIC_REPO_NAMES or f"pkg:{name}" in seen:
            return
        seen.add(f"pkg:{name}")
        out.append({
            "citing_id": citing_id,
            "ref_index": len(out),
            "raw_text": f"pyproject.toml dependency: {spec.strip()}"[:400],
            "parsed": {"package_name": name, "manifest": "pyproject.toml", **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": None,
            "target_url": None,
            "relation": "uses",
            "extractor": "manifest_dep",
            "evidence_url": evidence_url,
        })

    proj = doc.get("project") or {}
    if isinstance(proj, dict):
        for s in proj.get("dependencies") or []:
            if isinstance(s, str):
                add_pkg(s)
        opt = proj.get("optional-dependencies") or {}
        if isinstance(opt, dict):
            for vals in opt.values():
                if isinstance(vals, list):
                    for s in vals:
                        if isinstance(s, str):
                            add_pkg(s)
    tool = doc.get("tool") or {}
    if isinstance(tool, dict):
        poetry_deps = ((tool.get("poetry") or {}).get("dependencies") or {})
        if isinstance(poetry_deps, dict):
            for k, v in poetry_deps.items():
                if isinstance(v, dict) and isinstance(v.get("git"), str):
                    add_url(v["git"], str(k))
                elif str(k).lower() != "python":
                    add_pkg(str(k))
        uv_sources = ((tool.get("uv") or {}).get("sources") or {})
        if isinstance(uv_sources, dict):
            for k, v in uv_sources.items():
                if isinstance(v, dict) and isinstance(v.get("git"), str):
                    add_url(v["git"], str(k))
    return out


def parse_git_manifest_urls(manifest_name: str, text: str, citing_id: str, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts explicit GitHub repository URLs from .gitmodules, requirements.txt, Cargo.toml, Project.toml, or package.json."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in GH_REPO_RE.finditer(text):
        gh = m[1].lower()
        if gh == self_repo.lower() or gh in seen:
            continue
        seen.add(gh)
        u = f"https://github.com/{m[1]}"
        tid, turl, _ = canonical_target(url=u, raw_text=u)
        if tid == citing_id:
            continue
        out.append({
            "citing_id": citing_id,
            "ref_index": len(out),
            "raw_text": f"{manifest_name} dependency: {u}"[:400],
            "parsed": {"url": u, "manifest": manifest_name, **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": tid,
            "target_url": turl or u,
            "relation": "uses",
            "extractor": "manifest_dep",
            "evidence_url": evidence_url,
        })
    return out


def parse_reproduction_manifest(text: str, citing_id: str, manifest_url: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parses reproduction.yaml / mission.yaml into (record_references[], structured reproduction rows[])."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return [], []
    if not isinstance(doc, dict):
        return [], []
    library_id = str(doc.get("library") or citing_id).strip()
    entries = doc.get("reproductions") or doc.get("benchmarks") or []
    if not isinstance(entries, list):
        return [], []
    refs: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    valid_outcomes = {"reproduced", "partial", "discrepancy", "failed"}
    for item in entries:
        if not isinstance(item, dict):
            continue
        paper = str(item.get("paper") or item.get("target") or item.get("arxiv") or item.get("doi") or item.get("id") or "").strip()
        if not paper:
            continue
        tid, turl, doi = canonical_target(url=paper if paper.startswith("http") else None, raw_text=paper)
        if not tid and "/" in paper:
            tid = paper
        artifact = clean_url(str(item.get("artifact") or item.get("pr") or item.get("url") or "")) or manifest_url
        coverage = S.clean(str(item.get("coverage") or item.get("figures") or ""))[:240]
        outcome = str(item.get("outcome") or item.get("status") or "partial").strip().lower()
        if outcome not in valid_outcomes:
            outcome = "partial"
        discrepancy = S.clean(str(item.get("discrepancy") or item.get("errata") or item.get("notes") or ""))[:500]
        compute = S.clean(str(item.get("compute") or item.get("hardware") or ""))[:160]
        runtime = S.clean(str(item.get("runtime") or ""))[:80]
        metrics = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
        if tid and tid != citing_id:
            refs.append({
                "citing_id": citing_id,
                "ref_index": len(refs),
                "raw_text": f"Reproduces {paper} ({coverage or outcome}) {artifact}".strip()[:1200],
                "parsed": {
                    "paper": paper, "coverage": coverage, "outcome": outcome,
                    **({"discrepancy": discrepancy} if discrepancy else {}),
                    **({"doi": doi} if doi else {}),
                    **({"evidence_url": artifact} if artifact else {}),
                },
                "target_id": tid,
                "target_url": turl,
                "relation": "reproduces",
                "extractor": "reproduction_manifest",
                "evidence_url": artifact,
            })
            reports.append({
                "target_id": tid,
                "source_record_id": citing_id,
                "library_id": library_id,
                "artifact_url": artifact,
                "coverage": coverage,
                "outcome": outcome,
                "discrepancy": discrepancy,
                "compute": compute,
                "runtime": runtime,
                "metrics": metrics,
                "source_kind": "manifest",
                "verified": bool(item.get("verified", False)),
            })
    return refs, reports


def _dedupe_refs(citing_id: str, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in refs:
        key_target = (r.get("target_id") or r.get("target_url") or (r.get("parsed") or {}).get("package_name") or r.get("raw_text", "")[:120]).lower()
        dedupe_key = (key_target, r.get("relation") or "cites")
        if not key_target or dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        item = dict(r)
        item["citing_id"] = citing_id
        item["ref_index"] = len(out)
        out.append(item)
    return out


def extract_github_like(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts references, Lean/software deps, CITATION.cff, fork lineage, and reproduction manifests from GitHub/Lean/APP/Cogentic/Yang–Mills/Anthropic Science."""
    src = rec["source"]
    if src == "anthropic-science":
        html_text = cached_text(rec["url"], "web")
        if not html_text:
            return []
        urls = list(dict.fromkeys(clean_url(m[1]) for m in re.finditer(r'href=["\'](https?://[^"\']+)["\']', html_text)))
        out = []
        for u in urls:
            if not u:
                continue
            tid, turl, doi = canonical_target(url=u, raw_text=u)
            if tid and tid != rec["id"]:
                out.append({
                    "citing_id": rec["id"],
                    "ref_index": len(out),
                    "raw_text": u,
                    "parsed": {"url": u, **({"doi": doi} if doi else {})},
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "cites",
                    "extractor": "html_href",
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
                    "extractor": "pdf_refs",
                })
            if out:
                return out
        return []

    repo = (rec["record"] or {}).get("repo") or rec["url"] or ""
    m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git|/|$)", repo)
    if not m:
        return []
    owner_repo = m[1]
    subpath = ""
    if src == "lean" and (sm := GH_SUBPATH_RE.search(rec.get("url") or "")):
        subpath = sm[3]
    info = cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta")
    branch = (info or {}).get("default_branch") or "main"
    tree = cached_json(f"https://api.github.com/repos/{owner_repo}/git/trees/{branch}?recursive=1", "github-tree", timeout=20)
    blobs = [x["path"] for x in (tree or {}).get("tree") or [] if x.get("type") == "blob"]
    blob_set = set(blobs)
    collected: list[dict[str, Any]] = []

    def raw_and_blob(rel_path: str) -> tuple[str | None, str]:
        txt = cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(rel_path)}", "github-files")
        return txt, f"https://github.com/{owner_repo}/blob/{branch}/{rel_path}"

    # 1. GitHub fork / template lineage (anti-gaming: unmodified mirror forks keep lineage with eligible=False).
    if isinstance(info, dict):
        parent_obj = info.get("parent") or info.get("template_repository")
        parent_full = (parent_obj or {}).get("full_name") if isinstance(parent_obj, dict) else ""
        if parent_full and parent_full.lower() != owner_repo.lower():
            parent_url = f"https://github.com/{parent_full}"
            tid, turl, _ = canonical_target(url=parent_url, raw_text=parent_url)
            if tid and tid != rec["id"]:
                # A fork with pushed_at <= created_at (or identical to parent) has no original diverged work yet.
                diverged = not bool(info.get("fork")) or (
                    bool(info.get("pushed_at")) and bool(info.get("created_at"))
                    and str(info["pushed_at"]) > str(info["created_at"])
                    and str(info["pushed_at"]) != str((parent_obj or {}).get("pushed_at") or "")
                )
                collected.append({
                    "citing_id": rec["id"],
                    "ref_index": 0,
                    "raw_text": f"Forked from {parent_full}: {parent_url}",
                    "parsed": {"fork_of": parent_full, "diverged": diverged, "url": parent_url},
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "adapts",
                    "extractor": "github_fork",
                    "eligible": diverged,
                    "evidence_url": f"https://github.com/{owner_repo}",
                })

    # 2. CITATION.cff (preferred-citation + references)
    if "CITATION.cff" in blob_set:
        cff_txt, cff_ev = raw_and_blob("CITATION.cff")
        if cff_txt:
            collected.extend(parse_citation_cff_refs(cff_txt, rec["id"], evidence_url=cff_ev))

    # 3. Lean 4 Lake dependencies (lakefile.toml / lakefile.lean / lake-manifest.json)
    if any(p.endswith(("lakefile.toml", "lakefile.lean", "lake-manifest.json")) for p in blobs):
        collected.extend(extract_lean_deps_from_repo(rec["id"], owner_repo, branch, subpath=subpath, blobs=blobs))

    # 4. Software dependency manifests (pyproject.toml, requirements, Cargo.toml, Project.toml, package.json, .gitmodules)
    if "pyproject.toml" in blob_set:
        py_txt, py_ev = raw_and_blob("pyproject.toml")
        if py_txt:
            collected.extend(parse_pyproject_deps(py_txt, rec["id"], self_repo=owner_repo, evidence_url=py_ev))
    for mf in (".gitmodules", "requirements.txt", "Cargo.toml", "Project.toml", "package.json"):
        if mf in blob_set:
            mf_txt, mf_ev = raw_and_blob(mf)
            if mf_txt:
                collected.extend(parse_git_manifest_urls(mf, mf_txt, rec["id"], self_repo=owner_repo, evidence_url=mf_ev))

    # 5. Declarative reproduction / mission manifest (reproduction.yaml / mission.yaml)
    for rmf in ("reproduction.yaml", "mission.yaml"):
        if rmf in blob_set:
            rmf_txt, rmf_ev = raw_and_blob(rmf)
            if rmf_txt:
                r_refs, _ = parse_reproduction_manifest(rmf_txt, rec["id"], manifest_url=rmf_ev)
                collected.extend(r_refs)

    # 6. ALL .bib files (up to 25; benchmark/reproduction directories tag references as 'reproduces')
    bibs = sorted(
        (p for p in blobs if p.endswith(".bib") and (not subpath or p.startswith(f"{subpath}/") or "/" not in p)),
        key=lambda p: (0 if "/" not in p else 1 if any(k in p.lower() for k in ("benchmark", "reproduc")) else 2, len(p)),
    )
    bib_dirs: set[str] = set()
    for bp in bibs[:25]:
        bib_dirs.add(bp.rsplit("/", 1)[0] if "/" in bp else "")
        text, ev = raw_and_blob(bp)
        if not text:
            continue
        rel = "reproduces" if any(k in bp.lower() for k in ("benchmark", "reproduc")) else "cites"
        for item in parse_bibtex(text):
            pf = dict(item["parsed"])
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
            pf["evidence_url"] = ev
            collected.append({
                "citing_id": rec["id"],
                "ref_index": 0,
                "raw_text": item["raw_text"],
                "parsed": pf,
                "target_id": tid,
                "target_url": turl,
                "relation": rel,
                "extractor": "bibtex",
                "evidence_url": ev,
            })

    # 7. .tex \bibitem blocks (for directories without .bib)
    texs = sorted((p for p in blobs if p.endswith(".tex")), key=lambda x: (0 if "ref" in x.lower() else 1, len(x)))
    for tp in texs[:5]:
        tdir = tp.rsplit("/", 1)[0] if "/" in tp else ""
        if tdir in bib_dirs:
            continue
        text, ev = raw_and_blob(tp)
        if text and (found := parse_tex_bibitems(text)):
            for item in found:
                tid, turl, doi = canonical_target(raw_text=item["raw_text"])
                pf = dict(item["parsed"])
                if doi:
                    pf["doi"] = doi
                pf["evidence_url"] = ev
                collected.append({
                    "citing_id": rec["id"],
                    "ref_index": 0,
                    "raw_text": item["raw_text"],
                    "parsed": pf,
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "cites",
                    "extractor": "tex_bibitem",
                    "evidence_url": ev,
                })

    # 8. Root README.md + benchmark/reproduction READMEs (up to 25)
    root_readmes = [p for p in blobs if p.lower() == "readme.md" or (subpath and p.lower() == f"{subpath.lower()}/readme.md")]
    bench_readmes = sorted(
        p for p in blobs
        if p.lower().endswith("readme.md") and p not in root_readmes
        and any(seg in p.lower().split("/") for seg in ("benchmarks", "benchmark", "reproductions", "reproduction"))
    )[:25]
    for rp in [*root_readmes, *bench_readmes]:
        text, ev = raw_and_blob(rp)
        if not text:
            continue
        is_bench = rp in bench_readmes
        urls = list(dict.fromkeys(clean_url(u) for u in URL_RE.findall(text)))
        # Also catch inline arXiv:YYMM.NNNNN mentions in benchmark READMEs.
        inline_arxiv = [f"https://arxiv.org/abs/{strip_ver(am[1])}" for am in ARXIV_RE.finditer(text)] if is_bench else []
        for u in dict.fromkeys([*urls, *inline_arxiv]):
            if not u:
                continue
            if github_repo(u) == owner_repo.lower():
                continue
            tid, turl, doi = canonical_target(url=u, raw_text=u)
            if tid and tid != rec["id"]:
                collected.append({
                    "citing_id": rec["id"],
                    "ref_index": 0,
                    "raw_text": u,
                    "parsed": {"url": u, "evidence_url": ev, **({"doi": doi} if doi else {})},
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "reproduces" if is_bench and tid.startswith(("arxiv/", "doi/", "app/", "hexagon/")) else "cites",
                    "extractor": "benchmark_readme" if is_bench else "readme_url",
                    "evidence_url": ev,
                })
    return _dedupe_refs(rec["id"], collected)


EXTRACTORS = {
    "hexagon": extract_hexagon,
    "palomar": extract_palomar,
    "openai-math": extract_openai_math,
    "app": extract_github_like,
    "cogentic": extract_github_like,
    "yang-mills-group": extract_github_like,
    "anthropic-science": extract_github_like,
    "zenodo": extract_zenodo,
    "github": extract_github_like,
    "lean": extract_github_like,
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


# ---- OpenAlex human-indexable citations (no reinventing scholarly indexing) ----


def openalex_doi_for_record(rid: str, source: str, doi: str = "") -> str | None:
    """Derives the canonical DOI used to look up a human-indexable Delphi record in OpenAlex."""
    d = (doi or "").strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/").removeprefix("doi:")
    if d:
        return d.lower()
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


def parse_openalex_work(work: dict[str, Any], synced_at: str | None = None) -> dict[str, Any] | None:
    """Extracts a compact external_citations summary from an OpenAlex work payload."""
    if not isinstance(work, dict):
        return None
    oa_url = str(work.get("id") or "").strip()
    short_id = oa_url.rsplit("/", 1)[-1] if oa_url else ""
    if not short_id.startswith("W"):
        return None
    count = int(work.get("cited_by_count") or 0)
    return {
        "source": "openalex",
        "id": short_id,
        "count": count,
        "url": f"https://openalex.org/works?filter=cites:{short_id}",
        "synced_at": synced_at or dt_date.today().isoformat(),
    }


def parse_openalex_citing_work(work: dict[str, Any]) -> dict[str, Any] | None:
    """Maps an OpenAlex citing work into a Delphi citation-edge payload."""
    if not isinstance(work, dict):
        return None
    oa_url = str(work.get("id") or "").strip()
    short_id = oa_url.rsplit("/", 1)[-1] if oa_url else ""
    doi = str(work.get("doi") or "").strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/")
    ids = work.get("ids") or {}
    arxiv_id = ""
    if doi.lower().startswith("10.48550/arxiv."):
        arxiv_id = strip_ver(doi.lower().split("arxiv.", 1)[1])
    elif isinstance(ids, dict) and isinstance(ids.get("arxiv"), str):
        if m := ARXIV_RE.search(ids["arxiv"]):
            arxiv_id = strip_ver(m[1])
    if arxiv_id:
        citing_key, citing_source, citing_url = f"arxiv/{arxiv_id}", "arxiv", f"https://arxiv.org/abs/{arxiv_id}"
    elif doi:
        citing_key, citing_source, citing_url = f"doi/{doi.replace('/', '__')}", "doi", f"https://doi.org/{doi}"
    elif short_id:
        citing_key, citing_source, citing_url = f"openalex/{short_id}", "doi", oa_url
    else:
        return None
    authors = [
        S.clean(str((a.get("author") or {}).get("display_name") or ""))
        for a in (work.get("authorships") or [])[:8]
        if isinstance(a, dict)
    ]
    authors = [a for a in authors if a]
    pub_date = str(work.get("publication_date") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub_date):
        yr = work.get("publication_year")
        pub_date = f"{yr}-01-01" if isinstance(yr, int) else ""
    return {
        "citing_key": citing_key,
        "citing_source": citing_source,
        "citing_title": S.clean(str(work.get("display_name") or work.get("title") or ""))[:300],
        "citing_authors": "; ".join(authors),
        "citing_url": citing_url,
        "cited_at": pub_date or None,
    }


def cmd_sync_openalex(args: argparse.Namespace) -> int:
    """Syncs OpenAlex scholarly citation counts (and optionally citing edges) for human-indexable records."""
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    resolver = load_resolver()
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, coalesce(record->>'doi', '')
        FROM open_index.records
        WHERE NOT gone AND source = ANY(%s)
        ORDER BY published DESC NULLS LAST, id
        """,
        [sources],
    ).fetchall()
    doi_to_rids: dict[str, list[str]] = defaultdict(list)
    for rid, src, doi in rows:
        if d := openalex_doi_for_record(rid, src, doi):
            doi_to_rids[d].append(rid)
    all_dois = list(doi_to_rids.keys())
    if args.limit:
        all_dois = all_dois[: args.limit]
    print(f"Querying OpenAlex for {len(all_dois):,} DOI-addressable records ({', '.join(sources)})...", flush=True)
    if not all_dois:
        return 0

    mailto = os.environ.get("OPENALEX_MAILTO", "admin@delphi.science")
    updated = edges_added = 0
    BATCH = 50
    for i in range(0, len(all_dois), BATCH):
        chunk = all_dois[i : i + BATCH]
        filt = "|".join(f"https://doi.org/{d}" for d in chunk)
        qs = urllib.parse.urlencode({
            "filter": f"doi:{filt}",
            "per-page": str(BATCH),
            "select": "id,doi,cited_by_count,ids",
            "mailto": mailto,
        })
        data = cached_json(f"https://api.openalex.org/works?{qs}", "openalex", timeout=20)
        if not isinstance(data, dict):
            continue
        updates: list[tuple[Any, str]] = []
        citing_payload: list[dict[str, Any]] = []
        for work in data.get("results") or []:
            summary = parse_openalex_work(work)
            w_doi = str(work.get("doi") or "").strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/").lower()
            if not summary or w_doi not in doi_to_rids:
                continue
            for rid in doi_to_rids[w_doi]:
                updates.append((Jsonb(summary), rid))
                if args.ingest_citing and summary["count"] > 0:
                    cqs = urllib.parse.urlencode({
                        "filter": f"cites:{summary['id']}",
                        "per-page": str(min(50, args.max_citing_per_work)),
                        "sort": "publication_date:desc",
                        "select": "id,doi,ids,display_name,publication_date,publication_year,authorships",
                        "mailto": mailto,
                    })
                    cdata = cached_json(f"https://api.openalex.org/works?{cqs}", "openalex-cites", timeout=20)
                    for cw in (cdata or {}).get("results") or []:
                        parsed_c = parse_openalex_citing_work(cw)
                        if not parsed_c or parsed_c["citing_key"] == rid:
                            continue
                        cid = parsed_c["citing_key"] if parsed_c["citing_key"] in resolver.by_id else None
                        c_surnames = surnames(parsed_c["citing_authors"])
                        target_surnames = (resolver.by_id.get(rid) or {}).get("surnames") or set()
                        same_grp = resolver.same_group(cid, rid) if cid else bool(c_surnames and target_surnames and (c_surnames & target_surnames))
                        citing_payload.append({
                            **parsed_c,
                            "citing_id": cid,
                            "cited_id": rid,
                            "relation": "cites",
                            "same_group": same_grp,
                            "eligible": True,
                            "evidence_url": summary["url"],
                            "extractor": "openalex",
                            "confidence": 1.0,
                            "context": "",
                        })
        updated += len(updates)
        edges_added += len(citing_payload)
        if not args.dry_run and updates:
            with c.cursor() as cur:
                cur.executemany("UPDATE open_index.records SET external_citations = %s WHERE id = %s", updates)
                if citing_payload:
                    cur.execute(
                        """
                        INSERT INTO open_index.citations
                          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
                           citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at)
                        SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
                               citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at
                        FROM jsonb_to_recordset(%s::jsonb) AS x(
                          citing_key text, citing_id text, citing_source text, cited_id text, relation text,
                          same_group boolean, eligible boolean, evidence_url text,
                          citing_title text, citing_authors text, citing_url text,
                          extractor text, confidence real, context text, cited_at date
                        )
                        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                        """,
                        [Jsonb(citing_payload)],
                    )
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}OpenAlex sync complete: {updated:,} records updated, {edges_added:,} citing edges synced.")
    return 0


# ---- Agent verification of community citation proposals ----


def verify_proposal_evidence(
    proposal: dict[str, Any],
    citing_rec: dict[str, Any],
    cited_rec: dict[str, Any],
    *,
    evidence_text: str | None = None,
    github_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically verifies whether upstream evidence backs a proposed (citing -> cited) edge."""
    today = dt_date.today().isoformat()
    cited_id = cited_rec["id"]
    cited_url = (cited_rec.get("url") or "").strip().lower()
    cited_repo = github_repo(cited_rec.get("repo") or cited_rec.get("url"))
    cited_doi = (cited_rec.get("doi") or "").strip().lower()
    cited_suffix = cited_id.split("/", 1)[1].lower() if "/" in cited_id else cited_id.lower()

    # 1. Fork / template lineage from GitHub API metadata
    if isinstance(github_meta, dict) and cited_repo:
        parent_obj = github_meta.get("parent") or github_meta.get("template_repository")
        parent_full = ((parent_obj or {}).get("full_name") or "").lower() if isinstance(parent_obj, dict) else ""
        if parent_full == cited_repo:
            diverged = not bool(github_meta.get("fork")) or (
                bool(github_meta.get("pushed_at")) and bool(github_meta.get("created_at"))
                and str(github_meta["pushed_at"]) > str(github_meta["created_at"])
                and str(github_meta["pushed_at"]) != str((parent_obj or {}).get("pushed_at") or "")
            )
            return {
                "verified": True, "deterministic": True, "method": "github_fork",
                "eligible": diverged,
                "evidence_snippet": f"GitHub parent repository matches {parent_full} (diverged={diverged}).",
                "checked_at": today,
            }

    # 2. Direct identifier / URL / repo / DOI match in fetched evidence text (CITATION.cff, lakefile, pyproject.toml, .bib, PR, etc.)
    if evidence_text:
        low = evidence_text.lower()
        needles = [
            ("doi", cited_doi),
            ("github_repo", f"github.com/{cited_repo}" if cited_repo else ""),
            ("url", cited_url),
            ("record_id", cited_id.lower()),
            ("arxiv_or_id", cited_suffix if cited_rec.get("source") in ("arxiv", "hexagon", "palomar", "app") and len(cited_suffix) >= 8 else ""),
        ]
        for kind, needle in needles:
            if needle and needle in low:
                pos = low.find(needle)
                snippet = re.sub(r"\s+", " ", evidence_text[max(0, pos - 60) : pos + len(needle) + 120]).strip()[:280]
                return {
                    "verified": True, "deterministic": True, "method": f"evidence_{kind}",
                    "eligible": True, "evidence_snippet": snippet, "checked_at": today,
                }
        # Check Lake / pyproject dependency parsing on evidence text
        if cited_repo:
            for dep in (*parse_lakefile_toml(evidence_text), *parse_lakefile_lean(evidence_text), *parse_lake_manifest(evidence_text)):
                if github_repo(dep["url"]) == cited_repo:
                    return {
                        "verified": True, "deterministic": True, "method": "lean_deps",
                        "eligible": True, "evidence_snippet": f"Direct Lean dependency {dep['name']} -> {dep['url']}", "checked_at": today,
                    }
    return {
        "verified": False, "deterministic": False, "method": "needs_human_review",
        "eligible": True,
        "evidence_snippet": "No deterministic upstream identifier match found automatically; awaiting reviewer confirmation.",
        "checked_at": today,
    }


def cmd_verify_proposals(args: argparse.Namespace) -> int:
    """Runs automated upstream evidence checks on pending open_index.citation_proposals."""
    global GH_TOKEN
    GH_TOKEN = github_token()
    resolver = load_resolver()
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, citing_id, cited_id, relation, evidence_url, note
        FROM open_index.citation_proposals
        WHERE status = 'pending'
        ORDER BY created_at ASC
        LIMIT %s
        """,
        [args.limit],
    ).fetchall()
    print(f"Checking {len(rows)} pending citation proposals...", flush=True)
    promoted = held = 0
    for pid, citing_id, cited_id, relation, ev_url, note in rows:
        citing_info = resolver.by_id.get(citing_id)
        cited_info = resolver.by_id.get(cited_id)
        if not citing_info or not cited_info:
            continue
        ev_text: str | None = None
        if ev_url:
            fetch_u = ev_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
            ev_text = cached_text(fetch_u, "proposal-evidence", timeout=15)
        gh_meta = None
        if citing_gh := citing_info.get("gh_repo"):
            gh_meta = cached_json(f"https://api.github.com/repos/{citing_gh}", "github-meta")
            if not ev_text and isinstance(gh_meta, dict):
                branch = gh_meta.get("default_branch") or "main"
                for probe in ("CITATION.cff", "lakefile.toml", "lakefile.lean", "lake-manifest.json", "pyproject.toml", "reproduction.yaml", "mission.yaml"):
                    if txt := cached_text(f"https://raw.githubusercontent.com/{citing_gh}/{branch}/{probe}", "github-files"):
                        ev_text = (ev_text or "") + "\n" + txt
        cited_rec = {**cited_info, "repo": f"https://github.com/{cited_info['gh_repo']}" if cited_info.get("gh_repo") else "", "doi": next((d for d, r in resolver.by_doi.items() if r == cited_id), "")}
        verdict = verify_proposal_evidence(
            {"id": pid, "citing_id": citing_id, "cited_id": cited_id, "relation": relation, "evidence_url": ev_url, "note": note},
            citing_info, cited_rec, evidence_text=ev_text, github_meta=gh_meta,
        )
        if verdict["verified"] and verdict["deterministic"]:
            promoted += 1
            print(f"  + proposal #{pid}: {citing_id} -[{relation}]-> {cited_id} ({verdict['method']})")
            if not args.dry_run:
                pub = citing_info.get("published")
                with c.cursor() as cur:
                    cur.execute(
                        "UPDATE open_index.citation_proposals SET status = 'verified', verification = %s, reviewed_by = 'delphi-agent', reviewed_at = now() WHERE id = %s",
                        [Jsonb(verdict), pid],
                    )
                    cur.execute(
                        """
                        INSERT INTO open_index.citations
                          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'proposal+agent', 1.0, %s, %s)
                        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                        """,
                        [
                            citing_id, citing_id, citing_info["source"], cited_id, relation,
                            resolver.same_group(citing_id, cited_id), bool(verdict.get("eligible", True)),
                            ev_url or "", (note or verdict.get("evidence_snippet") or "")[:280],
                            pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                        ],
                    )
        else:
            held += 1
            print(f"  ? proposal #{pid}: {citing_id} -> {cited_id} held for human review")
            if not args.dry_run:
                c.execute("UPDATE open_index.citation_proposals SET verification = %s WHERE id = %s", [Jsonb(verdict), pid])
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {promoted} auto-verified, {held} awaiting human review.")
    return 0


# ---- Reproduction / mission manifest sync ----


def cmd_sync_reproductions(args: argparse.Namespace) -> int:
    """Harvests reproduction.yaml / mission.yaml manifests from indexed repos into open_index.reproductions and open_index.citations."""
    global GH_TOKEN
    GH_TOKEN = github_token()
    resolver = load_resolver()
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, url, record
        FROM open_index.records
        WHERE NOT gone AND source IN ('github', 'app')
          AND (coalesce(record->>'reproduction_manifest', '') <> '' OR agent_ready)
        ORDER BY published DESC NULLS LAST, id
        LIMIT %s
        """,
        [args.limit],
    ).fetchall()
    total_reports = total_edges = 0
    for rid, _src, url, rec_json in rows:
        repo = (rec_json or {}).get("repo") or url or ""
        gh = github_repo(repo)
        if not gh:
            continue
        info = cached_json(f"https://api.github.com/repos/{gh}", "github-meta")
        branch = (info or {}).get("default_branch") or "main"
        candidates = [rec_json["reproduction_manifest"]] if (rec_json or {}).get("reproduction_manifest") else ["reproduction.yaml", "mission.yaml"]
        for fname in candidates:
            txt = cached_text(f"https://raw.githubusercontent.com/{gh}/{branch}/{fname}", "github-files")
            if not txt:
                continue
            ev_url = f"https://github.com/{gh}/blob/{branch}/{fname}"
            refs, reports = parse_reproduction_manifest(txt, rid, manifest_url=ev_url)
            valid_reports = [rp for rp in reports if rp["target_id"] in resolver.by_id]
            total_reports += len(valid_reports)
            if not args.dry_run and valid_reports:
                with c.cursor() as cur:
                    for rp in valid_reports:
                        lib_id = rp["library_id"] if rp["library_id"] in resolver.by_id else rid
                        cur.execute(
                            """
                            INSERT INTO open_index.reproductions
                              (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                               compute, runtime, metrics, source_kind, verified)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'manifest', %s)
                            ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url) DO UPDATE SET
                              library_id = excluded.library_id,
                              coverage = excluded.coverage,
                              outcome = excluded.outcome,
                              discrepancy = excluded.discrepancy,
                              compute = excluded.compute,
                              runtime = excluded.runtime,
                              metrics = excluded.metrics,
                              verified = excluded.verified,
                              updated_at = now()
                            """,
                            [
                                rp["target_id"], rid, lib_id, rp["artifact_url"], rp["coverage"], rp["outcome"],
                                rp["discrepancy"], rp["compute"], rp["runtime"], Jsonb(rp["metrics"]), rp["verified"],
                            ],
                        )
            _, nc = upsert_batch(refs, resolver, args.dry_run)
            total_edges += nc
            break
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Synced {total_reports} structured reproduction reports and {total_edges} reproduction citation edges.")
    return 0


# ---- Auto-index human arXiv papers that cite indexed AI / formal / software works ----


AI_CITED_SOURCES = (
    "openai-math", "hexagon", "palomar", "app", "cogentic",
    "yang-mills-group", "anthropic-science", "lean", "github",
)


def citing_arxiv_id_from_key(citing_key: str) -> str | None:
    """Extracts a clean versionless arXiv identifier from a citing_key like `arxiv/2612.12345v2`."""
    if not citing_key or not citing_key.startswith("arxiv/"):
        return None
    aid = strip_ver(citing_key[6:])
    return aid if re.match(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})$", aid) else None


def cmd_index_citing_arxiv(args: argparse.Namespace) -> int:
    """Promotes unindexed human arXiv papers that cite AI/formal/code works into open_index.entries + open_index.records."""
    import index as I  # reuse to_item + save helpers

    target_sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    c = store.conn()
    rows = c.execute(
        """
        SELECT DISTINCT c.citing_key
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE c.citing_source = 'arxiv'
          AND c.citing_id IS NULL
          AND c.eligible
          AND (r.source = ANY(%s) OR r.origin = 'ai-generated')
        ORDER BY c.citing_key DESC
        LIMIT %s
        """,
        [target_sources, args.limit],
    ).fetchall()
    keys = [r[0] for r in rows if citing_arxiv_id_from_key(r[0])]
    print(f"Found {len(keys)} unindexed arXiv papers citing AI/formal/code works.", flush=True)
    if not keys:
        return 0

    arxiv = S.ArXiv()
    day = S.today()
    added = backfilled = failed = 0
    for key in keys:
        aid = citing_arxiv_id_from_key(key)
        if not aid:
            continue
        # If the record already exists (race/prior harvest), just backfill citing_id.
        exists = c.execute("SELECT 1 FROM open_index.records WHERE id = %s", [key]).fetchone()
        if exists:
            if not args.dry_run:
                c.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [key, key])
            backfilled += 1
            continue
        try:
            entry = arxiv.fetch(aid)
        except (S.NotFound, S.SourceError) as err:
            print(f"  skip {key}: {err}", file=sys.stderr)
            failed += 1
            continue
        entry = {**entry, "added": day, "added_by": "harvest:citing-ai", "refreshed": day}
        item = I.to_item(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} — {item['title'][:75]}")
            added += 1
            continue
        if not store.get(item["id"]):
            try:
                store.save(store.Ref(item["id"]), entry)
            except store.Conflict:
                pass
        rec_json = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
        pub = item.get("published") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(item.get("published") or "")) else None
        with c.cursor() as cur:
            cur.execute(
                """
                INSERT INTO open_index.records
                  (id, source, url, title, authors, abstract, tags, subject, division, domain, published,
                   category, origin, family, agent_ready, formalized, verified, withdrawn, gone, record, content_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                [
                    item["id"], item["source"], item["url"], item["title"],
                    "; ".join(item.get("authors") or []), item.get("summary") or "",
                    " ".join(item.get("tags") or []), item.get("subject") or "", item.get("division") or "",
                    item.get("domain") or "", pub, item.get("category") or "research", item.get("origin") or "",
                    item.get("family") or "", bool(item.get("agent_ready")), bool(item.get("formalized")),
                    bool(item.get("verified")), bool(item.get("withdrawn")), bool(item.get("gone")),
                    Jsonb(item), content_hash,
                ],
            )
            cur.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [item["id"], key])
        added += 1
        print(f"  + indexed {item['id']} ({item.get('subject') or item.get('domain') or 'arxiv'}) — {item['title'][:70]}", flush=True)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} newly indexed, {backfilled} backfilled, {failed} failed.")
    return 0


def _upsert_promoted_entry(c: Any, entry: dict[str, Any], item: dict[str, Any]) -> None:
    if not store.get(item["id"]):
        try:
            store.save(store.Ref(item["id"]), entry)
        except store.Conflict:
            pass
    rec_json = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
    content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
    pub = item.get("published") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(item.get("published") or "")) else None
    c.execute(
        """
        INSERT INTO open_index.records
          (id, source, url, title, authors, abstract, tags, subject, division, domain, published,
           category, origin, family, agent_ready, formalized, verified, withdrawn, gone, record, content_hash)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO NOTHING
        """,
        [
            item["id"], item["source"], item["url"], item["title"],
            "; ".join(item.get("authors") or []), item.get("summary") or "",
            " ".join(item.get("tags") or []), item.get("subject") or "", item.get("division") or "",
            item.get("domain") or "", pub, item.get("category") or "research", item.get("origin") or "",
            item.get("family") or "", bool(item.get("agent_ready")), bool(item.get("formalized")),
            bool(item.get("verified")), bool(item.get("withdrawn")), bool(item.get("gone")),
            Jsonb(item), content_hash,
        ],
    )


def promotable_ai_target(target_id: str) -> tuple[str, str] | None:
    """Returns (source, key) when an unresolved target_id is a fetchable AI/formal/software work worth auto-indexing."""
    if not target_id or "/" not in target_id:
        return None
    src, key = target_id.split("/", 1)
    if src not in ("hexagon", "palomar", "openai-math", "cogentic", "yang-mills-group", "anthropic-science", "zenodo", "github"):
        return None
    if src == "github":
        repo = key.replace("__", "/", 1).lower()
        if repo in LEAN_STDLIB_REPOS or repo in ("openai/math", "google-deepmind/formal-conjectures", "google-research/google-research", "anthropics/formal-math"):
            return None
    return (src, key) if src in S.BY_NAME else None


def cmd_index_cited_ai(args: argparse.Namespace) -> int:
    """Auto-indexes unindexed AI/formal/software targets cited by records (including normal arXiv/DOI papers), then resolves those edges."""
    import index as I

    c = store.conn()
    rows = c.execute(
        """
        SELECT target_id, count(DISTINCT citing_id)::int AS n_citing
        FROM open_index.record_references
        WHERE resolved_id IS NULL AND target_id IS NOT NULL
        GROUP BY target_id
        HAVING count(DISTINCT citing_id) >= %s
        ORDER BY n_citing DESC, target_id
        LIMIT %s
        """,
        [args.min_citations, args.limit],
    ).fetchall()
    candidates = [(tid, n, pair) for tid, n in rows if (pair := promotable_ai_target(tid))]
    print(f"Found {len(candidates)} unindexed AI/formal/software targets cited >= {args.min_citations} time(s).", flush=True)
    if not candidates:
        return 0
    day = S.today()
    added = failed = 0
    for tid, n_citing, (src, key) in candidates:
        if c.execute("SELECT 1 FROM open_index.records WHERE id = %s", [tid]).fetchone():
            continue
        try:
            entry = S.BY_NAME[src].fetch(key)
        except (S.NotFound, S.SourceError) as err:
            print(f"  skip {tid}: {err}", file=sys.stderr)
            failed += 1
            continue
        entry = {**entry, "added": day, "added_by": "harvest:cited-ai", "refreshed": day}
        item = I.to_item(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} (cited by {n_citing}) — {item['title'][:70]}")
            added += 1
            continue
        with c.cursor() as cur:
            _upsert_promoted_entry(cur, entry, item)
        added += 1
        print(f"  + indexed {item['id']} (cited by {n_citing}) — {item['title'][:70]}", flush=True)
    if added and not args.dry_run:
        cmd_resolve(argparse.Namespace(dry_run=False))
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} cited AI/formal targets indexed, {failed} failed.")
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
