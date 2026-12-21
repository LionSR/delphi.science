#!/usr/bin/env python3
"""Author-linked, citation-linked, corpus-synced, and curated Lean 4 formalizations listed as formal reproductions.

Collects Lean 4 formalization evidence from four complementary streams into `open_index.reproductions`
(alongside numerical reproductions and Prove2Me missions):

1. `sync-curated` (`metrics.sync = "curated-formalization"`):
   Primary-source-verified theorem links from `indexer/curated_formalizations.json` (deletes superseded
   lower-grade `lean-links` / `formalizes-backfill` duplicates on the same `(target_id, source_record_id)`).
2. `sync-corpora` (`metrics.sync = "formal-papers"` / `"lean-pool"`):
   Multi-package `formalization.yaml` monorepos (`google-deepmind/formal-papers-2020..2027` and
   `LeanPool/lean-pool`) synced via shallow sparse checkout of `**/formalization.yaml`.
3. `sync` (`metrics.sync = "lean-links"`):
   - Palomar registry entries and GitHub/Lean companions in `record->'formalized_by'` AND
     `open_index.citations WHERE relation = 'formalizes'` (with `formalization.yaml` epistemic checks).
   - Author-linked GitHub/GitLab/Codeberg repositories and arXiv ancillary Lean files in arXiv comments/abstracts.

Epistemic policy (kept deliberately conservative and truthful):
- `outcome = "reproduced"`, `verified = True`, `status = "checked"` ONLY when:
  (a) Palomar entry with `verified = True` (Lean kernel checked at a pinned commit) and `formalizes` relation, OR
  (b) `formalization.yaml` v0.4 passes `verified_by_yaml` (0 sorries, 0 sorries in definitions, standard axioms
      `{propext, Classical.choice, Quot.sound}` only, AND comparator or human/author review — never `agent-reviewed`
      alone), OR
  (c) Primary-source-audited curated entry in `curated_formalizations.json`.
- Every other link (author-linked repo, arXiv ancillary files, autonomous `agent-reviewed` Formal Papers package,
  or formalization using `@[megatheorem]` / extra axioms) -> `outcome = "partial"`, `verified = False`,
  `status = "linked"`.

Usage:
    python3 indexer/lean_links.py sync [--since 2026-01-01] [--index-targets] [--dry-run]
    python3 indexer/lean_links.py sync-curated [--dry-run]
    python3 indexer/lean_links.py sync-corpora [--corpus all|formal-papers|lean-pool] [--years 2026,2025] [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

import citation_common as CC
import repo_parsers as RP

SYNC_TAG = "lean-links"
CURATED_SYNC_TAG = "curated-formalization"
FORMAL_PAPERS_SYNC_TAG = "formal-papers"
LEAN_POOL_SYNC_TAG = "lean-pool"
CURATED_MANIFEST = Path(__file__).resolve().parent / "curated_formalizations.json"

ARXIV_NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_PAGE = 500

# A Lean mention strong enough to stand on its own (bare "lean" is also an ordinary English word).
STRONG_LEAN_RE = re.compile(
    r"\blean\s?4\b|\bmathlib4?\b|\blean\s+(?:formali[sz]ation|formali[sz]ed|proof|proofs|code|project|"
    r"repository|development|verification|verified|files?|source|library)\b|\b(?:formali[sz]ed|formali[sz]ation|"
    r"verified|checked|proved|proven)\s+(?:\w+\s+){0,3}in\s+lean\b|\blean\s+(?:theorem\s+)?prover\b",
    re.I,
)
ANY_LEAN_RE = re.compile(r"\blean\b|\bmathlib\b", re.I)
REPO_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(github\.com|gitlab\.com|codeberg\.org)/"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)((?:/(?:-/)?(?:tree|blob)/[^\s,;)\]}>\"']+)?)",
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
})
# Foundational theorem-prover / library papers mislisted as formalization targets.
SKIP_TARGET_IDS = RP.SKIP_FORMALIZE_TARGETS
PAPER_SOURCES = (
    "arxiv", "openai-math", "hexagon", "app",
    "anthropic-science", "cogentic", "yang-mills-group", "web",
)
FORMAL_PAPERS_DEFAULT_YEARS = ("2020", "2021", "2022", "2023", "2024", "2025", "2026", "2027")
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


def _strip_version(aid: str) -> str:
    return re.sub(r"v\d+$", "", aid.strip())


def extract_artifacts(text: str, arxiv_id: str = "") -> list[dict[str, Any]]:
    """Finds Lean formalization artifacts (repository URLs, arXiv ancillary files) in an arXiv comment/abstract.

    Each artifact carries `strong=True` when the text has an unambiguous Lean mention; callers confirm weak
    ones (bare "Lean") against the repository's language statistics before trusting them.
    """
    text = str(text or "")
    if not ANY_LEAN_RE.search(text):
        return []
    strong = bool(STRONG_LEAN_RE.search(text))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in REPO_URL_RE.finditer(text):
        host, owner, name, sub = m.group(1).lower(), m.group(2), m.group(3), m.group(4) or ""
        name = re.sub(r"\.git$", "", name.rstrip("."))
        sub = sub.rstrip(".")
        if not name or owner.lower() in SKIP_OWNERS or f"{owner}/{name}".lower() in SKIP_REPOS:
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
        })
    if arxiv_id and strong and ANCILLARY_RE.search(text):
        aid = _strip_version(arxiv_id)
        out.append({
            "platform": "arxiv-anc",
            "repo": "",
            "url": f"https://arxiv.org/src/{aid}/anc",
            "key": f"arxiv-anc:{aid}",
            "strong": True,
        })
    return out


def arxiv_query(since: dt.date, until: dt.date) -> str:
    """arXiv API search query for papers whose comment, title, or abstract mentions Lean or Mathlib."""
    fields = "co:lean OR co:mathlib OR ti:lean OR abs:lean OR abs:mathlib"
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
    import sources as S

    query = urllib.parse.quote(arxiv_query(since, until), safe=":()[]")
    start, total, out = 0, max_results, []
    while start < min(total, max_results):
        params = f"search_query={query}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={ARXIV_PAGE}"
        page: list[dict[str, str]] = []
        for attempt in range(3):
            try:
                total, page = parse_arxiv_feed(S.get(f"{ARXIV_API}?{params}", cache=False).decode("utf-8", "replace"))
            except Exception as exc:  # noqa: BLE001 - arXiv returns transient errors and empty pages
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
    # Hitting the max_results cap means older matches were never seen: report incomplete so nothing is pruned.
    return out, start >= total


def github_is_lean(repo: str) -> bool | None:
    """True/False from GitHub's language statistics; None when the API is unavailable."""
    langs = CC.cached_json(f"https://api.github.com/repos/{repo}/languages", "lean-links-languages")
    if langs is None:
        return None
    return isinstance(langs, dict) and "Lean" in langs


