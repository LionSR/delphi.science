"""Problem deduplication, record cross-linking, and GitHub/Palomar/paper consolidation."""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from typing import Any

import delphi.core as _CC
import delphi.sources as S
from delphi.core.constants import HERE

_PROBLEM_LINKS_PATH = HERE / "problem-links.json"
PROBLEM_LINKS: dict[str, Any] = (
    json.loads(_PROBLEM_LINKS_PATH.read_text())
    if _PROBLEM_LINKS_PATH.exists()
    else {"duplicates": [], "related": []}
)
REVIEWED_DUPLICATES: list[list[str]] = PROBLEM_LINKS["duplicates"]
REVIEWED_RELATED: list[list[str]] = PROBLEM_LINKS["related"]

_GH_REPO_RE = _CC.GH_REPO_RE
_OWNER_REPO_TITLE_RE = _CC.OWNER_REPO_RE
_CONSOLIDATE_SKIP_MONOREPOS = _CC.DEDICATED_MONOREPOS
_DISCLOSURE_RANK: dict[str, int] = {"": 0, "none_found": 1, "explicit_none": 2, "declared": 3}

PAPER_CONSOLIDATION_PRIORITY: dict[str, int] = {
    "app": 0,
    "arxiv": 1,
    "iacr": 2,
    "hexagon": 2,
    "aixiv-online": 3,
    "palomar": 4,
    "zenodo": 5,
}


def crosslink(all_items: list[dict[str, Any]]) -> None:
    """Links indexed records to each other: a discussion link to a paper that is also in the index gets a
    "record" field, and that record lists the item under "discusses". A record's "formalizes" target is linked
    the same way, and the target lists the record under "formalized_by"."""
    by_id = {it["id"]: it for it in all_items}
    by_url = {S.identity(it["url"]): it for it in all_items if it.get("url")}

    def indexed(url: str) -> dict[str, Any] | None:
        try:
            src, key = S.detect(url)
            if src.name != "web" and (found := by_id.get(f"{src.name}/{key}")):
                return found
        except ValueError:
            pass
        return by_url.get(S.identity(url))

    for it in all_items:
        for link in it.get("discussion") or []:
            target = indexed(link["url"])
            if not target or target is it:
                continue
            link["record"] = target["id"]
            discusses = target.setdefault("discusses", [])
            if all(d["id"] != it["id"] for d in discusses):
                discusses.append({"id": it["id"], "title": it["title"]})
        for link in it.get("repositories") or []:
            target = indexed(link["url"])
            if not target or target is it:
                continue
            link["record_id"] = target["id"]
            link["title"] = target["title"]
            if target.get("category"):
                link["category"] = target["category"]
            if target.get("subject"):
                link["subject"] = target["subject"]
        for f in it.get("formalizes") or []:
            rel = str(f.get("relationship") or "").strip().lower()
            if rel and rel != "formalizes":
                continue
            target = indexed(f.get("identifier") or "") or (by_id.get(f["record"]) if f.get("record") else None)
            if not target or target is it:
                continue
            f["record"] = target["id"]
            f.setdefault("title", target["title"])
            by = target.setdefault("formalized_by", [])
            if all(b["id"] != it["id"] for b in by):
                by.append({"id": it["id"], "title": it["title"]})


