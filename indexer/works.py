#!/usr/bin/env python3
"""Canonical work identity grouping (open_index.works and open_index.work_records).

Builds deterministic connected components of live records that are different representations
of the same underlying research work (preprint + companion GitHub repository / Lean
formalization / lab announcement / cross-venue mirror) while preserving multi-work umbrella
repositories and third-party formalizations as distinct works.

Usage:
    python3 indexer/works.py --dry-run
    python3 indexer/works.py --apply
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import citation_common as CC
import store

# Deterministic priority for choosing the canonical primary record_id (= work_id) of a work.
WORK_PRIMARY_PRIORITY: dict[str, int] = {
    "app": 0,
    "openai-math": 1,
    "anthropic-science": 2,
    "yang-mills-group": 3,
    "web": 4,
    "arxiv": 5,
    "cogentic": 6,
    "hexagon": 7,
    "aixiv-online": 8,
    "palomar": 9,
    "zenodo": 10,
    "lean": 11,
    "github": 12,
}

PAPER_SOURCES = frozenset({
    "app", "openai-math", "anthropic-science", "yang-mills-group",
    "web", "arxiv", "cogentic", "hexagon", "aixiv-online", "zenodo",
})

SAME_SOURCE_DUP_SOURCES = frozenset({
    "hexagon", "openai-math", "palomar", "app", "anthropic-science", "cogentic",
})

_GREEK_MAP = {
    "α": " alpha ", "β": " beta ", "γ": " gamma ", "δ": " delta ", "ε": " epsilon ",
    "ζ": " zeta ", "η": " eta ", "θ": " theta ", "λ": " lambda ", "μ": " mu ",
    "ν": " nu ", "ξ": " xi ", "π": " pi ", "ρ": " rho ", "σ": " sigma ",
    "τ": " tau ", "φ": " phi ", "χ": " chi ", "ψ": " psi ", "ω": " omega ",
    "Δ": " delta ", "Γ": " gamma ", "Λ": " lambda ", "Π": " pi ", "Σ": " sigma ",
    "Φ": " phi ", "Ψ": " psi ", "Ω": " omega ",
}
_SUBSCRIPT_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹", "01234567890123456789")

_HONORIFIC_RE = re.compile(r"\b(?:ph\.?d\.?|dr\.?|prof\.?|jr\.?|sr\.?|ii|iii|iv)\b", re.I)
_PAREN_HANDLE_RE = re.compile(r"\(([^()]{2,40})\)")
_GH_REPO_RE = re.compile(r"github\.com/([^/\s#?]+/[^/\s#?]+)", re.I)
_PALOMAR_ID_RE = re.compile(r"(PALOMAR-\d{4}-\d{2}-\d{2}-\d+)")
_CFF_COMPANION_RE = re.compile(r"Cites companion paper arXiv:(\d{4}\.\d{4,5})")

_AUTHOR_STOP = frozenset({
    "the", "and", "for", "with", "from", "lab", "labs", "team", "group",
    "research", "institute", "university", "authors", "author", "collaboration",
    "anonymous", "unknown", "project", "community", "foundation", "inc", "llc",
    "van", "von", "der", "den", "del", "della", "de", "la", "le", "da", "dos", "das",
})

_ORG_AUTHORS = frozenset({
    "openai", "anthropic", "claude", "google", "google deepmind", "deepmind",
    "nous research", "cogentic", "yang-mills-group", "axiommath", "harmonic",
    "leanprover-community", "qudeleap", "mistral", "meta ai",
})

_SLUG_STOP = frozenset({
    "lean", "lean4", "math", "mathlib", "mathlib4", "proof", "proofs", "formal",
    "formalization", "formalizations", "formalize", "formalized", "theorem", "theorems",
    "conjecture", "conjectures", "paper", "papers", "project", "code", "palomar",
    "erdos", "problem", "problems", "with", "from", "into", "over", "under", "about",
    "public", "main", "repo", "notes", "study", "studies", "results", "result",
    "bound", "bounds", "fixed", "finite", "infinite", "general", "exact", "sharp",
    "explicit", "new", "upper", "lower", "short", "simple", "theory", "model", "models",
    "random", "tree", "trees", "graph", "graphs", "group", "groups", "space", "spaces",
    "function", "functions", "number", "numbers", "series", "value", "values", "linear",
    "equation", "equations",
})

_THIRD_PARTY_SUMMARY_RE = re.compile(
    r"^(?:a\s+)?(?:lean(?:\s*4)?(?:\s*/\s*mathlib)?\s+)?(?:formalization|proof|adaptation)\s+of\s+(?:the\s+)?(?:theorem\s+of\s+|paper\s+|work\s+of\s+|arxiv:|(?=[A-Z][a-z]+\s+[A-Z]))",
    re.I,
)


@dataclass(frozen=True)
class LinkEvidence:
    a: str
    b: str
    rule: str
    detail: str = ""


@dataclass(frozen=True)
class WorkGroup:
    work_id: str
    title: str
    members: tuple[tuple[str, str], ...]  # ((record_id, relation), ...)
    rules: tuple[str, ...]


def norm_title(title: str) -> str:
    """Normalizes a title for cross-source exact matching, preserving Greek names and stripping LaTeX wrappers."""
    s = (title or "").translate(_SUBSCRIPT_MAP)
    s = re.sub(r"[\u2010-\u2015\u2212]", " ", s)
    for ch, repl in _GREEK_MAP.items():
        if ch in s:
            s = s.replace(ch, repl)
    # Strip TeX command names that only format text, keep Greek/math command names as words
    s = re.sub(r"\\(?:emph|textbf|textit|text|mathrm|mathbf|mathcal|mathbb|operatorname)\s*\{([^{}]*)\}", r" \1 ", s)
    s = re.sub(r"\\([a-zA-Z]+)", r" \1 ", s)
    s = s.replace("$", " ")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def norm_summary_prefix(summary: str, length: int = 80) -> str:
    s = norm_title(summary)
    return s[:length] if len(s) >= length else ""


def norm_gh_slug(url: str) -> str:
    m = _GH_REPO_RE.search(url or "")
    if not m:
        return ""
    slug = m.group(1).rstrip("/")
    if slug.lower().endswith(".git"):
        slug = slug[:-4]
    return slug.lower()


def _ascii_lower(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()


def _parse_author_parts(raw: str) -> tuple[list[tuple[list[str], str]], set[str]]:
    """Returns ([(words, concat_handle), ...], extracted_handles) for an author byline string."""
    entries: list[tuple[list[str], str]] = []
    handles: set[str] = set()
    for part in re.split(r";", raw or ""):
        part = part.strip()
        if not part:
            continue
        for hm in _PAREN_HANDLE_RE.findall(part):
            h = re.sub(r"[^a-z0-9]+", "", _ascii_lower(hm))
            if len(h) >= 4:
                handles.add(h)
        cleaned = _PAREN_HANDLE_RE.sub(" ", part)
        cleaned = _HONORIFIC_RE.sub(" ", cleaned)
        # Reorder "Family, Given" if exactly one comma with non-empty sides
        halves = [h.strip() for h in cleaned.split(",") if h.strip()]
        if len(halves) == 2:
            cleaned = f"{halves[1]} {halves[0]}"
        words = [w for w in re.findall(r"[a-z]+", _ascii_lower(cleaned)) if w not in _AUTHOR_STOP]
        if not words:
            continue
        concat = "".join(words)
        if len(words) == 1 and len(concat) >= 4:
            handles.add(concat)
        # Also handle missing-semicolon multi-author strings like "V. Shakhmurov R. Shahmurov"
        entries.append((words, concat))
    return entries, handles


def _is_org_only_author(raw: str) -> bool:
    parts = [p.strip() for p in re.split(r";", raw or "") if p.strip()]
    if not parts:
        return True
    for p in parts:
        low = re.sub(r"\s+", " ", _ascii_lower(p)).strip()
        if low in _ORG_AUTHORS:
            continue
        if re.search(r"\b(?:research|labs?|team|group|community|initiative|institute|university|foundation|ai)\b", low):
            continue
        return False
    return True


def person_author_match(authors_a: str, authors_b: str, gh_owner_a: str = "", gh_owner_b: str = "") -> bool:
    """High-precision person-level author matcher.

    Handles East Asian reversed order ('Lin Hanlin' <-> 'Hanlin Lin'), Spanish double surnames
    ('Francisco J. Fernández' <-> 'Fernández Fernández Francisco Javier'), initials
    ('V. Shakhmurov' <-> 'Veli Shakhmurov'), honorifics ('Michael Reale, Ph.D.'), and GitHub
    handles containing concatenated full names ('liubaiying101' <-> 'Baiying Liu',
    'QuanyuTang' <-> 'Quanyu Tang'). Rejects common-surname-only collisions like
    'Hong Liu' vs 'Xizhi Liu'.
    """
    ea, ha = _parse_author_parts(authors_a)
    eb, hb = _parse_author_parts(authors_b)
    if gh_owner_a:
        h = re.sub(r"[^a-z0-9]+", "", _ascii_lower(gh_owner_a))
        if len(h) >= 5:
            ha.add(h)
    if gh_owner_b:
        h = re.sub(r"[^a-z0-9]+", "", _ascii_lower(gh_owner_b))
        if len(h) >= 5:
            hb.add(h)

    # 1. Compare parsed author entries
    for wa, ca in ea:
        sa = [w for w in wa if len(w) >= 2]
        full_a = set(sa)
        for wb, cb in eb:
            sb = [w for w in wb if len(w) >= 2]
            full_b = set(sb)
            # (a) Order-invariant full multi-word match (handles East Asian reversed order & middle names)
            if len(full_a) >= 2 and len(full_b) >= 2:
                overlap = full_a & full_b
                if len(overlap) >= 2 and any(len(w) >= 3 for w in overlap):
                    return True
                # (b) Shared surname (len >= 4) + matching first-name initial from another token
                shared_long = [w for w in overlap if len(w) >= 4]
                if shared_long:
                    rem_a = [w for w in wa if w not in shared_long]
                    rem_b = [w for w in wb if w not in shared_long]
                    if rem_a and rem_b:
                        inits_a = {w[0] for w in rem_a}
                        inits_b = {w[0] for w in rem_b}
                        # Match when at least one side uses an initial (len==1) or same prefix len>=3
                        has_init_match = any(
                            (len(x) == 1 or len(y) == 1) and x[0] == y[0]
                            for x in rem_a for y in rem_b
                        )
                        has_prefix_match = any(
                            len(x) >= 3 and len(y) >= 3 and (x.startswith(y[:3]) or y.startswith(x[:3]))
                            for x in rem_a for y in rem_b
                        )
                        if has_init_match or has_prefix_match:
                            return True
            # (c) Single-word distinctive author/handle match (e.g. 'twinheterodox', 'Arthur' <-> 'Arthur Freitas Ramos')
            if len(wa) == 1 and len(wa[0]) >= 5:
                tok = wa[0]
                if tok not in _ORG_AUTHORS and (tok == cb or (len(wb) >= 2 and tok == wb[0])):
                    return True
            if len(wb) == 1 and len(wb[0]) >= 5:
                tok = wb[0]
                if tok not in _ORG_AUTHORS and (tok == ca or (len(wa) >= 2 and tok == wa[0])):
                    return True

    # 2. GitHub handle / username <-> full person name (e.g. 'liubaiying101' <-> 'Baiying Liu', 'taohu-hub' <-> 'Tao Hu')
    def _handle_matches_entries(handles: set[str], entries: list[tuple[list[str], str]]) -> bool:
        for h in handles:
            if h in _ORG_AUTHORS:
                continue
            for words, _ in entries:
                real = [w for w in words if len(w) >= 2]
                if len(real) < 2:
                    continue
                fwd = real[0] + real[-1]
                rev = real[-1] + real[0]
                if len(fwd) >= 5 and (fwd in h or rev in h):
                    return True
        return False

    if _handle_matches_entries(ha, eb) or _handle_matches_entries(hb, ea):
        return True
    # Exact distinctive handle overlap (excluding orgs)
    if (ha & hb) - _ORG_AUTHORS:
        for h in (ha & hb) - _ORG_AUTHORS:
            if len(h) >= 6:
                return True
    return False


def count_shared_person_authors(authors_a: str, authors_b: str) -> int:
    """Counts distinct person author entries in authors_a that match an entry in authors_b."""
    parts_a = [p.strip() for p in re.split(r";", authors_a or "") if p.strip()]
    parts_b = [p.strip() for p in re.split(r";", authors_b or "") if p.strip()]
    return sum(1 for pa in parts_a if any(person_author_match(pa, pb) for pb in parts_b))


def _pub_year(published: str) -> int | None:
    m = re.match(r"^(\d{4})", published or "")
    return int(m.group(1)) if m else None


def _distinctive_slug_tokens(rname: str) -> list[str]:
    norm = norm_title(rname.replace("_", " ").replace("-", " "))
    out: list[str] = []
    for w in norm.split():
        if w in _SLUG_STOP:
            continue
        if len(w) >= 4 or w in {"chi2", "beta", "zeta", "qit", "mps", "ldt", "sat", "rh"}:
            out.append(w)
    return list(dict.fromkeys(out))


def _title_token_jaccard(nt_a: str, nt_b: str) -> float:
    sa = {w for w in nt_a.split() if len(w) >= 3 and w not in _SLUG_STOP}
    sb = {w for w in nt_b.split() if len(w) >= 3 and w not in _SLUG_STOP}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _relation_for_member(rec: dict[str, Any], is_primary: bool) -> str:
    if is_primary:
        return "primary"
    src = str(rec.get("source") or "")
    if src == "github":
        return "code"
    if src in ("lean", "palomar"):
        return "formalization"
    if src in ("anthropic-science", "web", "cogentic"):
        return "announcement"
    return "version"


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


def _primary_sort_key(rec: dict[str, Any]) -> tuple[int, str, str]:
    src = str(rec.get("source") or "")
    return (
        WORK_PRIMARY_PRIORITY.get(src, 99),
        str(rec.get("published") or "9999-99-99"),
        str(rec.get("id") or ""),
    )


class _UnionFind:
    def __init__(self, items: Iterable[str]):
        self.parent: dict[str, str] = {x: x for x in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra < rb:
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb
        return True


def build_work_groups(
    records: list[dict[str, Any]],
    citations: list[dict[str, Any]],
) -> tuple[list[WorkGroup], list[LinkEvidence]]:
    """Groups live non-problem records into canonical multi-representation works.

    Returns only multi-record works (len(members) >= 2); singleton records resolve via
    coalesce(wr.work_id, r.id) without needing rows in open_index.works/work_records.
    """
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
        gh_slug = norm_gh_slug(repo_url)
        if not gh_slug and rid.startswith("github/"):
            gh_slug = rid[7:].replace("__", "/", 1).lower()
        gh_owner = gh_slug.split("/", 1)[0] if "/" in gh_slug else ""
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
            "sum80": norm_summary_prefix(str(raw.get("summary") or ""), 80),
            "gh_slug": gh_slug,
            "gh_owner": gh_owner,
            "rname": rname,
        }

    # --- Detect multi-work umbrella GitHub repositories ---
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
        distinct_titles = {by_id[r]["nt"] for r in rids if by_id[r]["nt"]}
        if len(distinct_titles) > 1:
            umbrella_slugs.add(slug)

    # Also treat github/* records whose formalized_by already lists >= 2 distinct child records as umbrella host repos
    umbrella_gh_ids: set[str] = set()
    for rid, rec in by_id.items():
        if rec["source"] == "github":
            if rec["gh_slug"] in umbrella_slugs:
                umbrella_gh_ids.add(rid)
            fb = rec.get("formalized_by") or []
            if isinstance(fb, list) and len(fb) >= 2:
                umbrella_gh_ids.add(rid)

    # Index citations between live records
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

    # Any github repo that cites/formalizes >= 2 distinct non-github titles (same_group) is an umbrella for non-title rules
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

    raw_edges: list[LinkEvidence] = []

    def add_edge(a: str, b: str, rule: str, detail: str = "") -> None:
        if a == b or a not in by_id or b not in by_id:
            return
        lo, hi = (a, b) if a < b else (b, a)
        raw_edges.append(LinkEvidence(lo, hi, rule, detail))

    # --- Rule 1: Cross-source exact same normalized title ---
    by_nt: dict[str, list[str]] = defaultdict(list)
    for rid, rec in by_id.items():
        if len(rec["nt"]) >= 15 and len(rec["nt"].split()) >= 2:
            by_nt[rec["nt"]].append(rid)

    for nt, rids in sorted(by_nt.items()):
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

    # --- Rule 1b: Same-source duplicate submissions (re-uploads / date-stamped revisions) ---
    by_src_nt: dict[tuple[str, str], list[str]] = defaultdict(list)
    for rid, rec in by_id.items():
        if rec["source"] in SAME_SOURCE_DUP_SOURCES and len(rec["nt"]) >= 15 and len(rec["nt"].split()) >= 2:
            by_src_nt[(rec["source"], rec["nt"])].append(rid)

    def _same_author_same_source(ra: dict[str, Any], rb: dict[str, Any]) -> bool:
        if person_author_match(ra["authors"], rb["authors"], ra["gh_owner"], rb["gh_owner"]):
            return True
        na = re.sub(r"\s+", " ", _ascii_lower(ra["authors"])).strip()
        nb = re.sub(r"\s+", " ", _ascii_lower(rb["authors"])).strip()
        return bool(na and na == nb)

    for (src, nt), rids in sorted(by_src_nt.items()):
        if len(rids) < 2:
            continue
        if src == "palomar":
            # Early Palomar entries often share an owner/repo placeholder title for distinct theorems:
            # require identical 80-char normalized summary prefix AND matching author.
            by_sum: dict[str, list[str]] = defaultdict(list)
            for rid in rids:
                if by_id[rid]["sum80"]:
                    by_sum[by_id[rid]["sum80"]].append(rid)
            for sum80, group_ids in sorted(by_sum.items()):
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

    # --- Rule 2: Explicit 1-to-1 CITATION.cff companion paper declaration ---
    # Only group when a single non-umbrella repository uniquely points to a single paper
    # (when multiple distinct libraries share one paper in CITATION.cff, e.g. TNLean + QICLean, keep them separate).
    repos_for_paper: dict[str, set[str]] = defaultdict(set)
    for gid, pids in cff_companions.items():
        if len(pids) == 1 and gid not in umbrella_gh_ids:
            repos_for_paper[next(iter(pids))].add(gid)
    for pid, gids in sorted(repos_for_paper.items()):
        if len(gids) == 1:
            gid = next(iter(gids))
            add_edge(gid, pid, "citation_cff", f"1-to-1 CITATION.cff -> {pid}")

    # --- Rule 3: Explicit 1-to-1 record.repo link (non-umbrella) ---
    for slug, non_gh_ids in sorted(non_gh_by_slug.items()):
        if slug in umbrella_slugs or len(non_gh_ids) != 1:
            continue
        gids = gh_by_slug.get(slug) or []
        if len(gids) == 1 and gids[0] not in umbrella_gh_ids:
            add_edge(non_gh_ids[0], gids[0], "repo_1to1", slug)

    # --- Rule 4: Paper record.formalizations -> live Palomar entry ---
    pal_backrefs: dict[str, set[str]] = defaultdict(set)
    paper_to_pals: list[tuple[str, str]] = []
    for rid, rec in by_id.items():
        if rec["source"] not in PAPER_SOURCES:
            continue
        forms = rec.get("formalizations") or []
        if not isinstance(forms, list):
            continue
        for u in forms:
            if not isinstance(u, str):
                continue
            if m := _PALOMAR_ID_RE.search(u):
                pid = f"palomar/{m.group(1)}"
                if pid in by_id:
                    pal_backrefs[pid].add(rid)
                    paper_to_pals.append((rid, pid))

    for paper_id, pal_id in paper_to_pals:
        # Never collapse a Palomar entry referenced by multiple distinct papers
        if len(pal_backrefs[pal_id]) != 1:
            continue
        p = by_id[paper_id]
        q = by_id[pal_id]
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
        else:
            if not person_author_match(p["authors"], q["authors"], p["gh_owner"], q["gh_owner"]):
                continue
            # Ensure the Palomar entry uniquely formalizes this paper (not a multi-paper or auxiliary theorem)
            q_formalizes = [
                f for f in (q.get("formalizes") or [])
                if isinstance(f, dict) and str(f.get("relationship") or "formalizes").lower() == "formalizes"
            ]
            explicit_formalizes = False
            if len(q_formalizes) == 1:
                f = q_formalizes[0]
                frec = str(f.get("record") or "")
                fident = str(f.get("identifier") or "")
                if frec == paper_id or (paper_id.startswith("arxiv/") and paper_id[6:] in fident):
                    explicit_formalizes = True
            if explicit_formalizes or p["nt"] == q["nt"] or _title_token_jaccard(p["nt"], q["nt"]) >= 0.45:
                add_edge(paper_id, pal_id, "declared_formalization", f"{p['source']} author formalization")

    # --- Rule 5: Companion GitHub/Lean repo <-> paper via named prefix, formalizes edge, or unique author slug ---
    # Pre-index papers by distinctive title tokens for fast unique-match lookup (Rule 5c)
    papers_by_token: dict[str, set[str]] = defaultdict(set)
    for rid, rec in by_id.items():
        if rec["source"] in PAPER_SOURCES:
            for tok in set(rec["nt"].split()):
                if len(tok) >= 3:
                    papers_by_token[tok].add(rid)

    for gid, g in sorted(by_id.items()):
        if g["source"] not in ("github", "lean"):
            continue
        rname = g["rname"]
        rname_norm = norm_title(rname.replace("_", " ").replace("-", " "))
        # Skip dedicated monorepo roots (subpath lean/* entries have 2 '__' and are fine)
        if g["source"] == "github" and g["gh_slug"] in CC.DEDICATED_MONOREPOS:
            continue

        # Direct citation targets of g that are papers
        cited_papers: dict[str, set[str]] = defaultdict(set)
        for c in cits_by_citing.get(gid, ()):
            tid = str(c["cited_id"])
            if by_id[tid]["source"] in PAPER_SOURCES:
                cited_papers[tid].add(str(c.get("relation") or "cites"))

        # (5a) Exact named-system prefix "<RepoName>:" on a cited paper (e.g. Lean-QIT:, Lean-QuantumAlg:, TorchLean:)
        if len(rname_norm) >= 7 and rname_norm not in CC.GENERIC_REPO_NAMES:
            pref_pat = re.compile(r"^" + re.escape(rname_norm) + r"\b")
            for tid in sorted(cited_papers):
                p = by_id[tid]
                if ":" in p["title"] and pref_pat.match(p["nt"]):
                    head_norm = norm_title(p["title"].split(":", 1)[0])
                    if head_norm == rname_norm:
                        add_edge(gid, tid, "companion_repo_title", f"named prefix {rname}")

        # (5b) Non-umbrella repo with degree-1 formalizes edge to paper + same author + topic or >=2 shared authors
        # Guard against merging a recent formalization into a much older paper (>2 years earlier) with a single overlapping co-author.
        slug_toks = _distinctive_slug_tokens(rname)
        formalize_targets = [tid for tid, rels in cited_papers.items() if "formalizes" in rels]
        if len(formalize_targets) == 1 and gid not in umbrella_gh_ids:
            tid = formalize_targets[0]
            p = by_id[tid]
            gy, py = _pub_year(g["published"]), _pub_year(p["published"])
            within_window = gy is None or py is None or abs(gy - py) <= 2
            if within_window and person_author_match(g["authors"], p["authors"], g["gh_owner"], p["gh_owner"]):
                p_words = set(p["nt"].split())
                slug_hits = sum(1 for t in slug_toks if t in p_words)
                shared_cnt = count_shared_person_authors(g["authors"], p["authors"])
                if slug_hits >= 2 or shared_cnt >= 2 or _title_token_jaccard(g["nt"], p["nt"]) >= 0.35:
                    add_edge(gid, tid, "companion_repo_title", "same-author formalizes")

        # (5c) Distinctive repo-slug tokens uniquely matching a paper by the same author
        # Requires either a direct citation edge + >=2 distinctive tokens, or >=3 distinctive tokens (no generic 2-word collisions).
        if g["source"] == "github" and len(slug_toks) >= 2 and g["gh_slug"] not in umbrella_slugs:
            # Prefer a unique match among directly cited papers by the same author first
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

    # --- Rule 6: Official lab announcement (web/anthropic-science) <-> official lab repo (github/lean) ---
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
            # Also split camelCase repo names like NavierStokesAndEuler -> navier stokes euler
            camel = re.sub(r"([a-z])([A-Z])", r"\1 \2", rr["rname"])
            r_toks |= {w for w in norm_title(camel).split() if len(w) >= 4 and w not in _SLUG_STOP}
            if len(a_toks & r_toks) >= 2:
                matches.append(rid)
        if len(matches) == 1:
            add_edge(aid, matches[0], "lab_announcement_pair", f"{lab} pair")

    # --- Build connected components with transitive safety guardrail ---
    # Never let a non-exact-title edge merge two distinct paper records with different titles.
    uf = _UnionFind(by_id.keys())
    accepted: list[LinkEvidence] = []
    # Deduplicate raw edges preserving rule priority (exact_title first!)
    rule_order = {
        "exact_title": 0,
        "same_source_duplicate": 0,
        "citation_cff": 1,
        "repo_1to1": 2,
        "lab_announcement_pair": 3,
        "declared_formalization": 4,
        "companion_repo_title": 5,
    }
    seen_pairs: set[tuple[str, str]] = set()
    ordered_edges = sorted(raw_edges, key=lambda e: (rule_order.get(e.rule, 99), e.a, e.b))
    comp_members: dict[str, set[str]] = {rid: {rid} for rid in by_id}

    for ev in ordered_edges:
        if (ev.a, ev.b) in seen_pairs:
            continue
        seen_pairs.add((ev.a, ev.b))
        ra, rb = uf.find(ev.a), uf.find(ev.b)
        if ra == rb:
            continue
        # Guardrail: merging ra and rb must not place two different-title paper sources into one work
        # (except official lab announcement + paper if ever linked; here both have distinct PAPER_SOURCES).
        papers_a = [m for m in comp_members[ra] if by_id[m]["source"] in PAPER_SOURCES]
        papers_b = [m for m in comp_members[rb] if by_id[m]["source"] in PAPER_SOURCES]
        if papers_a and papers_b:
            titles_a = {by_id[m]["nt"] for m in papers_a}
            titles_b = {by_id[m]["nt"] for m in papers_b}
            if not (titles_a & titles_b):
                continue
        uf.union(ra, rb)
        new_root = uf.find(ra)
        other_root = rb if new_root == ra else ra
        comp_members[new_root] |= comp_members.pop(other_root)
        accepted.append(ev)

    # Assemble canonical WorkGroups for every multi-record component
    comp_rules: dict[str, set[str]] = defaultdict(set)
    for ev in accepted:
        comp_rules[uf.find(ev.a)].add(ev.rule)

    groups: list[WorkGroup] = []
    for root, members in sorted(comp_members.items()):
        if len(members) < 2:
            continue
        ordered = sorted(members, key=lambda rid: _primary_sort_key(by_id[rid]))
        wid = ordered[0]
        title = by_id[wid]["title"] or wid
        rel_members = tuple((rid, _relation_for_member(by_id[rid], rid == wid)) for rid in ordered)
        groups.append(WorkGroup(
            work_id=wid,
            title=title,
            members=rel_members,
            rules=tuple(sorted(comp_rules.get(root, set()))),
        ))
    groups.sort(key=lambda g: g.work_id)
    return groups, accepted


def fetch_inputs(conn: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Loads candidate live records and eligible indexed citation edges from Postgres."""
    rec_rows = conn.execute(
        """
        SELECT id, source, title, authors, to_char(published, 'YYYY-MM-DD') AS published,
               coalesce(record->>'repo', '') AS repo,
               coalesce(record->>'url', '') AS url,
               left(coalesce(record->>'summary', ''), 240) AS summary,
               coalesce(record->'formalizations', '[]'::jsonb) AS formalizations,
               coalesce(record->'formalizes', '[]'::jsonb) AS formalizes,
               coalesce(record->'formalized_by', '[]'::jsonb) AS formalized_by
        FROM open_index.records
        WHERE NOT gone AND NOT (record ? 'problem')
          AND (
            source <> 'arxiv'
            OR citations_count > 0
            OR total_citations_count > 0
            OR coalesce(record->>'repo', '') <> ''
            OR record ? 'formalized_by'
            OR record ? 'formalizations'
            OR published >= '2026-06-01'
          )
        ORDER BY id
        """
    ).fetchall()
    records = [
        {
            "id": r[0], "source": r[1], "title": r[2], "authors": r[3] or "",
            "published": r[4] or "", "repo": r[5], "url": r[6], "summary": r[7],
            "formalizations": r[8], "formalizes": r[9], "formalized_by": r[10],
        }
        for r in rec_rows
    ]
    cit_rows = conn.execute(
        """
        SELECT citing_id, cited_id, relation, same_group, context
        FROM open_index.citations
        WHERE eligible AND citing_id IS NOT NULL
        """
    ).fetchall()
    citations = [
        {
            "citing_id": r[0], "cited_id": r[1], "relation": r[2],
            "same_group": bool(r[3]), "context": r[4] or "",
        }
        for r in cit_rows
    ]
    return records, citations


