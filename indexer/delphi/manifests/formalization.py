"""`formalization.yaml` v0.4 metadata/reference parsers and Lean README formalization lead extraction."""

from __future__ import annotations

import re
from typing import Any

import delphi.core as CC
import delphi.sources.base as SB
from delphi.manifests.yaml_util import safe_yaml_dict

STANDARD_LEAN_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
STATEMENT_ONLY_ROLES = frozenset({
    "statement-only",
    "conjecture-collection",
    "problem-collection",
    "benchmark",
})
# Foundational theorem-prover / library papers often mislisted under `sources:` instead of `related_formalizations:`.
SKIP_FORMALIZE_TARGETS = frozenset({
    "arxiv/1910.09336",  # The Lean Mathematical Library (Mathlib)
    "arxiv/2102.06205",  # The Lean 4 Theorem Prover and Programming Language
})
HUMAN_REVIEW_STATUSES = frozenset({
    "author-verified",
    "human-reviewed",
    "peer-reviewed",
    "community-reviewed",
})

_README_STOP_SECTION_RE = re.compile(
    r"(?im)^#{1,3}\s+(?:references|bibliography|related\s+work|prior\s+work|citations(?:\s+&\s+downstream)?|"
    r"downstream\s+use|acknowledg(?:e)?ments?|license|building|installation|how\s+to\s+build)\b"
)
_README_FORMALIZES_RE = re.compile(
    r"\b(?:lean\s*4?\s+(?:formali[sz]ation|proof|verification)\s+(?:of|for)|"
    r"(?:this|the)\s+(?:formali[sz]ation|repository|project)\s+(?:accompanies|formali[sz]es|proves|verifies)|"
    r"formali[sz]es\s+(?:the\s+)?(?:main\s+)?(?:results?|theorems?|proofs?|paper|conjecture|construction)|"
    r"proves\s+(?:the\s+)?(?:main\s+)?(?:results?|theorems?)\s+of|"
    r"machine[- ]checked\s+(?:lean\s*4?\s+)?(?:formali[sz]ation|proof)\s+of)\b",
    re.I,
)
_INLINE_HEXAGON_RE = re.compile(r"\b(?:hexagon[:\s]+|hexagon\s+preprint\s+)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
_PAPER_TARGET_PREFIXES = ("arxiv/", "iacr/", "hexagon/", "openai-math/", "anthropic-science/", "anthropic-crypto-notes/", "aixiv-online/", "doi/")


def _yaml_source_relation(raw_rel: str, role: str, target_id: str | None) -> str:
    """Maps `formalization.yaml` source relationship + repository role to a Delphi citation relation."""
    if role in STATEMENT_ONLY_ROLES:
        return "cites"
    rel = (raw_rel or "").strip().lower()
    if rel in ("adapts", "extends"):
        return "adapts"
    if rel and rel != "formalizes":
        return "cites"
    if target_id and target_id in SKIP_FORMALIZE_TARGETS:
        return "cites"
    return "formalizes"


def _opt_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _parse_status_and_results(status: dict[str, Any]) -> dict[str, Any]:
    """Parses `status:` sorries, axioms, comparator presence, and `main_results:` entries."""
    sorry_count = _opt_int(status.get("sorry_count"))
    sorry_in_defs = _opt_int(status.get("sorry_in_definitions"))
    raw_axioms = status.get("axioms") if isinstance(status.get("axioms"), list) else []
    top_axioms = [SB.clean(str(a)) for a in raw_axioms if str(a).strip()]

    main_results: list[dict[str, Any]] = []
    has_comparator = False
    for mr in status.get("main_results") or []:
        if not isinstance(mr, dict):
            continue
        decl = SB.clean(str(mr.get("declaration") or ""))
        fpath = SB.clean(str(mr.get("file") or ""))
        comp = SB.clean(str(mr.get("comparator_config") or ""))
        if comp:
            has_comparator = True
        mr_ax = (
            [SB.clean(str(a)) for a in (mr.get("axioms") or []) if str(a).strip()]
            if isinstance(mr.get("axioms"), list)
            else []
        )
        if decl or fpath:
            main_results.append({
                "declaration": decl,
                "file": fpath,
                "comparator_config": comp,
                "sorry_count": _opt_int(mr.get("sorry_count")),
                "axioms": mr_ax,
            })

    all_mr_ax = list(dict.fromkeys(a for mr in main_results for a in mr["axioms"]))
    axioms = list(dict.fromkeys([*top_axioms, *all_mr_ax]))
    extra_axioms = [a for a in axioms if a not in STANDARD_LEAN_AXIOMS]

    axioms_clean = bool(axioms) and not extra_axioms
    mr_sorries_ok = all(mr["sorry_count"] in (0, None) for mr in main_results)
    mr_explicit_zero = bool(main_results) and all(mr["sorry_count"] == 0 for mr in main_results)
    sorries_ok = (
        (sorry_count == 0 or (sorry_count is None and mr_explicit_zero))
        and sorry_in_defs in (0, None)
        and mr_sorries_ok
    )
    effective_sorry_count = 0 if (sorry_count is None and mr_explicit_zero) else sorry_count

    return {
        "sorry_count": effective_sorry_count,
        "sorry_in_definitions": sorry_in_defs,
        "axioms": axioms,
        "extra_axioms": extra_axioms,
        "has_comparator": has_comparator,
        "main_results": main_results,
        "axioms_clean": axioms_clean,
        "sorries_ok": sorries_ok,
    }


def _add_clean_str_or_list(val: Any, out: list[str], seen: set[str]) -> None:
    items = val if isinstance(val, list) else ([val] if isinstance(val, str) else [])
    for item in items:
        ms = SB.clean(str(item))
        if ms and ms not in seen:
            seen.add(ms)
            out.append(ms)


def _parse_automation_models(automation: dict[str, Any]) -> list[str]:
    """Extracts deduplicated model/framework names from `automation.models`, `automation.framework`, and `automation.methods[]`."""
    models: list[str] = []
    seen_models: set[str] = set()
    _add_clean_str_or_list(automation.get("models"), models, seen_models)
    _add_clean_str_or_list(automation.get("framework"), models, seen_models)
    for meth in automation.get("methods") or []:
        if not isinstance(meth, dict):
            continue
        _add_clean_str_or_list(meth.get("models"), models, seen_models)
        for key in ("framework", "harness", "tool"):
            _add_clean_str_or_list(meth.get(key), models, seen_models)
    return models


def _parse_per_target_meta(sources: Any, role: str) -> dict[str, dict[str, Any]]:
    """Extracts per-target location, file, declarations, audit URL, and endorsement for `formalizes` sources."""
    per_target: dict[str, dict[str, Any]] = {}
    for src in sources or []:
        if not isinstance(src, dict):
            continue
        title = SB.clean(str(src.get("title") or ""))
        ident = SB.clean(str(src.get("id") or src.get("url") or ""))
        raw = f"{title} ({ident})".strip() if title and ident else (title or ident)
        tid, _, _ = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=raw)
        rel = _yaml_source_relation(SB.clean(str(src.get("relationship") or "")), role, tid)
        if not tid or rel != "formalizes":
            continue
        entry_meta: dict[str, Any] = {}
        if loc := SB.clean(str(src.get("location") or src.get("coverage") or "")):
            entry_meta["location"] = loc
        if sfile := SB.clean(str(src.get("file") or "")).lstrip("/"):
            entry_meta["file"] = sfile
        raw_decls = src.get("declarations") or src.get("goal_titles")
        if isinstance(raw_decls, list):
            decls = [SB.clean(str(d)) for d in raw_decls if SB.clean(str(d))]
            if decls:
                entry_meta["declarations"] = decls[:8]
        if sa := SB.clean(str(src.get("audit_url") or "")):
            if sa.startswith(("https://", "http://")):
                entry_meta["audit_url"] = sa
        if endorse := SB.clean(str(src.get("author_endorsement") or "")):
            entry_meta["author_endorsement"] = endorse
        if sv := SB.clean(str(src.get("arxiv_version") or src.get("version") or "")):
            entry_meta["source_version"] = sv
        if entry_meta:
            per_target[tid] = entry_meta
    return per_target


