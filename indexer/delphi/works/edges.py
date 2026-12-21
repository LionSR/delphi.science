"""Record normalization, umbrella/citation detection, and edge-building passes for work grouping."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Iterable

import citation_common as CC
from delphi.works.matching import (
    _SLUG_STOP,
    _ascii_lower,
    _distinctive_slug_tokens,
    _is_org_only_author,
    _pub_year,
    _title_token_jaccard,
    count_shared_person_authors,
    norm_summary_prefix,
    norm_title,
    person_author_match,
    record_gh_slug_and_owner,
)

PAPER_SOURCES = CC.ALL_PAPER_SOURCES

SAME_SOURCE_DUP_SOURCES = frozenset({
    "hexagon", "openai-math", "palomar", "app", "anthropic-science", "cogentic",
})

_PALOMAR_ID_RE = re.compile(r"(PALOMAR-\d{4}-\d{2}-\d{2}-\d+)")
_CFF_COMPANION_RE = re.compile(r"Cites companion paper arXiv:(\d{4}\.\d{4,5})")

_THIRD_PARTY_SUMMARY_RE = re.compile(
    r"^(?:a\s+)?(?:lean(?:\s*4)?(?:\s*/\s*mathlib)?\s+)?(?:formalization|proof|adaptation)\s+of\s+(?:the\s+)?(?:theorem\s+of\s+|paper\s+|work\s+of\s+|arxiv:|(?=[A-Z][a-z]+\s+[A-Z]))",
    re.I,
)


def _lab_family(rec: dict[str, Any]) -> str:
    src = str(rec.get("source") or "")
    rid = str(rec.get("id") or "").lower()
    au = _ascii_lower(str(rec.get("authors") or ""))
    if src == "anthropic-science" or rid.startswith(("lean/anthropics__", "github/anthropics__")):
        return "anthropic"
    if src == "openai-math" or rid.startswith(("web/openai-", "github/openai__")):
        return "openai"
    if "anthropic" in au or au.strip() == "claude":
        return "anthropic"
    return ""


def _normalize_live_records(records: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for raw in records:
        if raw.get("gone") or raw.get("problem"):
            continue
        rid = str(raw.get("id") or "")
        if not rid:
            continue
        src = str(raw.get("source") or "")
        title = str(raw.get("title") or "")
        authors = raw.get("authors") or ""
        if isinstance(authors, list):
            authors = "; ".join(str(a) for a in authors if a)
        repo_url = str(raw.get("repo") or "")
        gh_slug, gh_owner = record_gh_slug_and_owner(rid, repo_url)
        rname = rid.split("/", 1)[1].split("__", 1)[-1] if src in ("github", "lean") and "__" in rid else ""
        by_id[rid] = {
            **raw,
            "id": rid,
            "source": src,
            "title": title,
            "authors": str(authors),
            "published": str(raw.get("published") or ""),
            "summary": str(raw.get("summary") or ""),
            "nt": norm_title(title),
            "sum80": norm_summary_prefix(str(raw["summary"]), 80) if raw.get("summary") else "",
            "gh_slug": gh_slug,
            "gh_owner": gh_owner,
            "rname": rname,
        }
    return by_id


def _detect_umbrellas_and_citations(
    by_id: dict[str, dict[str, Any]],
    citations: list[dict[str, Any]],
) -> tuple[
    dict[str, list[str]],
    dict[str, list[str]],
    set[str],
    set[str],
    dict[str, list[dict[str, Any]]],
    dict[str, set[str]],
]:
    non_gh_by_slug: dict[str, list[str]] = defaultdict(list)
    gh_by_slug: dict[str, list[str]] = defaultdict(list)
    for rid, rec in by_id.items():
        slug = rec["gh_slug"]
        if not slug:
            continue
        if rec["source"] == "github":
            gh_by_slug[slug].append(rid)
        elif rec["source"] != "lean":
            non_gh_by_slug[slug].append(rid)

    umbrella_slugs: set[str] = set(CC.DEDICATED_MONOREPOS)
    for slug, rids in non_gh_by_slug.items():
        if len({by_id[r]["nt"] for r in rids if by_id[r]["nt"]}) > 1:
            umbrella_slugs.add(slug)

    umbrella_gh_ids: set[str] = set()
    for rid, rec in by_id.items():
        if rec["source"] == "github":
            if rec["gh_slug"] in umbrella_slugs:
                umbrella_gh_ids.add(rid)
            fb = rec.get("formalized_by") or []
            if isinstance(fb, list) and len(fb) >= 2:
                umbrella_gh_ids.add(rid)

    cits_by_citing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cff_companions: dict[str, set[str]] = defaultdict(set)
    for c in citations:
        ck = str(c.get("citing_id") or "")
        cid = str(c.get("cited_id") or "")
        ctx = str(c.get("context") or "")
        if cid in by_id and ctx:
            if m := _CFF_COMPANION_RE.search(ctx):
                pid = f"arxiv/{m.group(1)}"
                if pid in by_id and by_id[cid]["source"] in ("github", "lean"):
                    cff_companions[cid].add(pid)
        if ck in by_id and cid in by_id and ck != cid:
            cits_by_citing[ck].append(c)

    gh_same_group_targets: dict[str, set[str]] = defaultdict(set)
    for ck, clist in cits_by_citing.items():
        if by_id[ck]["source"] != "github":
            continue
        for c in clist:
            cid = str(c["cited_id"])
            if by_id[cid]["source"] not in ("github", "lean") and c.get("same_group"):
                gh_same_group_targets[ck].add(by_id[cid]["nt"] or cid)
    for gid, titles in gh_same_group_targets.items():
        if len(titles) >= 2:
            umbrella_gh_ids.add(gid)

    return non_gh_by_slug, gh_by_slug, umbrella_slugs, umbrella_gh_ids, cits_by_citing, cff_companions


def _same_author_same_source(ra: dict[str, Any], rb: dict[str, Any]) -> bool:
    if person_author_match(ra["authors"], rb["authors"], ra["gh_owner"], rb["gh_owner"]):
        return True
    na = re.sub(r"\s+", " ", _ascii_lower(ra["authors"])).strip()
    nb = re.sub(r"\s+", " ", _ascii_lower(rb["authors"])).strip()
    return bool(na and na == nb)


def _edges_cross_source_exact_title(
    by_id: dict[str, dict[str, Any]],
    by_nt: dict[str, list[str]],
    umbrella_slugs: set[str],
    add_edge: Any,
) -> None:
    """Rule 1: cross-source exact title matches corroborated by author, repo, or summary."""
    for _, rids in sorted(by_nt.items()):
        if len({by_id[r]["source"] for r in rids}) <= 1 or len(rids) > 6:
            continue
        for i, a in enumerate(rids):
            ra = by_id[a]
            for b in rids[i + 1 :]:
                rb = by_id[b]
                if ra["source"] == rb["source"]:
                    continue
                if person_author_match(ra["authors"], rb["authors"], ra["gh_owner"], rb["gh_owner"]):
                    add_edge(a, b, "exact_title", "author match")
                elif ra["gh_slug"] and ra["gh_slug"] == rb["gh_slug"] and ra["gh_slug"] not in umbrella_slugs:
                    add_edge(a, b, "exact_title", f"repo {ra['gh_slug']}")
                elif ra["sum80"] and ra["sum80"] == rb["sum80"]:
                    add_edge(a, b, "exact_title", "summary match")


def _edges_same_source_duplicates(
    by_id: dict[str, dict[str, Any]],
    by_src_nt: dict[tuple[str, str], list[str]],
    add_edge: Any,
) -> None:
    """Rule 1b: same-source duplicate submissions (requiring summary match for Palomar)."""
    for (src, nt), rids in sorted(by_src_nt.items()):
        if len(rids) < 2:
            continue
        if src == "palomar":
            by_sum: dict[str, list[str]] = defaultdict(list)
            for rid in rids:
                if by_id[rid]["sum80"]:
                    by_sum[by_id[rid]["sum80"]].append(rid)
            for _, group_ids in sorted(by_sum.items()):
                if len(group_ids) < 2 or len(group_ids) > 8:
                    continue
                for i, a in enumerate(group_ids):
                    for b in group_ids[i + 1 :]:
                        if _same_author_same_source(by_id[a], by_id[b]):
                            add_edge(a, b, "same_source_duplicate", f"{src} title+summary+author")
        else:
            if len(nt) < 20 or len(nt.split()) < 3 or len(rids) > 6:
                continue
            for i, a in enumerate(rids):
                for b in rids[i + 1 :]:
                    if _same_author_same_source(by_id[a], by_id[b]):
                        add_edge(a, b, "same_source_duplicate", f"{src} title+author")


def _edges_exact_and_same_source(
    by_id: dict[str, dict[str, Any]],
    umbrella_slugs: set[str],
    add_edge: Any,
) -> None:
    """Rules 1 & 1b: cross-source exact title matches and same-source duplicate submissions."""
    by_nt: dict[str, list[str]] = defaultdict(list)
    by_src_nt: dict[tuple[str, str], list[str]] = defaultdict(list)
    for rid, rec in by_id.items():
        if len(rec["nt"]) >= 15 and len(rec["nt"].split()) >= 2:
            by_nt[rec["nt"]].append(rid)
            if rec["source"] in SAME_SOURCE_DUP_SOURCES:
                by_src_nt[(rec["source"], rec["nt"])].append(rid)

    _edges_cross_source_exact_title(by_id, by_nt, umbrella_slugs, add_edge)
    _edges_same_source_duplicates(by_id, by_src_nt, add_edge)


def _is_explicit_palomar_formalization(paper_id: str, pal_rec: dict[str, Any]) -> bool:
    """True when a Palomar entry declares exactly one `formalizes` target pointing at `paper_id`."""
    q_formalizes = [
        f for f in (pal_rec.get("formalizes") or [])
        if isinstance(f, dict) and str(f.get("relationship") or "formalizes").lower() == "formalizes"
    ]
    if len(q_formalizes) != 1:
        return False
    frec = str(q_formalizes[0].get("record") or "")
    fident = str(q_formalizes[0].get("identifier") or "")
    return frec == paper_id or (paper_id.startswith("arxiv/") and paper_id[6:] in fident)


def _edges_declared_palomar_formalizations(by_id: dict[str, dict[str, Any]], add_edge: Any) -> None:
    """Rule 4: declared paper -> Palomar formalizations (1-to-1 with author/org guardrails)."""
    pal_backrefs: dict[str, set[str]] = defaultdict(set)
    paper_to_pals: list[tuple[str, str]] = []
    for rid, rec in by_id.items():
        if rec["source"] not in PAPER_SOURCES:
            continue
        forms = rec.get("formalizations") or []
        if not isinstance(forms, list):
            continue
        for u in forms:
            if isinstance(u, str) and (m := _PALOMAR_ID_RE.search(u)):
                pid = f"palomar/{m.group(1)}"
                if pid in by_id:
                    pal_backrefs[pid].add(rid)
                    paper_to_pals.append((rid, pid))

    for paper_id, pal_id in paper_to_pals:
        if len(pal_backrefs[pal_id]) != 1:
            continue
        p, q = by_id[paper_id], by_id[pal_id]
        if p["source"] == "hexagon":
            if person_author_match(p["authors"], q["authors"], p["gh_owner"], q["gh_owner"]):
                add_edge(paper_id, pal_id, "declared_formalization", "hexagon author match")
            elif (
                p["nt"]
                and p["nt"] == q["nt"]
                and _is_org_only_author(p["authors"])
                and not _THIRD_PARTY_SUMMARY_RE.match(q["summary"].strip())
            ):
                add_edge(paper_id, pal_id, "declared_formalization", "hexagon org exact title")
            continue
        if not person_author_match(p["authors"], q["authors"], p["gh_owner"], q["gh_owner"]):
            continue
        if (
            _is_explicit_palomar_formalization(paper_id, q)
            or p["nt"] == q["nt"]
            or _title_token_jaccard(p["nt"], q["nt"]) >= 0.45
        ):
            add_edge(paper_id, pal_id, "declared_formalization", f"{p['source']} author formalization")


def _edges_declared_links(
    by_id: dict[str, dict[str, Any]],
    cff_companions: dict[str, set[str]],
    non_gh_by_slug: dict[str, list[str]],
    gh_by_slug: dict[str, list[str]],
    umbrella_slugs: set[str],
    umbrella_gh_ids: set[str],
    add_edge: Any,
) -> None:
    """Rules 2, 3 & 4: 1-to-1 CITATION.cff companions, 1-to-1 repo links, and paper->Palomar formalizations."""
    repos_for_paper: dict[str, set[str]] = defaultdict(set)
    for gid, pids in cff_companions.items():
        if len(pids) == 1 and gid not in umbrella_gh_ids:
            repos_for_paper[next(iter(pids))].add(gid)
    for pid, gids in sorted(repos_for_paper.items()):
        if len(gids) == 1:
            add_edge(next(iter(gids)), pid, "citation_cff", f"1-to-1 CITATION.cff -> {pid}")

    for slug, non_gh_ids in sorted(non_gh_by_slug.items()):
        if slug in umbrella_slugs or len(non_gh_ids) != 1:
            continue
        gids = gh_by_slug.get(slug) or []
        if len(gids) == 1 and gids[0] not in umbrella_gh_ids:
            add_edge(non_gh_ids[0], gids[0], "repo_1to1", slug)

    _edges_declared_palomar_formalizations(by_id, add_edge)


def _match_companion_named_prefix(
    gid: str,
    g: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    cited_papers: dict[str, set[str]],
    add_edge: Any,
) -> None:
    """Matches a companion repo whose normalized name is the exact colon-prefix of a cited paper's title."""
    rname = g["rname"]
    rname_norm = norm_title(rname.replace("_", " ").replace("-", " "))
    if len(rname_norm) < 7 or rname_norm in CC.GENERIC_REPO_NAMES:
        return
    pref_pat = re.compile(r"^" + re.escape(rname_norm) + r"\b")
    for tid in sorted(cited_papers):
        p = by_id[tid]
        if ":" in p["title"] and pref_pat.match(p["nt"]) and norm_title(p["title"].split(":", 1)[0]) == rname_norm:
            add_edge(gid, tid, "companion_repo_title", f"named prefix {rname}")