def apply_work_groups(conn: Any, groups: list[WorkGroup]) -> dict[str, int]:
    """Idempotently synchronizes open_index.works and open_index.work_records in batched statements."""
    old_members = {
        (wid, rid): rel
        for wid, rid, rel in conn.execute("SELECT work_id, record_id, relation FROM open_index.work_records").fetchall()
    }
    old_works = {wid: title for wid, title in conn.execute("SELECT id, title FROM open_index.works").fetchall()}

    desired_works = {g.work_id: g.title for g in groups}
    desired_members = {(g.work_id, rid): rel for g in groups for rid, rel in g.members}

    removed_members = sorted(set(old_members) - set(desired_members))
    added_or_changed = [(wid, rid, rel) for (wid, rid), rel in sorted(desired_members.items()) if old_members.get((wid, rid)) != rel]
    removed_works = sorted(set(old_works) - set(desired_works))
    upsert_works = [(wid, title) for wid, title in sorted(desired_works.items()) if old_works.get(wid) != title]

    # Remove stale memberships first (so unique(record_id) never conflicts when a record moves between works)
    if removed_members:
        conn.execute(
            """
            DELETE FROM open_index.work_records wr
            USING unnest(%s::text[], %s::text[]) AS d(work_id, record_id)
            WHERE wr.work_id = d.work_id AND wr.record_id = d.record_id
            """,
            [[w for w, _ in removed_members], [r for _, r in removed_members]],
        )
    if removed_works:
        conn.execute("DELETE FROM open_index.works WHERE id = ANY(%s)", [removed_works])

    # Batch-upsert works
    if upsert_works:
        conn.execute(
            """
            INSERT INTO open_index.works (id, title)
            SELECT * FROM unnest(%s::text[], %s::text[])
            ON CONFLICT (id) DO UPDATE SET title = excluded.title
            """,
            [[w for w, _ in upsert_works], [t for _, t in upsert_works]],
        )

    # Batch-upsert work_records (primary rows first, then secondary rows; trigger refreshes citation counts automatically)
    if added_or_changed:
        primaries = [(w, r, rel) for w, r, rel in added_or_changed if r == w]
        secondaries = [(w, r, rel) for w, r, rel in added_or_changed if r != w]
        for batch in (primaries, secondaries):
            if not batch:
                continue
            conn.execute(
                """
                INSERT INTO open_index.work_records (work_id, record_id, relation)
                SELECT * FROM unnest(%s::text[], %s::text[], %s::text[])
                ON CONFLICT (record_id) DO UPDATE
                  SET work_id = excluded.work_id, relation = excluded.relation
                """,
                [[w for w, _, _ in batch], [r for _, r, _ in batch], [rel for _, _, rel in batch]],
            )

    return {
        "works": len(desired_works),
        "members": len(desired_members),
        "added_or_changed": len(added_or_changed),
        "removed_members": len(removed_members),
        "removed_works": len(removed_works),
    }


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print all detected work groups without modifying DB")
    mode.add_argument("--apply", action="store_true", help="sync open_index.works and open_index.work_records in DB")
    ap.add_argument("--rule", help="filter dry-run output to groups containing a given rule")
    args = ap.parse_args(list(argv) if argv is not None else None)

    conn = store.conn()
    records, citations = fetch_inputs(conn)
    groups, evidence = build_work_groups(records, citations)

    if args.dry_run:
        shown = [g for g in groups if not args.rule or args.rule in g.rules]
        by_rule: dict[str, int] = defaultdict(int)
        for ev in evidence:
            by_rule[ev.rule] += 1
        print(f"Detected {len(groups)} canonical multi-representation works covering {sum(len(g.members) for g in groups)} records.")
        print("Edges by rule:", dict(sorted(by_rule.items())))
        for g in shown:
            parts = ", ".join(f"{rid} [{rel}]" for rid, rel in g.members)
            print(f"  WORK {g.work_id} ({'+'.join(g.rules)}): {parts}")
        return 0

    stats = apply_work_groups(conn, groups)
    print(f"Synced canonical works: {stats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
