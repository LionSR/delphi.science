#!/usr/bin/env python3
"""Graph-wide single-source-of-truth hygiene for citations, counts, and author identities.

Keeps Delphi's citation and author tables invariant across daily harvests:
  1. citations: normalize malformed https://openalex.org/W... keys, rewrite stale merged_into
     citing keys, backfill citing_id for newly indexed live records, and link unindexed
     external citations matching a live record by exact title + author.
  2. counts: detect and refresh any open_index.records row whose stored (citations_count,
     total_citations_count) drifts from open_index.work_citations.
  3. authors: resync record_authors rows affected by improved normalize_author_name/author_kind,
     compute high-precision canonical_id aliases (ORCID, software agents, middle-initial
     variants, East Asian order reversals), and prune orphaned open_index.authors rows.

Usage:
    python3 indexer/hygiene.py --dry-run
    python3 indexer/hygiene.py --apply
    python3 indexer/hygiene.py --apply --phase citations
    python3 indexer/hygiene.py --apply --phase counts,authors
"""

from __future__ import annotations

import argparse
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
import works as W

AI_CITATIONS_SOURCES = [
    "openai-math", "hexagon", "palomar", "app", "cogentic",
    "yang-mills-group", "anthropic-science", "lean", "github",
]

_NAME_PARTICLES = frozenset({"de", "da", "do", "dos", "das", "del", "della", "di", "du", "la", "le", "van", "von", "der", "den"})
_TITLE_STOP = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "under", "about",
    "using", "via", "towards", "toward", "proof", "proofs", "theorem", "theorems", "lemma",
    "conjecture", "problem", "problems", "study", "analysis", "theory", "model", "models",
    "method", "methods", "approach", "system", "systems", "general", "finite", "infinite",
    "bound", "bounds", "upper", "lower", "exact", "sharp", "explicit", "short", "simple",
    "formal", "formalization", "lean", "lean4", "mathlib", "quantum", "matrix", "linear",
    "function", "functions", "space", "spaces", "group", "groups", "graph", "graphs",
    "number", "numbers", "equation", "equations", "random", "optimal", "algorithm", "algorithms",
})


@dataclass(frozen=True)
class AuthorAliasEdge:
    alias_id: int
    canonical_id: int
    alias_name: str
    canonical_name: str
    rule: str
    detail: str = ""


def _fold_ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()


def _name_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"[a-z]+", _fold_ascii(name)) if t]


def _has_hyphenated_given(name: str) -> bool:
    """True when the first whitespace-separated token of a person name contains a hyphen (e.g. 'Zhi-Wei Sun')."""
    parts = (name or "").strip().split()
    return bool(parts and "-" in parts[0])