def _match_companion_formalizes(
    gid: str,
    g: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    cited_papers: dict[str, set[str]],
    slug_toks: list[str],
    umbrella_gh_ids: set[str],
    add_edge: Any,
) -> None:
    """Matches a single-target same-author `formalizes` repo within +/-2 years of the paper."""
    formalize_targets = [tid for tid, rels in cited_papers.items() if "formalizes" in rels]
    if len(formalize_targets) != 1 or gid in umbrella_gh_ids:
        return
    tid = formalize_targets[0]
    p = by_id[tid]
    gy, py = _pub_year(g["published"]), _pub_year(p["published"])
    within_window = gy is None or py is None or abs(gy - py) <= 2
    if not (within_window and person_author_match(g["authors"], p["authors"], g["gh_owner"], p["gh_owner"])):
        return
    p_words = set(p["nt"].split())
    slug_hits = sum(1 for t in slug_toks if t in p_words)
    shared_cnt = count_shared_person_authors(g["authors"], p["authors"])
    if slug_hits >= 2 or shared_cnt >= 2 or _title_token_jaccard(g["nt"], p["nt"]) >= 0.35:
        add_edge(gid, tid, "companion_repo_title", "same-author formalizes")


def _match_companion_author_slug(
    gid: str,
    g: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    cited_papers: dict[str, set[str]],
    slug_toks: list[str],
    papers_by_token: dict[str, set[str]],
    umbrella_slugs: set[str],
    add_edge: Any,
) -> None:
    """Matches a non-umbrella GitHub repo by distinctive slug tokens + author match."""
    if g["source"] != "github" or len(slug_toks) < 2 or g["gh_slug"] in umbrella_slugs:
        return
    rname = g["rname"]
    cited_matched = [
        tid for tid in sorted(cited_papers)
        if all(t in set(by_id[tid]["nt"].split()) for t in slug_toks)
        and person_author_match(g["authors"], by_id[tid]["authors"], g["gh_owner"], by_id[tid]["gh_owner"])
    ]
    if len(cited_matched) == 1:
        add_edge(gid, cited_matched[0], "companion_repo_title", f"cited author slug {rname}")
    elif len(slug_toks) >= 3:
        cand_sets = [papers_by_token.get(t, set()) for t in slug_toks]
        cands = set.intersection(*cand_sets) if cand_sets else set()
        matched = [
            pid for pid in sorted(cands)
            if person_author_match(g["authors"], by_id[pid]["authors"], g["gh_owner"], by_id[pid]["gh_owner"])
        ]
        if len(matched) == 1:
            add_edge(gid, matched[0], "companion_repo_title", f"unique author slug {rname}")