def _parse_review_meta(review: dict[str, Any], status: dict[str, Any], proj: dict[str, Any]) -> tuple[str, str]:
    """Extracts `(review_status, audit_url)` from review/status/project blocks."""
    review_status = SB.clean(str(review.get("status") or ""))
    audit_url = SB.clean(str(review.get("audit_url") or status.get("audit_url") or proj.get("audit_url") or ""))
    if not audit_url.startswith(("https://", "http://")):
        audit_url = ""
    return review_status, audit_url


def parse_formalization_yaml_meta(text: str) -> dict[str, Any]:
    """Extracts structured verification & epistemic metadata from mathlib-initiative `formalization.yaml` v0.4."""
    doc = safe_yaml_dict(text)
    if not doc:
        return {}
    proj = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    repo = doc.get("repository") if isinstance(doc.get("repository"), dict) else {}
    status = doc.get("status") if isinstance(doc.get("status"), dict) else {}
    review = doc.get("review") if isinstance(doc.get("review"), dict) else {}
    automation = doc.get("automation") if isinstance(doc.get("automation"), dict) else {}
    fidelity = doc.get("fidelity") if isinstance(doc.get("fidelity"), dict) else {}

    role = SB.clean(str(repo.get("role") or "")).lower()
    review_status, audit_url = _parse_review_meta(review, status, proj)
    status_info = _parse_status_and_results(status)
    models = _parse_automation_models(automation)
    automation_method = SB.clean(str(automation.get("method") or "")).lower()
    automation_notes = SB.clean(str(automation.get("notes") or ""))
    divergences = SB.clean(str(fidelity.get("divergences") or ""))
    per_target = _parse_per_target_meta(doc.get("sources"), role)

    source_version = ""
    author_endorsement = ""
    # Only fall back to top-level version/endorsement from `formalizes` targets (never background refs).
    if len(per_target) == 1:
        sole = next(iter(per_target.values()))
        source_version = str(sole.get("source_version") or "")
        author_endorsement = str(sole.get("author_endorsement") or "")
    else:
        for tmeta in per_target.values():
            if not source_version and tmeta.get("source_version"):
                source_version = str(tmeta["source_version"])
            if not author_endorsement and tmeta.get("author_endorsement"):
                author_endorsement = str(tmeta["author_endorsement"])
            if source_version and author_endorsement:
                break

    # Strictly verified only when: not statement-only, 0 sorries (repo-level or every main_result),
    # standard axioms only (across both repo-level and main_results), AND backed by comparator or
    # explicit human/author review (never agent-reviewed alone).
    reviewed_or_comp = status_info["has_comparator"] or (review_status.lower() in HUMAN_REVIEW_STATUSES)
    verified_by_yaml = (
        (role not in STATEMENT_ONLY_ROLES)
        and status_info["sorries_ok"]
        and status_info["axioms_clean"]
        and reviewed_or_comp
    )

    return {
        "project_name": SB.clean(str(proj.get("name") or "")),
        "role": role,
        "sorry_count": status_info["sorry_count"],
        "sorry_in_definitions": status_info["sorry_in_definitions"],
        "axioms": status_info["axioms"],
        "extra_axioms": status_info["extra_axioms"],
        "has_comparator": status_info["has_comparator"],
        "main_results": status_info["main_results"],
        "review_status": review_status,
        "automation_method": automation_method,
        "automation_notes": automation_notes,
        "models": models,
        "audit_url": audit_url,
        "divergences": divergences,
        "source_version": source_version,
        "author_endorsement": author_endorsement,
        "per_target": per_target,
        "verified_by_yaml": verified_by_yaml,
    }


