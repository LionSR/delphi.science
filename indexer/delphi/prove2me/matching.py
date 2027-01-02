"""Record indexing, candidate discovery, strict mission-to-record verification, and rotating backfill selection."""

from __future__ import annotations

import datetime as dt
import re
import time
from pathlib import Path
from typing import Any, Callable

import delphi.core as CC

from .client import _mission_detail_cache_path
from .parse import _extract_identifiers, author_surnames, norm_title, strip_mission_qualifier, title_tokens
from .urls import (
    ARXIV_RE,
    CACHE_DIR,
    OPENAI_MATH_RE,
    PAPER_SOURCES,
    PROBLEM_SOURCES,
    prove2me_path_key,
)


def extract_target_ids(
    mission: dict[str, Any],
    resources: list[dict[str, Any]],
    *,
    fallback_targets: list[str] | None = None,
) -> list[str]:
    """Resolves canonical Delphi target paper IDs linked to a Prove2me mission via resources, description, or backlinks."""
    targets: list[str] = []
    seen: set[str] = set()

    def _add(url: str = "", raw_text: str = "") -> None:
        tid, _, _ = CC.canonical_target(url=url or None, raw_text=raw_text)
        if tid and tid not in seen and not tid.startswith("web/"):
            seen.add(tid)
            targets.append(tid)

    ordered = sorted(
        resources,
        key=lambda r: (0 if str(r.get("type") or "").lower() == "paper" else 1),
    )
    for res in ordered:
        url = str(res.get("url") or "").strip()
        text = f"{res.get('title') or ''} {res.get('description') or ''}"
        _add(url=url, raw_text=text)

    if not targets:
        desc = str(mission.get("description") or "")
        for u in CC.URL_RE.findall(desc):
            _add(url=u, raw_text=u)
        if not targets:
            _add(raw_text=desc)

    if not targets and fallback_targets:
        for tid in fallback_targets:
            clean_tid = str(tid or "").strip()
            if clean_tid and clean_tid not in seen:
                seen.add(clean_tid)
                targets.append(clean_tid)
    return targets


def resolve_mission_toolchain(
    goals: list[dict[str, Any]],
    environments: dict[str, dict[str, Any]] | None = None,
    theorem_lookup: Callable[[str], dict[str, Any] | None] | None = None,
) -> tuple[str, str]:
    """Resolves (toolchain, mathlib_rev) from mission goals, optional theorem lookup, and environments map."""
    mathlib_rev = ""
    toolchain = ""
    for g in goals:
        rev = str(g.get("mathlib_rev") or "").strip()
        if rev:
            mathlib_rev = rev
            break
    if not mathlib_rev and theorem_lookup is not None:
        for g in goals:
            tid = str(g.get("theorem_id") or "").strip()
            if not tid:
                continue
            thm = theorem_lookup(tid)
            if isinstance(thm, dict):
                mathlib_rev = str(thm.get("mathlib_rev") or "").strip()
                toolchain = str(thm.get("toolchain") or "").strip()
                if mathlib_rev or toolchain:
                    break
            break  # Only probe the first goal with a theorem_id to avoid extra requests per mission.
    if mathlib_rev and not toolchain:
        env_info = (environments or {}).get(mathlib_rev)
        toolchain = str((env_info or {}).get("toolchain") or "").strip()
    return toolchain, mathlib_rev


