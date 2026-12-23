"""Links papers to their Lean formalizations: merges the evidence into reproduction reports and syncs them to Postgres."""

from __future__ import annotations

import datetime as dt
from typing import Any, Iterable

from delphi.core.identity import clean_text
import delphi.core as CC
import delphi.db.citations as citation_db
import delphi.db.store as store
from delphi.citations.external.arxiv_promote import promote_arxiv_targets
from delphi.formal.artifacts import PLATFORM_LABELS, SKIP_TARGET_IDS
from delphi.sources.arxiv_search import search_arxiv, submitted_between
from delphi.formal.evidence import (
    comment_evidence,
    db_evidence,
    enrich_yaml_citation_evidence,
    non_arxiv_paper_evidence,
)

SYNC_TAG = "lean-links"
_LEAN_FIELDS = (
    "co:lean OR co:mathlib OR co:formalization OR co:formalisation OR co:formalized OR co:formalised "
    "OR ti:lean OR ti:mathlib OR abs:lean OR abs:mathlib"
)


def lean_query(since: dt.date, until: dt.date) -> str:
    """arXiv API search query for Lean mentions and formalization links whose repositories confirm Lean."""
    return f"({_LEAN_FIELDS}) AND {submitted_between(since, until)}"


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
            "coverage": clean_text(coverage, 240),
            "outcome": "reproduced" if checked else "partial",
            "verified": checked,
            "metrics": metrics,
        })
    return reports


def sync_links(
    *,
    since: str | None = None,
    max_results: int = 6000,
    skip_arxiv: bool = False,
    skip_yaml: bool = False,
    index_targets: bool = False,
    index_limit: int = 200,
    dry_run: bool = False,
) -> int:
    CC.set_github_token(CC.active_github_token() or CC.github_token())
    today = dt.date.today()
    since = dt.date.fromisoformat(since) if since else dt.date(today.year, 1, 1)
    c = store.conn()

    hits, complete = ([], True) if skip_arxiv else search_arxiv(lean_query(since, today), max_results=max_results, page_size=500)
    print(f"lean-links: {len(hits)} arXiv papers since {since} mention Lean/Mathlib (complete={complete})", flush=True)
    evidence = (
        comment_evidence(hits)
        + non_arxiv_paper_evidence(c)
        + db_evidence(c, check_yaml=False)
    )

    target_ids = sorted({e["target_id"] for e in evidence})
    indexed = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [target_ids]).fetchall()}
    promoted = 0
    missing = [t[6:] for t in target_ids if t.startswith("arxiv/") and t not in indexed and t not in SKIP_TARGET_IDS]
    if index_targets and missing:
        promoted_items = promote_arxiv_targets(
            c,
            missing[: index_limit],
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
    if not skip_yaml:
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
            if complete and not skip_arxiv:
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
