"""Automated upstream evidence verification for community citation proposals."""

from __future__ import annotations

import re
from datetime import date as dt_date
from typing import Any, Iterator

from psycopg.types.json import Jsonb

import delphi.citations.software as SW
import delphi.core as CC
import delphi.db.citations as citation_db
import delphi.db.store as store
import delphi.manifests as RP
from delphi.citations.resolver import title_words
from delphi.index.deepseek import quoted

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
    diverged = SW.is_diverged_fork(github_meta)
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
        deps = (
            *RP.parse_lakefile_toml(evidence_text),
            *RP.parse_lakefile_lean(evidence_text),
            *RP.parse_lake_manifest(evidence_text),
        )
        for dep in deps:
            if CC.github_repo(dep["url"]) == cited_repo:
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
    cited_repo = CC.github_repo(cited_rec.get("repo") or cited_rec.get("url"))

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
) -> tuple[str | None, dict[str, Any] | None]:
    """Fetches proposal evidence text (explicit URL or citing repo manifests) and GitHub repo metadata."""
    ev_text: str | None = None
    if ev_url:
        fetch_u = ev_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
        ev_text = CC.cached_text(fetch_u, "proposal-evidence", timeout=15)
    gh_meta = None
    if citing_gh := citing_info.get("gh_repo"):
        gh_meta = CC.cached_json(f"https://api.github.com/repos/{citing_gh}", "github-meta")
        if not ev_text and isinstance(gh_meta, dict):
            branch = gh_meta.get("default_branch") or "main"
            for probe in _PROPOSAL_PROBE_FILES:
                if txt := CC.cached_text(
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
    if verdict["verified"]:
        print(f"  + proposal #{pid}: {citing_id} -[{relation}]-> {cited_id} ({verdict['method']})")
        if not dry_run:
            pub = citing_info.get("published")
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE open_index.citation_proposals SET status = 'verified', verification = %s, reviewed_by = 'delphi-agent', reviewed_at = now() WHERE id = %s",
                    [Jsonb(verdict), pid],
                )
                citation_db.upsert_citations([{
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


def pending_proposals(conn: Any, resolver: Any, limit: int) -> Iterator[dict[str, Any]]:
    """The pending proposals between indexed records, each with its evidence text and the rules' verdict: the arguments
    of _persist_proposal_verdict, and `text`."""
    rows = conn.execute(
        "SELECT id, citing_id, cited_id, relation, evidence_url, note FROM open_index.citation_proposals WHERE status = 'pending' ORDER BY created_at ASC LIMIT %s",
        [limit],
    ).fetchall()
    print(f"Checking {len(rows)} pending citation proposals...", flush=True)
    doi_by_id: dict[str, str] = {}
    for doi, rid in resolver.by_doi.items():
        doi_by_id.setdefault(rid, doi)
    for pid, citing_id, cited_id, relation, ev_url, note in rows:
        citing_info, cited_info = resolver.by_id.get(citing_id), resolver.by_id.get(cited_id)
        if not citing_info or not cited_info:
            continue
        text, gh_meta = _fetch_proposal_evidence(ev_url, citing_info)
        verdict = verify_proposal_evidence(
            {"id": pid, "citing_id": citing_id, "cited_id": cited_id, "relation": relation, "evidence_url": ev_url, "note": note},
            citing_info,
            _build_cited_record(cited_id, cited_info, doi_by_id),
            evidence_text=text,
            github_meta=gh_meta,
        )
        yield {"pid": pid, "citing_id": citing_id, "cited_id": cited_id, "relation": relation, "ev_url": ev_url, "note": note,
               "citing_info": citing_info, "verdict": verdict, "text": text or ""}


PASSAGE = 500
NAMED = 0.6  # the share of a title's words that a quoted reference must have


def _title_share(title: str, text: str) -> float:
    title_set = set(title_words(title))
    return len(title_set & set(title_words(text))) / len(title_set) if title_set else 0.0


def held_proposals(conn: Any, resolver: Any, limit: int = 50) -> list[dict[str, Any]]:
    """The `cites` proposals the rules leave open, with the passages of the evidence that share most words with the cited
    title. One whose evidence shares too few is left for a person."""
    items = []
    for p in pending_proposals(conn, resolver, limit):
        cited = resolver.by_id[p["cited_id"]]
        if p["verdict"]["verified"] or p["relation"] != "cites":
            continue
        text = re.sub(r"\s+", " ", p["text"])
        parts = [text[i:i + PASSAGE] for i in range(0, len(text), PASSAGE // 2)]
        best = sorted(((_title_share(cited["title"], part), part) for part in parts), key=lambda x: -x[0])[:3]
        if passages := [part for share, part in best if share >= NAMED]:
            items.append({
                "cited": {"title": cited["title"], "authors": cited["authors"][:200], "published": str(cited["published"] or "")},
                "passages": passages, "_proposal": p,
            })
    return items


def check_cites(item: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """{cites, quote}; a yes needs a reference that stands in a passage and names the cited title."""
    if r["cites"] is not True:
        return {"cites": False, "quote": ""}
    if not any(quoted(r["quote"], p) for p in item["passages"]) or _title_share(item["cited"]["title"], r["quote"]) < NAMED:
        raise ValueError("the quote does not show the reference")
    return {"cites": True, "quote": r["quote"][:280]}


def store_cites(conn: Any, answers: list[tuple[dict[str, Any], dict[str, Any]]], resolver: Any) -> dict[str, int]:
    """Verifies the proposals whose reference was found; the others keep waiting for a person."""
    verified = 0
    for item, r in answers:
        if r["cites"]:
            verdict = {"verified": True, "deterministic": False, "method": "deepseek_quote", "eligible": True,
                       "evidence_snippet": r["quote"], "checked_at": dt_date.today().isoformat()}
            context = {k: v for k, v in item["_proposal"].items() if k not in ("text", "verdict")}
            verified += _persist_proposal_verdict(conn, **context, verdict=verdict, resolver=resolver, dry_run=False)
    return {"verified": verified, "waiting": len(answers) - verified}


def verify_proposals(*, limit: int = 50, dry_run: bool = False) -> int:
    """Runs automated upstream evidence checks on pending open_index.citation_proposals."""
    from delphi.citations.resolver import load_resolver

    tok = CC.github_token()
    CC.set_github_token(tok)
    resolver = load_resolver()
    conn = store.conn()
    promoted = held = 0
    for proposal in pending_proposals(conn, resolver, limit):
        proposal.pop("text")
        if _persist_proposal_verdict(conn, **proposal, resolver=resolver, dry_run=dry_run):
            promoted += 1
        else:
            held += 1
    mode = "[dry-run] " if dry_run else ""
    print(f"{mode}Done: {promoted} auto-verified, {held} awaiting human review.")
    return 0
