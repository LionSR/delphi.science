"""Pure canonical author alias graph construction (ORCID, agents, middle variants, East Asian reversals)."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Iterable

import citation_common as CC
from work_grouping.matching import _ascii_lower, norm_title

_NAME_PARTICLES = frozenset({
    "de", "da", "do", "dos", "das", "del", "della", "di", "du", "la", "le", "van", "von", "der", "den",
})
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

_ALIAS_RULE_PRIORITY: dict[str, int] = {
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

_UnionFind = CC.UnionFind

_AddLink = Callable[[int, int, str, str], None]


@dataclass(frozen=True)
class AuthorAliasEdge:
    alias_id: int
    canonical_id: int
    alias_name: str
    canonical_name: str
    rule: str
    detail: str = ""


_fold_ascii = _ascii_lower


def _name_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"[a-z]+", _fold_ascii(name)) if t]


def _has_hyphenated_given(name: str) -> bool:
    """True when the first whitespace-separated token of a person name contains a hyphen (e.g. 'Zhi-Wei Sun')."""
    parts = (name or "").strip().split()
    return bool(parts and "-" in parts[0])


def _extract_distinctive_title_tokens(titles: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for t in titles:
        for w in norm_title(t).split():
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


def _index_author_profiles(
    authors: list[dict[str, Any]],
) -> tuple[
    dict[int, dict[str, Any]],
    dict[tuple[str, str], list[int]],
    dict[tuple[str, str], list[int]],
    dict[tuple[str, ...], list[int]],
    dict[str, list[int]],
    dict[tuple[str, ...], list[int]],
]:
    by_id: dict[int, dict[str, Any]] = {}
    for raw in authors:
        aid = int(raw["id"])
        name = str(raw.get("name") or "")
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
            "toks": _name_tokens(name),
            "hyphen_given": _has_hyphenated_given(name),
        }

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

    return by_id, by_fl, by_pair, by_exact_toks, by_concat, by_agent_toks


def _collect_orcid_candidates(
    by_id: dict[int, dict[str, Any]],
    orcid_to_authors: dict[str, list[int]] | None,
    add_link: _AddLink,
) -> None:
    for orcid, aids in sorted((orcid_to_authors or {}).items()):
        live = sorted({a for a in aids if a in by_id and by_id[a]["kind"] == "person"})
        for b in live[1:]:
            add_link(live[0], b, "orcid", orcid)


def _collect_exact_and_agent_candidates(
    by_agent_toks: dict[tuple[str, ...], list[int]],
    by_exact_toks: dict[tuple[str, ...], list[int]],
    add_link: _AddLink,
) -> None:
    for _, aids in sorted(by_agent_toks.items()):
        uniq = sorted(set(aids))
        for b in uniq[1:]:
            add_link(uniq[0], b, "software_agent", "token set")

    for _, aids in sorted(by_exact_toks.items()):
        uniq = sorted(set(aids))
        for i, a in enumerate(uniq):
            for b in uniq[i + 1 :]:
                add_link(a, b, "exact_tokens", "identical folded tokens")


def _collect_concat_name_candidates(
    by_id: dict[int, dict[str, Any]],
    by_concat: dict[str, list[int]],
    surname_freq: dict[str, int],
    add_link: _AddLink,
) -> None:
    for _, aids in sorted(by_concat.items()):
        uniq = sorted(set(aids))
        if len(uniq) < 2:
            continue
        for i, a in enumerate(uniq):
            ia = by_id[a]
            for b in uniq[i + 1 :]:
                ib = by_id[b]
                if ia["toks"] == ib["toks"] or ia["toks"][-1] != ib["toks"][-1]:
                    continue
                shared_w = len(ia["works"] & ib["works"])
                shared_co = len(ia["coauthors"] & ib["coauthors"])
                sf = surname_freq.get(ia["toks"][-1], 0)
                if shared_w >= 1 or shared_co >= 1 or sf <= 20:
                    add_link(a, b, "concat_name", f"sn={sf} co={shared_co} w={shared_w}")


def _classify_first_last_pair(
    ia: dict[str, Any],
    ib: dict[str, Any],
    *,
    first: str,
    sf: int,
    distinct_middles: set[str],
) -> tuple[str, str] | None:
    """Classifies whether two authors sharing `(first, last)` qualify as a middle-name alias pair."""
    ta, tb = ia["toks"], ib["toks"]
    if ta == tb:
        return None
    shared_w = len(ia["works"] & ib["works"])
    shared_co = len(ia["coauthors"] & ib["coauthors"])
    shared_gh = (
        bool(ia["gh_owners"] & ib["gh_owners"])
        or _gh_owner_matches_name(ia["gh_owners"], tb)
        or _gh_owner_matches_name(ib["gh_owners"], ta)
    )
    if ia["hyphen_given"] != ib["hyphen_given"] and shared_w == 0:
        return None
    ma = ta[1:-1] if ta[0] == first else ([ta[0]] + ta[2:-1])
    mb = tb[1:-1] if tb[0] == first else ([tb[0]] + tb[2:-1])
    compat, is_expansion = _middles_compatible(ma, mb)
    if not compat:
        return None
    if len(first) == 1 and not (sf <= 5 and (shared_w >= 1 or shared_co >= 1 or len(distinct_middles) <= 1)):
        return None
    is_omission = (not _strip_particles(ma)) or (not _strip_particles(mb))
    if is_omission and len(distinct_middles) >= 2 and not (shared_w >= 1 or shared_co >= 1 or shared_gh):
        return None
    if shared_w >= 1:
        return "middle_variant", f"shared_work={shared_w} sn={sf}"
    if shared_co >= 1:
        return "middle_variant", f"shared_co={shared_co} sn={sf}"
    if shared_gh:
        return "middle_variant", f"github_owner sn={sf}"
    if is_expansion and sf <= 60:
        return "middle_expansion", f"sn={sf}"
    if sf <= 10:
        return "rare_surname_middle", f"sn={sf}"
    if sf <= 25:
        shared_toks = ia["title_tokens"] & ib["title_tokens"]
        if len(shared_toks) >= 2:
            return "middle_topic_match", f"sn={sf} toks={sorted(shared_toks)[:3]}"
    return None


def _collect_first_last_candidates(
    by_id: dict[int, dict[str, Any]],
    by_fl: dict[tuple[str, str], list[int]],
    surname_freq: dict[str, int],
    all_first_last_middles: dict[tuple[str, str], set[str]],
    add_link: _AddLink,
) -> None:
    seen_fl_pairs: set[tuple[int, int]] = set()
    for (first, last), aids in sorted(by_fl.items()):
        uniq = sorted(set(aids))
        if len(uniq) < 2:
            continue
        sf = surname_freq.get(last, 0)
        distinct_middles = all_first_last_middles.get((first, last), set())
        for i, a in enumerate(uniq):
            ia = by_id[a]
            for b in uniq[i + 1 :]:
                pair = (min(a, b), max(a, b))
                if pair in seen_fl_pairs:
                    continue
                seen_fl_pairs.add(pair)
                match = _classify_first_last_pair(
                    ia, by_id[b], first=first, sf=sf, distinct_middles=distinct_middles,
                )
                if match:
                    add_link(a, b, match[0], match[1])


def _collect_reversed_order_candidates(
    by_id: dict[int, dict[str, Any]],
    by_pair: dict[tuple[str, str], list[int]],
    surname_freq: dict[str, int],
    add_link: _AddLink,
) -> None:
    for (t1, t2), aids in sorted(by_pair.items()):
        uniq = sorted(set(aids))
        if len(uniq) < 2:
            continue
        for i, a in enumerate(uniq):
            ia = by_id[a]
            for b in uniq[i + 1 :]:
                ib = by_id[b]
                if ia["toks"] == ib["toks"] or ia["toks"] != list(reversed(ib["toks"])):
                    continue
                shared_w = len(ia["works"] & ib["works"])
                shared_co = len(ia["coauthors"] & ib["coauthors"])
                if shared_w >= 1 or shared_co >= 1:
                    add_link(a, b, "reversed_order", f"co={shared_co} w={shared_w}")
                    continue
                sf1, sf2 = surname_freq.get(t1, 0), surname_freq.get(t2, 0)
                hi_sf, lo_sf, lo_tok = (sf1, sf2, t2) if sf1 >= sf2 else (sf2, sf1, t1)
                if hi_sf >= 100 and lo_sf <= 10 and len(lo_tok) >= 4:
                    add_link(a, b, "reversed_order", f"family_sf={hi_sf} given={lo_tok}(sf={lo_sf})")


def _collect_author_alias_candidates(
    by_id: dict[int, dict[str, Any]],
    by_fl: dict[tuple[str, str], list[int]],
    by_pair: dict[tuple[str, str], list[int]],
    by_exact_toks: dict[tuple[str, ...], list[int]],
    by_concat: dict[str, list[int]],
    by_agent_toks: dict[tuple[str, ...], list[int]],
    *,
    surname_freq: dict[str, int],
    all_first_last_middles: dict[tuple[str, str], set[str]],
    orcid_to_authors: dict[str, list[int]] | None,
) -> list[tuple[int, int, str, str]]:
    candidate_links: list[tuple[int, int, str, str]] = []

    def add_link(a: int, b: int, rule: str, detail: str = "") -> None:
        if a == b or a not in by_id or b not in by_id:
            return
        lo, hi = (a, b) if a < b else (b, a)
        candidate_links.append((lo, hi, rule, detail))

    _collect_orcid_candidates(by_id, orcid_to_authors, add_link)
    _collect_exact_and_agent_candidates(by_agent_toks, by_exact_toks, add_link)
    _collect_concat_name_candidates(by_id, by_concat, surname_freq, add_link)
    _collect_first_last_candidates(by_id, by_fl, surname_freq, all_first_last_middles, add_link)
    _collect_reversed_order_candidates(by_id, by_pair, surname_freq, add_link)
    return candidate_links


def _components_compatible(
    by_id: dict[int, dict[str, Any]],
    m1: set[int],
    m2: set[int],
    rule: str,
) -> bool:
    """Blocks transitive merges that would combine two authors with incompatible middle names."""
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


def _merge_alias_components(
    by_id: dict[int, dict[str, Any]],
    candidate_links: list[tuple[int, int, str, str]],
) -> tuple[dict[int, set[int]], dict[int, list[str]]]:
    uf = _UnionFind(by_id.keys())
    ordered = sorted(candidate_links, key=lambda x: (_ALIAS_RULE_PRIORITY.get(x[2], 99), x[0], x[1]))
    comp_members: dict[int, set[int]] = {aid: {aid} for aid in by_id}
    comp_rules: dict[int, list[str]] = defaultdict(list)

    for a, b, rule, detail in ordered:
        ra, rb = uf.find(a), uf.find(b)
        if ra == rb or not _components_compatible(by_id, comp_members[ra], comp_members[rb], rule):
            continue
        uf.union(ra, rb)
        new_root = uf.find(ra)
        other = rb if new_root == ra else ra
        comp_members[new_root] |= comp_members.pop(other)
        comp_rules[new_root].extend(comp_rules.pop(other, []))
        comp_rules[new_root].append(f"{rule}:{detail}" if detail else rule)

    return comp_members, comp_rules


def _canonical_winner_key(
    info: dict[str, Any],
    *,
    all_toks: list[list[str]],
    is_reversal: bool,
    surname_freq: dict[str, int],
) -> tuple[Any, ...]:
    t = info["toks"]
    western_pref = 1 if (is_reversal and surname_freq.get(t[-1], 0) > surname_freq.get(t[0], 0)) else 0
    not_abbrev = 0 if _is_abbreviated_form(t, all_toks) else 1
    has_diacritics = (
        1
        if info["name"] != _fold_ascii(info["name"]).title() and any(ord(ch) > 127 for ch in info["name"])
        else 0
    )
    return (
        western_pref,
        not_abbrev,
        info["cites"],
        sum(len(w) >= 2 for w in t),
        has_diacritics,
        len(info["name"]),
        -info["id"],
    )


def _select_canonical_winners(
    by_id: dict[int, dict[str, Any]],
    comp_members: dict[int, set[int]],
    comp_rules: dict[int, list[str]],
    surname_freq: dict[str, int],
) -> list[AuthorAliasEdge]:
    edges: list[AuthorAliasEdge] = []
    for root, members in sorted(comp_members.items()):
        if len(members) < 2:
            continue
        member_infos = [by_id[m] for m in sorted(members)]
        all_toks = [m["toks"] for m in member_infos]
        rules = sorted({r.split(":", 1)[0] for r in comp_rules.get(root, [])})
        is_reversal = (
            "reversed_order" in rules
            and len({tuple(m["toks"]) for m in member_infos}) == 2
            and all(len(m["toks"]) == 2 for m in member_infos)
        )
        winner = max(
            member_infos,
            key=lambda info: _canonical_winner_key(
                info, all_toks=all_toks, is_reversal=is_reversal, surname_freq=surname_freq,
            ),
        )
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


def build_author_aliases(
    authors: list[dict[str, Any]],
    *,
    surname_freq: dict[str, int],
    all_first_last_middles: dict[tuple[str, str], set[str]],
    orcid_to_authors: dict[str, list[int]] | None = None,
) -> list[AuthorAliasEdge]:
    """Deterministically computes high-precision 1-hop canonical author aliases."""
    by_id, by_fl, by_pair, by_exact_toks, by_concat, by_agent_toks = _index_author_profiles(authors)
    candidates = _collect_author_alias_candidates(
        by_id, by_fl, by_pair, by_exact_toks, by_concat, by_agent_toks,
        surname_freq=surname_freq,
        all_first_last_middles=all_first_last_middles,
        orcid_to_authors=orcid_to_authors,
    )
    comp_members, comp_rules = _merge_alias_components(by_id, candidates)
    return _select_canonical_winners(by_id, comp_members, comp_rules, surname_freq)