def _extract_distinctive_title_tokens(titles: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for t in titles:
        for w in W.norm_title(t).split():
            if len(w) >= 5 and w not in _TITLE_STOP and not w.isdigit():
                out.add(w)
    return out


def _strip_particles(middles: list[str]) -> list[str]:
    return [m for m in middles if m not in _NAME_PARTICLES]


def _middles_compatible(ma: list[str], mb: list[str]) -> tuple[bool, bool]:
    """Checks compatibility of two middle-token lists.

    Returns (compatible, is_initial_expansion), where is_initial_expansion is True iff both sides
    have non-empty non-particle middle tokens and one expands initials of the other.
    """
    pa = _strip_particles(ma)
    pb = _strip_particles(mb)
    if not pa or not pb:
        return True, False
    if len(pa) == len(pb):
        any_expansion = False
        for x, y in zip(pa, pb):
            if x == y:
                continue
            if (len(x) == 1 or len(y) == 1) and x[0] == y[0]:
                any_expansion = True
                continue
            return False, False
        return True, any_expansion or (pa == pb)
    # Different lengths: allow only when the shorter list is an ordered subsequence of initials/exact matches
    # of the longer list AND at least one side uses single-letter initials (e.g. "P. G." <-> "Pedro").
    short, long = (pa, pb) if len(pa) < len(pb) else (pb, pa)
    if not any(len(t) == 1 for t in short + long):
        return False, False
    j = 0
    for s in short:
        while j < len(long):
            t = long[j]
            j += 1
            if s == t or ((len(s) == 1 or len(t) == 1) and s[0] == t[0]):
                break
        else:
            return False, False
    return True, True


def _gh_owner_matches_name(gh_owners: set[str], toks: list[str]) -> bool:
    """True when a GitHub owner login exactly equals a concatenated multi-token full name (e.g. scottdhughes)."""
    if len(toks) < 3:
        return False
    concat_full = "".join(toks)
    concat_inits = toks[0] + "".join(t[0] for t in toks[1:-1]) + toks[-1]
    for owner in gh_owners:
        clean = re.sub(r"[^a-z]+", "", owner.lower())
        if len(clean) >= 7 and (clean == concat_full or clean == concat_inits):
            return True
    return False


def _is_abbreviated_form(toks: list[str], peers: list[list[str]]) -> bool:
    """True if toks uses a single-letter initial that another member of the same cluster spells out."""
    non_part = [t for t in toks if t not in _NAME_PARTICLES]
    if not any(len(t) == 1 for t in non_part):
        return False
    for other in peers:
        o_non = [t for t in other if t not in _NAME_PARTICLES]
        if len(o_non) >= len(non_part) and sum(len(t) >= 2 for t in o_non) > sum(len(t) >= 2 for t in non_part):
            # Confirm every non-particle token in toks is matched by a full token (or equal) in other
            if all(any(ot == t or (len(t) == 1 and len(ot) >= 2 and ot[0] == t) for ot in o_non) for t in non_part):
                return True
    return False


class _UnionFind:
    def __init__(self, items: Iterable[int]):
        self.parent = {x: x for x in items}

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra < rb:
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb
        return True


def build_author_aliases(
    authors: list[dict[str, Any]],
    *,
    surname_freq: dict[str, int],
    all_first_last_middles: dict[tuple[str, str], set[str]],
    orcid_to_authors: dict[str, list[int]] | None = None,
) -> list[AuthorAliasEdge]:
    """Deterministically computes high-precision 1-hop canonical author aliases.

    Pure function operating on pre-fetched author metadata so every positive match and negative
    boundary (common East Asian surnames, hyphenated Chinese given names, conflicting middle
    initials, distinct common-surname homonyms) can be unit-tested exhaustively.
    """
    by_id: dict[int, dict[str, Any]] = {}
    for raw in authors:
        aid = int(raw["id"])
        name = str(raw.get("name") or "")
        toks = _name_tokens(name)
        by_id[aid] = {
            "id": aid,
            "key": str(raw.get("key") or ""),
            "name": name,
            "kind": str(raw.get("kind") or "person"),
            "cites": int(raw.get("cites") or 0),
            "works": set(raw.get("works") or ()),
            "coauthors": set(raw.get("coauthors") or ()),
            "gh_owners": {str(o).lower() for o in (raw.get("gh_owners") or ()) if o},
            "title_tokens": set(raw.get("title_tokens") or ()),
            "toks": toks,
            "hyphen_given": _has_hyphenated_given(name),
        }

    # Index by (first, last), leading-initial (second, last), sorted 2-token pair, exact tokens, and software-agent tokens
    by_fl: dict[tuple[str, str], list[int]] = defaultdict(list)
    by_pair: dict[tuple[str, str], list[int]] = defaultdict(list)
    by_exact_toks: dict[tuple[str, ...], list[int]] = defaultdict(list)
    by_concat: dict[str, list[int]] = defaultdict(list)
    by_agent_toks: dict[tuple[str, ...], list[int]] = defaultdict(list)

    for aid, info in by_id.items():
        t = info["toks"]
        if info["kind"] == "software-agent":
            if len(t) >= 2:
                by_agent_toks[tuple(sorted(t))].append(aid)
            continue
        if info["kind"] != "person" or len(t) < 2:
            continue
        by_fl[(t[0], t[-1])].append(aid)
        if len(t) >= 3 and len(t[0]) == 1 and len(t[1]) >= 2:
            by_fl[(t[1], t[-1])].append(aid)
        if len(t) == 2 and len(t[0]) >= 2 and len(t[1]) >= 2:
            lo, hi = (t[0], t[1]) if t[0] <= t[1] else (t[1], t[0])
            by_pair[(lo, hi)].append(aid)
        by_exact_toks[tuple(t)].append(aid)
        by_concat["".join(t)].append(aid)

    candidate_links: list[tuple[int, int, str, str]] = []

    def add_link(a: int, b: int, rule: str, detail: str = "") -> None:
        if a == b or a not in by_id or b not in by_id:
            return
        lo, hi = (a, b) if a < b else (b, a)
        candidate_links.append((lo, hi, rule, detail))

    # --- Rule 0: Verified shared ORCID ---
    for orcid, aids in sorted((orcid_to_authors or {}).items()):
        live = sorted({a for a in aids if a in by_id and by_id[a]["kind"] == "person"})
        for b in live[1:]:
            add_link(live[0], b, "orcid", orcid)

    # --- Rule 1: Software-agent token-set match (e.g. "Codex (OpenAI)" <-> "OpenAI Codex") ---
    for _, aids in sorted(by_agent_toks.items()):
        uniq = sorted(set(aids))
        for b in uniq[1:]:
            add_link(uniq[0], b, "software_agent", "token set")

    # --- Rule 2: Same token sequence or same concatenated full name (hyphen/space/diacritic variants) ---
    for _, aids in sorted(by_exact_toks.items()):
        uniq = sorted(set(aids))
        for i, a in enumerate(uniq):
            for b in uniq[i + 1 :]:
                add_link(a, b, "exact_tokens", "identical folded tokens")

    for _, aids in sorted(by_concat.items()):
        uniq = sorted(set(aids))
        if len(uniq) < 2:
            continue
        for i, a in enumerate(uniq):
            ia = by_id[a]
            for b in uniq[i + 1 :]:
                ib = by_id[b]
                if ia["toks"] == ib["toks"]:
                    continue
                if ia["toks"][-1] != ib["toks"][-1]:
                    continue
                shared_w = len(ia["works"] & ib["works"])
                shared_co = len(ia["coauthors"] & ib["coauthors"])
                sf = surname_freq.get(ia["toks"][-1], 0)
                if shared_w >= 1 or shared_co >= 1 or sf <= 20:
                    add_link(a, b, "concat_name", f"sn={sf} co={shared_co} w={shared_w}")

    # --- Rule 3: Middle-initial expansion & middle-initial omission ---
    seen_fl_pairs: set[tuple[int, int]] = set()
    for (first, last), aids in sorted(by_fl.items()):
        uniq = sorted(set(aids))
        if len(uniq) < 2:
            continue
        sf = surname_freq.get(last, 0)
        distinct_middles = all_first_last_middles.get((first, last), set())
        for i, a in enumerate(uniq):
            ia = by_id[a]
            ta = ia["toks"]
            for b in uniq[i + 1 :]:
                pair = (min(a, b), max(a, b))
                if pair in seen_fl_pairs:
                    continue
                seen_fl_pairs.add(pair)
                ib = by_id[b]
                tb = ib["toks"]
                if ta == tb:
                    continue

                shared_w = len(ia["works"] & ib["works"])
                shared_co = len(ia["coauthors"] & ib["coauthors"])
                shared_gh = bool(ia["gh_owners"] & ib["gh_owners"]) or _gh_owner_matches_name(ia["gh_owners"], tb) or _gh_owner_matches_name(ib["gh_owners"], ta)

                # Guardrail 1: never merge hyphenated multi-syllable given name with bare syllable
                # (e.g. "Hong-Bin Chen" vs "Hong Chen", "Wei-Yuan Li" vs "Wei Li") without shared work!
                if ia["hyphen_given"] != ib["hyphen_given"] and shared_w == 0:
                    continue

                # Extract middle tokens relative to the matched (first, last) anchor
                ma = ta[1:-1] if ta[0] == first else ([ta[0]] + ta[2:-1])
                mb = tb[1:-1] if tb[0] == first else ([tb[0]] + tb[2:-1])

                # Guardrail 2: middle tokens must be compatible (no conflicting initials or distinct full names)
                compat, is_expansion = _middles_compatible(ma, mb)
                if not compat:
                    continue

                # Guardrail 3: single-letter first name (e.g. "P. Pyatov" <-> "P. N. Pyatov", "J. I. Cirac")
                if len(first) == 1:
                    if not (sf <= 5 and (shared_w >= 1 or shared_co >= 1 or len(distinct_middles) <= 1)):
                        continue

                # Guardrail 4: if one side omits middle completely and the DB has >=2 conflicting middle initials
                # for (first, last), require direct corroboration (shared work, coauthor, or GitHub owner).
                is_omission = (not _strip_particles(ma)) or (not _strip_particles(mb))
                if is_omission and len(distinct_middles) >= 2 and not (shared_w >= 1 or shared_co >= 1 or shared_gh):
                    continue

                # Positive evidence decision
                if shared_w >= 1:
                    add_link(a, b, "middle_variant", f"shared_work={shared_w} sn={sf}")
                elif shared_co >= 1:
                    add_link(a, b, "middle_variant", f"shared_co={shared_co} sn={sf}")
                elif shared_gh:
                    add_link(a, b, "middle_variant", f"github_owner sn={sf}")
                elif is_expansion and sf <= 60:
                    add_link(a, b, "middle_expansion", f"sn={sf}")
                elif sf <= 10:
                    add_link(a, b, "rare_surname_middle", f"sn={sf}")
                elif sf <= 25:
                    shared_toks = ia["title_tokens"] & ib["title_tokens"]
                    if len(shared_toks) >= 2:
                        add_link(a, b, "middle_topic_match", f"sn={sf} toks={sorted(shared_toks)[:3]}")

    # --- Rule 4: Reversed 2-token East Asian name order ---
    for (t1, t2), aids in sorted(by_pair.items()):
        uniq = sorted(set(aids))
        if len(uniq) < 2:
            continue
        for i, a in enumerate(uniq):
            ia = by_id[a]
            for b in uniq[i + 1 :]:
                ib = by_id[b]
                if ia["toks"] == ib["toks"]:
                    continue
                if ia["toks"] != list(reversed(ib["toks"])):
                    continue
                shared_w = len(ia["works"] & ib["works"])
                shared_co = len(ia["coauthors"] & ib["coauthors"])
                if shared_w >= 1 or shared_co >= 1:
                    add_link(a, b, "reversed_order", f"co={shared_co} w={shared_w}")
                    continue
                sf1 = surname_freq.get(t1, 0)
                sf2 = surname_freq.get(t2, 0)
                hi_sf, lo_sf, lo_tok = (sf1, sf2, t2) if sf1 >= sf2 else (sf2, sf1, t1)
                if hi_sf >= 100 and lo_sf <= 10 and len(lo_tok) >= 4:
                    add_link(a, b, "reversed_order", f"family_sf={hi_sf} given={lo_tok}(sf={lo_sf})")

    # --- Connected components with conflict safety check ---
    uf = _UnionFind(by_id.keys())
    rule_prio = {
        "orcid": 0,
        "software_agent": 0,
        "exact_tokens": 1,
        "concat_name": 2,
        "middle_variant": 3,
        "middle_expansion": 4,
        "reversed_order": 5,
        "rare_surname_middle": 6,
        "middle_topic_match": 7,
    }
    ordered = sorted(candidate_links, key=lambda x: (rule_prio.get(x[2], 99), x[0], x[1]))
    comp_members: dict[int, set[int]] = {aid: {aid} for aid in by_id}
    comp_rules: dict[int, list[str]] = defaultdict(list)

    def _component_compatible(m1: set[int], m2: set[int], rule: str) -> bool:
        # Never transitively merge two authors in the same component that have incompatible middle initials
        # (e.g. David M. Evans + David Evans + David E. Evans).
        if rule in ("orcid", "software_agent", "reversed_order"):
            return True
        combined = [by_id[x] for x in (m1 | m2)]
        for i, ia in enumerate(combined):
            for ib in combined[i + 1 :]:
                ta, tb = ia["toks"], ib["toks"]
                if len(ta) >= 3 and len(tb) >= 3 and ta[0] == tb[0] and ta[-1] == tb[-1]:
                    ok, _ = _middles_compatible(ta[1:-1], tb[1:-1])
                    if not ok:
                        return False
        return True

    for a, b, rule, detail in ordered:
        ra, rb = uf.find(a), uf.find(b)
        if ra == rb:
            continue
        if not _component_compatible(comp_members[ra], comp_members[rb], rule):
            continue
        uf.union(ra, rb)
        new_root = uf.find(ra)
        other = rb if new_root == ra else ra
        comp_members[new_root] |= comp_members.pop(other)
        comp_rules[new_root].extend(comp_rules.pop(other, []))
        comp_rules[new_root].append(f"{rule}:{detail}" if detail else rule)

    # Pick canonical winner for each multi-member component
    edges: list[AuthorAliasEdge] = []
    for root, members in sorted(comp_members.items()):
        if len(members) < 2:
            continue
        member_infos = [by_id[m] for m in sorted(members)]
        all_toks = [m["toks"] for m in member_infos]
        rules = sorted(set(r.split(":", 1)[0] for r in comp_rules.get(root, [])))
        is_reversal = "reversed_order" in rules and len({tuple(m["toks"]) for m in member_infos}) == 2 and all(len(m["toks"]) == 2 for m in member_infos)

        def _winner_key(info: dict[str, Any]) -> tuple[Any, ...]:
            t = info["toks"]
            # 1. For East Asian 2-token reversals, prefer Western "Given Family" order (higher surname_freq last)
            western_pref = 1 if (is_reversal and surname_freq.get(t[-1], 0) > surname_freq.get(t[0], 0)) else 0
            # 2. Avoid abbreviated initial forms when another member spells them out
            not_abbrev = 0 if _is_abbreviated_form(t, all_toks) else 1
            # 3. Prefer non-ASCII diacritics / cleaner capitalization, higher citation count, fuller name
            has_diacritics = 1 if info["name"] != _fold_ascii(info["name"]).title() and any(ord(ch) > 127 for ch in info["name"]) else 0
            return (
                western_pref,
                not_abbrev,
                info["cites"],
                sum(len(w) >= 2 for w in t),
                has_diacritics,
                len(info["name"]),
                -info["id"],
            )

        winner = max(member_infos, key=_winner_key)
        rule_label = "+".join(rules)
        detail_label = "; ".join(dict.fromkeys(comp_rules.get(root, [])))[:120]
        for info in member_infos:
            if info["id"] == winner["id"]:
                continue
            edges.append(AuthorAliasEdge(
                alias_id=info["id"],
                canonical_id=winner["id"],
                alias_name=info["name"],
                canonical_name=winner["name"],
                rule=rule_label,
                detail=detail_label,
            ))

    edges.sort(key=lambda e: (e.canonical_name.lower(), e.alias_name.lower(), e.alias_id))
    return edges


# ---- Phase 1: Citation Graph Hygiene ----


def _follow_merged_into(start_id: str, merged_map: dict[str, str]) -> str:
    cur = start_id
    seen = {cur}
    for _ in range(8):
        nxt = merged_map.get(cur)
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        cur = nxt
    return cur


def _rewrite_citation_citing_key(
    conn: Any,
    old_key: str,
    cited_id: str,
    relation: str,
    new_key: str,
    new_citing_id: str | None,
    new_source: str,
) -> str:
    """Safely moves or merges one citation edge to new_key, dropping self-loops and resolving PK conflicts."""
    if new_key == cited_id:
        conn.execute(
            "DELETE FROM open_index.citations WHERE citing_key = %s AND cited_id = %s AND relation = %s",
            [old_key, cited_id, relation],
        )
        return "deleted_self"
    exists = conn.execute(
        "SELECT 1 FROM open_index.citations WHERE citing_key = %s AND cited_id = %s AND relation = %s",
        [new_key, cited_id, relation],
    ).fetchone()
    if exists:
        conn.execute(
            """
            UPDATE open_index.citations dst
            SET citing_id = coalesce(dst.citing_id, %s),
                same_group = dst.same_group OR src.same_group,
                confidence = greatest(dst.confidence, src.confidence)
            FROM open_index.citations src
            WHERE dst.citing_key = %s AND dst.cited_id = %s AND dst.relation = %s
              AND src.citing_key = %s AND src.cited_id = %s AND src.relation = %s
            """,
            [new_citing_id, new_key, cited_id, relation, old_key, cited_id, relation],
        )
        conn.execute(
            "DELETE FROM open_index.citations WHERE citing_key = %s AND cited_id = %s AND relation = %s",
            [old_key, cited_id, relation],
        )
        return "merged_dup"
    conn.execute(
        """
        UPDATE open_index.citations
        SET citing_key = %s,
            citing_id = coalesce(%s, citing_id),
            citing_source = %s
        WHERE citing_key = %s AND cited_id = %s AND relation = %s
        """,
        [new_key, new_citing_id, new_source, old_key, cited_id, relation],
    )
    return "rewritten"


def sync_citation_hygiene(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Fixes malformed OpenAlex keys, stale merged_into citing keys, unlinked live citers, and external title matches."""
    stats = {
        "openalex_url_fixed": 0,
        "merged_into_fixed": 0,
        "citing_id_backfilled": 0,
        "external_title_linked": 0,
        "targets_refreshed": 0,
    }
    touched_targets: set[str] = set()

    # 1. Normalize https://openalex.org/W... -> openalex/W...
    oa_rows = conn.execute(
        "SELECT citing_key, cited_id, relation, citing_source FROM open_index.citations WHERE citing_key ~* '^https?://openalex\\.org/W'"
    ).fetchall()
    for ck, cid, rel, csrc in oa_rows:
        new_key = f"openalex/{CC.oa_short(ck)}"
        stats["openalex_url_fixed"] += 1
        touched_targets.add(cid)
        if dry_run:
            print(f"  [cit:openalex-url] {ck} -> {new_key} (cited={cid}, rel={rel})")
        else:
            _rewrite_citation_citing_key(conn, ck, cid, rel, new_key, None, csrc or "doi")

    # 2. Rewrite stale merged_into citing_keys
    merged_map = {
        rid: target
        for rid, target in conn.execute(
            "SELECT id, entry->>'merged_into' FROM open_index.entries WHERE entry ? 'merged_into'"
        ).fetchall()
        if target
    }
    live_meta = {
        rid: (src, title, authors, repo)
        for rid, src, title, authors, repo in conn.execute(
            "SELECT id, source, title, coalesce(authors, ''), coalesce(record->>'repo', '') FROM open_index.records WHERE NOT gone"
        ).fetchall()
    }
    stale_rows = conn.execute(
        """
        SELECT c.citing_key, c.cited_id, c.relation
        FROM open_index.citations c
        JOIN open_index.entries e ON e.id = c.citing_key AND e.entry ? 'merged_into'
        """
    ).fetchall()
    for ck, cid, rel in stale_rows:
        dest = _follow_merged_into(ck, merged_map)
        if dest == ck:
            continue
        live = live_meta.get(dest)
        new_cid = dest if live else None
        new_src = live[0] if live else dest.split("/", 1)[0]
        stats["merged_into_fixed"] += 1
        touched_targets.add(cid)
        if dry_run:
            print(f"  [cit:merged-into] {ck} -> {dest} (cited={cid}, rel={rel})")
        else:
            _rewrite_citation_citing_key(conn, ck, cid, rel, dest, new_cid, new_src)

    # 3. Backfill citing_id IS NULL where citing_key is now a live non-gone record
    unlinked_rows = conn.execute(
        """
        SELECT c.citing_key, c.cited_id, c.relation, r.source
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.citing_key AND NOT r.gone
        WHERE c.citing_id IS NULL
        """
    ).fetchall()
    stats["citing_id_backfilled"] = len(unlinked_rows)
    for ck, cid, rel, rsrc in unlinked_rows:
        touched_targets.add(cid)
        if dry_run:
            print(f"  [cit:backfill-id] {ck} ({rsrc}) -> {cid} [{rel}]")
    if not dry_run and unlinked_rows:
        conn.execute(
            """
            UPDATE open_index.citations c
            SET citing_id = r.id, citing_source = r.source
            FROM open_index.records r
            WHERE c.citing_id IS NULL AND r.id = c.citing_key AND NOT r.gone
            """
        )

    # 4. Link remaining external citing_id IS NULL rows matching a live record by exact title (>=25 chars) + author
    work_of = {
        rid: wid
        for wid, rid in conn.execute("SELECT work_id, record_id FROM open_index.work_records").fetchall()
    }
    by_nt: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    for rid, (src, title, authors, repo) in live_meta.items():
        nt = W.norm_title(title)
        if len(nt) >= 25 and len(nt.split()) >= 3:
            gh_slug = W.norm_gh_slug(repo) or (rid[7:].replace("__", "/", 1).lower() if rid.startswith("github/") else "")
            gh_owner = gh_slug.split("/", 1)[0] if "/" in gh_slug else ""
            by_nt[nt].append((rid, src, authors, gh_owner))

    ext_rows = conn.execute(
        """
        SELECT citing_key, citing_source, cited_id, relation, citing_title, citing_authors
        FROM open_index.citations
        WHERE citing_id IS NULL AND eligible AND length(coalesce(citing_title, '')) >= 25
        """
    ).fetchall()
    for ck, csrc, cid, rel, ctitle, cauthors in ext_rows:
        # Skip rows already handled in step 1/3 during dry-run
        if ck in live_meta or re.match(r"^https?://openalex\.org/W", ck, re.I):
            continue
        nt = W.norm_title(ctitle or "")
        cands = by_nt.get(nt)
        if not cands:
            continue
        cited_wid = work_of.get(cid, cid)
        matched = [
            m for m in cands
            if work_of.get(m[0], m[0]) != cited_wid
            and W.person_author_match(cauthors or "", m[2], gh_owner_b=m[3])
        ]
        matched_works = sorted({work_of.get(m[0], m[0]) for m in matched})
        if len(matched_works) != 1:
            continue
        live_id = matched_works[0]
        live_src = live_meta[live_id][0]
        stats["external_title_linked"] += 1
        touched_targets.add(cid)
        if ck.startswith("openalex/"):
            if dry_run:
                print(f"  [cit:openalex-live] {ck} -> {live_id} (cited={cid}, title={ctitle[:55]!r})")
            else:
                _rewrite_citation_citing_key(conn, ck, cid, rel, live_id, live_id, live_src)
        else:
            if dry_run:
                print(f"  [cit:ext-live-id] {ck} citing_id -> {live_id} (cited={cid}, title={ctitle[:55]!r})")
            else:
                conn.execute(
                    "UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND cited_id = %s AND relation = %s",
                    [live_id, ck, cid, rel],
                )

    if not dry_run and touched_targets:
        for tid in sorted(touched_targets):
            conn.execute("SELECT open_index.refresh_citation_counts(%s)", [tid])
        stats["targets_refreshed"] = len(touched_targets)
    return stats


# ---- Phase 2: Citation Count Drift Check & Refresh ----


def sync_citation_counts(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Detects and refreshes any record whose stored citation counts drift from open_index.work_citations."""
    drifted = conn.execute(
        """
        WITH per_work AS (
          SELECT cited_work_id AS work_id, citing_work_id, bool_or(same_group) AS same_group
          FROM open_index.work_citations
          WHERE eligible
          GROUP BY cited_work_id, citing_work_id
        ),
        expected AS (
          SELECT work_id,
                 count(*) FILTER (WHERE NOT same_group)::int AS indep_cnt,
                 count(*)::int AS total_cnt
          FROM per_work
          GROUP BY work_id
        ),
        scoped_records AS (
          SELECT r.id,
                 coalesce(wr.work_id, r.id) AS work_id,
                 r.citations_count,
                 r.total_citations_count
          FROM open_index.records r
          LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
          WHERE NOT r.gone
            AND (
              r.citations_count > 0
              OR r.total_citations_count > 0
              OR wr.work_id IS NOT NULL
              OR EXISTS (SELECT 1 FROM open_index.citations c WHERE c.cited_id = r.id AND c.eligible)
            )
        )
        SELECT sr.id, sr.citations_count, sr.total_citations_count,
               coalesce(e.indep_cnt, 0) AS exp_indep,
               coalesce(e.total_cnt, 0) AS exp_total
        FROM scoped_records sr
        LEFT JOIN expected e ON e.work_id = sr.work_id
        WHERE sr.citations_count <> coalesce(e.indep_cnt, 0)
           OR sr.total_citations_count <> coalesce(e.total_cnt, 0)
        ORDER BY sr.id
        """
    ).fetchall()
    for rid, c1, t1, c2, t2 in drifted:
        if dry_run:
            print(f"  [counts:drift] {rid}: stored=({c1}, {t1}) -> expected=({c2}, {t2})")
        else:
            conn.execute("SELECT open_index.refresh_citation_counts(%s)", [rid])
    return {"drifted": len(drifted), "refreshed": 0 if dry_run else len(drifted)}


# ---- Phase 3: Author Normalization Resync, Canonical Author Aliasing & Orphan Pruning ----


def _resync_dirty_record_authors(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Re-runs record_authors parsing for records whose byline/key/kind changes under the current SQL functions."""
    # Filter the smaller open_index.authors table first and probe record_authors via its (author_id, record_id) index.
    dirty_records = [
        r[0]
        for r in conn.execute(
            """
            WITH candidate_authors AS (
              SELECT id, key, kind
              FROM open_index.authors
              WHERE name ~ '[(){};:$]'
                 OR name ~ '[,;:]\\s*$'
                 OR name ~* '(ph\\.?\\s*d|m\\.?\\s*d|sc\\.?\\s*d|d\\.?\\s*phil|dr\\.|prof\\.|^(?:jr|sr|ii|iii|iv)\\.?\\s+|with\\s+|claude|codex|aristotle|gemini|gpt|opus|sonnet|grok|aletheia|alphaproof|alphaevolve|axiomprover)'
            )
            SELECT DISTINCT ra.record_id
            FROM candidate_authors ca
            JOIN open_index.record_authors ra ON ra.author_id = ca.id
            WHERE ra.evidence_source = ''
              AND (
                open_index.normalize_author_name(ra.raw_byline) IS DISTINCT FROM ra.byline
                OR open_index.author_key(ra.raw_byline) IS DISTINCT FROM ca.key
                OR (ca.kind <> 'software-agent' AND open_index.author_kind(ra.raw_byline) IS DISTINCT FROM ca.kind)
              )
            ORDER BY ra.record_id
            """
        ).fetchall()
    ]
    agent_upgrades = conn.execute(
        """
        SELECT id, key, name, kind, open_index.author_kind(name) AS new_kind
        FROM open_index.authors
        WHERE (
          kind <> 'software-agent'
          AND name ~* '(claude|codex|aristotle|gemini|gpt|opus|sonnet|grok|aletheia|alphaproof|alphaevolve|axiomprover|^o[134](?:[^a-z]|$))'
          AND open_index.author_kind(name) = 'software-agent'
        ) OR (
          kind = 'person'
          AND name ~* '(^|[[:space:]-])(community|research|labs?|initiative|project|collective|epoch ai|axiomatic ai)($|[[:space:]-])'
          AND open_index.author_kind(name) = 'organization'
        )
        ORDER BY id
        """
    ).fetchall()

    if dry_run:
        print(f"  [authors:dirty-records] {len(dirty_records)} records need record_authors resync")
        for aid, key, name, kind, new_kind in agent_upgrades:
            print(f"  [authors:kind] {key} ({name!r}): {kind} -> {new_kind}")
        return {"dirty_records": len(dirty_records), "kind_upgrades": len(agent_upgrades)}

    if dirty_records:
        conn.execute("DELETE FROM open_index.record_authors WHERE record_id = ANY(%s) AND evidence_source = ''", [dirty_records])
        conn.execute(
            """
            WITH parsed AS (
              SELECT r.id AS record_id, s.ordinality::integer AS position,
                     trim(s.name) AS raw_byline,
                     open_index.normalize_author_name(s.name) AS byline,
                     open_index.author_key(s.name) AS key,
                     open_index.author_kind(s.name) AS kind
              FROM open_index.records r
              CROSS JOIN LATERAL regexp_split_to_table(coalesce(r.authors, ''), ';') WITH ORDINALITY AS s(name, ordinality)
              WHERE r.id = ANY(%s)
            ), cleaned AS (
              SELECT record_id, min(position) AS position, max(raw_byline) AS raw_byline,
                     max(byline) AS byline, key, max(kind) AS kind
              FROM parsed
              WHERE byline <> '' AND key IS NOT NULL AND kind <> 'unknown'
              GROUP BY record_id, key
            ), entities AS (
              SELECT key, max(byline) AS byline, max(kind) AS kind FROM cleaned GROUP BY key
            ), upserted AS (
              INSERT INTO open_index.authors (key, name, kind)
              SELECT key, byline, kind FROM entities
              ON CONFLICT (key) DO UPDATE SET
                name = excluded.name,
                kind = CASE WHEN open_index.authors.kind = 'software-agent' THEN open_index.authors.kind ELSE excluded.kind END
              RETURNING id, key
            )
            INSERT INTO open_index.record_authors (record_id, author_id, position, byline, raw_byline)
            SELECT c.record_id, u.id, c.position, c.byline, c.raw_byline
            FROM cleaned c JOIN upserted u ON u.key = c.key
            ON CONFLICT (record_id, author_id) DO NOTHING
            """,
            [dirty_records],
        )

    if agent_upgrades:
        conn.execute(
            """
            UPDATE open_index.authors a
            SET kind = u.new_kind
            FROM unnest(%s::bigint[], %s::text[]) AS u(id, new_kind)
            WHERE a.id = u.id
            """,
            [[r[0] for r in agent_upgrades], [r[4] for r in agent_upgrades]],
        )

    return {"dirty_records": len(dirty_records), "kind_upgrades": len(agent_upgrades)}


def fetch_author_alias_inputs(conn: Any) -> tuple[list[dict[str, Any]], dict[str, int], dict[tuple[str, str], set[str]], dict[str, list[int]]]:
    """Fetches active authors (cited or AI/formal-work authors), global surname frequencies, and ORCIDs."""
    # 1. Global surname frequency & per-(first, last) middle initials across ALL person authors
    surname_freq: dict[str, int] = defaultdict(int)
    all_fl_middles: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (name,) in conn.execute("SELECT name FROM open_index.authors WHERE kind = 'person'").fetchall():
        toks = _name_tokens(name)
        if len(toks) >= 2:
            surname_freq[toks[-1]] += 1
            if len(toks) >= 3:
                mids = _strip_particles(toks[1:-1])
                if mids:
                    all_fl_middles[(toks[0], toks[-1])].add(mids[0][0])
                if len(toks[0]) == 1 and len(toks[1]) >= 2:
                    all_fl_middles[(toks[1], toks[-1])].add(toks[0][0])

    # 2. Active authors: anyone with >= 1 AI citation, OR >= 1 non-arXiv work, OR software-agent
    cited_rows = conn.execute(
        """
        WITH ai_cites AS (
          SELECT DISTINCT wc.cited_work_id AS work_id, wc.citing_work_id
          FROM open_index.work_citations wc
          WHERE wc.eligible AND wc.citing_source = ANY(%s)
        ),
        work_members AS (
          SELECT c.work_id, c.work_id AS record_id FROM (SELECT DISTINCT work_id FROM ai_cites) c
          UNION
          SELECT c.work_id, wr.record_id FROM (SELECT DISTINCT work_id FROM ai_cites) c
          JOIN open_index.work_records wr ON wr.work_id = c.work_id
        ),
        author_works AS (
          SELECT DISTINCT ra.author_id, wm.work_id
          FROM work_members wm
          JOIN open_index.records r ON r.id = wm.record_id AND NOT r.gone
          JOIN open_index.record_authors ra ON ra.record_id = r.id
        ),
        work_cite_cnt AS (
          SELECT work_id, count(*)::int AS c FROM ai_cites GROUP BY work_id
        )
        SELECT aw.author_id, sum(wcc.c)::int AS cites
        FROM author_works aw
        JOIN work_cite_cnt wcc ON wcc.work_id = aw.work_id
        GROUP BY aw.author_id
        """,
        [AI_CITATIONS_SOURCES],
    ).fetchall()
    cites_by_aid = {int(aid): int(c) for aid, c in cited_rows}

    active_rows = conn.execute(
        """
        WITH non_arxiv_authors AS (
          SELECT DISTINCT ra.author_id
          FROM open_index.record_authors ra
          JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
          WHERE r.source <> 'arxiv'
        ),
        active_ids AS (
          SELECT unnest(%s::bigint[]) AS id
          UNION
          SELECT author_id AS id FROM non_arxiv_authors
          UNION
          SELECT id FROM open_index.authors WHERE kind = 'software-agent'
        )
        SELECT a.id, a.key, a.name, a.kind
        FROM open_index.authors a
        JOIN active_ids act ON act.id = a.id
        WHERE a.kind IN ('person', 'software-agent')
        ORDER BY a.id
        """,
        [list(cites_by_aid.keys())],
    ).fetchall()

    active_ids = [int(r[0]) for r in active_rows]
    works_by_aid: dict[int, set[str]] = defaultdict(set)
    coauthors_by_aid: dict[int, set[int]] = defaultdict(set)
    gh_owners_by_aid: dict[int, set[str]] = defaultdict(set)
    titles_by_aid: dict[int, list[str]] = defaultdict(list)

    if active_ids:
        rec_rows = conn.execute(
            """
            SELECT ra.author_id,
                   coalesce(wr.work_id, r.id) AS work_id,
                   r.id AS record_id,
                   r.title,
                   coalesce(r.record->>'repo', '') AS repo
            FROM open_index.record_authors ra
            JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
            LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
            WHERE ra.author_id = ANY(%s)
            """,
            [active_ids],
        ).fetchall()
        rec_ids_needed: set[str] = set()
        for aid, wid, rid, title, repo in rec_rows:
            aid_i = int(aid)
            works_by_aid[aid_i].add(wid)
            rec_ids_needed.add(rid)
            if title and len(titles_by_aid[aid_i]) < 40:
                titles_by_aid[aid_i].append(title)
            slug = W.norm_gh_slug(repo) or (rid[7:].replace("__", "/", 1).lower() if rid.startswith("github/") else "")
            if "/" in slug:
                gh_owners_by_aid[aid_i].add(slug.split("/", 1)[0])

        # Load co-authors across ALL records authored by active authors (catches shared coauthors on uncited arXiv papers too!)
        if rec_ids_needed:
            rec_to_authors: dict[str, list[int]] = defaultdict(list)
            for rid, aid in conn.execute(
                "SELECT record_id, author_id FROM open_index.record_authors WHERE record_id = ANY(%s)",
                [list(rec_ids_needed)],
            ).fetchall():
                rec_to_authors[rid].append(int(aid))
            active_set = set(active_ids)
            for rid, aids in rec_to_authors.items():
                if len(aids) > 40:
                    continue  # skip giant consortium papers for co-author disambiguation
                for a in aids:
                    if a in active_set:
                        for b in aids:
                            if b != a:
                                coauthors_by_aid[a].add(b)

    orcid_to_authors: dict[str, list[int]] = defaultdict(list)
    for aid, val in conn.execute(
        "SELECT author_id, value FROM open_index.author_identifiers WHERE scheme = 'orcid'"
    ).fetchall():
        orcid_to_authors[val].append(int(aid))

    authors = [
        {
            "id": int(aid),
            "key": key,
            "name": name,
            "kind": kind,
            "cites": cites_by_aid.get(int(aid), 0),
            "works": works_by_aid.get(int(aid), set()),
            "coauthors": coauthors_by_aid.get(int(aid), set()),
            "gh_owners": gh_owners_by_aid.get(int(aid), set()),
            "title_tokens": _extract_distinctive_title_tokens(titles_by_aid.get(int(aid), ())),
        }
        for aid, key, name, kind in active_rows
    ]
    return authors, dict(surname_freq), dict(all_fl_middles), dict(orcid_to_authors)


def apply_author_aliases(conn: Any, edges: list[AuthorAliasEdge]) -> dict[str, int]:
    """Idempotently synchronizes open_index.authors.canonical_id to the exact desired alias set."""
    existing = {
        int(aid): int(cid)
        for aid, cid in conn.execute("SELECT id, canonical_id FROM open_index.authors WHERE canonical_id IS NOT NULL").fetchall()
    }
    desired = {e.alias_id: e.canonical_id for e in edges}
    to_clear = sorted(set(existing) - set(desired))
    to_set = [(aid, cid) for aid, cid in sorted(desired.items()) if existing.get(aid) != cid]

    if to_clear:
        conn.execute("UPDATE open_index.authors SET canonical_id = NULL WHERE id = ANY(%s)", [to_clear])
    if to_set:
        conn.execute(
            """
            UPDATE open_index.authors a
            SET canonical_id = u.canonical_id
            FROM unnest(%s::bigint[], %s::bigint[]) AS u(alias_id, canonical_id)
            WHERE a.id = u.alias_id
            """,
            [[a for a, _ in to_set], [c for _, c in to_set]],
        )
    return {"aliases": len(desired), "updated": len(to_set), "cleared": len(to_clear)}


def prune_orphan_authors(conn: Any, *, dry_run: bool = False) -> int:
    """Deletes open_index.authors rows with zero record_authors, zero incoming aliases, and zero identifiers."""
    if dry_run:
        return int(
            conn.execute(
                """
                SELECT count(*)::int
                FROM open_index.authors a
                WHERE NOT EXISTS (SELECT 1 FROM open_index.record_authors ra WHERE ra.author_id = a.id)
                  AND NOT EXISTS (SELECT 1 FROM open_index.authors alias WHERE alias.canonical_id = a.id)
                  AND NOT EXISTS (SELECT 1 FROM open_index.author_identifiers ai WHERE ai.author_id = a.id)
                """
            ).fetchone()[0]
        )
    cur = conn.execute(
        """
        DELETE FROM open_index.authors a
        WHERE NOT EXISTS (SELECT 1 FROM open_index.record_authors ra WHERE ra.author_id = a.id)
          AND NOT EXISTS (SELECT 1 FROM open_index.authors alias WHERE alias.canonical_id = a.id)
          AND NOT EXISTS (SELECT 1 FROM open_index.author_identifiers ai WHERE ai.author_id = a.id)
        """
    )
    return int(cur.rowcount or 0)


def sync_author_hygiene(conn: Any, *, dry_run: bool = False) -> dict[str, Any]:
    resync_stats = _resync_dirty_record_authors(conn, dry_run=dry_run)
    authors, surname_freq, all_fl_middles, orcid_map = fetch_author_alias_inputs(conn)
    edges = build_author_aliases(
        authors,
        surname_freq=surname_freq,
        all_first_last_middles=all_fl_middles,
        orcid_to_authors=orcid_map,
    )
    if dry_run:
        print(f"  [authors:aliases] {len(edges)} canonical author aliases detected:")
        for e in edges:
            print(f"    ALIAS {e.alias_name!r} (#{e.alias_id}) -> {e.canonical_name!r} (#{e.canonical_id}) [{e.rule}: {e.detail}]")
        alias_stats = {"aliases": len(edges), "updated": 0, "cleared": 0}
    else:
        alias_stats = apply_author_aliases(conn, edges)
    orphans = prune_orphan_authors(conn, dry_run=dry_run)
    if dry_run:
        print(f"  [authors:orphans] {orphans} orphaned open_index.authors rows to prune")
    return {**resync_stats, **alias_stats, "orphans": orphans}


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="audit and print proposed fixes without modifying DB")
    mode.add_argument("--apply", action="store_true", help="apply hygiene fixes in DB")
    ap.add_argument(
        "--phase",
        default="citations,counts,authors",
        help="comma-separated subset of phases to run: citations, counts, authors (default: all)",
    )
    args = ap.parse_args(list(argv) if argv is not None else None)
    phases = [p.strip() for p in args.phase.split(",") if p.strip()]
    valid = {"citations", "counts", "authors"}
    unknown = [p for p in phases if p not in valid]
    if unknown:
        raise SystemExit(f"unknown phase(s): {', '.join(unknown)}")

    conn = store.conn()
    summary: dict[str, Any] = {}
    if "citations" in phases:
        summary["citations"] = sync_citation_hygiene(conn, dry_run=args.dry_run)
    if "counts" in phases:
        summary["counts"] = sync_citation_counts(conn, dry_run=args.dry_run)
    if "authors" in phases:
        summary["authors"] = sync_author_hygiene(conn, dry_run=args.dry_run)

    prefix = "Dry-run" if args.dry_run else "Applied"
    print(f"{prefix} hygiene summary: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