def parse_formalization_yaml_refs(text: str, *, evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts source papers from mathlib-initiative `formalization.yaml`."""
    doc = safe_yaml_dict(text)
    if not doc:
        return []
    repo = doc.get("repository") if isinstance(doc.get("repository"), dict) else {}
    role = SB.clean(str(repo.get("role") or "")).lower()
    out: list[dict[str, Any]] = []
    for src in doc.get("sources") or []:
        if not isinstance(src, dict):
            continue
        title = SB.clean(str(src.get("title") or ""))
        ident = SB.clean(str(src.get("id") or src.get("url") or ""))
        if not title and not ident:
            continue
        raw = f"{title} ({ident})".strip() if title and ident else (title or ident)
        tid, turl, doi = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=raw)
        doi = doi or CC.normalize_doi(ident) or CC.normalize_doi(turl)
        raw_rel = SB.clean(str(src.get("relationship") or ""))
        relation = _yaml_source_relation(raw_rel, role, tid)
        parsed = {
            k: str(src[k])
            for k in ("title", "id", "type", "url", "relationship", "location", "file", "audit_url", "author_endorsement")
            if src.get(k)
        }
        if doi:
            parsed["doi"] = doi
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": raw[:1200],
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": relation,
            "extractor": "formalization_yaml",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


def extract_readme_formalizes(
    text: str,
    *,
    is_lean_repo: bool,
    evidence_url: str = "",
    max_targets: int = 4,
) -> list[dict[str, Any]]:
    """Extracts primary formalized paper target(s) from a single-paper Lean repo/subproject README lead."""
    if not is_lean_repo or not text:
        return []
    m_stop = _README_STOP_SECTION_RE.search(text)
    lead = (text[: m_stop.start()] if m_stop else text)[:3500]
    if not _README_FORMALIZES_RE.search(lead):
        return []

    raw_urls = [CC.clean_url(u) for u in CC.URL_RE.findall(lead)]
    inline_arxiv = [f"https://arxiv.org/abs/{CC.strip_ver(am[1])}" for am in CC.ARXIV_RE.finditer(lead)]
    inline_hex = [f"https://hexagonmath.org/abs/{hm[1]}" for hm in _INLINE_HEXAGON_RE.finditer(lead)]

    found: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()
    for u in dict.fromkeys(x for x in (*raw_urls, *inline_arxiv, *inline_hex) if x):
        tid, turl, doi = CC.canonical_target(url=u, raw_text=u)
        if not tid or not tid.startswith(_PAPER_TARGET_PREFIXES):
            continue
        if tid in SKIP_FORMALIZE_TARGETS or tid in seen:
            continue
        seen.add(tid)
        found.append((tid, turl or u, doi))

    if not found or len(found) > max_targets:
        return []

    out: list[dict[str, Any]] = []
    for tid, turl, doi in found:
        parsed: dict[str, Any] = {"url": turl, "relationship": "formalizes"}
        if doi:
            parsed["doi"] = doi
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": turl,
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": "formalizes",
            "extractor": "readme_formalization",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out
