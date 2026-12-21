#!/usr/bin/env python3
"""Author-linked and registry-checked Lean 4 formalizations of arXiv papers, listed as formal reproductions.

Many recent arXiv papers ship a Lean 4 companion: the arXiv comment points at a GitHub repository
("Lean formalization: https://github.com/..."), the Lean files sit in the ancillary files, or a Palomar
registry entry / indexed Lean repository already formalizes the paper (`formalized_by`). This module
collects that evidence and writes it into `open_index.reproductions` next to numerical reproductions and
Prove2me missions, with `metrics.kind = "formal"` and `metrics.sync = "lean-links"`.

Epistemic policy (kept deliberately conservative):
- Palomar entry with status "registered" (Lean kernels checked the proof at a pinned commit) and a
  `formalizes` (not `adapts`) relation to the paper -> outcome "reproduced", verified=True, status "checked".
- Every other link (author-linked GitHub/GitLab/Codeberg repository, arXiv ancillary Lean files, indexed
  Lean repository) -> outcome "partial", verified=False, status "linked": the formalization exists, but
  Delphi has not checked that it builds, is sorry-free, or covers every result of the paper.
- Target papers gain `formalized = true` and the artifact URL in `formalizations[]`; only "checked" rows
  set `verified = true`.

Usage:
    python3 indexer/lean_links.py sync [--since 2026-01-01] [--index-targets] [--dry-run]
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
from typing import Any, Iterable

SYNC_TAG = "lean-links"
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
# Statement-only catalogs: they formalize a paper's open problems, not its results.
SKIP_REPOS = frozenset({"google-deepmind/formal-conjectures"})
PAPER_SOURCES = (
    "arxiv", "openai-math", "hexagon", "app",
    "anthropic-science", "cogentic", "yang-mills-group", "web",
)
PLATFORM_LABELS = {
    "palomar": "Palomar",
    "github": "GitHub",
    "gitlab": "GitLab",
    "codeberg": "Codeberg",
    "arxiv-anc": "arXiv ancillary files",
    "lean": "Lean repository",
}


def _clean(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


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
    import citation_common as CC

    langs = CC.cached_json(f"https://api.github.com/repos/{repo}/languages", "lean-links-languages")
    if langs is None:
        return None
    return isinstance(langs, dict) and "Lean" in langs


def comment_evidence(entries: Iterable[dict[str, str]], *, lean_check=github_is_lean, workers: int = 6) -> list[dict[str, Any]]:
    """Turns arXiv comment/abstract hits into confirmed (target_id, artifact) link candidates."""
    pending: list[tuple[dict[str, str], dict[str, Any], str]] = []
    for e in entries:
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


def db_evidence(c: Any, since: dt.date) -> list[dict[str, Any]]:
    """Existing companion links: Palomar/Lean/GitHub records in `formalized_by`, and Lean repos on formalized papers."""
    out: list[dict[str, Any]] = []
    rows = c.execute(
        """
        SELECT p.id, comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''), comp.verified,
               comp.title, comp.record->'formalizes', coalesce(comp.record->>'commit', '')
        FROM open_index.records p
        CROSS JOIN LATERAL jsonb_array_elements(
          CASE WHEN jsonb_typeof(p.record->'formalized_by') = 'array' THEN p.record->'formalized_by' ELSE '[]'::jsonb END
        ) b
        JOIN open_index.records comp ON comp.id = b->>'id'
        WHERE p.source = ANY(%s) AND NOT p.gone AND (p.source <> 'arxiv' OR p.published >= %s)
          AND NOT comp.gone AND comp.source IN ('palomar', 'github', 'lean')
        """,
        [list(PAPER_SOURCES), since],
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
    # Lean repositories attached directly to formalized papers (`repo`, non-Prove2me `formalizations[]`).
    rows = c.execute(
        """
        SELECT p.id, p.source, coalesce(p.url, ''), coalesce(p.record->>'repo', ''),
               CASE WHEN jsonb_typeof(p.record->'formalizations') = 'array' THEN p.record->'formalizations' ELSE '[]'::jsonb END
        FROM open_index.records p
        WHERE p.source = ANY(%s) AND NOT p.gone AND p.formalized AND (p.source <> 'arxiv' OR p.published >= %s)
        """,
        [list(PAPER_SOURCES), since],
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
    return out


def build_reports(evidence: Iterable[dict[str, Any]], record_ids: set[str]) -> list[dict[str, Any]]:
    """Merges evidence per (paper, repository) into reproduction rows; Palomar-checked evidence wins."""
    rank = {"palomar": 0, "companion-record": 1, "record-link": 2, "arxiv-comment": 3, "arxiv-summary": 4}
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
    from psycopg.types.json import Jsonb

    import citation_common as CC
    import prove2me as P
    import store

    CC.GH_TOKEN = CC.GH_TOKEN or CC.github_token()
    today = dt.date.today()
    since = dt.date.fromisoformat(args.since) if args.since else dt.date(today.year, 1, 1)
    dry_run = bool(args.dry_run)
    c = store.conn()

    hits, complete = ([], True) if args.skip_arxiv else fetch_arxiv_candidates(since, today, max_results=args.max_results)
    print(f"lean-links: {len(hits)} arXiv papers since {since} mention Lean/Mathlib (complete={complete})", flush=True)
    evidence = comment_evidence(hits) + db_evidence(c, since)

    target_ids = sorted({e["target_id"] for e in evidence})
    indexed = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [target_ids]).fetchall()}
    promoted = 0
    missing = [t[6:] for t in target_ids if t.startswith("arxiv/") and t not in indexed]
    if args.index_targets and missing:
        import external_citations as EXT
        import index as I
        import sources as S

        fetched = S.ArXiv().fetch_many(missing[: args.index_limit])
        day = S.today()
        for aid, raw in fetched.items():
            entry = {**raw, "added": day, "added_by": "harvest:lean-formalization-target", "refreshed": day}
            item = I.to_item(entry)
            if not item:
                continue
            promoted += 1
            indexed.add(item["id"])
            if not dry_run:
                with c.cursor() as cur:
                    EXT._upsert_promoted_entry(cur, entry, item)
        if not dry_run:
            c.commit()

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
    for rep in reports:
        emitted.add((rep["target_id"], rep["artifact_url"]))
        synced += 1
        if dry_run:
            print(f"  [dry-run] {rep['target_id']} <- {rep['artifact_url']} ({rep['metrics']['status']})")
            continue
        with c.cursor() as cur:
            cur.execute(
                """
                INSERT INTO open_index.reproductions
                  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                   compute, runtime, metrics, source_kind, verified)
                VALUES (%s, %s, NULL, %s, %s, %s, '', '', '', %s, 'manifest', %s)
                ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
                DO UPDATE SET coverage = excluded.coverage, outcome = excluded.outcome,
                  metrics = excluded.metrics, verified = excluded.verified, updated_at = now()
                WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)
                """,
                [rep["target_id"], rep["source_record_id"], rep["artifact_url"], rep["coverage"], rep["outcome"],
                 Jsonb(rep["metrics"]), rep["verified"], SYNC_TAG],
            )
            if P._patch_record_formalization(cur, rep["target_id"], rep["artifact_url"], rep["verified"]):
                patched += 1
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
        f"({checked} Palomar-checked, {patched} records updated, {promoted} targets promoted, "
        f"{skipped} unindexed targets skipped, {pruned} stale rows pruned)."
    )
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("sync", help="link Lean formalizations of arXiv papers and list them as formal reproductions")
    sp.add_argument("--since", help="earliest arXiv submission date (YYYY-MM-DD); default: January 1 of this year")
    sp.add_argument("--max-results", type=int, default=6000, help="cap on arXiv API hits to scan")
    sp.add_argument("--skip-arxiv", action="store_true", help="only use links already in the index (no arXiv API scan, no pruning)")
    sp.add_argument("--index-targets", action="store_true", help="index arXiv papers with Lean links that are not yet in Delphi")
    sp.add_argument("--index-limit", type=int, default=200)
    sp.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    if not (os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")):
        print("lean-links: SUPABASE_DB_URL / DATABASE_URL not set; skipping.")
        return 0
    return cmd_sync(args)


if __name__ == "__main__":
    sys.exit(main())