def statement_identity(it: dict[str, Any]) -> str:
    """An exact statement key: Unicode compatibility and whitespace are immaterial, but case and punctuation are not."""
    p = it.get("problem") or {}
    text = p.get("statement") or it.get("summary") or ""
    if not text or (not p.get("statement") and text.endswith("…")):
        return ""  # a truncated summary is not an exact statement
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _merge_problem_group(
    all_items: list[dict[str, Any]],
    indexes: list[int],
    keep: int,
    resolution: dict[str, int],
) -> None:
    """Merges duplicate problem listings in `indexes` onto `all_items[keep]` in place."""
    target = all_items[keep]
    merged = dict(target.get("problem") or {})
    for field in ("references", "variants"):
        values = {}
        for i in indexes:
            for value in (all_items[i].get("problem") or {}).get(field) or []:
                values[json.dumps(value, sort_keys=True, ensure_ascii=False)] = value
        if values:
            merged[field] = list(values.values())
    for field in ("related",):
        values = list(dict.fromkeys(x for i in indexes for x in (all_items[i].get("problem") or {}).get(field) or []))
        if values:
            merged[field] = values
    for field in ("evidence", "benchmark"):
        values = list(dict.fromkeys((all_items[i].get("problem") or {}).get(field) for i in indexes if (all_items[i].get("problem") or {}).get(field)))
        if values:
            merged[field] = "; ".join(values)
    for field in ("posed", "posed_by", "prize", "source", "verification", "target"):
        if not merged.get(field):
            merged[field] = next(((all_items[i].get("problem") or {}).get(field) for i in indexes if (all_items[i].get("problem") or {}).get(field)), None)
    dated = [(i, (all_items[i].get("problem") or {}).get("checked"), (all_items[i].get("problem") or {}).get("status")) for i in indexes]
    dated = [(i, day, status) for i, day, status in dated if day and status in resolution]
    statuses = [(all_items[i].get("problem") or {}).get("status") for i in indexes]
    latest = max(dated, key=lambda x: (x[1], resolution[x[2]])) if dated else None
    status = latest[2] if latest else max(statuses, key=lambda s: resolution.get(s, -1), default=None)
    if any(d.get("stance") == "solves" for i in indexes for d in all_items[i].get("discussion") or []):
        status = "solved"
    if status in resolution:
        merged["status"] = status
    for flag in ("disputed", "claimed_solved"):
        flagged = bool((all_items[latest[0]].get("problem") or {}).get(flag)) if latest else any(
            (all_items[i].get("problem") or {}).get(flag) for i in indexes)
        if flagged:
            merged[flag] = True
        else:
            merged.pop(flag, None)
    if merged.get("status") == "solved":
        merged.pop("claimed_solved", None)
    checked = [p.get("checked") for i in indexes if (p := all_items[i].get("problem") or {}).get("checked")]
    if checked:
        merged["checked"] = max(checked)
    aliases = list(dict.fromkeys([
        *(x for i in indexes for x in (all_items[i].get("problem") or {}).get("same_as") or []),
        *(all_items[i]["id"] for i in indexes if i != keep),
    ]))
    if aliases := [x for x in aliases if x != target["id"]]:
        merged["same_as"] = aliases
    target["problem"] = {k: v for k, v in merged.items() if v is not None}