def _github_raw_url(blob_url: str) -> str:
    """Converts a GitHub blob URL to its raw.githubusercontent.com URL."""
    m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", (blob_url or "").strip())
    if not m:
        return ""
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}/{m.group(4)}"


def fetch_formalization_yaml(repo: str, evidence_url: str = "") -> str:
    """Fetches cached formalization.yaml text from an evidence blob URL or repository root."""
    urls: list[str] = []
    if evidence_url and evidence_url.rstrip("/").endswith("formalization.yaml"):
        raw = _github_raw_url(evidence_url)
        if raw:
            urls.append(raw)
    if repo:
        urls.append(f"https://raw.githubusercontent.com/{repo}/main/formalization.yaml")
        urls.append(f"https://raw.githubusercontent.com/{repo}/master/formalization.yaml")
    for u in dict.fromkeys(urls):
        txt = CC.cached_text(u, "lean-links-yaml")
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
        for field in ("comment", "summary"):
            for art in extract_artifacts(e.get(field) or "", e["id"] if field == "comment" else ""):
                pending.append((e, art, field))
    gh_repos = sorted({a["repo"] for _, a, _ in pending if a["platform"] == "github"})
    with ThreadPoolExecutor(max_workers=workers) as pool:
        lean_by_repo = dict(zip(gh_repos, pool.map(lean_check, gh_repos)))
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for e, art, field in pending:
        confirmed = lean_by_repo.get(art["repo"]) if art["platform"] == "github" else None
        if confirmed is False or (confirmed is None and not art["strong"]):
            continue
        tid = f"arxiv/{e['id']}"
        if (tid, art["key"]) in seen:
            continue
        seen.add((tid, art["key"]))
        snippet = e.get(field) or ""
        out.append({
            **art,
            "target_id": tid,
            "evidence": f"arxiv-{field}",
            "evidence_text": _clean(snippet, 300),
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


def enrich_yaml_citation_evidence(
    evidence: list[dict[str, Any]],
    *,
    yaml_fetch=fetch_formalization_yaml,
) -> list[dict[str, Any]]:
    """Validates `formalizes` citation rows against their live formalization.yaml and upgrades verified ones.

    Drops edges whose live YAML actually marks `relationship != 'formalizes'` or `repository.role` in
    `STATEMENT_ONLY_ROLES`, and marks `checked=True` when `verified_by_yaml` passes.
    """
    out: list[dict[str, Any]] = []
    cache: dict[tuple[str, str], tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    for ev in evidence:
        if ev.get("evidence") != "formalizes-citation" or ev.get("platform") == "palomar":
            out.append(ev)
            continue
        repo = ev.get("repo") or ""
        ev_url = ev.get("yaml_url") or ""
        if not repo and not ev_url:
            out.append(ev)
            continue
        ck = (repo.lower(), ev_url)
        if ck not in cache:
            txt = yaml_fetch(repo, ev_url)
            meta = RP.parse_formalization_yaml_meta(txt) if txt else {}
            refs = RP.parse_formalization_yaml_refs(txt, evidence_url=ev_url) if txt else []
            cache[ck] = (meta, refs)
        meta, refs = cache[ck]
        if meta:
            if meta.get("role") in RP.STATEMENT_ONLY_ROLES:
                continue
            # If the live YAML lists this target explicitly, confirm it actually has relation == 'formalizes'.
            tid = ev["target_id"]
            matching_rels = [r["relation"] for r in refs if r.get("target_id") == tid]
            if matching_rels and "formalizes" not in matching_rels:
                continue
            ev = dict(ev)
            if meta.get("verified_by_yaml"):
                ev["checked"] = True
                ev["yaml_verified"] = True
            if meta.get("review_status"):
                ev["review_status"] = meta["review_status"]
            if meta.get("models"):
                ev["models"] = meta["models"]
            if meta.get("extra_axioms"):
                ev["extra_axioms"] = meta["extra_axioms"]
            goals = [mr["declaration"] for mr in (meta.get("main_results") or []) if mr.get("declaration")]
            if goals:
                ev["goal_titles"] = goals[:5]
        out.append(ev)
    return out


def db_evidence(c: Any, since: dt.date | None = None, *, check_yaml: bool = True) -> list[dict[str, Any]]:
    """Existing companion links: `formalized_by`, `formalizations[]`, and `citations WHERE relation = 'formalizes'`."""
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
        WHERE p.source = ANY(%s) AND NOT p.gone AND p.id <> ALL(%s)
          AND NOT comp.gone AND comp.source IN ('palomar', 'github', 'lean')
        """,
        [list(PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, cid, csrc, curl, crepo, cverified, ctitle, cforms, commit in rows:
        if not companion_formalizes_target(cforms, tid) or _repo_slug(crepo or curl).lower() in SKIP_REPOS:
            continue
        if csrc == "palomar":
            checked = bool(cverified)
            out.append({
                "target_id": tid, "platform": "palomar", "repo": _repo_slug(crepo or curl),
                "url": _palomar_entry_url(cid), "key": _repo_key(crepo or curl) or f"palomar:{cid}",
                "source_record_id": cid, "title": _clean(ctitle, 140), "checked": checked,
                "evidence": "palomar", "commit": commit, "lean_confirmed": True,
            })
        else:
            url = crepo or curl
            out.append({
                "target_id": tid, "platform": "github" if "github.com" in (url or "") else "lean",
                "repo": _repo_slug(url), "url": url, "key": _repo_key(url) or f"record:{cid}",
                "source_record_id": cid, "title": _clean(ctitle, 140), "evidence": "companion-record",
                "lean_confirmed": True,
            })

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
        slug = _repo_slug(crepo or curl).lower()
        if not companion_formalizes_target(cforms, tid) or slug in SKIP_REPOS:
            continue
        if csrc == "palomar":
            checked = bool(cverified)
            out.append({
                "target_id": tid, "platform": "palomar", "repo": _repo_slug(crepo or curl),
                "url": _palomar_entry_url(cid), "key": _repo_key(crepo or curl) or f"palomar:{cid}",
                "source_record_id": cid, "title": _clean(ctitle, 140), "checked": checked,
                "evidence": "palomar", "commit": commit, "lean_confirmed": True,
            })
        else:
            url = crepo or curl
            if not url:
                continue
            owner = slug.split("/", 1)[0] if "/" in slug else ""
            if owner in SKIP_OWNERS:
                continue
            out.append({
                "target_id": tid,
                "platform": "github" if "github.com" in url else "lean",
                "repo": _repo_slug(url),
                "url": url,
                "key": _repo_key(url) or f"record:{cid}",
                "source_record_id": cid,
                "title": _clean(ctitle, 140),
                "evidence": "formalizes-citation",
                "yaml_url": ev_url if extractor == "formalization_yaml" else "",
                "lean_confirmed": True,
            })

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
            if m.group(2).lower() in SKIP_OWNERS or slug in SKIP_REPOS:
                continue
            if own_slug and slug == own_slug and psrc != "arxiv":
                continue
            out.append({
                "target_id": tid, "platform": m.group(1).lower().split(".", 1)[0], "repo": f"{m.group(2)}/{m.group(3)}",
                "url": url, "key": _repo_key(url), "evidence": "record-link", "lean_confirmed": True,
            })
    if check_yaml:
        out = enrich_yaml_citation_evidence(out)
    return out


def build_reports(evidence: Iterable[dict[str, Any]], record_ids: set[str]) -> list[dict[str, Any]]:
    """Merges evidence per (paper, repository) into reproduction rows; Palomar/YAML-checked evidence wins."""
    rank = {
        "palomar": 0,
        "formalizes-citation": 1,
        "companion-record": 2,
        "record-link": 3,
        "arxiv-comment": 4,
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
                if ev.get("yaml_verified"):
                    merged[k]["yaml_verified"] = True
                if ev.get("goal_titles"):
                    merged[k]["goal_titles"] = ev["goal_titles"]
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
            coverage = f"Lean 4 formalization in {repo or label} (0 sorries, standard axioms; {rv})"
            artifact_label = "Lean proof"
        else:
            coverage = f"Author-linked Lean 4 formalization in {repo or label} (not independently checked)"
            artifact_label = "Lean source"
        metrics: dict[str, Any] = {
            "kind": "formal",
            "sync": SYNC_TAG,
            "platform": platform,
            "platform_label": repo if platform in ("github", "gitlab", "codeberg") and repo else label,
            "status": "checked" if checked else "linked",
            "artifact_label": artifact_label,
            "evidence": sources_by_key.get(k) or [],
        }
        if repo:
            metrics["repo"] = repo
        if ev.get("commit"):
            metrics["commit"] = ev["commit"]
        if ev.get("evidence_text"):
            metrics["evidence_text"] = ev["evidence_text"]
        if ev.get("goal_titles"):
            metrics["goal_titles"] = ev["goal_titles"]
        if ev.get("review_status"):
            metrics["review_status"] = ev["review_status"]
        if ev.get("models"):
            metrics["models"] = ev["models"]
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


# ---- Multi-package formalization.yaml corpus builders (Formal Papers & LeanPool) ----


def _sparse_checkout_yamls(repo_slug: str, dest: Path, pattern: str = "**/formalization.yaml") -> list[Path]:
    """Shallow sparse-checkouts only `formalization.yaml` manifests from a GitHub monorepo."""
    url = f"https://github.com/{repo_slug}.git"
    subprocess.run(
        ["git", "clone", "--depth", "1", "--filter=blob:none", "--no-checkout", url, str(dest)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["git", "-C", str(dest), "sparse-checkout", "set", "--no-cone", pattern],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["git", "-C", str(dest), "checkout"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return sorted(dest.rglob("formalization.yaml"))


def build_formal_paper_report(
    *,
    target_id: str,
    year: str,
    pkg_rel_dir: str,
    meta: dict[str, Any],
    source_record_id: str,
    library_id: str = "github/google-deepmind__formal-papers",
) -> dict[str, Any]:
    """Constructs one epistemically accurate reproduction report for a Google DeepMind Formal Papers package."""
    verified = bool(meta.get("verified_by_yaml"))
    sorry_count = meta.get("sorry_count")
    extra_axioms = list(meta.get("extra_axioms") or [])
    models = list(meta.get("models") or [])
    review_status = str(meta.get("review_status") or "agent-reviewed")

    who_parts = []
    if models:
        who_parts.append(", ".join(models[:2]))
    if review_status:
        who_parts.append(review_status)
    who = f" ({', '.join(who_parts)})" if who_parts else ""

    sorry_note = "0 sorries" if sorry_count == 0 else (f"{sorry_count} sorries" if sorry_count is not None else "Lean 4")
    if extra_axioms:
        ax_note = f"{len(extra_axioms)} megatheorem/extra axiom{'s' if len(extra_axioms) != 1 else ''}"
    else:
        ax_note = "standard axioms"

    if verified:
        coverage = f"Google DeepMind Formal Papers{who}: Lean 4 proof ({sorry_note}, {ax_note})"
    else:
        coverage = f"Google DeepMind Formal Papers{who}: Lean 4 proof ({sorry_note}, {ax_note}; statement alignment not human-audited)"

    repo = f"google-deepmind/formal-papers-{year}"
    url = f"https://github.com/{repo}/tree/main/{pkg_rel_dir}"
    metrics: dict[str, Any] = {
        "kind": "formal",
        "sync": FORMAL_PAPERS_SYNC_TAG,
        "platform": "github",
        "platform_label": "google-deepmind/formal-papers",
        "repo": repo,
        "status": "checked" if verified else "linked",
        "artifact_label": f"formal-papers-{year}/{pkg_rel_dir}",
        "evidence": ["formalization-yaml"],
        "review_status": review_status,
        "megatheorem_count": len(extra_axioms),
    }
    if sorry_count is not None:
        metrics["sorry_count"] = sorry_count
    if models:
        metrics["models"] = models
    if extra_axioms:
        metrics["extra_axioms"] = extra_axioms[:8]
    if verified:
        metrics["audited"] = True

    return {
        "target_id": target_id,
        "source_record_id": source_record_id,
        "library_id": library_id,
        "artifact_url": url,
        "coverage": _clean(coverage, 240),
        "outcome": "reproduced" if verified else "partial",
        "verified": verified,
        "metrics": metrics,
    }


def build_lean_pool_report(
    *,
    target_id: str,
    pkg_rel_dir: str,
    meta: dict[str, Any],
    source_record_id: str = "github/LeanPool__lean-pool",
) -> dict[str, Any]:
    """Constructs one reproduction report for a LeanPool package formalizing an indexed paper."""
    verified = bool(meta.get("verified_by_yaml"))
    proj_name = meta.get("project_name") or pkg_rel_dir.rsplit("/", 1)[-1]
    extra_axioms = list(meta.get("extra_axioms") or [])
    review_status = str(meta.get("review_status") or "")
    goals = [mr["declaration"] for mr in (meta.get("main_results") or []) if mr.get("declaration")]

    if verified:
        coverage = f"LeanPool package “{proj_name}”: Lean 4 proof (0 sorries, standard axioms; {review_status or 'comparator'})"
    else:
        ax_note = f", {len(extra_axioms)} extra axiom(s)" if extra_axioms else ""
        coverage = f"LeanPool package “{proj_name}”: CI-built Lean 4 formalization in LeanPool/lean-pool{ax_note}"

    url = f"https://github.com/LeanPool/lean-pool/tree/main/{pkg_rel_dir}"
    metrics: dict[str, Any] = {
        "kind": "formal",
        "sync": LEAN_POOL_SYNC_TAG,
        "platform": "github",
        "platform_label": "LeanPool/lean-pool",
        "repo": "LeanPool/lean-pool",
        "status": "checked" if verified else "linked",
        "artifact_label": pkg_rel_dir,
        "evidence": ["formalization-yaml", "ci"],
    }
    if review_status:
        metrics["review_status"] = review_status
    if meta.get("models"):
        metrics["models"] = meta["models"]
    if goals:
        metrics["goal_titles"] = goals[:5]
    if verified:
        metrics["audited"] = True

    return {
        "target_id": target_id,
        "source_record_id": source_record_id,
        "library_id": source_record_id,
        "artifact_url": url,
        "coverage": _clean(coverage, 240),
        "outcome": "reproduced" if verified else "partial",
        "verified": verified,
        "metrics": metrics,
    }


def _batch_mark_formalizations(c: Any, pairs: list[tuple[str, str, bool]]) -> int:
    """Monotonically updates formalized/verified/formalizations[] across records and entries in batches."""
    if not pairs:
        return 0
    # Deduplicate per (record_id, artifact_url), keeping mark_verified=True if any pair sets it.
    dedup: dict[tuple[str, str], bool] = {}
    for rid, url, ver in pairs:
        k = (rid, url)
        dedup[k] = dedup.get(k, False) or bool(ver)

    rids = [k[0] for k in dedup]
    urls = [k[1] for k in dedup]
    vers = [v for v in dedup.values()]

    updated = 0
    batch_size = 500
    with c.cursor() as cur:
        for i in range(0, len(rids), batch_size):
            b_rids = rids[i : i + batch_size]
            b_urls = urls[i : i + batch_size]
            b_vers = vers[i : i + batch_size]
            cur.execute(
                """
                WITH batch AS (
                  SELECT rid,
                         bool_or(ver) AS any_ver,
                         array_agg(DISTINCT url) AS new_urls
                  FROM unnest(%s::text[], %s::text[], %s::boolean[]) AS t(rid, url, ver)
                  GROUP BY rid
                )
                UPDATE open_index.records r
                SET formalized = true,
                    verified = r.verified OR b.any_ver,
                    record = jsonb_set(
                      r.record || jsonb_build_object('formalized', true)
                        || CASE WHEN b.any_ver THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
                      '{formalizations}',
                      (
                        SELECT coalesce(jsonb_agg(DISTINCT u), '[]'::jsonb)
                        FROM (
                          SELECT jsonb_array_elements_text(
                            CASE WHEN jsonb_typeof(r.record->'formalizations') = 'array'
                              THEN r.record->'formalizations' ELSE '[]'::jsonb END
                          ) AS u
                          UNION ALL
                          SELECT unnest(b.new_urls) AS u
                        ) s
                      )
                    )
                FROM batch b
                WHERE r.id = b.rid
                """,
                [b_rids, b_urls, b_vers],
            )
            updated += cur.rowcount
            cur.execute(
                """
                WITH batch AS (
                  SELECT rid,
                         bool_or(ver) AS any_ver,
                         array_agg(DISTINCT url) AS new_urls
                  FROM unnest(%s::text[], %s::text[], %s::boolean[]) AS t(rid, url, ver)
                  GROUP BY rid
                )
                UPDATE open_index.entries e
                SET entry = jsonb_set(
                      e.entry || jsonb_build_object('formalized', true)
                        || CASE WHEN b.any_ver THEN jsonb_build_object('verified', true) ELSE '{}'::jsonb END,
                      '{formalizations}',
                      (
                        SELECT coalesce(jsonb_agg(DISTINCT u), '[]'::jsonb)
                        FROM (
                          SELECT jsonb_array_elements_text(
                            CASE WHEN jsonb_typeof(e.entry->'formalizations') = 'array'
                              THEN e.entry->'formalizations' ELSE '[]'::jsonb END
                          ) AS u
                          UNION ALL
                          SELECT unnest(b.new_urls) AS u
                        ) s
                      )
                    ),
                    version = e.version + 1,
                    updated_at = now()
                FROM batch b
                WHERE e.id = b.rid
                  AND (
                    coalesce((e.entry->>'formalized')::boolean, false) IS NOT TRUE
                    OR (b.any_ver AND coalesce((e.entry->>'verified')::boolean, false) IS NOT TRUE)
                    OR NOT (
                      jsonb_typeof(e.entry->'formalizations') = 'array'
                      AND (e.entry->'formalizations') @> to_jsonb(b.new_urls)
                    )
                  )
                """,
                [b_rids, b_urls, b_vers],
            )
    return updated


def _upsert_curated_citation(cur: Any, *, citing_id: str, cited_id: str, evidence_url: str, coverage: str) -> None:
    """Inserts or updates a `formalizes` edge in `open_index.citations` for a curated formalization."""
    cur.execute(
        """
        SELECT source, title, authors, url FROM open_index.records
        WHERE id = %s AND NOT gone
        """,
        [citing_id],
    )
    row = cur.fetchone()
    if not row:
        return
    src, title, authors, url = row
    cur.execute(
        """
        INSERT INTO open_index.citations (
          citing_key, citing_id, citing_source, cited_id, relation,
          same_group, extractor, confidence, context, cited_at, at,
          citing_title, citing_authors, citing_url, eligible, evidence_url
        )
        VALUES (%s, %s, %s, %s, 'formalizes', false, 'curated_formalization', 1.0, %s, now(), now(), %s, %s, %s, true, %s)
        ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
          extractor = CASE WHEN open_index.citations.extractor IN ('', 'readme_url', 'bibtex') THEN 'curated_formalization' ELSE open_index.citations.extractor END,
          confidence = GREATEST(open_index.citations.confidence, 1.0),
          context = CASE WHEN coalesce(open_index.citations.context, '') = '' THEN EXCLUDED.context ELSE open_index.citations.context END,
          evidence_url = coalesce(nullif(EXCLUDED.evidence_url, ''), open_index.citations.evidence_url)
        """,
        [citing_id, citing_id, src, cited_id, coverage[:500], title or "", authors or [], url or "", evidence_url],
    )


def cmd_sync_curated(args: argparse.Namespace) -> int:
    """Syncs primary-source-audited curated formalizations from `indexer/curated_formalizations.json`."""
    import store

    manifest_path = Path(args.manifest) if getattr(args, "manifest", None) else CURATED_MANIFEST
    entries: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    dry_run = bool(args.dry_run)
    c = store.conn()

    target_ids = sorted({e["target_id"] for e in entries})
    source_ids = sorted({e["source_record_id"] for e in entries if e.get("source_record_id")})
    indexed_targets = {
        r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [target_ids]).fetchall()
    }
    indexed_sources = {
        r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [source_ids]).fetchall()
    }

    synced = skipped_target = superseded = 0
    touched_targets: set[str] = set()
    formal_pairs: list[tuple[str, str, bool]] = []

    for item in entries:
        tid = item["target_id"]
        if tid not in indexed_targets:
            skipped_target += 1
            print(f"  [skip-missing-target] {tid}", flush=True)
            continue
        srid = item.get("source_record_id")
        if srid and srid not in indexed_sources:
            srid = None
        lib_id = item.get("library_id")
        if lib_id and lib_id not in indexed_sources:
            lib_id = srid
        rep = {
            "target_id": tid,
            "source_record_id": srid,
            "library_id": lib_id,
            "artifact_url": item["artifact_url"],
            "coverage": _clean(item["coverage"], 240),
            "outcome": item.get("outcome", "reproduced"),
            "verified": bool(item.get("verified", True)),
            "metrics": {**item.get("metrics", {}), "kind": "formal", "sync": CURATED_SYNC_TAG},
        }
        synced += 1
        touched_targets.add(tid)
        formal_pairs.append((tid, rep["artifact_url"], rep["verified"]))
        if dry_run:
            print(f"  [dry-run] {tid} <- {srid or rep['artifact_url']} (verified={rep['verified']})")
            continue
        with c.cursor() as cur:
            # Remove any lower-grade duplicate (`lean-links` / `formalizes-backfill`) on the same (target, source)
            if srid:
                cur.execute(
                    """
                    DELETE FROM open_index.reproductions
                    WHERE target_id = %s AND source_record_id = %s
                      AND artifact_url <> %s
                      AND coalesce(metrics->>'sync', '') IN ('lean-links', 'formalizes-backfill')
                    """,
                    [tid, srid, rep["artifact_url"]],
                )
                superseded += cur.rowcount
            CC.upsert_reproductions([rep], cursor=cur)
            if srid:
                _upsert_curated_citation(
                    cur,
                    citing_id=srid,
                    cited_id=tid,
                    evidence_url=rep["artifact_url"],
                    coverage=rep["coverage"],
                )

    if not dry_run:
        patched = _batch_mark_formalizations(c, formal_pairs)
        with c.cursor() as cur:
            for tid in sorted(touched_targets):
                cur.execute("SELECT open_index.refresh_citation_counts(%s)", [tid])
        c.commit()
    else:
        patched = 0

    print(
        f"lean-links (curated): synced {synced} formal verifications across {len(touched_targets)} papers "
        f"({superseded} lower-grade duplicates replaced, {patched} records updated, {skipped_target} missing targets skipped)."
    )
    return 0


def _discover_formal_papers_years(requested_years: list[str] | None) -> list[str]:
    if requested_years:
        return [y.strip() for y in requested_years if y.strip()]
    org_repos = CC.cached_json("https://api.github.com/orgs/google-deepmind/repos?per_page=100&sort=updated", "lean-links-org")
    years = set(FORMAL_PAPERS_DEFAULT_YEARS)
    if isinstance(org_repos, list):
        for r in org_repos:
            m = re.match(r"^formal-papers-(\d{4})$", str(r.get("name") or ""))
            if m:
                years.add(m.group(1))
    return sorted(years)


def cmd_sync_corpora(args: argparse.Namespace) -> int:
    """Syncs multi-package formalization.yaml corpora (Google DeepMind Formal Papers & LeanPool)."""
    import store

    CC.GH_TOKEN = CC.GH_TOKEN or CC.github_token()
    dry_run = bool(args.dry_run)
    corpus = getattr(args, "corpus", "all") or "all"
    c = store.conn()

    # Load all indexed paper IDs + DOI map once for O(1) matching
    indexed_records = {
        r[0]: r[1]
        for r in c.execute(
            "SELECT id, lower(coalesce(record->>'doi', '')) FROM open_index.records WHERE NOT gone AND source = ANY(%s)",
            [list(PAPER_SOURCES)],
        ).fetchall()
    }
    doi_to_id = {doi: rid for rid, doi in indexed_records.items() if doi}
    corpus_records = {
        r[0]
        for r in c.execute(
            "SELECT id FROM open_index.records WHERE NOT gone AND (id LIKE 'github/google-deepmind__formal-papers%%' OR id = 'github/LeanPool__lean-pool')"
        ).fetchall()
    }

    total_written = 0

    if corpus in ("all", "formal-papers"):
        years = _discover_formal_papers_years(args.years.split(",") if getattr(args, "years", None) else None)
        fp_reports: list[dict[str, Any]] = []
        fp_pairs: list[tuple[str, str, bool]] = []
        fp_lib = "github/google-deepmind__formal-papers" if "github/google-deepmind__formal-papers" in corpus_records else None
        for yr in years:
            slug = f"google-deepmind/formal-papers-{yr}"
            srid = f"github/google-deepmind__formal-papers-{yr}"
            srid = srid if srid in corpus_records else fp_lib
            with tempfile.TemporaryDirectory(prefix=f"delphi-fp-{yr}-") as td:
                try:
                    yamls = _sparse_checkout_yamls(slug, Path(td))
                except subprocess.CalledProcessError:
                    print(f"lean-links (formal-papers): skipping {slug} (unavailable)", flush=True)
                    continue
                matched_yr = 0
                for yp in yamls:
                    rel_dir = str(yp.parent.relative_to(td)).replace("\\", "/")
                    txt = yp.read_text(encoding="utf-8", errors="replace")
                    meta = RP.parse_formalization_yaml_meta(txt)
                    tids: set[str] = set()
                    if rel_dir.startswith("arxiv/"):
                        aid = _strip_version(rel_dir.split("/", 1)[1])
                        cand = f"arxiv/{aid}"
                        if cand in indexed_records and cand not in SKIP_TARGET_IDS:
                            tids.add(cand)
                    else:
                        for ref in RP.parse_formalization_yaml_refs(txt):
                            if ref.get("relation") != "formalizes":
                                continue
                            tid = ref.get("target_id")
                            if not tid and ref.get("parsed", {}).get("doi"):
                                tid = doi_to_id.get(ref["parsed"]["doi"].lower())
                            if tid and tid in indexed_records and tid not in SKIP_TARGET_IDS:
                                tids.add(tid)
                    for tid in sorted(tids):
                        rep = build_formal_paper_report(
                            target_id=tid,
                            year=yr,
                            pkg_rel_dir=rel_dir,
                            meta=meta,
                            source_record_id=srid,
                            library_id=fp_lib,
                        )
                        fp_reports.append(rep)
                        fp_pairs.append((tid, rep["artifact_url"], rep["verified"]))
                        matched_yr += 1
                print(f"lean-links (formal-papers): {slug}: {matched_yr}/{len(yamls)} packages matched indexed papers", flush=True)

        if not dry_run and fp_reports:
            with c.cursor() as cur:
                CC.upsert_reproductions(fp_reports, cursor=cur, only_overwrite_sync=FORMAL_PAPERS_SYNC_TAG)
            patched = _batch_mark_formalizations(c, fp_pairs)
            c.commit()
            total_written += len(fp_reports)
            checked = sum(1 for r in fp_reports if r["verified"])
            mega = sum(1 for r in fp_reports if (r["metrics"].get("megatheorem_count") or 0) > 0)
            print(
                f"lean-links (formal-papers): synced {len(fp_reports)} Formal Papers links "
                f"({checked} author-verified, {mega} with megatheorem axioms, {patched} records updated).",
                flush=True,
            )
        elif dry_run:
            print(f"lean-links (formal-papers): [dry-run] would sync {len(fp_reports)} links.", flush=True)

    if corpus in ("all", "lean-pool"):
        lp_srid = "github/LeanPool__lean-pool" if "github/LeanPool__lean-pool" in corpus_records else None
        lp_reports: list[dict[str, Any]] = []
        lp_pairs: list[tuple[str, str, bool]] = []
        with tempfile.TemporaryDirectory(prefix="delphi-leanpool-") as td:
            try:
                yamls = _sparse_checkout_yamls("LeanPool/lean-pool", Path(td))
            except subprocess.CalledProcessError as exc:
                print(f"lean-links (lean-pool): checkout failed ({exc})", flush=True)
                yamls = []
            seen_lp: set[tuple[str, str]] = set()
            for yp in yamls:
                rel_dir = str(yp.parent.relative_to(td)).replace("\\", "/")
                txt = yp.read_text(encoding="utf-8", errors="replace")
                meta = RP.parse_formalization_yaml_meta(txt)
                if meta.get("role") in RP.STATEMENT_ONLY_ROLES:
                    continue
                for ref in RP.parse_formalization_yaml_refs(txt):
                    if ref.get("relation") != "formalizes":
                        continue
                    tid = ref.get("target_id")
                    if not tid and ref.get("parsed", {}).get("doi"):
                        tid = doi_to_id.get(ref["parsed"]["doi"].lower())
                    if not tid or tid not in indexed_records or tid in SKIP_TARGET_IDS:
                        continue
                    if (tid, rel_dir) in seen_lp:
                        continue
                    seen_lp.add((tid, rel_dir))
                    rep = build_lean_pool_report(
                        target_id=tid,
                        pkg_rel_dir=rel_dir,
                        meta=meta,
                        source_record_id=lp_srid,
                    )
                    lp_reports.append(rep)
                    lp_pairs.append((tid, rep["artifact_url"], rep["verified"]))

        if not dry_run and lp_reports:
            with c.cursor() as cur:
                # Replace any older repo-root `lean-links` rows for LeanPool/lean-pool now superseded by per-package rows
                if lp_srid:
                    cur.execute(
                        "DELETE FROM open_index.reproductions WHERE source_record_id = %s AND metrics->>'sync' = %s",
                        [lp_srid, SYNC_TAG],
                    )
                CC.upsert_reproductions(lp_reports, cursor=cur, only_overwrite_sync=LEAN_POOL_SYNC_TAG)
            patched = _batch_mark_formalizations(c, lp_pairs)
            c.commit()
            total_written += len(lp_reports)
            checked = sum(1 for r in lp_reports if r["verified"])
            print(
                f"lean-links (lean-pool): synced {len(lp_reports)} LeanPool package links across "
                f"{len({r['target_id'] for r in lp_reports})} papers ({checked} YAML-verified, {patched} records updated).",
                flush=True,
            )
        elif dry_run:
            print(f"lean-links (lean-pool): [dry-run] would sync {len(lp_reports)} links.", flush=True)

    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    import store

    CC.GH_TOKEN = CC.GH_TOKEN or CC.github_token()
    today = dt.date.today()
    since = dt.date.fromisoformat(args.since) if args.since else dt.date(today.year, 1, 1)
    dry_run = bool(args.dry_run)
    c = store.conn()

    hits, complete = ([], True) if args.skip_arxiv else fetch_arxiv_candidates(since, today, max_results=args.max_results)
    print(f"lean-links: {len(hits)} arXiv papers since {since} mention Lean/Mathlib (complete={complete})", flush=True)
    evidence = comment_evidence(hits) + db_evidence(c, since, check_yaml=not getattr(args, "skip_yaml", False))

    target_ids = sorted({e["target_id"] for e in evidence})
    indexed = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [target_ids]).fetchall()}
    promoted = 0
    missing = [t[6:] for t in target_ids if t.startswith("arxiv/") and t not in indexed and t not in SKIP_TARGET_IDS]
    if args.index_targets and missing:
        import external_citations as EXT

        promoted_items = EXT.promote_arxiv_targets(
            c,
            missing[: args.index_limit],
            added_by="harvest:lean-formalization-target",
            dry_run=dry_run,
        )
        promoted = len(promoted_items)
        indexed.update(item["id"] for item in promoted_items)

    gh_ids = sorted({f"github/{e['repo'].replace('/', '__')}" for e in evidence if e.get("platform") == "github" and e.get("repo")})
    record_ids = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [gh_ids]).fetchall()}
    # Never emit an unverified `lean-links` fallback when a richer/curated formal row already exists
    # for the same (target_id, source_record_id) pair (even if its artifact_url points at a specific theorem file).
    existing_rich = {
        (tid, srid)
        for tid, srid in c.execute(
            """
            SELECT target_id, source_record_id
            FROM open_index.reproductions
            WHERE source_record_id IS NOT NULL
              AND metrics->>'kind' = 'formal'
              AND coalesce(metrics->>'sync', '') NOT IN ('', %s)
            """,
            [SYNC_TAG],
        ).fetchall()
    }
    reports = [
        r for r in build_reports(evidence, record_ids)
        if r["target_id"] in indexed and (not r["source_record_id"] or (r["target_id"], r["source_record_id"]) not in existing_rich)
    ]
    skipped = len({e["target_id"] for e in evidence} - indexed)

    synced = patched = pruned = 0
    emitted: set[tuple[str, str]] = set()
    formal_pairs: list[tuple[str, str, bool]] = []
    for rep in reports:
        emitted.add((rep["target_id"], rep["artifact_url"]))
        synced += 1
        formal_pairs.append((rep["target_id"], rep["artifact_url"], rep["verified"]))
        if dry_run:
            print(f"  [dry-run] {rep['target_id']} <- {rep['artifact_url']} ({rep['metrics']['status']})")
            continue
    if not dry_run and reports:
        with c.cursor() as cur:
            CC.upsert_reproductions(reports, cursor=cur, only_overwrite_sync=SYNC_TAG)
        patched = _batch_mark_formalizations(c, formal_pairs)
    if not dry_run and complete and not args.skip_arxiv:
        existing = c.execute(
            """
            SELECT rep.target_id, rep.artifact_url
            FROM open_index.reproductions rep JOIN open_index.records r ON r.id = rep.target_id
            WHERE rep.metrics->>'sync' = %s AND (r.source <> 'arxiv' OR r.published >= %s)
            """,
            [SYNC_TAG, since],
        ).fetchall()
        with c.cursor() as cur:
            for tid, url in existing:
                if (tid, url) not in emitted:
                    cur.execute(
                        "DELETE FROM open_index.reproductions WHERE metrics->>'sync' = %s AND target_id = %s AND artifact_url = %s",
                        [SYNC_TAG, tid, url],
                    )
                    pruned += cur.rowcount
    if not dry_run:
        c.commit()
    checked = sum(1 for r in reports if r["verified"])
    print(
        f"lean-links: synced {synced} Lean formalization links on {len({r['target_id'] for r in reports})} papers "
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
        return cmd_sync_curated(args)
    if args.cmd == "sync-corpora":
        return cmd_sync_corpora(args)
    return cmd_sync(args)


if __name__ == "__main__":
    sys.exit(main())
