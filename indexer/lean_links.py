#!/usr/bin/env python3
"""Lean 4 formalization linker and CLI for Delphi (`open_index.reproductions`).

Collects Lean 4 formalization evidence across four streams:
1. `sync-curated` (`delphi.formal.curated`): primary-source-verified entries in `curated_formalizations.json`.
2. `sync-corpora` (`delphi.formal.corpora`): multi-package `formalization.yaml` monorepos (Formal Papers, LeanPool).
3. `sync` (this module):
   - Palomar registry entries and GitHub/Lean companions from `record->'formalized_by'`, `formalizations[]`,
     and `open_index.citations WHERE relation = 'formalizes'` (with live `formalization.yaml` epistemic checks).
   - Author-linked GitHub/GitLab/Codeberg repositories and arXiv ancillary files in arXiv comments/abstracts.

Usage:
    python3 indexer/lean_links.py sync [--since 2026-01-01] [--index-targets] [--dry-run]
    python3 indexer/lean_links.py sync-curated [--dry-run]
    python3 indexer/lean_links.py sync-corpora [--corpus all|formal-papers|lean-pool] [--years 2026,2025] [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

import delphi.core as CC
import delphi.db.citations as citation_db
import delphi.formal.corpora as FC
import delphi.formal.curated as FCUR
import delphi.manifests as RP

SYNC_TAG = "lean-links"
# Re-exported constants & builders for callers and unit tests.
CURATED_SYNC_TAG = FCUR.CURATED_SYNC_TAG
CURATED_MANIFEST = FCUR.CURATED_MANIFEST
FORMAL_PAPERS_SYNC_TAG = FC.FORMAL_PAPERS_SYNC_TAG
LEAN_POOL_SYNC_TAG = FC.LEAN_POOL_SYNC_TAG
PAPER_SOURCES = CC.PAPER_SOURCES
build_formal_paper_report = FC.build_formal_paper_report
build_lean_pool_report = FC.build_lean_pool_report

ARXIV_NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_PAGE = 500

# A Lean mention strong enough to stand on its own (bare "lean" is also an ordinary English word).
STRONG_LEAN_RE = re.compile(
    r"\blean\s?4\b|\bmathlib4?\b|\blean\s+(?:formali[sz]ation|formali[sz]ed|proof|proofs|code|project|"
    r"repository|development|verification|verified|files?|sources?|library|certificates?|encodings?|checks?|"
    r"companion|illustration|ancillary)\b|\blean\s*/\s*coq\s+formal\s+checks\b|"
    r"\b(?:formali[sz]ed|formali[sz]ation|verified|checked|proved|proven)\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\blean\s+(?:theorem\s+)?prover\b",
    re.I,
)
DECLARED_LEAN_RE = re.compile(
    r"\blean\s?4?\s+(?:formali[sz]ation|verification|proofs?|sources?|files?|certificates?|encodings?|checks)\b|"
    r"\b(?:formali[sz]ed|formali[sz]ation|verified|checked|proved|proven)\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\bwe\s+(?:\w+\s+){0,3}formali[sz]\w*\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\bmachine[- ]check(?:ed|s|ing)?\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\b(?:full\s+)?generated\s+lean\s+code\b",
    re.I,
)
ANY_LEAN_RE = re.compile(r"\blean\b|\bmathlib\b", re.I)
FORMALIZATION_CONTEXT_RE = re.compile(r"\bformali[sz](?:ation|ed)\b", re.I)
REPO_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(github\.com|gitlab\.com|codeberg\.org)/"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)((?:/(?:-/)?(?:tree|blob|pull|commit|commits)/[^\s,;)\]}>\"']+)?)",
    re.I,
)
ANCILLARY_RE = re.compile(r"\bancillary\b|\banc/", re.I)
SKIP_OWNERS = frozenset({"leanprover", "leanprover-community", "lean-forward", "lean-dojo"})
# Statement-only catalogs, blanket library root manifests, and multi-package corpora handled by `sync-corpora`.
SKIP_REPOS = frozenset({
    "google-deepmind/formal-conjectures",
    "n1stal/conjecture-lab",
    "ajt60gaibb/openproblemsinnla",
    "facebookresearch/atlas-lean",
    "leanpool/lean-pool",
    "openai/math",
})


def _is_skipped_repo(slug: str) -> bool:
    low = (slug or "").lower()
    return low in SKIP_REPOS or low.startswith("google-deepmind/formal-papers")
SKIP_TARGET_IDS = RP.SKIP_FORMALIZE_TARGETS
PLATFORM_LABELS = {
    "palomar": "Palomar",
    "github": "GitHub",
    "gitlab": "GitLab",
    "codeberg": "Codeberg",
    "arxiv-anc": "arXiv ancillary files",
    "lean": "Lean repository",
}


def _clean(value: Any, limit: int = 240) -> str:
    return CC.clean_text(value, limit)


_strip_version = CC.strip_arxiv_version


def extract_artifacts(text: str, arxiv_id: str = "", *, context: str = "") -> list[dict[str, Any]]:
    """Finds Lean formalization artifacts (repository URLs, arXiv ancillary files) in an arXiv comment/abstract.

    Each artifact carries `strong=True` when the text or supplied paper context has an unambiguous Lean mention;
    callers confirm weak ones (bare "Lean") against the repository's language statistics before trusting them.
    """
    text = str(text or "")
    context = str(context or text)
    if not ANY_LEAN_RE.search(context) and not FORMALIZATION_CONTEXT_RE.search(context):
        return []
    strong = bool(STRONG_LEAN_RE.search(context))
    declared = bool(DECLARED_LEAN_RE.search(context))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in REPO_URL_RE.finditer(text):
        host, owner, name, sub = m.group(1).lower(), m.group(2), m.group(3), m.group(4) or ""
        name = re.sub(r"\.git$", "", name.rstrip("."))
        sub = sub.rstrip(".")
        slug = f"{owner}/{name}".lower()
        proof_subpath = bool(re.search(r"^/(?:pull|commit|commits)/", sub, re.I))
        if not name or owner.lower() in SKIP_OWNERS or (slug in SKIP_REPOS and not proof_subpath):
            continue
        platform = host.split(".", 1)[0]
        key = f"{platform}:{owner.lower()}/{name.lower()}"
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "platform": platform,
            "repo": f"{owner}/{name}",
            "url": f"https://{host}/{owner}/{name}{sub}",
            "key": key,
            "strong": strong,
            "declared": declared,
        })
    ancillary_sources = bool(STRONG_LEAN_RE.search(text) or re.search(r"\bsources?\b", text, re.I))
    if arxiv_id and strong and ancillary_sources and ANCILLARY_RE.search(text):
        aid = _strip_version(arxiv_id)
        out.append({
            "platform": "arxiv-anc",
            "repo": "",
            "url": f"https://arxiv.org/src/{aid}/anc",
            "key": f"arxiv-anc:{aid}",
            "strong": True,
            "declared": declared,
        })
    return out


def arxiv_query(since: dt.date, until: dt.date) -> str:
    """arXiv API search query for Lean mentions and formalization links whose repositories confirm Lean."""
    fields = "co:lean OR co:mathlib OR co:formalization OR co:formalisation OR co:formalized OR co:formalised OR ti:lean OR ti:mathlib OR abs:lean OR abs:mathlib"
    return f"({fields}) AND submittedDate:[{since:%Y%m%d}0000 TO {until:%Y%m%d}2359]"


def parse_arxiv_feed(xml_text: str) -> tuple[int, list[dict[str, str]]]:
    """Parses one arXiv API Atom page into (total hits, [{id, title, comment, summary, published}])."""
    root = ET.fromstring(xml_text)
    total = int(root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults", "0") or 0)
    rows: list[dict[str, str]] = []
    for e in root.findall("a:entry", ARXIV_NS):
        raw_id = (e.findtext("a:id", "", ARXIV_NS) or "").strip()
        if "/api/errors" in raw_id or e.find("a:title", ARXIV_NS) is None:
            continue
        rows.append({
            "id": _strip_version(raw_id.rsplit("/abs/", 1)[-1]),
            "title": _clean(e.findtext("a:title", "", ARXIV_NS), 300),
            "comment": _clean(e.findtext("x:comment", "", ARXIV_NS), 2000),
            "summary": _clean(e.findtext("a:summary", "", ARXIV_NS), 4000),
            "published": (e.findtext("a:published", "", ARXIV_NS) or "")[:10],
        })
    return total, rows


def fetch_arxiv_candidates(since: dt.date, until: dt.date, *, max_results: int = 6000) -> tuple[list[dict[str, str]], bool]:
    """Pages through the arXiv API; returns (entries, complete) where complete=False on any failed page."""
    import delphi.sources as S

    query = urllib.parse.quote(arxiv_query(since, until), safe=":()[]")
    start, total, out = 0, max_results, []
    while start < min(total, max_results):
        params = f"search_query={query}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={ARXIV_PAGE}"
        page: list[dict[str, str]] = []
        for attempt in range(3):
            try:
                total, page = parse_arxiv_feed(S.get(f"{ARXIV_API}?{params}", cache=False).decode("utf-8", "replace"))
            except Exception as exc:  # noqa: BLE001
                print(f"lean-links: arXiv page {start} failed ({exc}); retrying")
                page = []
            if page or start >= total:
                break
            time.sleep(5 * (attempt + 1))
        if not page:
            return out, start >= total
        out.extend(page)
        start += len(page)
        time.sleep(3)
    return out, start >= total


def github_is_lean(repo: str) -> bool | None:
    """True/False from GitHub's language statistics; None when the API is unavailable."""
    langs = CC.cached_json(f"https://api.github.com/repos/{repo}/languages", "lean-links-languages")
    if langs is None:
        return None
    return isinstance(langs, dict) and "Lean" in langs