def _edges_companion_repos(
    by_id: dict[str, dict[str, Any]],
    cits_by_citing: dict[str, list[dict[str, Any]]],
    umbrella_slugs: set[str],
    umbrella_gh_ids: set[str],
    add_edge: Any,
) -> None:
    """Rule 5: Companion GitHub/Lean repo <-> paper via named prefix, formalizes edge, or unique author slug."""
    papers_by_token: dict[str, set[str]] = defaultdict(set)
    for rid, rec in by_id.items():
        if rec["source"] in PAPER_SOURCES:
            for tok in set(rec["nt"].split()):
                if len(tok) >= 3:
                    papers_by_token[tok].add(rid)

    for gid, g in sorted(by_id.items()):
        if g["source"] not in ("github", "lean"):
            continue
        if g["source"] == "github" and g["gh_slug"] in CC.DEDICATED_MONOREPOS:
            continue

        cited_papers: dict[str, set[str]] = defaultdict(set)
        for c in cits_by_citing.get(gid, ()):
            tid = str(c["cited_id"])
            if by_id[tid]["source"] in PAPER_SOURCES:
                cited_papers[tid].add(str(c.get("relation") or "cites"))

        _match_companion_named_prefix(gid, g, by_id, cited_papers, add_edge)
        slug_toks = _distinctive_slug_tokens(g["rname"])
        _match_companion_formalizes(gid, g, by_id, cited_papers, slug_toks, umbrella_gh_ids, add_edge)
        _match_companion_author_slug(gid, g, by_id, cited_papers, slug_toks, papers_by_token, umbrella_slugs, add_edge)


