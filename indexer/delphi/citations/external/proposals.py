"""Automated upstream evidence verification for community citation proposals."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date as dt_date
from typing import Any

from psycopg.types.json import Jsonb

import delphi.citations.software as SW
import delphi.common as CC
import delphi.db.store as store
import delphi.manifests as RP
from delphi.citations.external import facade_attr

_PROPOSAL_PROBE_FILES: tuple[str, ...] = (
    "CITATION.cff",
    "lakefile.toml",
    "lakefile.lean",
    "lake-manifest.json",
    "pyproject.toml",
    "reproduction.yaml",
    "mission.yaml",
)
_SUFFIX_MATCH_SOURCES = frozenset({"arxiv", "hexagon", "palomar", "app"})


def _match_github_fork_evidence(
    github_meta: dict[str, Any] | None,
    cited_repo: str | None,
    today: str,
) -> dict[str, Any] | None:
    """Verifies whether `github_meta` confirms a direct fork or template parent matching `cited_repo`."""
    if not (isinstance(github_meta, dict) and cited_repo):
        return None
    parent_obj = github_meta.get("parent") or github_meta.get("template_repository")
    parent_full = ((parent_obj or {}).get("full_name") or "").lower() if isinstance(parent_obj, dict) else ""
    if parent_full != cited_repo:
        return None
    sw = facade_attr("SW", SW)
    diverged = sw.is_diverged_fork(github_meta)
    return {
        "verified": True,
        "deterministic": True,
        "method": "github_fork",
        "eligible": diverged,
        "evidence_snippet": f"GitHub parent repository matches {parent_full} (diverged={diverged}).",
        "checked_at": today,
    }


def _match_text_evidence(
    evidence_text: str | None,
    cited_rec: dict[str, Any],
    cited_repo: str | None,
    today: str,
) -> dict[str, Any] | None:
    """Checks evidence text for deterministic identifiers (DOI, repo, URL, record ID, Lean dependency)."""
    if not evidence_text:
        return None
    cited_id = cited_rec["id"]
    cited_url = (cited_rec.get("url") or "").strip().lower()
    cited_doi = (cited_rec.get("doi") or "").strip().lower()
    cited_suffix = cited_id.split("/", 1)[1].lower() if "/" in cited_id else cited_id.lower()

    low = evidence_text.lower()
    needles = (
        ("doi", cited_doi),
        ("github_repo", f"github.com/{cited_repo}" if cited_repo else ""),
        ("url", cited_url),
        ("record_id", cited_id.lower()),
        ("arxiv_or_id", cited_suffix if cited_rec.get("source") in _SUFFIX_MATCH_SOURCES and len(cited_suffix) >= 8 else ""),
    )
    for kind, needle in needles:
        if needle and needle in low:
            pos = low.find(needle)
            snippet = re.sub(r"\s+", " ", evidence_text[max(0, pos - 60) : pos + len(needle) + 120]).strip()[:280]
            return {
                "verified": True,
                "deterministic": True,
                "method": f"evidence_{kind}",
                "eligible": True,
                "evidence_snippet": snippet,
                "checked_at": today,
            }

    if cited_repo:
        rp = facade_attr("RP", RP)
        cc = facade_attr("CC", CC)
        deps = (
            *rp.parse_lakefile_toml(evidence_text),
            *rp.parse_lakefile_lean(evidence_text),
            *rp.parse_lake_manifest(evidence_text),
        )
        for dep in deps:
            if cc.github_repo(dep["url"]) == cited_repo:
                return {
                    "verified": True,
                    "deterministic": True,
                    "method": "lean_deps",
                    "eligible": True,
                    "evidence_snippet": f"Direct Lean dependency {dep['name']} -> {dep['url']}",
                    "checked_at": today,
                }
    return None


def verify_proposal_evidence(
    proposal: dict[str, Any],
    citing_rec: dict[str, Any],
    cited_rec: dict[str, Any],
    *,
    evidence_text: str | None = None,
    github_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically verifies whether upstream evidence backs a proposed (citing -> cited) edge."""
    del proposal, citing_rec
    today = dt_date.today().isoformat()
    sw = facade_attr("SW", SW)
    cited_repo = sw._gh_repo(cited_rec.get("repo") or cited_rec.get("url"))

    if verdict := _match_github_fork_evidence(github_meta, cited_repo, today):
        return verdict
    if verdict := _match_text_evidence(evidence_text, cited_rec, cited_repo, today):
        return verdict
    return {
        "verified": False,
        "deterministic": False,
        "method": "needs_human_review",
        "eligible": True,
        "evidence_snippet": "No deterministic upstream identifier match found automatically; awaiting reviewer confirmation.",
        "checked_at": today,
    }