def _github_raw_url(blob_url: str) -> str:
    m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", (blob_url or "").strip())
    if not m:
        return ""
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}/{m.group(4)}"


def _github_subpath(url: str) -> str:
    """Extracts a directory subpath from a GitHub /tree/<branch>/<dir> or /blob/<branch>/<dir>/<file> URL."""
    m = re.match(r"https?://github\.com/[^/]+/[^/]+/(?:tree|blob)/[^/]+/(.+)$", (url or "").strip())
    if not m:
        return ""
    sub = m.group(1).strip("/")
    if "/blob/" in (url or "") and "." in sub.rsplit("/", 1)[-1]:
        sub = sub.rsplit("/", 1)[0] if "/" in sub else ""
    return sub


def fetch_formalization_yaml(repo: str, evidence_url: str = "") -> str:
    """Fetches cached formalization.yaml from an evidence blob URL, subproject path, repo root, or lean/ folder."""
    urls: list[str] = []
    if evidence_url and evidence_url.rstrip("/").endswith("formalization.yaml"):
        raw = _github_raw_url(evidence_url)
        if raw:
            urls.append(raw)
    elif repo:
        bm = re.match(r"https?://github\.com/[^/]+/[^/]+/(?:tree|blob)/([^/]+)/", (evidence_url or "").strip())
        branch_hint = bm.group(1) if bm else ""
        branches = list(dict.fromkeys(([branch_hint] if branch_hint else []) + ["main", "master"]))
        subpath = _github_subpath(evidence_url)
        if subpath:
            sub_branches = [branch_hint] if branch_hint else ["main", "master"]
            for br in sub_branches:
                urls.append(f"https://raw.githubusercontent.com/{repo}/{br}/{subpath}/formalization.yaml")
            top = subpath.split("/", 1)[0]
            if top != subpath:
                for br in sub_branches:
                    urls.append(f"https://raw.githubusercontent.com/{repo}/{br}/{top}/formalization.yaml")
        # Always retain repo-root and lean/ fallbacks so source-file URLs (e.g. /blob/main/Solution/Basic.lean)
        # still resolve a root formalization.yaml idempotently on subsequent syncs.
        for br in branches:
            urls.append(f"https://raw.githubusercontent.com/{repo}/{br}/formalization.yaml")
        urls.append(f"https://raw.githubusercontent.com/{repo}/{branches[0]}/lean/formalization.yaml")
        if branches[0] != "main":
            urls.append(f"https://raw.githubusercontent.com/{repo}/main/lean/formalization.yaml")
    for u in dict.fromkeys(urls):
        txt = CC.cached_text(u, "lean-links-yaml", timeout=8)
        if txt and ("sources:" in txt or "project:" in txt):
            return txt
    return ""


