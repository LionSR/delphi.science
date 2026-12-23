"""Multi-package `formalization.yaml` monorepo corpus sync (Google DeepMind Formal Papers & LeanPool).

Shallow sparse-checkouts only `**/formalization.yaml` manifests from each monorepo, parses exact
verification metadata (`sorry_count`, standard vs `@[megatheorem]` axioms, `review.status`, `models`),
resolves source papers against indexed Delphi records, and writes honest formal reproduction reports.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import delphi.core as CC
import delphi.db.citations as citation_db
import delphi.manifests as RP

FORMAL_PAPERS_SYNC_TAG = "formal-papers"
LEAN_POOL_SYNC_TAG = "lean-pool"
# google-deepmind/formal-papers-<bucket>: pre1500, centuries/decades up to the 1990s, then one repo per year.
FORMAL_PAPERS_DEFAULT_YEARS = (
    "pre1500", "1500s", "1600s", "1700s", "1800s", "1900s", "1910s", "1920s", "1930s", "1940s", "1950s",
    "1960s", "1970s", "1980s", "1990s", *(str(y) for y in range(2000, 2028)),
)


def sparse_checkout_yamls(repo_slug: str, dest: Path, pattern: str = "**/formalization.yaml") -> list[Path]:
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


def resolve_yaml_targets(
    rel_dir: str,
    yaml_text: str,
    indexed_records: set[str] | dict[str, Any],
    doi_to_id: dict[str, str],
    *,
    allow_arxiv_dir: bool = False,
) -> list[str]:
    """Resolves indexed Delphi target IDs formalized by one `formalization.yaml` package."""
    tids: set[str] = set()
    if allow_arxiv_dir and rel_dir.startswith("arxiv/"):
        aid = CC.strip_arxiv_version(rel_dir.split("/", 1)[1])
        cand = f"arxiv/{aid}"
        if cand in indexed_records and cand not in RP.SKIP_FORMALIZE_TARGETS:
            tids.add(cand)
        return sorted(tids)

    for ref in RP.parse_formalization_yaml_refs(yaml_text):
        if ref.get("relation") != "formalizes":
            continue
        tid = ref.get("target_id")
        if (not tid or tid not in indexed_records) and ref.get("parsed", {}).get("doi"):
            tid = doi_to_id.get(ref["parsed"]["doi"].lower())
        if tid and tid in indexed_records and tid not in RP.SKIP_FORMALIZE_TARGETS:
            tids.add(tid)
    return sorted(tids)


_README_REF_RE = re.compile(r"README\.md(?:#([A-Za-z0-9_.-]+))?", re.I)
_NO_DIVERGENCE_RE = re.compile(
    r"^(?:none|no\s+(?:substantive\s+|known\s+|material\s+)?divergences?)\b",
    re.I,
)
_SEE_ONLY_RE = re.compile(
    r"^(?:see\s+)?(?:(?:section|##)\s*)?(?:formalization\s+notes\s+(?:in|of)\s+)?"
    r"README\.md(?:#[A-Za-z0-9_.-]+|\s*[\(,]\s*(?:section\s+)?formalization\s+notes\s*\)?)?\.?$",
    re.I,
)
_TRAILING_SEE_RE = re.compile(
    r"\s*[;—–-]*\s*(?:see\s+)?(?:##\s*Formalization\s+Notes\s+in\s+)?README\.md(?:#[A-Za-z0-9_.-]+|\s*\([^)]*\))?\.?\s*$",
    re.I,
)


def _formal_papers_divergence_info(
    repo: str,
    pkg_rel_dir: str,
    divergences_raw: str,
) -> tuple[str, str]:
    """Parses `fidelity.divergences` into `(notes_url, inline_summary)`.

    Skips explicit `"None..."` declarations, links to `README.md#formalization-notes` (or the
    explicit anchor) when divergences are declared, and strips boilerplate `See README.md...`
    wrappers from any inline summary.
    """
    raw = CC.clean_text(divergences_raw, 400)
    if not raw or _NO_DIVERGENCE_RE.match(raw):
        return "", ""
    m = _README_REF_RE.search(raw)
    anchor = (m.group(1) if m and m.group(1) else "formalization-notes").strip()
    notes_url = f"https://github.com/{repo}/blob/main/{pkg_rel_dir}/README.md#{anchor}"
    if _SEE_ONLY_RE.match(raw):
        return notes_url, ""
    summary = CC.clean_text(_TRAILING_SEE_RE.sub("", raw).strip(" ;—–-"), 240)
    return notes_url, summary


def build_formal_paper_report(
    *,
    target_id: str,
    year: str,
    pkg_rel_dir: str,
    meta: dict[str, Any],
    source_record_id: str | None,
    library_id: str | None = "github/google-deepmind__formal-papers",
) -> dict[str, Any]:
    """Constructs one epistemically accurate reproduction report for a Google DeepMind Formal Papers package."""
    verified = bool(meta.get("verified_by_yaml"))
    sorry_count = meta.get("sorry_count")
    extra_axioms = list(meta.get("extra_axioms") or [])
    models = list(meta.get("models") or [])
    review_status = str(meta.get("review_status") or "agent-reviewed")

    who_parts = [p for p in (", ".join(models[:2]), review_status) if p]
    who = f" ({', '.join(who_parts)})" if who_parts else ""
    sorry_note = "0 sorries" if sorry_count == 0 else (f"{sorry_count} sorries" if sorry_count is not None else "Lean 4")
    ax_note = (
        f"{len(extra_axioms)} megatheorem/extra axiom{'s' if len(extra_axioms) != 1 else ''}"
        if extra_axioms else "standard axioms"
    )
    suffix = "" if verified else "; statement alignment not human-audited"
    coverage = f"Google DeepMind Formal Papers{who}: Lean 4 proof ({sorry_note}, {ax_note}{suffix})"

    repo = f"google-deepmind/formal-papers-{year}"
    url = f"https://github.com/{repo}/tree/main/{pkg_rel_dir}"
    notes_url, divergences_summary = _formal_papers_divergence_info(
        repo, pkg_rel_dir, str(meta.get("divergences") or "")
    )
    per_target = meta.get("per_target") if isinstance(meta.get("per_target"), dict) else {}
    target_meta = per_target.get(target_id) if isinstance(per_target.get(target_id), dict) else {}
    source_version = CC.clean_text(target_meta.get("source_version") or (meta.get("source_version") if not per_target else ""), 40)
    author_endorsement = CC.clean_text(target_meta.get("author_endorsement") or (meta.get("author_endorsement") if not per_target else ""), 40)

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
    if source_version:
        metrics["source_version"] = source_version
    if author_endorsement:
        metrics["author_endorsement"] = author_endorsement
    if notes_url:
        metrics["notes_url"] = notes_url
    if divergences_summary:
        metrics["divergences"] = divergences_summary
        # Autonomous AI inline divergence summary: calibrated at C1 (preliminary, unaudited)
        # so it surfaces cleanly on the record page without promoting outcome to "discrepancy".
        metrics["max_confidence"] = 1
        metrics["discrepancies"] = [{
            "id": f"fp-notes-{pkg_rel_dir.replace('/', '-')}",
            "title": divergences_summary,
            "target": "source",
            "url": notes_url,
            "confidence": 1,
            "confirmed_by": "none",
            **({"source_version": source_version} if source_version else {}),
        }]

    return {
        "target_id": target_id,
        "source_record_id": source_record_id,
        "library_id": library_id,
        "artifact_url": url,
        "coverage": CC.clean_text(coverage, 240),
        "outcome": "reproduced" if verified else "partial",
        "verified": verified,
        "metrics": metrics,
    }


def build_lean_pool_report(
    *,
    target_id: str,
    pkg_rel_dir: str,
    meta: dict[str, Any],
    source_record_id: str | None = "github/LeanPool__lean-pool",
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
        "coverage": CC.clean_text(coverage, 240),
        "outcome": "reproduced" if verified else "partial",
        "verified": verified,
        "metrics": metrics,
    }


def discover_formal_papers_years(requested_years: list[str] | None = None) -> list[str]:
    """Discovers `google-deepmind/formal-papers-YYYY` year repos via GitHub org API with static fallback."""
    if requested_years:
        return [y.strip() for y in requested_years if y.strip()]
    org_repos = CC.cached_json("https://api.github.com/orgs/google-deepmind/repos?per_page=100&sort=updated", "lean-links-org")
    years = set(FORMAL_PAPERS_DEFAULT_YEARS)
    if isinstance(org_repos, list):
        for r in org_repos:
            m = re.match(r"^formal-papers-(\d{4}|\d{3,4}0s|pre\d+)$", str(r.get("name") or ""))
            if m:
                years.add(m.group(1))
    return sorted(years)


def _persist_corpus_reports(
    conn: Any,
    reports: list[dict[str, Any]],
    *,
    sync_tag: str,
    dry_run: bool,
    delete_legacy_source_id: str | None = None,
) -> int:
    """Batch-persists corpus reproduction rows and updates `records` + `entries` formalization flags."""
    import delphi.db.store as store

    if dry_run or not reports:
        return 0
    pairs = [(r["target_id"], r["artifact_url"], bool(r["verified"])) for r in reports]
    with conn.cursor() as cur:
        if delete_legacy_source_id:
            cur.execute(
                "DELETE FROM open_index.reproductions WHERE source_record_id = %s AND metrics->>'sync' = 'lean-links'",
                [delete_legacy_source_id],
            )
        citation_db.upsert_reproductions(reports, cursor=cur, only_overwrite_sync=sync_tag)
        patched = store.add_record_formalizations(cur, pairs)
    conn.commit()
    return patched


def sync_corpora(
    *,
    corpus: str = "all",
    years: list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Syncs Google DeepMind Formal Papers and/or LeanPool multi-package `formalization.yaml` monorepos."""
    import delphi.db.store as store

    CC.set_github_token(CC.active_github_token() or CC.github_token())
    c = store.conn()

    indexed_records = {
        r[0]: r[1]
        for r in c.execute(
            """
            SELECT r.id, lower(coalesce(f.doi, ''))
            FROM open_index.records r
            LEFT JOIN open_index.record_resources f ON f.id = r.id
            WHERE NOT r.gone AND r.source = ANY(%s)
            """,
            [list(CC.PAPER_SOURCES)],
        ).fetchall()
    }
    doi_to_id = {doi: rid for rid, doi in indexed_records.items() if doi}
    corpus_records = {
        r[0]
        for r in c.execute(
            "SELECT id FROM open_index.records WHERE NOT gone AND (id LIKE 'github/google-deepmind__formal-papers%%' OR id = 'github/LeanPool__lean-pool')"
        ).fetchall()
    }

    counts = {"formal_papers": 0, "lean_pool": 0}

    if corpus in ("all", "formal-papers"):
        fp_years = discover_formal_papers_years(years)
        fp_reports: list[dict[str, Any]] = []
        fp_lib = "github/google-deepmind__formal-papers" if "github/google-deepmind__formal-papers" in corpus_records else None
        for yr in fp_years:
            slug = f"google-deepmind/formal-papers-{yr}"
            cand_srid = f"github/google-deepmind__formal-papers-{yr}"
            srid = cand_srid if cand_srid in corpus_records else fp_lib
            with tempfile.TemporaryDirectory(prefix=f"delphi-fp-{yr}-") as td:
                try:
                    yamls = sparse_checkout_yamls(slug, Path(td))
                except subprocess.CalledProcessError:
                    print(f"lean-links (formal-papers): skipping {slug} (unavailable)", flush=True)
                    continue
                matched_yr = 0
                for yp in yamls:
                    rel_dir = str(yp.parent.relative_to(td)).replace("\\", "/")
                    txt = yp.read_text(encoding="utf-8", errors="replace")
                    meta = RP.parse_formalization_yaml_meta(txt)
                    for tid in resolve_yaml_targets(rel_dir, txt, indexed_records, doi_to_id, allow_arxiv_dir=True):
                        fp_reports.append(build_formal_paper_report(
                            target_id=tid,
                            year=yr,
                            pkg_rel_dir=rel_dir,
                            meta=meta,
                            source_record_id=srid,
                            library_id=fp_lib,
                        ))
                        matched_yr += 1
                print(f"lean-links (formal-papers): {slug}: {matched_yr}/{len(yamls)} packages matched indexed papers", flush=True)

        patched = _persist_corpus_reports(c, fp_reports, sync_tag=FORMAL_PAPERS_SYNC_TAG, dry_run=dry_run)
        counts["formal_papers"] = len(fp_reports)
        if dry_run:
            print(f"lean-links (formal-papers): [dry-run] would sync {len(fp_reports)} links.", flush=True)
        elif fp_reports:
            checked = sum(1 for r in fp_reports if r["verified"])
            mega = sum(1 for r in fp_reports if (r["metrics"].get("megatheorem_count") or 0) > 0)
            print(
                f"lean-links (formal-papers): synced {len(fp_reports)} Formal Papers links "
                f"({checked} author-verified, {mega} with megatheorem axioms, {patched} records updated).",
                flush=True,
            )

    if corpus in ("all", "lean-pool"):
        lp_srid = "github/LeanPool__lean-pool" if "github/LeanPool__lean-pool" in corpus_records else None
        lp_reports: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="delphi-leanpool-") as td:
            try:
                yamls = sparse_checkout_yamls("LeanPool/lean-pool", Path(td))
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
                for tid in resolve_yaml_targets(rel_dir, txt, indexed_records, doi_to_id, allow_arxiv_dir=False):
                    if (tid, rel_dir) in seen_lp:
                        continue
                    seen_lp.add((tid, rel_dir))
                    lp_reports.append(build_lean_pool_report(
                        target_id=tid,
                        pkg_rel_dir=rel_dir,
                        meta=meta,
                        source_record_id=lp_srid,
                    ))

        patched = _persist_corpus_reports(
            c,
            lp_reports,
            sync_tag=LEAN_POOL_SYNC_TAG,
            dry_run=dry_run,
            delete_legacy_source_id=lp_srid,
        )
        counts["lean_pool"] = len(lp_reports)
        if dry_run:
            print(f"lean-links (lean-pool): [dry-run] would sync {len(lp_reports)} links.", flush=True)
        elif lp_reports:
            checked = sum(1 for r in lp_reports if r["verified"])
            print(
                f"lean-links (lean-pool): synced {len(lp_reports)} LeanPool package links across "
                f"{len({r['target_id'] for r in lp_reports})} papers ({checked} YAML-verified, {patched} records updated).",
                flush=True,
            )

    return counts
