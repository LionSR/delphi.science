#!/usr/bin/env python3
"""Discovers citations from arXiv preprints (and peer-reviewed DOIs) to Delphi's AI-research records.

Traditional citation APIs (OpenAlex `cites:`, Semantic Scholar, Crossref) cannot track citations to
venues without DOIs or arXiv IDs (OpenAI Math, Hexagon, Palomar, Anthropic Science, Cogentic, Yang–Mills,
APP). Rather than parsing 100k+ arXiv PDFs, this script uses a two-stage funnel over existing free APIs:

  1. Candidate discovery: OpenAlex full-text search (filtered to arXiv), INSPIRE-HEP full-text search,
     and local Supabase arXiv abstracts/titles narrow the corpus to the ~1,000 arXiv papers that mention
     or link an AI-research venue.
  2. Exact bibliography verification: for each candidate arXiv paper, fetches its clean LaTeXML HTML
     (`https://arxiv.org/html/<id>`, falling back to `.bbl`/`.bib`/`.tex` inside `arxiv.org/e-print/<id>`)
     and resolves each bibliography item and explicit AI-venue link against `open_index.records` via
     `citations.Resolver`, enforcing venue and temporal guards before upserting into `open_index.citations`.

Usage:
    python3 indexer/arxiv_citations.py discover [--since 2026-08-01] [--limit N] [--workers 6] [--dry-run]
    python3 indexer/arxiv_citations.py discover --arxiv 2612.21913,2612.21460 [--dry-run]
    python3 indexer/arxiv_citations.py stats
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import html
import io
import json
import os
import re
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

import citations as C
import sources as S
import store

CACHE = C.CACHE / "arxiv-ai"
OPENALEX_WORKS = "https://api.openalex.org/works"
OPENALEX_ARXIV_SOURCE = "S4306400194"
INSPIRE_LIT = "https://inspirehep.net/api/literature"

# Delphi record sources whose works are AI-lab / non-arXiv research outputs targeted by reverse arXiv discovery.
AI_TARGET_SOURCES: frozenset[str] = frozenset({
    "openai-math",
    "hexagon",
    "palomar",
    "anthropic-science",
    "cogentic",
    "yang-mills-group",
    "app",
    "lean",
    "web",
})

# Full-text search phrases for OpenAlex (filtered to arXiv) and INSPIRE-HEP.
OPENALEX_FULLTEXT_QUERIES: tuple[str, ...] = (
    '"openai/math"',
    '"oai-math-revised"',
    '"hexagonmath.org"',
    '"palomar-registry.org"',
    '"anthropics/formal-math"',
    '"anthropic.com/research"',
    '"agenticpapers.app"',
    '"alpo.ge/remark"',
    '"arithmetic tensor geometry"',
)
INSPIRE_FULLTEXT_QUERIES: tuple[str, ...] = (
    '"openai/math"',
    '"oai-math-revised"',
    '"hexagonmath.org"',
    '"palomar-registry.org"',
    '"anthropics/formal-math"',
)
LOCAL_ABSTRACT_PATTERN = (
    r"openai/math|hexagonmath|palomar-registry|oai-math-revised|"
    r"anthropics/formal-math|agenticpapers\.app|arithmetic tensor geometry|alpo\.ge"
)
LOCAL_RECENT_LAB_PATTERN = r"\y(?:OpenAI|Anthropic|Claude|Cogentic|Hexagon|Palomar)\y"
VENDOR_DOMAINS = ("cs.AI", "cs.CL", "cs.LG", "cs.SE", "cs.CR", "cs.HC", "cs.CY", "cs.MA", "cs.IR", "cs.RO", "cs.CV")

# Explicit URL patterns pointing to specific AI-research preprints (including raw.githubusercontent.com & mirrors).
OAI_FOLDER_RE = re.compile(
    r"(?:(?:raw\.githubusercontent\.com|github\.com)/openai/math/(?:(?:tree|blob)/)?[^/\s\"'<>)]+/preprints/"
    r"|mathcommunity\.github\.io/oai-math-revised/papers/)([^/?#\"'<>)\s]+)",
    re.I,
)
ARXIV_DOI_RE = re.compile(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
ARXIV_URL_RE = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
LTX_BIBITEM_RE = re.compile(r'<li\b[^>]*class="[^"]*ltx_bibitem[^"]*"[^>]*>(.*?)</li>', re.S | re.I)
HREF_RE = re.compile(r'href=["\'](https?://[^"\']+)["\']', re.I)
AI_VENUE_HINT_RE = re.compile(
    r"\b(?:openai|hexagon|palomar|anthropic|claude|cogentic|lean|axiom\s+math|yang[- ]mills|agenticpapers)\b"
    r"|openai/math|oai-math-revised|hexagonmath\.org|palomar-registry\.org|alpo\.ge",
    re.I,
)

# Polite per-host throttling for arxiv.org fetches across worker threads.
_ARXIV_LOCK = threading.Lock()
_ARXIV_LAST = 0.0
ARXIV_DELAY = 0.45


def _arxiv_fetch(url: str, bucket: str, *, timeout: int = 25, refresh: bool = False) -> bytes | None:
    """Fetches an arxiv.org URL with persistent disk caching and polite cross-thread rate limiting."""
    global _ARXIV_LAST
    key = C.hashlib.sha256(url.encode()).hexdigest()[:24]
    path = CACHE / bucket / key
    if not refresh and path.exists():
        raw = path.read_bytes()
        return None if raw == b"__404__" else raw
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": S.USER_AGENT}
    for attempt in range(3):
        with _ARXIV_LOCK:
            wait = ARXIV_DELAY - (time.time() - _ARXIV_LAST)
            if wait > 0:
                time.sleep(wait)
            _ARXIV_LAST = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                raw = r.read()
            path.write_bytes(raw)
            return raw
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                path.write_bytes(b"__404__")
                return None
            if err.code in (429, 500, 502, 503, 504) and attempt < 2:
                retry_after = err.headers.get("Retry-After") if err.headers else None
                time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 3.0 * (attempt + 1))
                continue
            return None
        except (OSError, urllib.error.URLError, TimeoutError):
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
                continue
            return None
    return None


def _api_json(url: str, bucket: str, *, timeout: int = 20, refresh: bool = False) -> Any:
    """Fetches a JSON API endpoint with disk cache (overridable via refresh=True)."""
    key = C.hashlib.sha256(url.encode()).hexdigest()[:24]
    path = CACHE / bucket / key
    if not refresh and path.exists():
        raw = path.read_bytes()
        if raw == b"__404__":
            return None
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": S.USER_AGENT}), timeout=timeout) as r:
                raw = r.read()
            path.write_bytes(raw)
            return json.loads(raw.decode("utf-8", "replace"))
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                path.write_bytes(b"__404__")
                return None
            if err.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2.0 * (attempt + 1))
                continue
            return None
        except (OSError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            return None
    return None


# ---- Stage 1: Candidate citing arXiv papers ----


def openalex_arxiv_id(w: dict[str, Any]) -> str | None:
    """Extracts a canonical arXiv id (without version suffix) from an OpenAlex work."""
    if m := ARXIV_DOI_RE.search(w.get("doi") or ""):
        return m[1]
    for loc in w.get("locations") or []:
        if m := ARXIV_URL_RE.search((loc.get("landing_page_url") or "") + " " + (loc.get("pdf_url") or "")):
            return m[1]
    return None


def openalex_authors(w: dict[str, Any]) -> str:
    names = [S.clean((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])[:12]]
    return "; ".join(n for n in names if n)


def discover_openalex_candidates(
    *,
    since: str = "2026-08-01",
    queries: Iterable[str] = OPENALEX_FULLTEXT_QUERIES,
    max_pages: int = 10,
    refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Queries OpenAlex full-text search (filtered to arXiv) for papers mentioning Delphi's AI venues."""
    found: dict[str, dict[str, Any]] = {}
    for qterm in queries:
        cursor = "*"
        for _ in range(max_pages):
            params = urllib.parse.urlencode({
                "filter": f"fulltext.search:{qterm},locations.source.id:{OPENALEX_ARXIV_SOURCE},from_publication_date:{since}",
                "select": "id,doi,title,publication_date,authorships,locations",
                "per-page": 200,
                "cursor": cursor,
            })
            data = _api_json(f"{OPENALEX_WORKS}?{params}", "openalex-ft", refresh=refresh)
            if not isinstance(data, dict):
                break
            results = data.get("results") or []
            for w in results:
                aid = openalex_arxiv_id(w)
                if not aid:
                    continue
                cur = found.setdefault(aid, {
                    "arxiv_id": aid,
                    "title": S.clean(w.get("title") or ""),
                    "authors": openalex_authors(w),
                    "published": S.iso_date(w.get("publication_date") or ""),
                    "via": [],
                })
                if not cur["title"] and w.get("title"):
                    cur["title"] = S.clean(w["title"])
                if not cur["authors"]:
                    cur["authors"] = openalex_authors(w)
                if not cur["published"] and w.get("publication_date"):
                    cur["published"] = S.iso_date(w["publication_date"])
                if "openalex_ft" not in cur["via"]:
                    cur["via"].append("openalex_ft")
            next_cursor = (data.get("meta") or {}).get("next_cursor")
            if not next_cursor or len(results) < 200:
                break
            cursor = next_cursor
            time.sleep(0.12)
    return found