def comment_evidence(entries: Iterable[dict[str, str]], *, lean_check=github_is_lean, workers: int = 6) -> list[dict[str, Any]]:
    """Turns arXiv comment/abstract hits into confirmed (target_id, artifact) link candidates."""
    pending: list[tuple[dict[str, str], dict[str, Any], str]] = []
    for e in entries:
        tid = f"arxiv/{e['id']}"
        if tid in SKIP_TARGET_IDS:
            continue
        context = "\n".join(e.get(field) or "" for field in ("title", "comment", "summary"))
        for field in ("comment", "summary"):
            for art in extract_artifacts(e.get(field) or "", e["id"], context=context):
                pending.append((e, art, field))
    gh_repos = sorted({a["repo"] for _, a, _ in pending if a["platform"] == "github"})
    with ThreadPoolExecutor(max_workers=workers) as pool:
        lean_by_repo = dict(zip(gh_repos, pool.map(lean_check, gh_repos)))
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for e, art, field in pending:
        confirmed = lean_by_repo.get(art["repo"]) if art["platform"] == "github" else None
        if not art["declared"] and (confirmed is False or (confirmed is None and not art["strong"])):
            continue
        tid = f"arxiv/{e['id']}"
        if (tid, art["key"]) in seen:
            continue
        seen.add((tid, art["key"]))
        out.append({
            **art,
            "target_id": tid,
            "evidence": f"arxiv-{field}",
            "evidence_text": _clean(e.get(field) or "", 300),
            "lean_confirmed": bool(confirmed),
        })
    return out


def _palomar_entry_url(record_id: str) -> str:
    return f"https://palomar-registry.org/entry?id={urllib.parse.quote(record_id.split('/', 1)[-1], safe='')}"


def _repo_key(url: str) -> str:
    m = REPO_URL_RE.search(url or "")
    if not m:
        return ""
    name = re.sub(r"\.git$", "", m.group(3))
    return f"{m.group(1).lower().split('.', 1)[0]}:{m.group(2).lower()}/{name.lower()}"


def _repo_slug(url: str) -> str:
    m = REPO_URL_RE.search(url or "")
    if not m:
        return ""
    name = re.sub(r"\.git$", "", m.group(3))
    return f"{m.group(2)}/{name}"


def companion_formalizes_target(formalizes: Any, target_id: str) -> bool:
    """False only when the companion lists the target with a weaker relation (e.g. Palomar `adapts`)."""
    if not isinstance(formalizes, list):
        return True
    rels = [str(f.get("relationship") or "formalizes") for f in formalizes if isinstance(f, dict) and f.get("record") == target_id]
    return not rels or "formalizes" in rels


def _yaml_hint_url(ev: dict[str, Any]) -> str:
    if ev.get("yaml_url"):
        return str(ev["yaml_url"])
    url = str(ev.get("url") or "")
    return url if _github_subpath(url) else ""