def _edges_lab_announcements(by_id: dict[str, dict[str, Any]], add_edge: Any) -> None:
    """Rule 6: Official lab announcement (web/anthropic-science) <-> official lab repo (github/lean)."""
    lab_announcements = [rid for rid, r in by_id.items() if r["source"] in ("web", "anthropic-science") and _lab_family(r)]
    lab_repos = [rid for rid, r in by_id.items() if r["source"] in ("github", "lean") and _lab_family(r)]
    for aid in sorted(lab_announcements):
        ra = by_id[aid]
        lab = _lab_family(ra)
        a_toks = {w for w in ra["nt"].split() if len(w) >= 4 and w not in _SLUG_STOP}
        matches: list[str] = []
        for rid in lab_repos:
            rr = by_id[rid]
            if _lab_family(rr) != lab:
                continue
            r_toks = {w for w in (rr["nt"] + " " + norm_title(rr["rname"])).split() if len(w) >= 4 and w not in _SLUG_STOP}
            camel = re.sub(r"([a-z])([A-Z])", r"\1 \2", rr["rname"])
            r_toks |= {w for w in norm_title(camel).split() if len(w) >= 4 and w not in _SLUG_STOP}
            if len(a_toks & r_toks) >= 2:
                matches.append(rid)
        if len(matches) == 1:
            add_edge(aid, matches[0], "lab_announcement_pair", f"{lab} pair")
