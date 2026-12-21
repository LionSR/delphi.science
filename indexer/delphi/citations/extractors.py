"""Per-source bibliographic reference extractors (Hexagon, Palomar, OpenAI Math, Zenodo, aiXiv.online, PDFs, repos)."""

from __future__ import annotations

import functools
import json
import re
import sys
import urllib.parse
from collections import defaultdict
from pathlib import Path
from typing import Any

import delphi.citations.software as SW
import delphi.common as CC
import delphi.sources as S
from delphi.citations.software import extract_lean_deps_from_repo
from delphi.common import (
    OWNER_REPO_RE,
    VALID_RELATIONS,
    canonical_target,
    clean_url,
    parse_bibtex,
    parse_tex_bibitems,
)

GH_TOKEN: str | None = None


def _facade() -> Any:
    mod = sys.modules.get("citations")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    if main_file and Path(str(main_file)).name == "citations.py":
        return main_mod
    return None


def cached_bytes(url: str, bucket: str, timeout: int = 15, retries: int = 4) -> bytes | None:
    """Fetches a URL with persistent disk caching under .cache/citations/<bucket>/, per-host concurrency cap, and retry."""
    fac = _facade()
    token = getattr(fac, "GH_TOKEN", None) if fac is not None else None
    if token is None:
        token = GH_TOKEN
    return CC.cached_bytes(url, bucket, timeout=timeout, retries=retries, token=token)


def _call_cached_bytes(*args: Any, **kwargs: Any) -> bytes | None:
    fac = _facade()
    fn = getattr(fac, "cached_bytes", None) if fac is not None else None
    if fn is not None and fn is not cached_bytes:
        return fn(*args, **kwargs)
    return cached_bytes(*args, **kwargs)


def cached_json(url: str, bucket: str, timeout: int = 12) -> Any:
    raw = _call_cached_bytes(url, bucket, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None


def _call_cached_json(*args: Any, **kwargs: Any) -> Any:
    fac = _facade()
    fn = getattr(fac, "cached_json", None) if fac is not None else None
    if fn is not None and fn is not cached_json:
        return fn(*args, **kwargs)
    return cached_json(*args, **kwargs)


def cached_text(url: str, bucket: str, timeout: int = 12) -> str | None:
    raw = _call_cached_bytes(url, bucket, timeout=timeout)
    return raw.decode("utf-8", "replace") if raw else None


def _call_cached_text(*args: Any, **kwargs: Any) -> str | None:
    fac = _facade()
    fn = getattr(fac, "cached_text", None) if fac is not None else None
    if fn is not None and fn is not cached_text:
        return fn(*args, **kwargs)
    return cached_text(*args, **kwargs)


def extract_hexagon(rec: dict[str, Any]) -> list[dict[str, Any]]:
    key = rec["id"].split("/", 1)[1]
    version = (rec["record"] or {}).get("version")
    urls = [f"https://hexagonmath.org/api/v1/works/{key}v{version}"] if version else []
    urls += [f"https://hexagonmath.org/api/v1/works/{key}", f"https://hexagonmath.org/api/v1/works/{key}v1"]
    work = None
    for u in urls:
        data = _call_cached_json(u, "hexagon")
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
    full = _call_cached_json(json_url, "palomar")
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
    root = _call_cached_json("https://api.github.com/repos/openai/math/git/trees/main", "github-tree", timeout=20)
    if not root:
        return {}
    pre = next((x["sha"] for x in root.get("tree") or [] if x["path"] == "preprints"), None)
    if not pre:
        return {}
    tree = _call_cached_json(f"https://api.github.com/repos/openai/math/git/trees/{pre}?recursive=1", "github-tree", timeout=25)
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
        text = _call_cached_text(f"https://raw.githubusercontent.com/openai/math/main/preprints/{urllib.parse.quote(bibs[0])}", "openai-math")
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
        text = _call_cached_text(f"https://raw.githubusercontent.com/openai/math/main/preprints/{urllib.parse.quote(tp)}", "openai-math")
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
    ref_text = full[matches[-1].end() :] if matches else full
    end = re.search(
        r"(?im)^\s*(?:contributions\s+and\s+review\s+status|acknowledg(?:e)?ments?|appendix(?:\s+[A-Z0-9]+)?)\s*$",
        ref_text,
    )
    if end:
        ref_text = ref_text[: end.start()]
    for _ in range(4):
        repaired = re.sub(r"(https?://[^\s]+)-\s+([A-Za-z0-9_.-]+)", r"\1-\2", ref_text)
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


def _call_parse_pdf_references(pdf_bytes: bytes) -> list[dict[str, Any]]:
    fac = _facade()
    fn = getattr(fac, "parse_pdf_references", None) if fac is not None else None
    if fn is not None and fn is not parse_pdf_references:
        return fn(pdf_bytes)
    return parse_pdf_references(pdf_bytes)


def extract_zenodo(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts structured Zenodo references, or the bibliography in the primary manuscript PDF."""
    key = rec["id"].split("/", 1)[1]
    data = _call_cached_json(f"https://zenodo.org/api/records/{key}", "zenodo", timeout=20)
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
        if not pdf_url or not (pdf_bytes := _call_cached_bytes(pdf_url, "pdf", timeout=30)):
            continue
        for item in _call_parse_pdf_references(pdf_bytes):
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
        html_text = _call_cached_text(rec["url"], "web")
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
        if raw_pdf and (pdf_bytes := _call_cached_bytes(raw_pdf, "pdf", timeout=25)):
            out = []
            for idx, item in enumerate(_call_parse_pdf_references(pdf_bytes)):
                tid, turl, doi = canonical_target(raw_text=item["raw_text"])
                pf = {**item["parsed"], **({"doi": doi} if doi else {})}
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
    if pdf_url and (pdf_bytes := _call_cached_bytes(pdf_url, "pdf", timeout=25)):
        seen = {(r.get("target_id"), r.get("target_url")) for r in refs if r.get("target_id") or r.get("target_url")}
        out = list(refs)
        for item in _call_parse_pdf_references(pdf_bytes):
            tid, turl, doi = canonical_target(raw_text=item["raw_text"])
            if (tid or turl) and (tid, turl) in seen:
                continue
            if tid or turl:
                seen.add((tid, turl))
            pf = {**item["parsed"], **({"doi": doi} if doi else {})}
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
