"""Unresolved reference inspection and DeepSeek Flash LLM batch disambiguation."""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

import delphi.db.citations as citation_db
import delphi.db.store as store
from delphi.core import DATA, OAI_FAMILY_RE, OWNER_REPO_RE, YEAR_RE, norm_title

from .resolver import load_resolver
from .storage import build_citation_row

RESOLVE_PROMPT = DATA / "prompts" / "resolve_citations.md"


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


def resolve_llm(
    *,
    limit: int = 50,
    batch_size: int = 25,
    min_confidence: float = 0.8,
    allow_paid_deepseek: bool = False,
    max_cost_usd: float | None = None,
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    """Resolves pre-filtered ambiguous title candidates in batches using DeepSeek Flash (gated by GenerationBudget)."""
    import delphi.index.deepseek as DS  # reuse GenerationBudget + deepseek chat() + Vault key lookup

    resolver = load_resolver()
    rows = store.conn().execute(
        """
        SELECT citing_id, ref_index, raw_text, coalesce(parsed->>'title', ''), target_id, relation, extractor
        FROM open_index.record_references
        WHERE resolved_id IS NULL AND coalesce(match_method, '') <> 'llm_none'
        ORDER BY citing_id, ref_index
        """
    ).fetchall()

    clusters: dict[tuple[str, tuple[str, ...]], list[tuple[str, int, str, str]]] = defaultdict(list)
    cluster_rep: dict[tuple[str, tuple[str, ...]], tuple[str, str, list[tuple[float, str]]]] = {}
    for citing_id, ref_index, raw_text, title_str, target_id, relation, extractor in rows:
        if _is_external_unindexed_target(target_id):
            continue
        raw_years = [int(y) for y in YEAR_RE.findall(raw_text or "")]
        latest_year = max(raw_years) if raw_years else None
        cands = [(s, rid) for s, rid in resolver.title_candidates(f"{title_str} {raw_text}", raw_year=latest_year, top=3) if rid != citing_id]
        if (target_id == "github/openai__math" or "openai" in (raw_text or "").lower()) and (fm := OAI_FAMILY_RE.search(raw_text or "")):
            fam = fm[1] or fm[2]
            existing = {rid for _, rid in cands}
            for h in resolver.oai_by_family.get(fam, []):
                if h != citing_id and h not in existing and len(cands) < 5:
                    cands.append((0.60, h))
                    existing.add(h)
        if not cands:
            continue
        use_tid = bool(target_id and not target_id.startswith("github/"))
        sig = target_id if use_tid else norm_title(title_str or raw_text[:160])[:90]
        ckey = (sig, tuple(rid for _, rid in cands))
        clusters[ckey].append((citing_id, ref_index, relation, extractor))
        cluster_rep.setdefault(ckey, (citing_id, raw_text, cands))

    ordered_keys = sorted(clusters, key=lambda k: (-len(clusters[k]), k))
    if limit:
        ordered_keys = ordered_keys[: limit]

    items: list[dict[str, Any]] = []
    meta_by_key: dict[str, tuple[list[tuple[str, int, str, str]], set[str]]] = {}
    for idx_k, ckey in enumerate(ordered_keys):
        rep_citing, rep_raw, cands = cluster_rep[ckey]
        members = clusters[ckey]
        key = f"c{idx_k}:{rep_citing}"
        meta_by_key[key] = (members, {rid for _, rid in cands})
        cand_objs = []
        for _, rid in cands:
            info = resolver.by_id[rid]
            obj = {
                "id": rid,
                "source": info["source"],
                "title": info["title"],
                "authors": info["authors"][:120],
                "published": str(info["published"] or ""),
            }
            if info["abstract"] and (OWNER_REPO_RE.match((info["title"] or "").strip()) or len((info["title"] or "").split()) <= 4):
                obj["abstract"] = info["abstract"][:180]
            cand_objs.append(obj)
        items.append({
            "key": key,
            "citing_id": rep_citing,
            "raw_text": rep_raw[:450],
            "candidates": cand_objs,
        })

    total_member_refs = sum(len(clusters[k]) for k in ordered_keys)
    print(f"Prepared {len(items)} deduplicated clusters covering {total_member_refs:,} ambiguous references for DeepSeek Flash.", flush=True)
    if not items:
        return 0

    enabled, configured_cap = DS.generation_settings()
    cap = configured_cap if max_cost_usd is None else DS.parse_usd(str(max_cost_usd), "max-cost-usd must be a finite nonnegative number")
    budget = DS.GenerationBudget(enabled or allow_paid_deepseek, cap)
    DS.GENERATION_BUDGET = budget
    system = RESOLVE_PROMPT.read_text()

    matched_updates = []
    rejected_updates = []
    cit_rows = []
    seen_cits: set[tuple[str, str, str]] = set()
    accepted = rejected = 0

    try:
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            user = "BEGIN_REFS\n" + json.dumps(batch, ensure_ascii=False) + "\nEND_REFS"
            reply = json.loads(DS.chat(system, user))
            for entry in reply.get("results") or []:
                key = entry.get("key")
                if key not in meta_by_key:
                    continue
                members, allowed_ids = meta_by_key[key]
                rid = entry.get("resolved_id")
                conf = float(entry.get("confidence") or 0.85)
                reason = entry.get("reason") or ""
                if rid and rid in allowed_ids and conf >= min_confidence:
                    applied = 0
                    clamped_conf = round(min(1.0, max(0.0, conf)), 3)
                    for citing_id, ref_index, relation, extractor in members:
                        if rid == citing_id:
                            continue
                        applied += 1
                        matched_updates.append({
                            "resolved_id": rid,
                            "match_method": "llm",
                            "confidence": clamped_conf,
                            "citing_id": citing_id,
                            "ref_index": ref_index,
                        })
                        ck = (citing_id, rid, relation)
                        if ck not in seen_cits:
                            seen_cits.add(ck)
                            cit_rows.append(
                                build_citation_row(
                                    citing_id=citing_id,
                                    cited_id=rid,
                                    relation=relation,
                                    extractor=f"{extractor}+llm",
                                    confidence=clamped_conf,
                                    resolver=resolver,
                                )
                            )
                    accepted += applied
                    if applied:
                        print(f"  + [{conf:.2f}] x{applied:<2d} -> {rid}  ({reason})")
                else:
                    for citing_id, ref_index, _, _ in members:
                        rejected += 1
                        rejected_updates.append({"match_method": "llm_none", "citing_id": citing_id, "ref_index": ref_index})
                    if verbose:
                        print(f"  - [skip] x{len(members):<2d} {key}  ({reason})")
    finally:
        if budget.calls:
            print(
                f"DeepSeek budget: ${budget.used} of ${budget.limit} "
                f"across {len(budget.calls)} calls",
                file=sys.stderr,
            )

    print(f"LLM resolution summary: {accepted} matched, {rejected} rejected.")
    if dry_run or (not matched_updates and not rejected_updates):
        return 0

    with store.conn().cursor() as cur:
        if matched_updates:
            cur.execute(
                """
                UPDATE open_index.record_references r
                SET resolved_id = x.resolved_id, match_method = x.match_method, confidence = x.confidence
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_id text, ref_index integer, resolved_id text, match_method text, confidence real
                )
                WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index
                """,
                [Jsonb(matched_updates)],
            )
        if rejected_updates:
            cur.execute(
                """
                UPDATE open_index.record_references r
                SET match_method = x.match_method
                FROM jsonb_to_recordset(%s::jsonb) AS x(
                  citing_id text, ref_index integer, match_method text
                )
                WHERE r.citing_id = x.citing_id AND r.ref_index = x.ref_index AND r.resolved_id IS NULL
                """,
                [Jsonb(rejected_updates)],
            )
        if cit_rows:
            citation_db.upsert_citations(cit_rows, mode="ignore", cursor=cur)
    print(f"Stored {len(matched_updates)} LLM-resolved references and {len(cit_rows)} citation edges.")
    return 0