def enrich_yaml_citation_evidence(
    evidence: list[dict[str, Any]],
    *,
    yaml_fetch=fetch_formalization_yaml,
    workers: int = 8,
) -> list[dict[str, Any]]:
    """Validates GitHub/Lean formalization evidence against live formalization.yaml in parallel and upgrades verified ones."""
    keys_to_fetch: list[tuple[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()
    for ev in evidence:
        if ev.get("platform") not in ("github", "lean"):
            continue
        repo = ev.get("repo") or ""
        ev_url = _yaml_hint_url(ev)
        ck = (repo.lower(), ev_url)
        if (repo or ev_url) and ck not in seen_keys:
            seen_keys.add(ck)
            keys_to_fetch.append((repo, ev_url))

    def _load(pair: tuple[str, str]) -> tuple[tuple[str, str], tuple[dict[str, Any], list[dict[str, Any]]]]:
        repo, ev_url = pair
        txt = yaml_fetch(repo, ev_url)
        meta = RP.parse_formalization_yaml_meta(txt) if txt else {}
        refs = RP.parse_formalization_yaml_refs(txt, evidence_url=ev_url) if txt else []
        return (repo.lower(), ev_url), (meta, refs)

    cache: dict[tuple[str, str], tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    if keys_to_fetch:
        if workers <= 1 or len(keys_to_fetch) == 1:
            for pair in keys_to_fetch:
                ck, val = _load(pair)
                cache[ck] = val
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for ck, val in pool.map(_load, keys_to_fetch):
                    cache[ck] = val

    out: list[dict[str, Any]] = []
    for ev in evidence:
        if ev.get("platform") not in ("github", "lean"):
            out.append(ev)
            continue
        repo = ev.get("repo") or ""
        ev_url = _yaml_hint_url(ev)
        ck = (repo.lower(), ev_url)
        meta, refs = cache.get(ck, ({}, []))
        if meta:
            if meta.get("role") in RP.STATEMENT_ONLY_ROLES:
                continue
            tid = ev["target_id"]
            matching_rels = [r["relation"] for r in refs if r.get("target_id") == tid]
            if matching_rels and "formalizes" not in matching_rels:
                continue
            formalizes_tids = {r["target_id"] for r in refs if r.get("relation") == "formalizes" and r.get("target_id")}
            target_confirmed = (
                tid in formalizes_tids
                or (not formalizes_tids and ev.get("evidence") in ("formalizes-citation", "companion-record"))
            )
            ev = dict(ev)
            if meta.get("verified_by_yaml") and target_confirmed:
                ev["checked"] = True
                ev["yaml_verified"] = True
            if meta.get("review_status"):
                ev["review_status"] = meta["review_status"]
            if meta.get("models"):
                ev["models"] = meta["models"]
            if meta.get("extra_axioms"):
                ev["extra_axioms"] = meta["extra_axioms"]
            per_t = (meta.get("per_target") or {}).get(tid) or {}
            if per_t.get("location"):
                ev["location"] = per_t["location"]
            if per_t.get("audit_url") or meta.get("audit_url"):
                ev["audit_url"] = per_t.get("audit_url") or meta.get("audit_url")
            if per_t.get("file") and repo:
                bm = re.search(r"github\.com/[^/]+/[^/]+/(?:tree|blob)/([^/]+)/", str(ev_url or ev.get("url") or ""))
                branch = bm.group(1) if bm else "main"
                ev["url"] = f"https://github.com/{repo}/blob/{branch}/{per_t['file']}"
                ev["artifact_label"] = per_t["file"].rsplit("/", 1)[-1]
            goals = list(per_t.get("declarations") or []) or [
                mr["declaration"] for mr in (meta.get("main_results") or []) if mr.get("declaration")
            ]
            if goals:
                ev["goal_titles"] = goals[:5]
        out.append(ev)
    return out


def _companion_ev(
    tid: str,
    cid: str,
    csrc: str,
    curl: str,
    crepo: str,
    cverified: bool,
    ctitle: str,
    commit: str,
    *,
    evidence: str,
    yaml_url: str = "",
) -> dict[str, Any] | None:
    slug = _repo_slug(crepo or curl).lower()
    if _is_skipped_repo(slug):
        return None
    if csrc == "palomar":
        return {
            "target_id": tid, "platform": "palomar", "repo": _repo_slug(crepo or curl),
            "url": _palomar_entry_url(cid), "key": _repo_key(crepo or curl) or f"palomar:{cid}",
            "source_record_id": cid, "title": _clean(ctitle, 140), "checked": bool(cverified),
            "evidence": "palomar", "commit": commit, "lean_confirmed": True,
        }
    url = curl if (csrc == "lean" and curl) else (crepo or curl)
    if not url:
        return None
    owner = slug.split("/", 1)[0] if "/" in slug else ""
    if evidence == "formalizes-citation" and owner in SKIP_OWNERS:
        return None
    sub = _github_subpath(url)
    base_key = _repo_key(url) or f"record:{cid}"
    key = f"{base_key}/{sub.lower()}" if (csrc == "lean" and sub) else base_key
    return {
        "target_id": tid,
        "platform": "github" if "github.com" in url else "lean",
        "repo": _repo_slug(url),
        "url": url,
        "key": key,
        "source_record_id": cid,
        "title": _clean(ctitle, 140),
        "evidence": evidence,
        **({"yaml_url": yaml_url} if yaml_url else {}),
        "lean_confirmed": True,
    }


def non_arxiv_paper_evidence(
    c: Any,
    *,
    lean_check=github_is_lean,
    workers: int = 6,
) -> list[dict[str, Any]]:
    """Scans indexed non-arXiv papers (Hexagon, aiXiv.online, OpenAI Math) for unlinked Lean GitHub repositories."""
    rows = c.execute(
        """
        SELECT id, source, coalesce(title, ''), coalesce(url, ''),
               coalesce(record->>'repo', ''), coalesce(record->>'summary', '')
        FROM open_index.records
        WHERE NOT gone AND NOT formalized
          AND source IN ('hexagon', 'aixiv-online', 'openai-math')
          AND id <> ALL(%s)
          AND (
            coalesce(record->>'repo', '') ILIKE '%%github.com/%%'
            OR (coalesce(record->>'summary', '') ~* '\\yLean\\s*4?\\y' AND coalesce(record->>'summary', '') ILIKE '%%github.com/%%')
            OR coalesce(title, '') ~* '\\yLean\\s*4?\\s+formali[sz]ation\\y'
          )
        """,
        [list(SKIP_TARGET_IDS)],
    ).fetchall()

    pending: list[tuple[str, dict[str, Any], str]] = []
    seen_pending: set[tuple[str, str]] = set()
    for tid, psrc, title, purl, repo_url, summary in rows:
        own_slug = _repo_slug(purl).lower()
        context = f"{title}\n{summary}"
        if repo_url and REPO_URL_RE.search(repo_url):
            m = REPO_URL_RE.search(repo_url)
            slug = _repo_slug(repo_url).lower()
            if m and m.group(2).lower() not in SKIP_OWNERS and not _is_skipped_repo(slug) and slug != own_slug:
                k = (tid, _repo_key(repo_url))
                if k not in seen_pending:
                    seen_pending.add(k)
                    pending.append((
                        tid,
                        {
                            "platform": m.group(1).lower().split(".", 1)[0],
                            "repo": _repo_slug(repo_url),
                            "url": repo_url,
                            "key": _repo_key(repo_url),
                            "strong": bool(STRONG_LEAN_RE.search(context)),
                            "declared": False,
                        },
                        f"{psrc}-repo",
                    ))
        for art in extract_artifacts(summary, "", context=context):
            if own_slug and art["repo"].lower() == own_slug:
                continue
            k = (tid, art["key"])
            if k not in seen_pending:
                seen_pending.add(k)
                pending.append((tid, art, f"{psrc}-summary"))

    repo_by_key = {art["repo"].lower(): art["repo"] for _, art, _ in pending if art["platform"] == "github" and art.get("repo")}
    gh_repos = sorted(repo_by_key.items())
    if gh_repos:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            checked = pool.map(lean_check, (repo for _, repo in gh_repos))
            lean_by_repo = {key: result for (key, _), result in zip(gh_repos, checked)}
    else:
        lean_by_repo = {}

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for tid, art, ev_kind in pending:
        confirmed = lean_by_repo.get(art["repo"].lower()) if art["platform"] == "github" else None
        # For bare repo fields without Lean mention in text, strictly require GitHub language stats to confirm Lean.
        if ev_kind.endswith("-repo"):
            if confirmed is not True:
                continue
        elif not art.get("declared") and (confirmed is False or (confirmed is None and not art.get("strong"))):
            continue
        if (tid, art["key"]) in seen:
            continue
        seen.add((tid, art["key"]))
        out.append({
            **art,
            "target_id": tid,
            "evidence": ev_kind,
            "lean_confirmed": bool(confirmed),
        })
    return out


def db_evidence(c: Any, since: dt.date | None = None, *, check_yaml: bool = True) -> list[dict[str, Any]]:
    """Existing companion links: `formalized_by`, `palomar`/`lean` `formalizes[]`, `citations WHERE relation = 'formalizes'`, and `formalizations[]`."""
    del since  # DB links cover all eras; `since` scopes only the arXiv API scan window.
    out: list[dict[str, Any]] = []

    # 1. Palomar / GitHub / Lean records referenced in `p.record->'formalized_by'`
    rows = c.execute(
        """
        SELECT p.id, comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''), comp.verified,
               comp.title, comp.record->'formalizes', coalesce(comp.record->>'commit', '')
        FROM open_index.records p
        CROSS JOIN LATERAL jsonb_array_elements(
          CASE WHEN jsonb_typeof(p.record->'formalized_by') = 'array' THEN p.record->'formalized_by' ELSE '[]'::jsonb END
        ) b
        JOIN open_index.records comp ON comp.id = b->>'id'
        WHERE p.source = ANY(%s) AND NOT p.gone AND p.id <> ALL(%s) AND p.record ? 'formalized_by'
          AND NOT comp.gone AND comp.source IN ('palomar', 'github', 'lean')
        """,
        [list(PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, cid, csrc, curl, crepo, cverified, ctitle, cforms, commit in rows:
        if not companion_formalizes_target(cforms, tid):
            continue
        ev = _companion_ev(tid, cid, csrc, curl, crepo, cverified, ctitle, commit, evidence="companion-record")
        if ev:
            out.append(ev)

    # 1b. Direct `record->'formalizes'` declarations on Palomar, Lean, and GitHub records (catches entries before `index.py build` populates `formalized_by`).
    rows = c.execute(
        """
        SELECT comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''), comp.verified,
               comp.title, comp.record->'formalizes', coalesce(comp.record->>'commit', '')
        FROM open_index.records comp
        WHERE NOT comp.gone AND comp.source IN ('palomar', 'lean', 'github')
          AND jsonb_typeof(comp.record->'formalizes') = 'array'
          AND jsonb_array_length(comp.record->'formalizes') > 0
        """
    ).fetchall()
    for cid, csrc, curl, crepo, cverified, ctitle, cforms, commit in rows:
        for item in cforms or []:
            if not isinstance(item, dict):
                continue
            rel = str(item.get("relationship") or "formalizes").strip().lower()
            if rel and rel != "formalizes":
                continue
            tid = str(item.get("record") or "").strip()
            if not tid:
                ident = str(item.get("identifier") or item.get("url") or "").strip()
                if ident:
                    resolved, _, _ = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=ident)
                    tid = resolved or ""
            if not tid or tid in SKIP_TARGET_IDS or tid.split("/", 1)[0] not in PAPER_SOURCES:
                continue
            ev = _companion_ev(tid, cid, csrc, curl, crepo, cverified, ctitle, commit, evidence="companion-record")
            if ev:
                out.append(ev)

    # 2. `open_index.citations WHERE relation = 'formalizes'` from Palomar, GitHub, and Lean repositories
    rows = c.execute(
        """
        SELECT DISTINCT ON (c.cited_id, c.citing_id)
               c.cited_id, comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''),
               comp.verified, comp.title, comp.record->'formalizes',
               coalesce(comp.record->>'commit', ''), coalesce(c.evidence_url, ''), coalesce(c.extractor, '')
        FROM open_index.citations c
        JOIN open_index.records comp ON comp.id = c.citing_id AND NOT comp.gone
        JOIN open_index.records p ON p.id = c.cited_id AND NOT p.gone
        WHERE c.relation = 'formalizes'
          AND comp.source IN ('palomar', 'github', 'lean')
          AND p.source = ANY(%s)
          AND p.id <> ALL(%s)
        ORDER BY c.cited_id, c.citing_id, (c.evidence_url IS NULL), c.extractor
        """,
        [list(PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, cid, csrc, curl, crepo, cverified, ctitle, cforms, commit, ev_url, extractor in rows:
        if not companion_formalizes_target(cforms, tid):
            continue
        ev = _companion_ev(
            tid, cid, csrc, curl, crepo, cverified, ctitle, commit,
            evidence="formalizes-citation",
            yaml_url=ev_url if extractor == "formalization_yaml" else "",
        )
        if ev:
            out.append(ev)

    # 3. Lean repositories attached directly to formalized papers (`repo`, non-Prove2me `formalizations[]`).
    rows = c.execute(
        """
        SELECT p.id, p.source, coalesce(p.url, ''), coalesce(p.record->>'repo', ''),
               CASE WHEN jsonb_typeof(p.record->'formalizations') = 'array' THEN p.record->'formalizations' ELSE '[]'::jsonb END
        FROM open_index.records p
        WHERE p.source = ANY(%s) AND NOT p.gone AND p.formalized AND p.id <> ALL(%s)
        """,
        [list(PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, psrc, purl, repo, forms in rows:
        own_slug = _repo_slug(purl).lower()
        for url in [repo, *[str(u) for u in forms or []]]:
            if not url or "prove2.me/" in url or "palomar-registry.org" in url or not REPO_URL_RE.search(url):
                continue
            m = REPO_URL_RE.search(url)
            slug = _repo_slug(url).lower()
            if m.group(2).lower() in SKIP_OWNERS or _is_skipped_repo(slug):
                continue
            if own_slug and slug == own_slug and psrc != "arxiv":
                continue
            out.append({
                "target_id": tid, "platform": m.group(1).lower().split(".", 1)[0], "repo": f"{m.group(2)}/{m.group(3)}",
                "url": url, "key": _repo_key(url), "evidence": "record-link", "lean_confirmed": True,
            })

    return enrich_yaml_citation_evidence(out) if check_yaml else out


def build_reports(evidence: Iterable[dict[str, Any]], record_ids: set[str]) -> list[dict[str, Any]]:
    """Merges evidence per (paper, repository) into reproduction rows; Palomar/YAML-checked evidence wins."""
    rank = {
        "palomar": 0,
        "formalizes-citation": 1,
        "companion-record": 2,
        "record-link": 3,
        "hexagon-repo": 4,
        "aixiv-online-repo": 4,
        "openai-math-repo": 4,
        "arxiv-comment": 4,
        "hexagon-summary": 5,
        "aixiv-online-summary": 5,
        "openai-math-summary": 5,
        "arxiv-summary": 5,
    }
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    sources_by_key: dict[tuple[str, str], list[str]] = {}
    for ev in sorted(evidence, key=lambda e: (rank.get(e.get("evidence", ""), 9), not e.get("checked"))):
        k = (ev["target_id"], ev.get("key") or ev["url"])
        sources_by_key.setdefault(k, [])
        if ev.get("evidence") and ev["evidence"] not in sources_by_key[k]:
            sources_by_key[k].append(ev["evidence"])
        if k in merged:
            if ev.get("evidence_text") and not merged[k].get("evidence_text"):
                merged[k]["evidence_text"] = ev["evidence_text"]
            if ev.get("checked") and not merged[k].get("checked"):
                merged[k]["checked"] = True
                for field in ("yaml_verified", "goal_titles", "review_status", "location", "audit_url", "artifact_label"):
                    if ev.get(field):
                        merged[k][field] = ev[field]
                if ev.get("artifact_label") and ev.get("url"):
                    merged[k]["url"] = ev["url"]
            continue
        merged[k] = dict(ev)

    reports: list[dict[str, Any]] = []
    for k, ev in merged.items():
        platform = ev["platform"]
        checked = bool(ev.get("checked"))
        repo = ev.get("repo") or ""
        gh_id = f"github/{repo.replace('/', '__')}" if platform == "github" and repo else ""
        source_record_id = ev.get("source_record_id") or (gh_id if gh_id in record_ids else None)
        label = PLATFORM_LABELS.get(platform, platform)
        if platform == "palomar":
            subject = f"Palomar entry “{ev['title']}”" if ev.get("title") else "Palomar entry"
            coverage = (f"{subject}: Lean 4 proof kernel-checked at a pinned commit" if checked
                        else f"{subject}: Lean 4 formalization registered, not yet kernel-checked")
            artifact_label = "Palomar entry"
        elif platform == "arxiv-anc":
            coverage = "Lean 4 formalization in the paper's arXiv ancillary files (not independently checked)"
            artifact_label = "Ancillary Lean files"
        elif checked and ev.get("yaml_verified"):
            rv = ev.get("review_status") or "comparator"
            loc = f"{ev['location']}: " if ev.get("location") else ""
            coverage = f"{loc}Lean 4 formalization in {repo or label} (0 sorries, standard axioms; {rv})"
            artifact_label = str(ev.get("artifact_label") or "Lean proof")
        else:
            loc = f"{ev['location']}: " if ev.get("location") else ""
            coverage = f"{loc}Author-linked Lean 4 formalization in {repo or label} (not independently checked)"
            artifact_label = str(ev.get("artifact_label") or "Lean source")

        metrics: dict[str, Any] = {
            "kind": "formal",
            "sync": SYNC_TAG,
            "platform": platform,
            "platform_label": repo if platform in ("github", "gitlab", "codeberg") and repo else label,
            "status": "checked" if checked else "linked",
            "artifact_label": artifact_label,
            "evidence": sources_by_key.get(k) or [],
        }
        for field in ("repo", "commit", "evidence_text", "goal_titles", "review_status", "models", "audit_url"):
            if ev.get(field):
                metrics[field] = ev[field]
        if checked and ev.get("yaml_verified"):
            metrics["audited"] = True
        reports.append({
            "target_id": ev["target_id"],
            "source_record_id": source_record_id,
            "artifact_url": ev["url"],
            "coverage": _clean(coverage, 240),
            "outcome": "reproduced" if checked else "partial",
            "verified": checked,
            "metrics": metrics,
        })
    return reports


def cmd_sync(args: argparse.Namespace) -> int:
    import delphi.db.store as store

    CC.set_github_token(CC.active_github_token() or CC.github_token())
    today = dt.date.today()
    since = dt.date.fromisoformat(args.since) if args.since else dt.date(today.year, 1, 1)
    dry_run = bool(args.dry_run)
    c = store.conn()

    hits, complete = ([], True) if args.skip_arxiv else fetch_arxiv_candidates(since, today, max_results=args.max_results)
    print(f"lean-links: {len(hits)} arXiv papers since {since} mention Lean/Mathlib (complete={complete})", flush=True)
    evidence = (
        comment_evidence(hits)
        + non_arxiv_paper_evidence(c)
        + db_evidence(c, since, check_yaml=False)
    )

    target_ids = sorted({e["target_id"] for e in evidence})
    indexed = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [target_ids]).fetchall()}
    promoted = 0
    missing = [t[6:] for t in target_ids if t.startswith("arxiv/") and t not in indexed and t not in SKIP_TARGET_IDS]
    if args.index_targets and missing:
        from delphi.citations.external.arxiv_promote import promote_arxiv_targets

        promoted_items = promote_arxiv_targets(
            c,
            missing[: args.index_limit],
            added_by="harvest:lean-formalization-target",
            dry_run=dry_run,
        )
        promoted = len(promoted_items)
        indexed.update(item["id"] for item in promoted_items)

    gh_ids = sorted({f"github/{e['repo'].replace('/', '__')}" for e in evidence if e.get("platform") == "github" and e.get("repo")})
    record_ids = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [gh_ids]).fetchall()}
    existing_rich = citation_db.existing_rich_formal_pairs(c, fallback_syncs=(SYNC_TAG,))
    # Avoid fetching formalization.yaml for unindexed targets, entries already covered by richer syncs, or verified Palomar keys.
    palomar_checked_keys = {
        (e["target_id"], e.get("key") or e["url"])
        for e in evidence
        if e.get("platform") == "palomar" and e.get("checked")
    }
    indexed_evidence = [e for e in evidence if e["target_id"] in indexed]
    if not getattr(args, "skip_yaml", False):
        to_enrich: list[dict[str, Any]] = []
        passthrough: list[dict[str, Any]] = []
        for e in indexed_evidence:
            k = (e["target_id"], e.get("key") or e["url"])
            srid = e.get("source_record_id") or (
                f"github/{e['repo'].replace('/', '__')}" if e.get("platform") == "github" and e.get("repo") else None
            )
            if (
                e.get("platform") not in ("github", "lean")
                or k in palomar_checked_keys
                or (srid and (e["target_id"], srid) in existing_rich)
            ):
                passthrough.append(e)
            else:
                to_enrich.append(e)
        indexed_evidence = passthrough + enrich_yaml_citation_evidence(to_enrich, workers=12)

    reports = [
        r for r in build_reports(indexed_evidence, record_ids)
        if r["target_id"] in indexed and (not r["source_record_id"] or (r["target_id"], r["source_record_id"]) not in existing_rich)
    ]
    skipped = len({e["target_id"] for e in evidence} - indexed)

    emitted = {(rep["target_id"], rep["artifact_url"]) for rep in reports}
    formal_pairs = [(rep["target_id"], rep["artifact_url"], bool(rep["verified"])) for rep in reports]
    patched = pruned = 0

    if dry_run:
        for rep in reports:
            print(f"  [dry-run] {rep['target_id']} <- {rep['artifact_url']} ({rep['metrics']['status']})")
    else:
        with c.cursor() as cur:
            if reports:
                citation_db.upsert_reproductions(reports, cursor=cur, only_overwrite_sync=SYNC_TAG)
                patched = store.add_record_formalizations(cur, formal_pairs)
            if complete and not args.skip_arxiv:
                existing = cur.execute(
                    """
                    SELECT rep.target_id, rep.artifact_url
                    FROM open_index.reproductions rep JOIN open_index.records r ON r.id = rep.target_id
                    WHERE rep.metrics->>'sync' = %s AND (r.source <> 'arxiv' OR r.published >= %s)
                    """,
                    [SYNC_TAG, since],
                ).fetchall()
                for tid, url in existing:
                    if (tid, url) not in emitted:
                        cur.execute(
                            "DELETE FROM open_index.reproductions WHERE metrics->>'sync' = %s AND target_id = %s AND artifact_url = %s",
                            [SYNC_TAG, tid, url],
                        )
                        pruned += cur.rowcount or 0
        c.commit()

    checked = sum(1 for r in reports if r["verified"])
    print(
        f"lean-links: synced {len(reports)} Lean formalization links on {len({r['target_id'] for r in reports})} papers "
        f"({checked} checked, {patched} records updated, {promoted} targets promoted, "
        f"{skipped} unindexed targets skipped, {pruned} stale rows pruned)."
    )
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("sync", help="link Lean formalizations from Palomar, citations, companions, and arXiv")
    sp.add_argument("--since", help="earliest arXiv submission date for arXiv API scan (YYYY-MM-DD); default: Jan 1")
    sp.add_argument("--max-results", type=int, default=6000, help="cap on arXiv API hits to scan")
    sp.add_argument("--skip-arxiv", action="store_true", help="only use links already in the index (no arXiv API scan, no pruning)")
    sp.add_argument("--skip-yaml", action="store_true", help="skip live formalization.yaml verification checks")
    sp.add_argument("--index-targets", action="store_true", help="index arXiv papers with Lean links that are not yet in Delphi")
    sp.add_argument("--index-limit", type=int, default=200)
    sp.add_argument("--dry-run", action="store_true")

    sc = sub.add_parser("sync-curated", help="sync primary-source-verified curated formalizations manifest")
    sc.add_argument("--manifest", help="path to curated formalizations JSON (default: indexer/curated_formalizations.json)")
    sc.add_argument("--dry-run", action="store_true")

    sm = sub.add_parser("sync-corpora", help="sync multi-package formalization.yaml monorepos (Formal Papers, LeanPool)")
    sm.add_argument("--corpus", choices=("all", "formal-papers", "lean-pool"), default="all")
    sm.add_argument("--years", help="comma-separated years for google-deepmind/formal-papers-YYYY (default: auto)")
    sm.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    if not (os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")):
        print("lean-links: SUPABASE_DB_URL / DATABASE_URL not set; skipping.")
        return 0
    if args.cmd == "sync-curated":
        FCUR.sync_curated(manifest_path=Path(args.manifest) if args.manifest else None, dry_run=bool(args.dry_run))
        return 0
    if args.cmd == "sync-corpora":
        years = args.years.split(",") if args.years else None
        FC.sync_corpora(corpus=args.corpus, years=years, dry_run=bool(args.dry_run))
        return 0
    return cmd_sync(args)


if __name__ == "__main__":
    sys.exit(main())