def _fetch_proposal_evidence(
    ev_url: str | None,
    citing_info: dict[str, Any],
    citations_mod: Any,
) -> tuple[str | None, dict[str, Any] | None]:
    """Fetches proposal evidence text (explicit URL or citing repo manifests) and GitHub repo metadata."""
    ev_text: str | None = None
    if ev_url:
        fetch_u = ev_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
        ev_text = citations_mod.cached_text(fetch_u, "proposal-evidence", timeout=15)
    gh_meta = None
    if citing_gh := citing_info.get("gh_repo"):
        gh_meta = citations_mod.cached_json(f"https://api.github.com/repos/{citing_gh}", "github-meta")
        if not ev_text and isinstance(gh_meta, dict):
            branch = gh_meta.get("default_branch") or "main"
            for probe in _PROPOSAL_PROBE_FILES:
                if txt := citations_mod.cached_text(
                    f"https://raw.githubusercontent.com/{citing_gh}/{branch}/{probe}",
                    "github-files",
                ):
                    ev_text = (ev_text or "") + "\n" + txt
    return ev_text, gh_meta


def _build_cited_record(cited_id: str, cited_info: dict[str, Any], doi_by_id: dict[str, str]) -> dict[str, Any]:
    """Builds the normalized cited-record dictionary expected by `verify_proposal_evidence`."""
    return {
        **cited_info,
        "repo": f"https://github.com/{cited_info['gh_repo']}" if cited_info.get("gh_repo") else "",
        "doi": doi_by_id.get(cited_id, ""),
    }


def _persist_proposal_verdict(
    conn: Any,
    *,
    pid: Any,
    citing_id: str,
    cited_id: str,
    relation: str,
    ev_url: str | None,
    note: str | None,
    citing_info: dict[str, Any],
    verdict: dict[str, Any],
    resolver: Any,
    dry_run: bool,
) -> bool:
    """Persists one proposal verification outcome and returns True if auto-verified."""
    cc = facade_attr("CC", CC)
    if verdict["verified"] and verdict["deterministic"]:
        print(f"  + proposal #{pid}: {citing_id} -[{relation}]-> {cited_id} ({verdict['method']})")
        if not dry_run:
            pub = citing_info.get("published")
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE open_index.citation_proposals SET status = 'verified', verification = %s, reviewed_by = 'delphi-agent', reviewed_at = now() WHERE id = %s",
                    [Jsonb(verdict), pid],
                )
                cc.upsert_citations([{
                    "citing_key": citing_id,
                    "citing_id": citing_id,
                    "citing_source": citing_info["source"],
                    "cited_id": cited_id,
                    "relation": relation,
                    "same_group": resolver.same_group(citing_id, cited_id),
                    "eligible": bool(verdict.get("eligible", True)),
                    "evidence_url": ev_url or "",
                    "extractor": "proposal+agent",
                    "confidence": 1.0,
                    "context": (note or verdict.get("evidence_snippet") or "")[:280],
                    "cited_at": pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                }], mode="ignore", cursor=cur)
        return True

    print(f"  ? proposal #{pid}: {citing_id} -> {cited_id} held for human review")
    if not dry_run:
        conn.execute("UPDATE open_index.citation_proposals SET verification = %s WHERE id = %s", [Jsonb(verdict), pid])
    return False


def cmd_verify_proposals(args: argparse.Namespace) -> int:
    """Runs automated upstream evidence checks on pending open_index.citation_proposals."""
    from delphi.citations.resolver import load_resolver

    store_mod = facade_attr("store", store)
    verify_fn = facade_attr("verify_proposal_evidence", verify_proposal_evidence)
    tok = CC.facade_attr("citations", "github_token", CC.github_token)()
    CC.GH_TOKEN = tok
    c_mod = sys.modules.get("citations")
    if c_mod is not None:
        c_mod.GH_TOKEN = tok
    resolver = CC.facade_attr("citations", "load_resolver", load_resolver)()
    http_mod = c_mod if c_mod is not None else CC
    conn = store_mod.conn()
    rows = conn.execute(
        "SELECT id, citing_id, cited_id, relation, evidence_url, note FROM open_index.citation_proposals WHERE status = 'pending' ORDER BY created_at ASC LIMIT %s",
        [args.limit],
    ).fetchall()
    print(f"Checking {len(rows)} pending citation proposals...", flush=True)

    doi_by_id: dict[str, str] = {}
    for doi, rid in resolver.by_doi.items():
        doi_by_id.setdefault(rid, doi)

    promoted = held = 0
    for pid, citing_id, cited_id, relation, ev_url, note in rows:
        citing_info, cited_info = resolver.by_id.get(citing_id), resolver.by_id.get(cited_id)
        if not citing_info or not cited_info:
            continue
        ev_text, gh_meta = _fetch_proposal_evidence(ev_url, citing_info, http_mod)
        cited_rec = _build_cited_record(cited_id, cited_info, doi_by_id)
        verdict = verify_fn(
            {"id": pid, "citing_id": citing_id, "cited_id": cited_id, "relation": relation, "evidence_url": ev_url, "note": note},
            citing_info,
            cited_rec,
            evidence_text=ev_text,
            github_meta=gh_meta,
        )
        if _persist_proposal_verdict(
            conn,
            pid=pid,
            citing_id=citing_id,
            cited_id=cited_id,
            relation=relation,
            ev_url=ev_url,
            note=note,
            citing_info=citing_info,
            verdict=verdict,
            resolver=resolver,
            dry_run=bool(args.dry_run),
        ):
            promoted += 1
        else:
            held += 1
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {promoted} auto-verified, {held} awaiting human review.")
    return 0
