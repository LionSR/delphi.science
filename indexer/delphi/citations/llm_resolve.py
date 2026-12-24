"""Unresolved reference inspection and DeepSeek Flash LLM batch disambiguation."""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

import delphi.db.citations as citation_db
import delphi.db.store as store
from delphi.core import OAI_FAMILY_RE, OWNER_REPO_RE, YEAR_RE, norm_title
from delphi.core.identity import fold_latex_text, title_words

from .resolver import load_resolver
from .storage import build_citation_row


# Below this the model matched works of one topic, or a report about a work with the work itself (run of 2026-12-23).
MIN_CONFIDENCE = 0.9


TITLE_SHARE = 0.8  # of a title's words, that a reference must have


def names_record(raw: str, rid: str, info: dict[str, Any], shared_repos: set[str]) -> bool:
    """True when the reference itself names the record: its repository, its id beside the registry's name, its OpenAI
    family, or nearly all of its title together with an author. A model's own confidence is no evidence of that."""
    text = fold_latex_text(raw or "").lower()
    if (repo := info["gh_repo"]) and repo not in shared_repos and re.search(rf"(?<![\w-]){re.escape(repo.lower())}(?![\w-])", text):
        return True
    source, key = rid.split("/", 1)
    if source in ("hexagon", "palomar", "aixiv-online") and key.lower() in text and source.split("-")[0] in text:
        return True
    if source == "openai-math" and info["family"] and any(info["family"] in (m[1], m[2]) for m in OAI_FAMILY_RE.finditer(raw or "")):
        return True
    title = set(title_words(info["title"]))
    share = len(title & set(title_words(raw))) / len(title) if len(title) >= 2 else 0.0
    organization = {"openai-math": "openai", "anthropic-science": "anthropic", "anthropic-crypto-notes": "anthropic"}.get(source)
    if organization or info["surnames"]:
        named = organization in text if organization else any(re.search(rf"\b{re.escape(n)}\b", text) for n in info["surnames"])
        return named and share >= TITLE_SHARE
    return share == 1.0


def _is_external_unindexed_target(target_id: str | None) -> bool:
    return bool(
        target_id
        and (
            target_id.startswith("arxiv/")
            or (target_id.startswith("doi/") and not target_id.startswith("doi/10.5281__zenodo."))
        )
    )


def inspect_unresolved(*, limit: int = 25, out: str | None = None) -> int:
    resolver = load_resolver()
    rows = store.conn().execute(
        """
        SELECT citing_id, ref_index, raw_text, parsed, target_id, target_url, extractor
        FROM open_index.record_references
        WHERE resolved_id IS NULL
        """
    ).fetchall()

    unindexed = Counter(r[4] for r in rows if r[4] and not r[4].startswith(("doi/", "arxiv/")))
    ambiguous = []
    for citing_id, ref_index, raw_text, parsed, target_id, target_url, extractor in rows:
        if _is_external_unindexed_target(target_id):
            continue
        title_str = (parsed or {}).get("title") or ""
        raw_years = [int(y) for y in YEAR_RE.findall(raw_text or "")]
        latest_year = max(raw_years) if raw_years else None
        cands = resolver.title_candidates(f"{title_str} {raw_text}", raw_year=latest_year, top=3)
        cands = [(s, rid) for s, rid in cands if rid != citing_id]
        if cands:
            ambiguous.append({
                "key": f"{citing_id}#{ref_index}",
                "citing_id": citing_id,
                "ref_index": ref_index,
                "extractor": extractor,
                "target_id": target_id,
                "target_url": target_url,
                "raw_text": raw_text[:400],
                "candidates": [
                    {
                        "score": round(s, 3),
                        "id": rid,
                        "source": resolver.by_id[rid]["source"],
                        "title": resolver.by_id[rid]["title"],
                        "authors": resolver.by_id[rid]["authors"][:100],
                        "published": str(resolver.by_id[rid]["published"] or ""),
                    }
                    for s, rid in cands
                ],
            })
    ambiguous.sort(key=lambda x: -x["candidates"][0]["score"])

    print(f"Total unresolved references: {len(rows):,}")
    print("\nTop 20 unindexed non-arXiv/non-DOI targets (discovery feed):")
    for tid, n in unindexed.most_common(20):
        print(f"  {n:4d}  {tid}")
    print(f"\nAmbiguous title-overlap candidates against core AI/formal records: {len(ambiguous)}")
    for item in ambiguous[: limit]:
        top = item["candidates"][0]
        print(f"  [{top['score']:.2f}] {item['citing_id']} -> {top['id']} ({top['title'][:65]})")
        print(f"         raw: {item['raw_text'][:130]}")
    if out:
        Path(out).write_text(json.dumps({"unindexed": unindexed.most_common(100), "ambiguous": ambiguous[:200]}, indent=2, ensure_ascii=False))
        print(f"\nWrote inspection report to {out}")
    return 0


