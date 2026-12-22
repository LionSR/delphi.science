"""arXiv LaTeXML HTML / e-print source archive parsing and direct AI-venue URL detection."""

from __future__ import annotations

import gzip
import html
import io
import json
import re
import tarfile
import urllib.parse
from pathlib import Path
from typing import Any

import delphi.core as CC
import delphi.sources as S
import delphi.sources.base as SB
from delphi.citations.resolver import Resolver

CACHE = CC.CACHE / "arxiv-ai"

# Explicit URL patterns pointing to specific AI-research preprints (including raw.githubusercontent.com & mirrors).
OAI_FOLDER_RE = re.compile(
    r"(?:(?:raw\.githubusercontent\.com|github\.com)/openai/math/(?:(?:tree|blob)/)?[^/\s\"'<>)]+/preprints/"
    r"|mathcommunity\.github\.io/oai-math-revised/papers/)([^/?#\"'<>)\s]+)",
    re.I,
)
LTX_BIBITEM_RE = re.compile(r'<li\b[^>]*class="[^"]*ltx_bibitem[^"]*"[^>]*>(.*?)</li>', re.S | re.I)
HREF_RE = re.compile(r'href=["\'](https?://[^"\']+)["\']', re.I)
AI_VENUE_HINT_RE = re.compile(
    r"\b(?:openai|hexagon|palomar|anthropic|claude|cogentic|lean|axiom\s+math|yang[- ]mills|agenticpapers)\b"
    r"|openai/math|oai-math-revised|hexagonmath\.org|palomar-registry\.org|alpo\.ge|alpoge-anon-claude|ExoticFourSphere",
    re.I,
)


def _arxiv_fetch(url: str, bucket: str, *, timeout: int = 25, refresh: bool = False) -> bytes | None:
    """Fetches an arxiv.org URL with persistent disk caching and polite cross-thread rate limiting."""
    return CC.cached_bytes(
        url,
        bucket,
        timeout=timeout,
        retries=3,
        refresh=refresh,
        cache_root=CACHE,
        user_agent=SB.USER_AGENT,
    )


def build_openai_folder_map(resolver: Resolver) -> dict[str, str]:
    """Maps lowercase OpenAI Math preprint folder slugs to their indexed `openai-math/<key>` record id."""
    out: dict[str, str] = {}
    for rid, info in resolver.by_id.items():
        if info.get("source") != "openai-math":
            continue
        url = (info.get("url") or "").rstrip("/")
        if "/" in url:
            out[url.rsplit("/", 1)[-1].lower()] = rid
    return out


def _detect_direct_url(url: str, resolver: Resolver, oai_folders: dict[str, str]) -> str | None:
    """Deterministically resolves a single URL to a specific AI-target record id, or None."""
    try:
        clean = urllib.parse.urldefrag(CC.clean_url(url) or "")[0]
    except ValueError:
        return None
    if not clean:
        return None
    if m := OAI_FOLDER_RE.search(clean):
        if rid := oai_folders.get(m[1].lower()):
            return rid
    try:
        tid, _, _ = CC.canonical_target(url=clean, raw_text=clean)
    except ValueError:
        tid = None
    if tid and tid in resolver.by_id and resolver.by_id[tid]["source"] in CC.AI_TARGET_SOURCES:
        return tid
    try:
        ident = S.identity(clean)
    except ValueError:
        ident = ""
    if ident and (hit := resolver.by_url.get(ident)):
        if resolver.by_id[hit]["source"] in CC.AI_TARGET_SOURCES:
            return hit
    if sm := CC.GH_SUBPATH_RE.search(clean):
        if hit := resolver.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower())):
            if resolver.by_id[hit]["source"] in CC.AI_TARGET_SOURCES:
                return hit
    return None