def one_per_problem(all_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Serve one record per problem, joined by reviewed ID group, collection/number or exact full statement.
    The first ID in a reviewed group supplies the preferred statement; otherwise source order decides. Duplicates
    contribute the newest dated status (most resolved when undated), evidence, references, variants and their ids.
    Reviewed related pairs stay separate and are linked bidirectionally."""
    rank = {s.name: i for i, s in enumerate(S.SOURCES)}
    preferred_by_id = {record: group[0] for group in REVIEWED_DUPLICATES for record in group}
    resolution = {"open": 0, "partial": 1, "solved": 2}
    parent = list(range(len(all_items)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a: int, b: int) -> None:
        a, b = root(a), root(b)
        if a != b:
            parent[b] = a

    by_id = {it["id"]: i for i, it in enumerate(all_items)}
    for group in REVIEWED_DUPLICATES:
        present = [by_id[record] for record in group if record in by_id]
        for i in present[1:]:
            join(present[0], i)

    first: dict[tuple[str, ...], int] = {}
    for i, it in enumerate(all_items):
        p = it.get("problem") or {}
        keys = []
        if p.get("collection") and p.get("number"):
            keys.append(("collection", p["collection"], str(p["number"])))
        if statement := statement_identity(it):
            keys.append(("statement", statement))
        for key in keys:
            if key in first:
                join(first[key], i)
            else:
                first[key] = i

    groups: dict[int, list[int]] = {}
    for i, it in enumerate(all_items):
        if it.get("problem"):
            groups.setdefault(root(i), []).append(i)
    chosen: dict[int, int] = {}
    for indexes in groups.values():
        indexes.sort(key=lambda i: (rank.get(all_items[i]["source"], len(rank)), i))
        preferred = next((preferred_by_id.get(all_items[i]["id"]) for i in indexes if all_items[i]["id"] in preferred_by_id), None)
        if preferred:
            indexes.sort(key=lambda i: (all_items[i]["id"] != preferred, rank.get(all_items[i]["source"], len(rank)), i))
        keep = indexes[0]
        chosen[root(keep)] = keep
        if len(indexes) > 1:
            _merge_problem_group(all_items, indexes, keep, resolution)

    canonical = {all_items[i]["id"]: all_items[keep]["id"] for grp_root, keep in chosen.items() for i in groups[grp_root]}
    kept_by_id = {all_items[keep]["id"]: all_items[keep] for keep in chosen.values()}
    for record, it in kept_by_id.items():
        problem = it.get("problem") or {}
        related = list(dict.fromkeys(canonical.get(x, x) for x in problem.get("related") or []))
        related = [x for x in related if x != record]
        if related:
            problem["related"] = related
        else:
            problem.pop("related", None)
    for a, b in REVIEWED_RELATED:
        a, b = canonical.get(a, a), canonical.get(b, b)
        if a == b or a not in kept_by_id or b not in kept_by_id:
            continue
        for source, target in ((a, b), (b, a)):
            problem = kept_by_id[source]["problem"]
            problem["related"] = list(dict.fromkeys([*(problem.get("related") or []), target]))
    return [it for i, it in enumerate(all_items) if not it.get("problem") or chosen[root(i)] == i]


def _gh_repo_slug(it: dict[str, Any]) -> str:
    for field in ("repo", "url"):
        if slug := _CC.github_repo(str(it.get(field) or "")):
            return slug
    return ""


def _norm_repo_title(title: str) -> str:
    return _CC.norm_title(title)


def _effective_disclosure(rec: dict[str, Any]) -> str:
    raw = str(rec.get("ai_disclosure") or "").strip()
    if raw == "declared" or rec.get("ai_providers"):
        return "declared"
    if raw in ("explicit_none", "none_found"):
        return raw
    return ""


def _merge_ai_disclosure_and_ack(out: dict[str, Any], primary: dict[str, Any], extras: list[dict[str, Any]]) -> None:
    """Selects the winning AI disclosure state (declared > explicit_none > none_found) and an acknowledgement matching it."""
    sources = [primary, *extras]
    best_discl = max((_effective_disclosure(s) for s in sources), key=lambda v: _DISCLOSURE_RANK.get(v, 0))
    if not best_discl:
        return
    out["ai_disclosure"] = best_discl
    if best_discl == "none_found":
        out.pop("ai_acknowledgement", None)
        return
    matching_acks = [
        s["ai_acknowledgement"]
        for s in sources
        if _effective_disclosure(s) == best_discl and isinstance(s.get("ai_acknowledgement"), dict)
    ]
    quoted = next((a for a in matching_acks if a.get("quote")), None)
    chosen = quoted or (matching_acks[0] if matching_acks else None)
    if chosen:
        out["ai_acknowledgement"] = chosen
    else:
        out.pop("ai_acknowledgement", None)


def _merge_formalizes_and_discussions(out: dict[str, Any], extras: list[dict[str, Any]]) -> None:
    """Merges deduplicated `formalizes` and `discussion` entries from `extras` into `out`."""
    form_by_id: dict[str, dict[str, Any]] = {}
    for src in [out, *extras]:
        for f in src.get("formalizes") or []:
            key = str(f.get("identifier") or f.get("record") or json.dumps(f, sort_keys=True))
            form_by_id.setdefault(key, dict(f))
    if form_by_id:
        out["formalizes"] = list(form_by_id.values())
    disc_by_url: dict[str, dict[str, Any]] = {}
    for src in [out, *extras]:
        for d in src.get("discussion") or []:
            u = S.identity(str(d.get("url") or ""))
            if u:
                disc_by_url.setdefault(u, dict(d))
    if disc_by_url:
        out["discussion"] = list(disc_by_url.values())


def merge_palomar_into_github(gh: dict[str, Any], pals: list[dict[str, Any]]) -> dict[str, Any]:
    """Merges 1-to-1 (or duplicate-revision) Palomar metadata into its canonical GitHub library record."""
    out = dict(gh)
    pals_ordered = sorted(pals, key=lambda p: (str(p.get("published") or ""), str(p.get("id") or "")), reverse=True)
    primary = pals_ordered[0]
    out["formalized"] = True
    if any(p.get("verified") for p in pals_ordered):
        out["verified"] = True
    for field in ("trust", "authorship", "human_understanding", "subject", "division", "domain"):
        if not out.get(field):
            val = next((p.get(field) for p in pals_ordered if p.get(field)), None)
            if val:
                out[field] = val
    for list_field in ("ai_models", "ai_providers", "ai_model_ids", "formalizations"):
        vals = list(dict.fromkeys([*(out.get(list_field) or []), *(x for p in pals_ordered for x in (p.get(list_field) or []))]))
        if vals:
            out[list_field] = vals
    _merge_ai_disclosure_and_ack(out, gh, pals_ordered)
    tags = list(dict.fromkeys([*(out.get("tags") or []), *(t for p in pals_ordered for t in (p.get("tags") or []))]))[:12]
    if tags:
        out["tags"] = tags
    _merge_formalizes_and_discussions(out, pals_ordered)
    gh_title = str(out.get("title") or "").strip()
    pal_title = str(primary.get("title") or "").strip()
    if (
        not out.get("citation_cff")
        and pal_title
        and not _OWNER_REPO_TITLE_RE.match(pal_title)
        and (len(gh_title.split()) <= 2 or gh_title.lower() in {"main", "lean", "math"})
        and len(pal_title) > len(gh_title)
    ):
        out["title"] = pal_title
    gh_authors = list(out.get("authors") or [])
    pal_authors = list(primary.get("authors") or [])
    if pal_authors and (not gh_authors or (len(gh_authors) == 1 and " " not in gh_authors[0])):
        out["authors"] = pal_authors
    gh_sum = str(out.get("summary") or "").strip()
    pal_sum = str(primary.get("summary") or "").strip()
    if pal_sum and len(pal_sum) > len(gh_sum) + 40:
        out["summary"] = pal_sum
    same_as = list(dict.fromkeys([*(out.get("same_as") or []), *(p["id"] for p in pals_ordered if p.get("id"))]))
    if same_as:
        out["same_as"] = same_as
    return out


def plan_repo_consolidation(all_items: list[dict[str, Any]]) -> dict[str, Any]:
    """Plans repo-level consolidations shared by build-time `consolidate_repos` and DB `cmd_consolidate`.

    Returns dict with keys:
      - `crosslinks`: list of `(host_idx, [child_idx, ...])` to link via `formalized_by`
      - `gh_pal_merges`: list of `(gh_idx, [pal_idx, ...])` for 1-to-1 GitHub+Palomar merges
      - `pal_dedups`: list of `(keep_idx, [dup_idx, ...])` for identical descriptive-title Palomar revisions
    """
    by_repo: dict[str, list[int]] = {}
    for i, it in enumerate(all_items):
        if it.get("source") in ("github", "palomar", "lean") and (slug := _gh_repo_slug(it)):
            by_repo.setdefault(slug, []).append(i)

    crosslinks: list[tuple[int, list[int]]] = []
    gh_pal_merges: list[tuple[int, list[int]]] = []
    pal_dedups: list[tuple[int, list[int]]] = []

    for slug, idxs in sorted(by_repo.items()):
        gh_idxs = [i for i in idxs if all_items[i].get("source") == "github"]
        pal_idxs = [i for i in idxs if all_items[i].get("source") == "palomar"]
        lean_idxs = [i for i in idxs if all_items[i].get("source") == "lean"]

        # Cross-link subpath lean/* entries onto their host github/* monorepo (e.g. anthropics/formal-math).
        if gh_idxs and lean_idxs:
            crosslinks.append((gh_idxs[0], lean_idxs))

        if slug in _CONSOLIDATE_SKIP_MONOREPOS:
            continue

        if gh_idxs and pal_idxs:
            gh_i = gh_idxs[0]
            pal_items = [all_items[i] for i in pal_idxs]
            distinct_titles = {_norm_repo_title(str(p.get("title") or "")) for p in pal_items if p.get("title")}
            if len(pal_items) == 1 or len(distinct_titles) <= 1:
                gh_pal_merges.append((gh_i, pal_idxs))
            else:
                crosslinks.append((gh_i, pal_idxs))
        elif not gh_idxs and len(pal_idxs) > 1:
            by_title: dict[str, list[int]] = {}
            for pi in pal_idxs:
                t = str(all_items[pi].get("title") or "").strip()
                if not t or _OWNER_REPO_TITLE_RE.match(t):
                    continue
                by_title.setdefault(_norm_repo_title(t), []).append(pi)
            for grp in by_title.values():
                if len(grp) <= 1:
                    continue
                leads = {
                    str(all_items[pi].get("summary") or "").strip()[:100].lower()
                    for pi in grp
                    if str(all_items[pi].get("summary") or "").strip()
                }
                if len(leads) > 1:
                    continue
                grp.sort(key=lambda pi: (str(all_items[pi].get("published") or ""), str(all_items[pi].get("id") or "")), reverse=True)
                pal_dedups.append((grp[0], grp[1:]))

    return {"crosslinks": crosslinks, "gh_pal_merges": gh_pal_merges, "pal_dedups": pal_dedups}


def consolidate_repos(all_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Consolidates 1-to-1 GitHub repo and Palomar entries sharing the same repository into one record,
    deduplicates identical descriptive-title Palomar revisions, and cross-links multi-theorem Palomar
    and subpath Lean entries onto their host GitHub library via formalized_by."""
    plan = plan_repo_consolidation(all_items)
    dropped: set[int] = set()
    replaced: dict[int, dict[str, Any]] = {}

    for host_i, child_is in plan["crosslinks"]:
        host = dict(replaced.get(host_i, all_items[host_i]))
        by = list(host.get("formalized_by") or [])
        seen_ids = {b.get("id") for b in by}
        for ci in child_is:
            child = all_items[ci]
            if child["id"] not in seen_ids:
                by.append({"id": child["id"], "title": child["title"]})
                seen_ids.add(child["id"])
        if by:
            host["formalized_by"] = by
        replaced[host_i] = host

    for gh_i, pal_is in plan["gh_pal_merges"]:
        replaced[gh_i] = merge_palomar_into_github(replaced.get(gh_i, all_items[gh_i]), [all_items[i] for i in pal_is])
        dropped.update(pal_is)

    for keep_i, dup_is in plan["pal_dedups"]:
        kept = dict(replaced.get(keep_i, all_items[keep_i]))
        same_as = list(dict.fromkeys([*(kept.get("same_as") or []), *(all_items[di]["id"] for di in dup_is)]))
        if same_as:
            kept["same_as"] = same_as
        replaced[keep_i] = kept
        dropped.update(dup_is)

    return [replaced.get(i, it) for i, it in enumerate(all_items) if i not in dropped]


def _is_retroactive_formalization(keep: dict[str, Any], dup: dict[str, Any]) -> bool:
    """True when `dup` is a later Palomar formalization of an earlier paper whose AI tooling should not be attributed to the original paper."""
    if keep.get("source") == "palomar" or dup.get("source") != "palomar":
        return False
    keep_pub = str(keep.get("published") or "")[:10]
    dup_pub = str(dup.get("published") or "")[:10]
    if keep_pub and keep_pub < "2026-01-01":
        return True
    if len(keep_pub) == 10 and len(dup_pub) == 10:
        try:
            return (dt.date.fromisoformat(dup_pub) - dt.date.fromisoformat(keep_pub)).days > 30
        except ValueError:
            return False
    return False


def merge_paper_duplicates(keep: dict[str, Any], dups: list[dict[str, Any]]) -> dict[str, Any]:
    """Merges exact-same-paper duplicate listings across venues into one canonical record."""
    out = dict(keep)
    ordered = sorted(dups, key=lambda d: (PAPER_CONSOLIDATION_PRIORITY.get(str(d.get("source") or ""), 99), str(d.get("id") or "")))
    ai_dups = [d for d in ordered if not _is_retroactive_formalization(keep, d)]
    for flag in ("formalized", "verified", "agent_ready"):
        if any(d.get(flag) for d in ordered):
            out[flag] = True
    if not out.get("origin") and any(d.get("origin") == "ai-generated" for d in ai_dups):
        out["origin"] = "ai-generated"
    for field in ("subject", "division", "domain", "pdf", "doi", "journal_ref", "repo", "trust",
                  "authorship", "human_understanding", "mission"):
        if not out.get(field):
            val = next((d.get(field) for d in ordered if d.get(field)), None)
            if val:
                out[field] = val
    for list_field in ("ai_models", "ai_providers", "ai_model_ids"):
        vals = list(dict.fromkeys([*(out.get(list_field) or []), *(x for d in ai_dups for x in (d.get(list_field) or []))]))
        if vals:
            out[list_field] = vals
    form_vals = list(dict.fromkeys([*(out.get("formalizations") or []), *(x for d in ordered for x in (d.get("formalizations") or []))]))
    if form_vals:
        out["formalizations"] = form_vals
    _merge_ai_disclosure_and_ack(out, keep, ai_dups)
    repos_by_url: dict[str, dict[str, Any]] = {}
    for src in [out, *ordered]:
        for repo in src.get("repositories") or []:
            if url := repo.get("url"):
                repos_by_url[str(url)] = {**repos_by_url.get(str(url), {}), **repo}
    if repos_by_url:
        out["repositories"] = list(repos_by_url.values())
    tags = list(dict.fromkeys([*(out.get("tags") or []), *(t for d in ordered for t in (d.get("tags") or []))]))[:12]
    if tags:
        out["tags"] = tags
    _merge_formalizes_and_discussions(out, ordered)
    by_map: dict[str, dict[str, Any]] = {}
    for src in [out, *ordered]:
        for b in src.get("formalized_by") or []:
            if bid := b.get("id"):
                by_map.setdefault(str(bid), dict(b))
    if by_map:
        out["formalized_by"] = list(by_map.values())
    if not out.get("authors"):
        if au := next((d.get("authors") for d in ordered if d.get("authors")), None):
            out["authors"] = list(au)
    keep_sum = str(out.get("summary") or "").strip()
    best_sum = max((str(d.get("summary") or "").strip() for d in ordered), key=len, default="")
    if best_sum and (not keep_sum or len(best_sum) > len(keep_sum) + 40):
        out["summary"] = best_sum
    same_as = list(dict.fromkeys([
        *(out.get("same_as") or []),
        *(x for d in ordered for x in [d.get("id"), *(d.get("same_as") or [])] if x and x != out.get("id")),
    ]))
    if same_as:
        out["same_as"] = same_as
    return out


def _item_author_tokens(it: dict[str, Any]) -> set[str]:
    raw = it.get("authors") or ""
    joined = "; ".join(str(a) for a in raw) if isinstance(raw, list) else str(raw)
    return _CC.surnames(joined) | _CC.full_names(joined)


def plan_paper_consolidation(all_items: list[dict[str, Any]]) -> list[tuple[int, list[int]]]:
    """Plans conservative cross-source merges for exact-title + shared-author/repo papers across
    app, arxiv, hexagon, palomar, and zenodo (priority: app > arxiv > hexagon > palomar > zenodo)."""
    by_title: dict[str, list[int]] = {}
    for i, it in enumerate(all_items):
        if it.get("problem") or it.get("gone") or it.get("source") not in PAPER_CONSOLIDATION_PRIORITY:
            continue
        nt = _norm_repo_title(str(it.get("title") or ""))
        if len(nt) < 15 or len(nt.split()) < 2:
            continue
        by_title.setdefault(nt, []).append(i)

    merges: list[tuple[int, list[int]]] = []
    for idxs in by_title.values():
        if len({all_items[i].get("source") for i in idxs}) <= 1:
            continue
        tokens = {i: _item_author_tokens(all_items[i]) for i in idxs}
        repos = {i: _gh_repo_slug(all_items[i]) for i in idxs}
        adj: dict[int, list[int]] = {i: [] for i in idxs}
        for pos, a in enumerate(idxs):
            for b in idxs[pos + 1 :]:
                if (tokens[a] and tokens[b] and (tokens[a] & tokens[b])) or (repos[a] and repos[a] == repos[b]):
                    adj[a].append(b)
                    adj[b].append(a)
        seen: set[int] = set()
        for start in idxs:
            if start in seen:
                continue
            comp: list[int] = []
            stack = [start]
            seen.add(start)
            while stack:
                u = stack.pop()
                comp.append(u)
                for v in adj[u]:
                    if v not in seen:
                        seen.add(v)
                        stack.append(v)
            if len({all_items[i].get("source") for i in comp}) <= 1:
                continue
            comp.sort(key=lambda i: (
                PAPER_CONSOLIDATION_PRIORITY.get(str(all_items[i].get("source") or ""), 99),
                str(all_items[i].get("published") or "9999"),
                str(all_items[i].get("id") or ""),
            ))
            merges.append((comp[0], comp[1:]))
    return merges


def consolidate_papers(all_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Consolidates exact-title + shared-author duplicate papers across app, arxiv, hexagon, palomar, and zenodo."""
    merges = plan_paper_consolidation(all_items)
    if not merges:
        return all_items
    dropped: set[int] = set()
    replaced: dict[int, dict[str, Any]] = {}
    for keep_i, dup_is in merges:
        replaced[keep_i] = merge_paper_duplicates(replaced.get(keep_i, all_items[keep_i]), [all_items[i] for i in dup_is])
        dropped.update(dup_is)
    return [replaced.get(i, it) for i, it in enumerate(all_items) if i not in dropped]