def ambiguous_references(resolver: Any, *, again: bool = False) -> list[dict[str, Any]]:
    """The unresolved references that name a record but that the title rules match only loosely, one item for each
    distinct reference and set of candidates, the most cited first. Without `again`, those a model already found no match for are left out."""
    rows = store.conn().execute(
        f"""
        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), target_id, relation, extractor
        FROM open_index.record_references
        WHERE resolved_id IS NULL {"" if again else "AND coalesce(match_method, '') <> 'llm_none'"}
        ORDER BY citing_id, ref_index
        """
    ).fetchall()

    clusters: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    for citing_id, ref_index, raw_text, title_str, target_id, relation, extractor in rows:
        if _is_external_unindexed_target(target_id):
            continue
        raw_years = [int(y) for y in YEAR_RE.findall(raw_text or "")]
        latest_year = max(raw_years) if raw_years else None
        cands = [rid for _, rid in resolver.title_candidates(f"{title_str} {raw_text}", raw_year=latest_year, top=3) if rid != citing_id]
        if (target_id == "github/openai__math" or "openai" in (raw_text or "").lower()) and (fm := OAI_FAMILY_RE.search(raw_text or "")):
            for h in resolver.oai_by_family.get(fm[1] or fm[2], []):
                if h != citing_id and h not in cands and len(cands) < 5:
                    cands.append(h)
        cands = [rid for rid in cands if names_record(raw_text, rid, resolver.by_id[rid], resolver.shared_gh_repos)]
        if not cands:
            continue
        use_tid = bool(target_id and not target_id.startswith("github/"))
        sig = target_id if use_tid else norm_title(title_str or raw_text[:160])[:90]
        cluster = clusters.setdefault((sig, tuple(cands)), {
            "citing_id": citing_id, "raw_text": raw_text[:450], "candidates": cands, "_reference": sig, "_members": [],
        })
        cluster["_members"].append((citing_id, ref_index, relation, extractor))

    items = [clusters[k] for k in sorted(clusters, key=lambda k: (-len(clusters[k]["_members"]), k))]
    for item in items:
        item["candidates"] = [_candidate(resolver.by_id[rid], rid) for rid in item["candidates"]]
    return items


def _candidate(info: dict[str, Any], rid: str) -> dict[str, Any]:
    out = {
        "id": rid,
        "source": info["source"],
        "title": info["title"],
        "authors": info["authors"][:120],
        "published": str(info["published"] or ""),
    }
    if info["abstract"] and (OWNER_REPO_RE.match((info["title"] or "").strip()) or len((info["title"] or "").split()) <= 4):
        out["abstract"] = info["abstract"][:180]
    return out