def parse_arxiv_html(page_html: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Extracts (bibitems, all_urls) from an arXiv LaTeXML HTML page.

    Each bibitem dict has `raw_text` (cleaned text) and `urls` (href URLs inside that bibliography item).
    """
    bibitems: list[dict[str, Any]] = []
    for chunk in LTX_BIBITEM_RE.findall(page_html):
        urls = [html.unescape(u) for u in HREF_RE.findall(chunk)]
        text = SB.clean(chunk)
        if text:
            bibitems.append({"raw_text": text[:1400], "urls": urls})
    all_urls = list(dict.fromkeys(html.unescape(u) for u in HREF_RE.findall(page_html)))
    return bibitems, all_urls


def _extract_source_texts(raw: bytes) -> list[tuple[str, str]]:
    """Unpacks `.bbl`, `.bib`, and `.tex` payloads from a tarball, gzip stream, or plain TeX buffer."""
    texts: list[tuple[str, str]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile() or member.size > 4_000_000:
                    continue
                low = member.name.lower()
                if low.endswith((".bbl", ".bib", ".tex")):
                    f = tf.extractfile(member)
                    if f:
                        texts.append((low, f.read().decode("utf-8", "replace")))
    except tarfile.TarError:
        try:
            body = gzip.decompress(raw).decode("utf-8", "replace")
            if "\\begin" in body or "\\bibitem" in body or "@" in body:
                texts.append(("paper.tex", body))
        except OSError:
            if b"\\begin" in raw or b"\\bibitem" in raw:
                texts.append(("paper.tex", raw.decode("utf-8", "replace")))
    return texts


def parse_arxiv_source_archive(raw: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Extracts (bibitems, all_urls) from an arXiv e-print source tarball or gzipped TeX file."""
    if not raw or raw.lstrip()[:5] == b"%PDF-":
        return [], []
    texts = _extract_source_texts(raw)

    bibitems: list[dict[str, Any]] = []
    all_urls: list[str] = []
    for name, txt in texts:
        all_urls.extend(CC.URL_RE.findall(txt))
        if name.endswith(".bib"):
            for entry in CC.parse_bibtex(txt):
                p = entry["parsed"]
                urls = [u for u in (p.get("url"), p.get("howpublished")) if u and "http" in u]
                urls.extend(CC.URL_RE.findall(entry["raw_text"]))
                bibitems.append({"raw_text": entry["raw_text"], "urls": list(dict.fromkeys(urls)), "parsed": p})
        elif name.endswith((".bbl", ".tex")) and "\\bibitem" in txt:
            for item in CC.parse_tex_bibitems(txt):
                raw_txt = item["raw_text"]
                bibitems.append({
                    "raw_text": raw_txt,
                    "urls": CC.URL_RE.findall(raw_txt),
                    "parsed": item.get("parsed") or {},
                })
    return bibitems, list(dict.fromkeys(all_urls))


def _load_cached_parsed(parsed_path: Path) -> dict[str, Any] | None:
    """Loads cached compact bibliography/URL parse output if present and valid JSON."""
    if not parsed_path.exists():
        return None
    try:
        data = json.loads(parsed_path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _filter_and_cache_parsed(
    parsed_path: Path,
    mode: str,
    bibitems: list[dict[str, Any]],
    all_urls: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Persists AI-relevant bibitems and URLs so future re-resolutions need zero network calls."""
    ai_bibs = [b for b in bibitems if b.get("urls") or AI_VENUE_HINT_RE.search(b.get("raw_text") or "")]
    ai_urls = [u for u in all_urls if AI_VENUE_HINT_RE.search(u) or "github.com" in u.lower()]
    parsed_path.parent.mkdir(parents=True, exist_ok=True)
    parsed_path.write_text(json.dumps({"mode": mode, "bibitems": ai_bibs, "urls": ai_urls}, ensure_ascii=False))
    return ai_bibs, ai_urls


def extract_one_arxiv(
    arxiv_id: str,
    meta: dict[str, Any],
    resolver: Resolver,
    oai_folders: dict[str, str],
    *,
    refresh: bool = False,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Fetches arXiv HTML (or source fallback) for one candidate paper and returns (arxiv_id, mode, citation_rows)."""
    from delphi.citations.arxiv.resolve import resolve_arxiv_ai_citations


    parsed_path = CACHE / "parsed" / f"{arxiv_id.replace('/', '_')}.json"
    if not refresh and (cached := _load_cached_parsed(parsed_path)):
        mode = cached.get("mode") or "none"
        rows = resolve_arxiv_ai_citations(
            arxiv_id,
            meta,
            cached.get("bibitems") or [],
            cached.get("urls") or [],
            resolver,
            oai_folders,
            extractor=mode,
        )
        return arxiv_id, mode, rows

    bibitems: list[dict[str, Any]] = []
    all_urls: list[str] = []
    mode = "none"

    html_bytes = _arxiv_fetch(f"https://arxiv.org/html/{arxiv_id}", "html", refresh=refresh)
    if html_bytes:
        bibitems, all_urls = parse_arxiv_html(html_bytes.decode("utf-8", "replace"))
        mode = "arxiv_html"
    else:
        src_bytes = _arxiv_fetch(f"https://arxiv.org/e-print/{arxiv_id}", "src", refresh=refresh)
        if src_bytes:
            bibitems, all_urls = parse_arxiv_source_archive(src_bytes)
            if bibitems or all_urls:
                mode = "arxiv_src"

    ai_bibs, ai_urls = _filter_and_cache_parsed(parsed_path, mode, bibitems, all_urls)
    rows = resolve_arxiv_ai_citations(arxiv_id, meta, ai_bibs, ai_urls, resolver, oai_folders, extractor=mode)
    return arxiv_id, mode, rows