def discover_inspire_candidates(
    *,
    since: str = "2026-08-01",
    queries: Iterable[str] = INSPIRE_FULLTEXT_QUERIES,
    max_pages: int = 5,
    refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Queries INSPIRE-HEP full-text search for physics/quantum arXiv preprints mentioning AI venues."""
    found: dict[str, dict[str, Any]] = {}
    for qterm in queries:
        for page in range(1, max_pages + 1):
            params = urllib.parse.urlencode({
                "q": f"ft {qterm} and de >= {since}",
                "size": 100,
                "page": page,
                "fields": "arxiv_eprints,titles,authors.full_name,preprint_date",
            })
            data = _api_json(f"{INSPIRE_LIT}?{params}", "inspire-ft", refresh=refresh)
            hits = ((data or {}).get("hits") or {}).get("hits") or []
            for h in hits:
                m = h.get("metadata") or {}
                eprints = m.get("arxiv_eprints") or []
                if not eprints or not eprints[0].get("value"):
                    continue
                aid = C.strip_ver(str(eprints[0]["value"]))
                title = S.clean(((m.get("titles") or [{}])[0]).get("title") or "")
                authors = "; ".join(S.clean(a.get("full_name") or "") for a in (m.get("authors") or [])[:12] if a.get("full_name"))
                pub = S.iso_date(m.get("preprint_date") or "")
                cur = found.setdefault(aid, {
                    "arxiv_id": aid,
                    "title": title,
                    "authors": authors,
                    "published": pub,
                    "via": [],
                })
                if "inspire_ft" not in cur["via"]:
                    cur["via"].append("inspire_ft")
            if len(hits) < 100:
                break
            time.sleep(0.25)
    return found


def discover_local_arxiv_candidates(*, since: str = "2026-08-01", recent_days: int = 14) -> dict[str, dict[str, Any]]:
    """Finds indexed arXiv records whose abstract/title names an AI-research venue, plus recent non-AI-vendor
    arXiv papers mentioning an AI lab by name (covering the 24-72h lag before OpenAlex/INSPIRE index full text)."""
    recent_cutoff = max(since, (dt.date.today() - dt.timedelta(days=recent_days)).isoformat())
    rows = store.conn().execute(
        """
        SELECT id, title, authors, published
        FROM open_index.records
        WHERE source = 'arxiv'
          AND (
            ((published IS NULL OR published >= %s::date)
             AND (abstract ~* %s OR title ~* %s))
            OR (published >= %s::date
                AND coalesce(domain, '') <> ALL(%s)
                AND (abstract ~ %s OR title ~ %s))
          )
        """,
        [since, LOCAL_ABSTRACT_PATTERN, LOCAL_ABSTRACT_PATTERN,
         recent_cutoff, list(VENDOR_DOMAINS), LOCAL_RECENT_LAB_PATTERN, LOCAL_RECENT_LAB_PATTERN],
    ).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for rid, title, authors, pub in rows:
        aid = rid.split("/", 1)[1]
        found[aid] = {
            "arxiv_id": aid,
            "title": S.clean(title or ""),
            "authors": S.clean(authors or ""),
            "published": pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else ""),
            "via": ["local_abstract"],
        }
    return found


# ---- Stage 2: Exact bibliography & link extraction from arXiv HTML / source ----


def build_openai_folder_map(resolver: C.Resolver) -> dict[str, str]:
    """Maps lowercase OpenAI Math preprint folder slugs to their indexed `openai-math/<key>` record id."""
    out: dict[str, str] = {}
    for rid, info in resolver.by_id.items():
        if info.get("source") != "openai-math":
            continue
        url = (info.get("url") or "").rstrip("/")
        if "/" in url:
            out[url.rsplit("/", 1)[-1].lower()] = rid
    return out


def _detect_direct_url(url: str, resolver: C.Resolver, oai_folders: dict[str, str]) -> str | None:
    """Deterministically resolves a single URL to a specific AI-target record id, or None."""
    try:
        clean = urllib.parse.urldefrag(C.clean_url(url) or "")[0]
    except ValueError:
        return None
    if not clean:
        return None
    if m := OAI_FOLDER_RE.search(clean):
        if rid := oai_folders.get(m[1].lower()):
            return rid
    try:
        tid, _, _ = C.canonical_target(url=clean, raw_text=clean)
    except ValueError:
        tid = None
    if tid and tid in resolver.by_id and resolver.by_id[tid]["source"] in AI_TARGET_SOURCES:
        return tid
    try:
        ident = S.identity(clean)
    except ValueError:
        ident = ""
    if ident and (hit := resolver.by_url.get(ident)):
        if resolver.by_id[hit]["source"] in AI_TARGET_SOURCES:
            return hit
    if sm := C.GH_SUBPATH_RE.search(clean):
        if hit := resolver.by_gh_subpath.get((sm[1].lower(), sm[2].lower(), sm[3].lower())):
            if resolver.by_id[hit]["source"] in AI_TARGET_SOURCES:
                return hit
    return None


def parse_arxiv_html(page_html: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Extracts (bibitems, all_urls) from an arXiv LaTeXML HTML page.

    Each bibitem dict has `raw_text` (cleaned text) and `urls` (href URLs inside that bibliography item).
    """
    bibitems: list[dict[str, Any]] = []
    for chunk in LTX_BIBITEM_RE.findall(page_html):
        urls = [html.unescape(u) for u in HREF_RE.findall(chunk)]
        text = S.clean(chunk)
        if text:
            bibitems.append({"raw_text": text[:1400], "urls": urls})
    all_urls = list(dict.fromkeys(html.unescape(u) for u in HREF_RE.findall(page_html)))
    return bibitems, all_urls


def parse_arxiv_source_archive(raw: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Extracts (bibitems, all_urls) from an arXiv e-print source tarball or gzipped TeX file."""
    if not raw or raw.lstrip()[:5] == b"%PDF-":
        return [], []
    texts: list[tuple[str, str]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for m in tf.getmembers():
                if not m.isfile() or m.size > 4_000_000:
                    continue
                low = m.name.lower()
                if low.endswith((".bbl", ".bib", ".tex")):
                    f = tf.extractfile(m)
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

    bibitems: list[dict[str, Any]] = []
    all_urls: list[str] = []
    for name, txt in texts:
        all_urls.extend(C.URL_RE.findall(txt))
        if name.endswith(".bib"):
            for entry in C.parse_bibtex(txt):
                p = entry["parsed"]
                urls = [u for u in (p.get("url"), p.get("howpublished")) if u and "http" in u]
                urls.extend(C.URL_RE.findall(entry["raw_text"]))
                bibitems.append({"raw_text": entry["raw_text"], "urls": list(dict.fromkeys(urls)), "parsed": p})
        elif name.endswith((".bbl", ".tex")) and "\\bibitem" in txt:
            for item in C.parse_tex_bibitems(txt):
                raw_txt = item["raw_text"]
                bibitems.append({"raw_text": raw_txt, "urls": C.URL_RE.findall(raw_txt), "parsed": item.get("parsed") or {}})
    return bibitems, list(dict.fromkeys(all_urls))


def _date_compatible(citing_date: str, target_published: Any) -> bool:
    """Rejects impossible citations where the citing paper predates the AI preprint by more than 14 days."""
    if not citing_date or not target_published:
        return True
    try:
        cday = dt.date.fromisoformat(citing_date[:10])
        tday = target_published if isinstance(target_published, dt.date) else dt.date.fromisoformat(str(target_published)[:10])
        return cday >= tday - dt.timedelta(days=14)
    except ValueError:
        return True


def resolve_arxiv_ai_citations(
    arxiv_id: str,
    meta: dict[str, Any],
    bibitems: list[dict[str, Any]],
    all_urls: list[str],
    resolver: C.Resolver,
    oai_folders: dict[str, str],
    *,
    extractor: str,
) -> list[dict[str, Any]]:
    """Resolves extracted bibliography items and explicit page URLs to verified AI-target citation rows."""
    citing_key = f"arxiv/{arxiv_id}"
    in_index = citing_key in resolver.by_id
    citing_id = citing_key if in_index else None
    if in_index:
        rec = resolver.by_id[citing_key]
        title = rec["title"]
        authors = rec["authors"]
        pub = rec.get("published")
        pub_date = pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else meta.get("published") or "")
    else:
        title = meta.get("title") or ""
        authors = meta.get("authors") or ""
        pub_date = meta.get("published") or ""

    c_surnames = C.surnames(authors)
    c_full = C.full_names(authors)
    edges: dict[str, dict[str, Any]] = {}

    def _add(target_id: str, method: str, conf: float, context: str) -> None:
        if target_id == citing_key or target_id not in resolver.by_id:
            return
        tinfo = resolver.by_id[target_id]
        if tinfo.get("source") not in AI_TARGET_SOURCES:
            return
        if not _date_compatible(pub_date, tinfo.get("published")):
            return
        if target_id in edges and edges[target_id]["confidence"] >= conf:
            return
        same = bool(
            (citing_id and resolver.same_group(citing_id, target_id))
            or (c_surnames and tinfo.get("surnames") and (c_surnames & tinfo["surnames"]))
            or (c_full and tinfo.get("full_names") and (c_full & tinfo["full_names"]))
        )
        edges[target_id] = {
            "citing_key": citing_key,
            "citing_id": citing_id,
            "citing_source": "arxiv",
            "cited_id": target_id,
            "relation": "cites",
            "same_group": same,
            "extractor": f"{extractor}:{method}",
            "confidence": round(conf, 3),
            "context": S.clean(context)[:280],
            "citing_title": S.clean(title)[:240],
            "citing_authors": S.clean(authors)[:240],
            "citing_url": f"https://arxiv.org/abs/{arxiv_id}",
            "cited_at": S.iso_date(pub_date) or None,
        }

    # 1. Explicit AI-venue URLs anywhere in the paper (body footnotes, tables, bibliography links)
    for u in all_urls:
        if target := _detect_direct_url(u, resolver, oai_folders):
            _add(target, "url", 1.0, f"Links {u}")

    # 2. Bibliography items (catches URL links inside bibitems AND title/slug/family/bare-ID references)
    for item in bibitems:
        raw = item.get("raw_text") or ""
        urls = item.get("urls") or []
        parsed = item.get("parsed") or {}
        if not urls and not AI_VENUE_HINT_RE.search(raw):
            continue

        matched_via_url = False
        for u in urls:
            if target := _detect_direct_url(u, resolver, oai_folders):
                _add(target, "bib_url", 1.0, raw)
                matched_via_url = True
        if matched_via_url:
            continue

        # Fall back to citations.Resolver (slug, OpenAI family, bare Hexagon/Palomar IDs, high-confidence title match)
        first_url = urls[0] if urls else None
        try:
            tid, turl, doi = C.canonical_target(url=first_url, doi=parsed.get("doi"), raw_text=raw)
            ref = {
                "citing_id": citing_key,
                "target_id": tid,
                "target_url": turl,
                "parsed": {**parsed, **({"doi": doi} if doi else {})},
                "raw_text": raw,
            }
            resolved_id, method, conf = resolver.resolve_one(ref)
        except ValueError:
            continue
        if not resolved_id or resolved_id not in resolver.by_id:
            continue
        tsrc = resolver.by_id[resolved_id]["source"]
        if tsrc not in AI_TARGET_SOURCES:
            continue
        # Guard title matches: require an explicit AI-venue hint in the bibitem so classic titles never false-match.
        if method in ("title_exact", "title_fuzzy") and not AI_VENUE_HINT_RE.search(raw):
            continue
        _add(resolved_id, method or "bib", conf, raw)

    return list(edges.values())


def extract_one_arxiv(
    arxiv_id: str,
    meta: dict[str, Any],
    resolver: C.Resolver,
    oai_folders: dict[str, str],
    *,
    refresh: bool = False,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Fetches arXiv HTML (or source fallback) for one candidate paper and returns (arxiv_id, mode, citation_rows)."""
    parsed_path = CACHE / "parsed" / f"{arxiv_id.replace('/', '_')}.json"
    if not refresh and parsed_path.exists():
        try:
            cached = json.loads(parsed_path.read_text())
            mode = cached.get("mode") or "none"
            rows = resolve_arxiv_ai_citations(
                arxiv_id, meta, cached.get("bibitems") or [], cached.get("urls") or [],
                resolver, oai_folders, extractor=mode,
            )
            return arxiv_id, mode, rows
        except (OSError, json.JSONDecodeError):
            pass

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

    # Persist compact parsed AI-relevant items + URLs so future re-resolutions need zero network calls.
    ai_bibs = [b for b in bibitems if b.get("urls") or AI_VENUE_HINT_RE.search(b.get("raw_text") or "")]
    ai_urls = [u for u in all_urls if AI_VENUE_HINT_RE.search(u) or "github.com" in u.lower()]
    parsed_path.parent.mkdir(parents=True, exist_ok=True)
    parsed_path.write_text(json.dumps({"mode": mode, "bibitems": ai_bibs, "urls": ai_urls}, ensure_ascii=False))

    rows = resolve_arxiv_ai_citations(arxiv_id, meta, ai_bibs, ai_urls, resolver, oai_folders, extractor=mode)
    return arxiv_id, mode, rows


# ---- Persistence & CLI ----


def upsert_citations(rows: list[dict[str, Any]], dry_run: bool) -> int:
    """Upserts discovered arXiv citation edges into open_index.citations (triggering citations_count refresh)."""
    if not rows:
        return 0
    if dry_run:
        return len(rows)
    from psycopg.types.json import Jsonb

    with store.conn().cursor() as cur:
        cur.execute(
            """
            INSERT INTO open_index.citations
              (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor,
               confidence, context, citing_title, citing_authors, citing_url, cited_at)
            SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor,
                   confidence, context, citing_title, citing_authors, citing_url, cited_at
            FROM jsonb_to_recordset(%s::jsonb) AS x(
              citing_key text, citing_id text, citing_source text, cited_id text, relation text,
              same_group boolean, extractor text, confidence real, context text,
              citing_title text, citing_authors text, citing_url text, cited_at date
            )
            ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
              citing_id      = coalesce(excluded.citing_id, open_index.citations.citing_id),
              citing_source  = CASE WHEN open_index.citations.citing_source = '' THEN excluded.citing_source ELSE open_index.citations.citing_source END,
              same_group     = excluded.same_group,
              confidence     = greatest(open_index.citations.confidence, excluded.confidence),
              context        = CASE WHEN open_index.citations.context = '' THEN excluded.context ELSE open_index.citations.context END,
              citing_title   = CASE WHEN open_index.citations.citing_title = '' THEN excluded.citing_title ELSE open_index.citations.citing_title END,
              citing_authors = CASE WHEN open_index.citations.citing_authors = '' THEN excluded.citing_authors ELSE open_index.citations.citing_authors END,
              citing_url     = CASE WHEN open_index.citations.citing_url = '' THEN excluded.citing_url ELSE open_index.citations.citing_url END,
              cited_at       = coalesce(excluded.cited_at, open_index.citations.cited_at)
            """,
            [Jsonb(rows)],
        )
    return len(rows)


def load_ai_resolver(candidate_arxiv_ids: Iterable[str] = ()) -> C.Resolver:
    """Loads only AI-research target records plus the candidate citing arXiv records (~11k rows vs 138k)."""
    citing_ids = [f"arxiv/{a}" for a in candidate_arxiv_ids]
    rows = store.conn().execute(
        """
        SELECT id, source, url, title, authors, family, published,
               coalesce(record->>'doi', ''), coalesce(record->>'repo', ''),
               coalesce(left(abstract, 240), '')
        FROM open_index.records
        WHERE source = ANY(%s) OR id = ANY(%s)
        """,
        [sorted(AI_TARGET_SOURCES), citing_ids],
    ).fetchall()
    return C.Resolver(rows)


def cmd_discover(args: argparse.Namespace) -> int:
    candidates: dict[str, dict[str, Any]] = {}
    if args.arxiv:
        for raw in args.arxiv.split(","):
            aid = C.strip_ver(raw.strip().removeprefix("arxiv/"))
            if aid:
                candidates[aid] = {"arxiv_id": aid, "title": "", "authors": "", "published": "", "via": ["manual"]}
    else:
        since = (dt.date.today() - dt.timedelta(days=args.days)).isoformat() if args.days else args.since
        if not args.skip_openalex:
            oa = discover_openalex_candidates(since=since, refresh=args.refresh)
            for aid, info in oa.items():
                candidates[aid] = info
            print(f"OpenAlex full-text: {len(oa)} arXiv candidates (since {since})", flush=True)
        if not args.skip_inspire:
            ins = discover_inspire_candidates(since=since, refresh=args.refresh)
            for aid, info in ins.items():
                if aid not in candidates:
                    candidates[aid] = info
                elif "inspire_ft" not in candidates[aid]["via"]:
                    candidates[aid]["via"].append("inspire_ft")
            print(f"INSPIRE full-text:  {len(ins)} arXiv candidates", flush=True)
        if not args.skip_local:
            loc = discover_local_arxiv_candidates(since=since)
            for aid, info in loc.items():
                if aid not in candidates:
                    candidates[aid] = info
                elif "local_abstract" not in candidates[aid]["via"]:
                    candidates[aid]["via"].append("local_abstract")
            print(f"Local arXiv abs:    {len(loc)} arXiv candidates", flush=True)

    resolver = load_ai_resolver(candidates.keys())
    oai_folders = build_openai_folder_map(resolver)

    ordered = sorted(candidates.items(), key=lambda kv: (kv[1].get("published") or "", kv[0]), reverse=True)
    if args.limit:
        ordered = ordered[: args.limit]

    print(f"Inspecting bibliographies for {len(ordered)} unique arXiv papers (workers={args.workers})...", flush=True)
    all_rows: list[dict[str, Any]] = []
    mode_counts: dict[str, int] = {}
    papers_with_edges = 0

    def _work(item: tuple[str, dict[str, Any]]) -> tuple[str, str, list[dict[str, Any]]]:
        return extract_one_arxiv(item[0], item[1], resolver, oai_folders, refresh=args.refresh)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for idx, (aid, mode, rows) in enumerate(pool.map(_work, ordered), 1):
            mode_counts[mode] = mode_counts.get(mode, 0) + 1
            if rows:
                papers_with_edges += 1
                all_rows.extend(rows)
            if idx % 100 == 0 or idx == len(ordered):
                print(f"  [{idx}/{len(ordered)}] modes={mode_counts} papers_citing_ai={papers_with_edges} edges={len(all_rows)}", flush=True)

    # Deduplicate by (citing_key, cited_id, relation) keeping highest confidence
    dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r in all_rows:
        k = (r["citing_key"], r["cited_id"], r["relation"])
        if k not in dedup or r["confidence"] > dedup[k]["confidence"]:
            dedup[k] = r
    final_rows = list(dedup.values())

    indep = sum(1 for r in final_rows if not r["same_group"])
    targets = len({r["cited_id"] for r in final_rows})
    print(f"\nResolved {len(final_rows)} arXiv->AI citation edges ({indep} independent) from {papers_with_edges} arXiv papers -> {targets} AI records.")

    # Upsert in chunks of 500 so Postgres triggers stay snappy
    written = 0
    for i in range(0, len(final_rows), 500):
        written += upsert_citations(final_rows[i : i + 500], dry_run=args.dry_run)
    action = "Would upsert" if args.dry_run else "Upserted"
    print(f"{action} {written} citation rows into open_index.citations.")
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    c = store.conn()
    print("=== Citations pointing to AI-research records, by citing_source ===")
    for row in c.execute(
        """
        SELECT c.citing_source, count(DISTINCT (c.citing_key, c.cited_id)) AS edges,
               count(DISTINCT c.citing_key) AS citing_works,
               count(DISTINCT c.cited_id) AS cited_records
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE r.source = ANY(%s) AND NOT c.same_group
        GROUP BY c.citing_source
        ORDER BY edges DESC
        """,
        [sorted(AI_TARGET_SOURCES)],
    ).fetchall():
        print(f"  {row[0] or '(none)':18s} edges={row[1]:5d}  citing_works={row[2]:5d}  cited_records={row[3]:5d}")

    print("\n=== Top 20 AI records by independent arXiv citations ===")
    for row in c.execute(
        """
        SELECT c.cited_id, count(DISTINCT c.citing_key) AS arxiv_cites, r.citations_count AS total_indep, r.title
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE r.source = ANY(%s) AND c.citing_source IN ('arxiv', 'doi') AND NOT c.same_group
        GROUP BY c.cited_id, r.citations_count, r.title
        ORDER BY arxiv_cites DESC, total_indep DESC
        LIMIT 20
        """,
        [sorted(AI_TARGET_SOURCES)],
    ).fetchall():
        print(f"  {row[1]:3d} arXiv / {row[2]:3d} total  {row[0]} — {(row[3] or '')[:60]}")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover", help="discover and extract arXiv citations to AI-research records")
    d.add_argument("--since", default="2026-08-01", help="earliest citing paper publication date (YYYY-MM-DD)")
    d.add_argument("--days", type=int, help="shortcut: discover papers published in the last N days (overrides --since)")
    d.add_argument("--arxiv", help="comma-separated arXiv IDs to inspect directly (skips search discovery)")
    d.add_argument("--limit", type=int, help="max candidate arXiv papers to inspect")
    d.add_argument("--workers", type=int, default=6, help="parallel bibliography fetchers")
    d.add_argument("--skip-openalex", action="store_true")
    d.add_argument("--skip-inspire", action="store_true")
    d.add_argument("--skip-local", action="store_true")
    d.add_argument("--refresh", action="store_true", help="bypass cached search/HTML results")
    d.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="summarize arXiv vs. AI-repo citations to AI records")
    args = ap.parse_args(list(argv) if argv is not None else None)
    return cmd_discover(args) if args.cmd == "discover" else cmd_stats(args)


if __name__ == "__main__":
    sys.exit(main())