def check_match(item: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """{resolved_id, confidence, reason}: one of the item's own candidates, or None."""
    rid = r["resolved_id"]
    if rid is not None and rid not in {c["id"] for c in item["candidates"]}:
        raise ValueError("not one of the candidates")
    conf = float(r["confidence"]) if rid else 0.0
    return {"resolved_id": rid, "confidence": round(min(1.0, max(0.0, conf)), 3), "reason": str(r.get("reason") or "")[:200]}


def store_matches(answers: list[tuple[dict[str, Any], dict[str, Any]]], resolver: Any, *, min_confidence: float = MIN_CONFIDENCE, verbose: bool = False) -> dict[str, int]:
    """Resolves the references an answer matches and marks the others `llm_none`."""
    matched, rejected, cit_rows = [], [], {}
    for item, r in answers:
        rid = r["resolved_id"] if r["confidence"] >= min_confidence else None
        members = [m for m in item["_members"] if m[0] != rid]
        for citing_id, ref_index, relation, extractor in members:
            ref = {"citing_id": citing_id, "ref_index": ref_index}
            if not rid:
                rejected.append({**ref, "match_method": "llm_none"})
                continue
            matched.append({**ref, "resolved_id": rid, "match_method": "llm", "confidence": r["confidence"]})
            cit_rows.setdefault((citing_id, rid, relation), build_citation_row(
                citing_id=citing_id, cited_id=rid, relation=relation, extractor=f"{extractor}+llm", confidence=r["confidence"], resolver=resolver))
        if rid and members:
            print(f"  + [{r['confidence']:.2f}] x{len(members):<2d} -> {rid}  ({r['reason']})")
        elif verbose:
            print(f"  - [skip] x{len(members):<2d} {item['citing_id']}  ({r['reason']})")
    with store.conn().cursor() as cur:
        if matched:
            cur.execute(
                """
                UPDATE open_index.record_references r
                SET resolved_id = x.resolved_id, match_method = x.match_method, confidence = x.confidence
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_id text, ref_index integer, resolved_id text, match_method text, confidence real
                )
                WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index AND r.resolved_id IS NULL
                """,
                [Jsonb(matched)],
            )
        if rejected:
            cur.execute(
                """
                UPDATE open_index.record_references r
                SET match_method = x.match_method
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_id text, ref_index integer, match_method text
                )
                WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index AND r.resolved_id IS NULL
                """,
                [Jsonb(rejected)],
            )
        if cit_rows:
            citation_db.upsert_citations(list(cit_rows.values()), mode="ignore", cursor=cur)
    return {"matched": len(matched), "rejected": len(rejected), "citations": len(cit_rows)}


def retract_llm(*, since: str, dry_run: bool = False) -> int:
    """Takes back the matches a model stored from `since` on (an ISO time) that would not be made today: below
    MIN_CONFIDENCE, or to a record the reference does not name. Their citations go, and their references are unresolved
    again. A second run finds nothing."""
    resolver = load_resolver()
    conn = store.conn()
    rows = conn.execute(
        """
        SELECT r.citing_id, r.ref_index, r.raw_text, r.resolved_id, r.relation, r.confidence::float8
        FROM open_index.record_references r
        JOIN open_index.citations c ON c.citing_key = r.citing_id AND c.cited_id = r.resolved_id AND c.relation = r.relation
        WHERE r.match_method = 'llm' AND c.extractor LIKE '%%+llm' AND c.at >= %s::timestamptz
        ORDER BY r.citing_id, r.ref_index
        """,
        [since],
    ).fetchall()
    weak = [{"citing_id": citing, "ref_index": n, "resolved_id": rid, "relation": relation}
            for citing, n, raw, rid, relation, confidence in rows
            if round(confidence, 3) < MIN_CONFIDENCE
            or not (rid in resolver.by_id and names_record(raw, rid, resolver.by_id[rid], resolver.shared_gh_repos))]
    for w in weak:
        print(f"  - {w['citing_id']}#{w['ref_index']} -> {w['resolved_id']}")
    print(f"{'[dry-run] ' if dry_run else ''}{len(weak)} of {len(rows)} matches are taken back.")
    if dry_run or not weak:
        return 0
    with conn.transaction():
        conn.execute(
            """
            UPDATE open_index.record_references r SET resolved_id = NULL, match_method = NULL, confidence = 1.0
            FROM jsonb_to_recordset(%s::jsonb) AS x(citing_id text, ref_index integer)
            WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index
            """,
            [Jsonb(weak)],
        )
        # A citation that a better match of the same paper supports is kept.
        conn.execute(
            """
            DELETE FROM open_index.citations c
            USING jsonb_to_recordset(%s::jsonb) AS x(citing_id text, resolved_id text, relation text)
            WHERE c.citing_key = x.citing_id AND c.cited_id = x.resolved_id AND c.relation = x.relation
              AND c.extractor LIKE '%%+llm' AND c.at >= %s::timestamptz
              AND NOT EXISTS (
                SELECT 1 FROM open_index.record_references s
                WHERE s.citing_id = c.citing_key AND s.resolved_id = c.cited_id AND s.relation = c.relation)
            """,
            [Jsonb(weak), since],
        )
    return 0


def resolve_llm(
    *,
    limit: int = 50,
    batch_size: int = 25,
    min_confidence: float = MIN_CONFIDENCE,
    allow_paid_deepseek: bool = False,
    max_cost_usd: float | None = None,
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    """Resolves pre-filtered ambiguous title candidates in batches using DeepSeek Flash (gated by GenerationBudget)."""
    import delphi.index.deepseek as DS

    resolver = load_resolver()
    items = ambiguous_references(resolver)[: limit or None]
    print(f"Prepared {len(items)} deduplicated clusters covering {sum(len(i['_members']) for i in items):,} ambiguous references for DeepSeek Flash.", flush=True)
    if not items:
        return 0

    enabled, configured_cap = DS.generation_settings()
    cap = configured_cap if max_cost_usd is None else DS.parse_usd(str(max_cost_usd), "max-cost-usd must be a finite nonnegative number")
    DS.GENERATION_BUDGET = DS.GenerationBudget(enabled or allow_paid_deepseek, cap)
    totals: Counter[str] = Counter()

    def use(answers: list[tuple[dict[str, Any], Any]], _failed: list[dict[str, Any]]) -> None:
        if dry_run:
            for item, r in answers:
                print(f"  [dry-run] [{r['confidence']:.2f}] {item['citing_id']} -> {r['resolved_id']}  ({r['reason']})")
        else:
            totals.update(store_matches(answers, resolver, min_confidence=min_confidence, verbose=verbose))

    try:
        tally = DS.ask_all(DS.prompt("resolve_citations"), items, check_match, use, size=batch_size)
        print(f"References: {tally}. Stored: {dict(totals)}")
    finally:
        print(f"DeepSeek budget: {DS.GENERATION_BUDGET}", file=sys.stderr)
    return 0