def _record_arxiv_ids(rec: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    rid = str(rec.get("id") or "")
    if rid.startswith("arxiv/"):
        ids.add(rid[6:])
    for s in rec.get("same_as") or []:
        ss = str(s or "")
        if ss.startswith("arxiv/"):
            ids.add(ss[6:])
    if m := ARXIV_RE.search(str(rec.get("url") or "")):
        ids.add(m.group(1))
    return ids


def _record_hexagon_ids(rec: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    rid = str(rec.get("id") or "")
    if rid.startswith("hexagon/"):
        ids.add(rid[8:])
    for s in rec.get("same_as") or []:
        ss = str(s or "")
        if ss.startswith("hexagon/"):
            ids.add(ss[8:])
    return ids


def _record_doi(rec: dict[str, Any]) -> str:
    raw = str(rec.get("doi") or "").strip().lower()
    raw = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw)
    raw = re.sub(r"^doi:", "", raw).strip()
    if raw:
        return raw
    rid = str(rec.get("id") or "")
    if rid.startswith("doi/"):
        return rid[4:].replace("__", "/").lower()
    return ""


def build_record_index(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_id: dict[str, dict[str, Any]] = {}
    by_arxiv: dict[str, list[str]] = {}
    by_hexagon: dict[str, list[str]] = {}
    by_doi: dict[str, list[str]] = {}
    by_p2m_key: dict[str, list[str]] = {}
    by_norm_title: dict[str, list[str]] = {}
    ai_venue_tokens: list[tuple[str, set[str]]] = []

    for rec in records:
        rid = str(rec.get("id") or "")
        src = str(rec.get("source") or "")
        if not rid or rec.get("gone"):
            continue
        if src not in PAPER_SOURCES and src not in PROBLEM_SOURCES:
            continue
        by_id[rid] = rec
        for aid in _record_arxiv_ids(rec):
            by_arxiv.setdefault(aid, []).append(rid)
        for hid in _record_hexagon_ids(rec):
            by_hexagon.setdefault(hid, []).append(rid)
        if doi := _record_doi(rec):
            by_doi.setdefault(doi, []).append(rid)
        for u in rec.get("formalizations") or []:
            if pk := prove2me_path_key(str(u)):
                by_p2m_key.setdefault(pk, []).append(rid)
        nt = norm_title(rec.get("title") or "")
        if len(nt) >= 12:
            by_norm_title.setdefault(nt, []).append(rid)
        if src in ("openai-math", "app", "cogentic", "yang-mills-group", "anthropic-crypto-notes"):
            toks = title_tokens(rec.get("title") or "")
            if len(toks) >= 4:
                ai_venue_tokens.append((rid, toks))

    return {
        "by_id": by_id,
        "by_arxiv": by_arxiv,
        "by_hexagon": by_hexagon,
        "by_doi": by_doi,
        "by_p2m_key": by_p2m_key,
        "by_norm_title": by_norm_title,
        "ai_venue_tokens": ai_venue_tokens,
    }


def _eligible_for_mission_type(rec: dict[str, Any], mission_type: str) -> bool:
    src = str(rec.get("source") or "")
    if mission_type == "OpenProblem":
        return src in PROBLEM_SOURCES or src in PAPER_SOURCES
    return src in PAPER_SOURCES


def find_candidates(missions: list[dict[str, Any]], idx: dict[str, Any]) -> list[tuple[dict[str, Any], str, str]]:
    pairs: list[tuple[dict[str, Any], str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(m: dict[str, Any], rid: str, signal: str) -> None:
        rec = idx["by_id"].get(rid)
        if not rec or not _eligible_for_mission_type(rec, str(m.get("missionType") or "")):
            return
        key = (str(m["id"]), rid)
        if key not in seen:
            seen.add(key)
            pairs.append((m, rid, signal))

    for m in missions:
        murl = str(m.get("url") or "")
        mname = str(m.get("name") or "")
        mdesc = str(m.get("description") or "")

        if pk := prove2me_path_key(murl):
            for rid in idx["by_p2m_key"].get(pk, []):
                add(m, rid, "existing_link")

        ids = _extract_identifiers(f"{mname}\n{mdesc}")
        for aid in ids["arxivs"]:
            for rid in idx["by_arxiv"].get(aid, []):
                add(m, rid, "snippet_arxiv")
        for hid in ids["hexagons"]:
            for rid in idx["by_hexagon"].get(hid, []):
                add(m, rid, "snippet_hexagon")
        for doi in ids["dois"]:
            for rid in idx["by_doi"].get(doi, []):
                add(m, rid, "snippet_doi")

        for i, variant in enumerate(strip_mission_qualifier(mname)):
            sig = "exact_title" if i == 0 else "qualified_title"
            for rid in idx["by_norm_title"].get(variant, []):
                add(m, rid, sig)

        mtoks = title_tokens(mname)
        if len(mtoks) >= 4:
            for rid, rtoks in idx["ai_venue_tokens"]:
                inter = len(mtoks & rtoks)
                if inter >= 4 and inter / max(len(mtoks), len(rtoks)) >= 0.72:
                    add(m, rid, "token_overlap")

    return pairs


def verify_match(
    mission: dict[str, Any],
    detail: dict[str, Any],
    rec: dict[str, Any],
    signal: str,
) -> tuple[bool, str]:
    """Strictly verifies that a Prove2Me mission corresponds to the candidate Delphi record."""
    if detail.get("outcome") not in ("proved", "disproved"):
        return False, f"outcome={detail.get('outcome')}"

    rec_arxivs = _record_arxiv_ids(rec)
    rec_hexagons = _record_hexagon_ids(rec)
    rec_doi = _record_doi(rec)
    rec_src = str(rec.get("source") or "")
    rec_title_norm = norm_title(rec.get("title") or "")
    mission_variants = strip_mission_qualifier(str(mission.get("name") or ""))
    title_exact = rec_title_norm in mission_variants
    title_overlap = 0.0
    t_rec = title_tokens(str(rec.get("title") or ""))
    t_mis = title_tokens(str(mission.get("name") or ""))
    if t_rec and t_mis:
        title_overlap = len(t_rec & t_mis) / min(len(t_rec), len(t_mis))

    if signal == "existing_link":
        return True, "existing_link"

    goal_ids = detail.get("goal_ids") or {}
    prim_ids = detail.get("primary_ids") or {}
    all_ids = detail.get("all_ids") or {}
    full_low = str(detail.get("full_text") or "").lower()
    prim_low = str(detail.get("primary_text") or "").lower()

    goal_arxivs = set(goal_ids.get("arxivs") or [])
    prim_arxivs = set(prim_ids.get("arxivs") or [])
    all_arxivs = set(all_ids.get("arxivs") or [])
    prim_hexagons = set(prim_ids.get("hexagons") or [])
    all_hexagons = set(all_ids.get("hexagons") or [])
    prim_dois = set(prim_ids.get("dois") or [])
    all_dois = set(all_ids.get("dois") or [])
    all_openai_paths = [p.lower() for p in (all_ids.get("openai_paths") or [])]

    if rec_arxivs and goal_arxivs and not (rec_arxivs & goal_arxivs):
        return False, f"goal_arxiv_conflict:{sorted(goal_arxivs)}"

    mname_low = str(mission.get("name") or "").lower()
    is_openai_mission = bool(re.search(r"(?:\(\s*openai\s*\)|[—–-]\s*openai\b|\bopenai\b)", mname_low))
    rec_authors_low = " ".join(str(a).lower() for a in (rec.get("authors") or []))
    if is_openai_mission and rec_src != "openai-math" and "openai" not in rec_authors_low and not (rec_arxivs & goal_arxivs):
        return False, "openai_mission_non_openai_record"

    openai_match = False
    if rec_src == "openai-math":
        rec_url = str(rec.get("url") or "").lower()
        m_folder = OPENAI_MATH_RE.search(rec_url)
        folder_slug = ""
        if m_folder:
            parts = m_folder.group(1).lower().split("/")
            folder_slug = "/".join(parts[1:]) if parts[0] == "preprints" and len(parts) > 1 else parts[0]
        if folder_slug and any(f"/{folder_slug}/" in f"/{p}/" or p.endswith(f"/{folder_slug}") or p == folder_slug for p in all_openai_paths):
            openai_match = True
        elif title_exact and (all_openai_paths or "openai" in prim_low):
            openai_match = True

    if openai_match:
        return True, "openai_math_match"

    id_in_goal = bool(rec_arxivs & goal_arxivs)
    id_in_primary = bool((rec_arxivs & prim_arxivs) or (rec_hexagons & prim_hexagons) or (rec_doi and rec_doi in prim_dois))
    id_in_any = bool((rec_arxivs & all_arxivs) or (rec_hexagons & all_hexagons) or (rec_doi and rec_doi in all_dois))

    surnames = author_surnames(rec.get("authors") if isinstance(rec.get("authors"), list) else [])
    matched_authors = [s for s in surnames if re.search(rf"(?<![a-z]){re.escape(s)}(?![a-z])", full_low)]

    if not id_in_goal:
        m_years = [int(y) for y in re.findall(r"\b(19\d{2}|20\d{2})\b", str(mission.get("name") or ""))]
        rec_year: int | None = None
        pub_m = re.match(r"^(19\d{2}|20\d{2})\b", str(rec.get("published") or ""))
        if pub_m:
            rec_year = int(pub_m.group(1))
        elif rec_arxivs:
            for aid in sorted(rec_arxivs):
                if am := re.match(r"^(\d{2})\d{2}\.\d{4,5}$", aid):
                    yy = int(am.group(1))
                    if 7 <= yy <= 29:
                        rec_year = 2000 + yy
                        break
        author_in_mname = any(re.search(rf"(?<![a-z]){re.escape(s)}(?![a-z])", mname_low) for s in surnames)
        if m_years and rec_year is not None and not author_in_mname and all(abs(y - rec_year) >= 2 for y in m_years):
            return False, f"mission_year_conflict:{m_years[0]}!={rec_year}"

    if title_exact and id_in_any:
        return True, "title+id"
    if id_in_goal and (title_overlap >= 0.4 or bool(matched_authors)):
        return True, "goal_id"
    if id_in_primary and len(prim_arxivs) == 1 and bool(rec_arxivs & prim_arxivs) and bool(matched_authors) and title_overlap >= 0.45:
        return True, "sole_primary_id+author"
    if id_in_primary and (title_overlap >= 0.55 or (title_overlap >= 0.45 and bool(matched_authors))):
        return True, "primary_id+title"
    if title_exact and matched_authors:
        return True, f"title+author({matched_authors[0]})"
    if title_exact and len(t_rec) >= 6 and len(rec_title_norm) >= 42:
        if rec_arxivs and prim_arxivs and not (rec_arxivs & prim_arxivs):
            return False, f"primary_arxiv_conflict:{sorted(prim_arxivs)}"
        return True, "specific_exact_title"

    return False, f"uncorroborated(exact={title_exact},overlap={title_overlap:.2f},authors={len(matched_authors)},id_any={id_in_any})"


def select_backfill_batch(
    unmatched: list[dict[str, Any]],
    backfill_limit: int,
    *,
    detail_ttl: int = 24 * 3600,
    cache_dir: Path = CACHE_DIR,
    today: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Selects a rotating backfill slice so permanently unmatched prefixes never starve later missions."""
    if backfill_limit <= 0 or len(unmatched) <= backfill_limit:
        return list(unmatched)
    now = time.time()
    uncached: list[dict[str, Any]] = []
    cached: list[dict[str, Any]] = []
    for m in unmatched:
        cpath = _mission_detail_cache_path(str(m.get("url") or ""), cache_dir=cache_dir)
        is_fresh = bool(detail_ttl > 0 and cpath and cpath.exists() and (now - cpath.stat().st_mtime <= detail_ttl))
        (cached if is_fresh else uncached).append(m)

    day_ord = (today or dt.date.today()).toordinal()

    def _rotate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not items:
            return []
        offset = (day_ord * backfill_limit) % len(items)
        return items[offset:] + items[:offset]

    ordered = _rotate(uncached) + _rotate(cached)
    return ordered[:backfill_limit]
