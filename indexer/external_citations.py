"""External scholarly citations (OpenAlex), community proposal verification, and bidirectional arXiv<->AI record promotion.

Separated from indexer/citations.py so core citation extraction and resolution stay compact and maintainable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
from collections import defaultdict
from datetime import date as dt_date
from typing import Any

from psycopg.types.json import Jsonb

import software_citations as SW
import sources as S
import store

AI_CITED_SOURCES = (
    "openai-math", "hexagon", "palomar", "app", "cogentic",
    "yang-mills-group", "anthropic-science", "lean", "github",
)
MONOREPO_ROOTS = frozenset({
    "openai/math", "google-deepmind/formal-conjectures",
    "google-research/google-research", "anthropics/formal-math",
})


# ---- OpenAlex human-indexable scholarly citations ----


def openalex_doi_for_record(rid: str, source: str, doi: str = "") -> str | None:
    """Derives the canonical DOI used to look up a human-indexable Delphi record in OpenAlex."""
    d = (doi or "").strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/").removeprefix("doi:")
    if d:
        return d.lower()
    if source == "doi" and "/" in rid:
        return rid.split("/", 1)[1].replace("__", "/").lower()
    if source == "arxiv" and "/" in rid:
        aid = re.sub(r"v\d+$", "", rid.split("/", 1)[1].strip())
        if re.match(r"^\d{4}\.\d{4,5}$", aid):
            return f"10.48550/arxiv.{aid}".lower()
    if source == "zenodo" and "/" in rid:
        zid = rid.split("/", 1)[1]
        if zid.isdigit():
            return f"10.5281/zenodo.{zid}"
    return None


def parse_openalex_work(work: dict[str, Any], synced_at: str | None = None) -> dict[str, Any] | None:
    """Extracts a compact external_citations summary from an OpenAlex work payload."""
    if not isinstance(work, dict):
        return None
    oa_url = str(work.get("id") or "").strip()
    short_id = oa_url.rsplit("/", 1)[-1] if oa_url else ""
    if not short_id.startswith("W"):
        return None
    return {
        "source": "openalex",
        "id": short_id,
        "count": int(work.get("cited_by_count") or 0),
        "url": f"https://openalex.org/works?filter=cites:{short_id}",
        "synced_at": synced_at or dt_date.today().isoformat(),
    }


def parse_openalex_citing_work(work: dict[str, Any]) -> dict[str, Any] | None:
    """Maps an OpenAlex citing work into a Delphi citation-edge payload."""
    import citations as C

    if not isinstance(work, dict):
        return None
    oa_url = str(work.get("id") or "").strip()
    short_id = oa_url.rsplit("/", 1)[-1] if oa_url else ""
    doi = str(work.get("doi") or "").strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/")
    ids = work.get("ids") or {}
    arxiv_id = ""
    if doi.lower().startswith("10.48550/arxiv."):
        arxiv_id = C.strip_ver(doi.lower().split("arxiv.", 1)[1])
    elif isinstance(ids, dict) and isinstance(ids.get("arxiv"), str):
        if m := C.ARXIV_RE.search(ids["arxiv"]):
            arxiv_id = C.strip_ver(m[1])
    if arxiv_id:
        citing_key, citing_source, citing_url = f"arxiv/{arxiv_id}", "arxiv", f"https://arxiv.org/abs/{arxiv_id}"
    elif doi:
        citing_key, citing_source, citing_url = f"doi/{doi.replace('/', '__')}", "doi", f"https://doi.org/{doi}"
    elif short_id:
        citing_key, citing_source, citing_url = f"openalex/{short_id}", "doi", oa_url
    else:
        return None
    authors = [
        S.clean(str((a.get("author") or {}).get("display_name") or ""))
        for a in (work.get("authorships") or [])[:8]
        if isinstance(a, dict)
    ]
    pub_date = str(work.get("publication_date") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub_date):
        yr = work.get("publication_year")
        pub_date = f"{yr}-01-01" if isinstance(yr, int) else ""
    return {
        "citing_key": citing_key,
        "citing_source": citing_source,
        "citing_title": S.clean(str(work.get("display_name") or work.get("title") or ""))[:300],
        "citing_authors": "; ".join(a for a in authors if a),
        "citing_url": citing_url,
        "cited_at": pub_date or None,
    }


def cmd_sync_openalex(args: argparse.Namespace) -> int:
    """Syncs OpenAlex scholarly citation counts (and optionally citing edges) for human-indexable records."""
    import citations as C

    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    resolver = C.load_resolver()
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, coalesce(record->>'doi', '')
        FROM open_index.records
        WHERE NOT gone AND source = ANY(%s)
        ORDER BY published DESC NULLS LAST, id
        """,
        [sources],
    ).fetchall()
    doi_to_rids: dict[str, list[str]] = defaultdict(list)
    for rid, src, doi in rows:
        if d := openalex_doi_for_record(rid, src, doi):
            doi_to_rids[d].append(rid)
    all_dois = list(doi_to_rids.keys())[: args.limit] if args.limit else list(doi_to_rids.keys())
    print(f"Querying OpenAlex for {len(all_dois):,} DOI-addressable records ({', '.join(sources)})...", flush=True)
    if not all_dois:
        return 0

    mailto = os.environ.get("OPENALEX_MAILTO", "admin@delphi.science")
    updated = edges_added = 0
    for i in range(0, len(all_dois), 50):
        chunk = all_dois[i : i + 50]
        qs = urllib.parse.urlencode({
            "filter": "doi:" + "|".join(f"https://doi.org/{d}" for d in chunk),
            "per-page": "50", "select": "id,doi,cited_by_count,ids", "mailto": mailto,
        })
        data = C.cached_json(f"https://api.openalex.org/works?{qs}", "openalex", timeout=20)
        if not isinstance(data, dict):
            continue
        updates: list[tuple[Any, str]] = []
        citing_payload: list[dict[str, Any]] = []
        for work in data.get("results") or []:
            summary = parse_openalex_work(work)
            w_doi = str(work.get("doi") or "").strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/").lower()
            if not summary or w_doi not in doi_to_rids:
                continue
            for rid in doi_to_rids[w_doi]:
                updates.append((Jsonb(summary), rid))
                if not (args.ingest_citing and summary["count"] > 0):
                    continue
                cqs = urllib.parse.urlencode({
                    "filter": f"cites:{summary['id']}",
                    "per-page": str(min(50, args.max_citing_per_work)),
                    "sort": "publication_date:desc",
                    "select": "id,doi,ids,display_name,publication_date,publication_year,authorships",
                    "mailto": mailto,
                })
                cdata = C.cached_json(f"https://api.openalex.org/works?{cqs}", "openalex-cites", timeout=20)
                for cw in (cdata or {}).get("results") or []:
                    parsed_c = parse_openalex_citing_work(cw)
                    if not parsed_c or parsed_c["citing_key"] == rid:
                        continue
                    cid = parsed_c["citing_key"] if parsed_c["citing_key"] in resolver.by_id else None
                    c_surnames = C.surnames(parsed_c["citing_authors"])
                    t_surnames = (resolver.by_id.get(rid) or {}).get("surnames") or set()
                    same_grp = resolver.same_group(cid, rid) if cid else bool(c_surnames and t_surnames and (c_surnames & t_surnames))
                    citing_payload.append({
                        **parsed_c, "citing_id": cid, "cited_id": rid, "relation": "cites",
                        "same_group": same_grp, "eligible": True, "evidence_url": summary["url"],
                        "extractor": "openalex", "confidence": 1.0, "context": "",
                    })
        updated += len(updates)
        edges_added += len(citing_payload)
        if not args.dry_run and updates:
            with c.cursor() as cur:
                cur.executemany("UPDATE open_index.records SET external_citations = %s WHERE id = %s", updates)
                if citing_payload:
                    cur.execute(
                        """
                        INSERT INTO open_index.citations
                          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
                           citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at)
                        SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
                               citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at
                        FROM jsonb_to_recordset(%s::jsonb) AS x(
                          citing_key text, citing_id text, citing_source text, cited_id text, relation text,
                          same_group boolean, eligible boolean, evidence_url text,
                          citing_title text, citing_authors text, citing_url text,
                          extractor text, confidence real, context text, cited_at date
                        )
                        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                        """,
                        [Jsonb(citing_payload)],
                    )
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}OpenAlex sync complete: {updated:,} records updated, {edges_added:,} citing edges synced.")
    return 0


# ---- Agent verification of community citation proposals ----


def verify_proposal_evidence(
    proposal: dict[str, Any],
    citing_rec: dict[str, Any],
    cited_rec: dict[str, Any],
    *,
    evidence_text: str | None = None,
    github_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically verifies whether upstream evidence backs a proposed (citing -> cited) edge."""
    today = dt_date.today().isoformat()
    cited_id = cited_rec["id"]
    cited_url = (cited_rec.get("url") or "").strip().lower()
    cited_repo = SW._gh_repo(cited_rec.get("repo") or cited_rec.get("url"))
    cited_doi = (cited_rec.get("doi") or "").strip().lower()
    cited_suffix = cited_id.split("/", 1)[1].lower() if "/" in cited_id else cited_id.lower()

    if isinstance(github_meta, dict) and cited_repo:
        parent_obj = github_meta.get("parent") or github_meta.get("template_repository")
        parent_full = ((parent_obj or {}).get("full_name") or "").lower() if isinstance(parent_obj, dict) else ""
        if parent_full == cited_repo:
            diverged = SW.is_diverged_fork(github_meta)
            return {
                "verified": True, "deterministic": True, "method": "github_fork",
                "eligible": diverged,
                "evidence_snippet": f"GitHub parent repository matches {parent_full} (diverged={diverged}).",
                "checked_at": today,
            }

    if evidence_text:
        low = evidence_text.lower()
        needles = (
            ("doi", cited_doi),
            ("github_repo", f"github.com/{cited_repo}" if cited_repo else ""),
            ("url", cited_url),
            ("record_id", cited_id.lower()),
            ("arxiv_or_id", cited_suffix if cited_rec.get("source") in ("arxiv", "hexagon", "palomar", "app") and len(cited_suffix) >= 8 else ""),
        )
        for kind, needle in needles:
            if needle and needle in low:
                pos = low.find(needle)
                snippet = re.sub(r"\s+", " ", evidence_text[max(0, pos - 60) : pos + len(needle) + 120]).strip()[:280]
                return {
                    "verified": True, "deterministic": True, "method": f"evidence_{kind}",
                    "eligible": True, "evidence_snippet": snippet, "checked_at": today,
                }
        if cited_repo:
            for dep in (*SW.parse_lakefile_toml(evidence_text), *SW.parse_lakefile_lean(evidence_text), *SW.parse_lake_manifest(evidence_text)):
                if SW._gh_repo(dep["url"]) == cited_repo:
                    return {
                        "verified": True, "deterministic": True, "method": "lean_deps",
                        "eligible": True, "evidence_snippet": f"Direct Lean dependency {dep['name']} -> {dep['url']}", "checked_at": today,
                    }
    return {
        "verified": False, "deterministic": False, "method": "needs_human_review",
        "eligible": True,
        "evidence_snippet": "No deterministic upstream identifier match found automatically; awaiting reviewer confirmation.",
        "checked_at": today,
    }


def cmd_verify_proposals(args: argparse.Namespace) -> int:
    """Runs automated upstream evidence checks on pending open_index.citation_proposals."""
    import citations as C

    C.GH_TOKEN = C.github_token()
    resolver = C.load_resolver()
    c = store.conn()
    rows = c.execute(
        "SELECT id, citing_id, cited_id, relation, evidence_url, note FROM open_index.citation_proposals WHERE status = 'pending' ORDER BY created_at ASC LIMIT %s",
        [args.limit],
    ).fetchall()
    print(f"Checking {len(rows)} pending citation proposals...", flush=True)
    promoted = held = 0
    for pid, citing_id, cited_id, relation, ev_url, note in rows:
        citing_info, cited_info = resolver.by_id.get(citing_id), resolver.by_id.get(cited_id)
        if not citing_info or not cited_info:
            continue
        ev_text: str | None = None
        if ev_url:
            fetch_u = ev_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
            ev_text = C.cached_text(fetch_u, "proposal-evidence", timeout=15)
        gh_meta = None
        if citing_gh := citing_info.get("gh_repo"):
            gh_meta = C.cached_json(f"https://api.github.com/repos/{citing_gh}", "github-meta")
            if not ev_text and isinstance(gh_meta, dict):
                branch = gh_meta.get("default_branch") or "main"
                for probe in ("CITATION.cff", "lakefile.toml", "lakefile.lean", "lake-manifest.json", "pyproject.toml", "reproduction.yaml", "mission.yaml"):
                    if txt := C.cached_text(f"https://raw.githubusercontent.com/{citing_gh}/{branch}/{probe}", "github-files"):
                        ev_text = (ev_text or "") + "\n" + txt
        cited_rec = {
            **cited_info,
            "repo": f"https://github.com/{cited_info['gh_repo']}" if cited_info.get("gh_repo") else "",
            "doi": next((d for d, r in resolver.by_doi.items() if r == cited_id), ""),
        }
        verdict = verify_proposal_evidence(
            {"id": pid, "citing_id": citing_id, "cited_id": cited_id, "relation": relation, "evidence_url": ev_url, "note": note},
            citing_info, cited_rec, evidence_text=ev_text, github_meta=gh_meta,
        )
        if verdict["verified"] and verdict["deterministic"]:
            promoted += 1
            print(f"  + proposal #{pid}: {citing_id} -[{relation}]-> {cited_id} ({verdict['method']})")
            if not args.dry_run:
                pub = citing_info.get("published")
                with c.cursor() as cur:
                    cur.execute(
                        "UPDATE open_index.citation_proposals SET status = 'verified', verification = %s, reviewed_by = 'delphi-agent', reviewed_at = now() WHERE id = %s",
                        [Jsonb(verdict), pid],
                    )
                    cur.execute(
                        """
                        INSERT INTO open_index.citations
                          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'proposal+agent', 1.0, %s, %s)
                        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                        """,
                        [
                            citing_id, citing_id, citing_info["source"], cited_id, relation,
                            resolver.same_group(citing_id, cited_id), bool(verdict.get("eligible", True)),
                            ev_url or "", (note or verdict.get("evidence_snippet") or "")[:280],
                            pub.isoformat() if hasattr(pub, "isoformat") else (pub or None),
                        ],
                    )
        else:
            held += 1
            print(f"  ? proposal #{pid}: {citing_id} -> {cited_id} held for human review")
            if not args.dry_run:
                c.execute("UPDATE open_index.citation_proposals SET verification = %s WHERE id = %s", [Jsonb(verdict), pid])
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {promoted} auto-verified, {held} awaiting human review.")
    return 0


# ---- Bidirectional arXiv <-> AI record promotion ----


def citing_arxiv_id_from_key(citing_key: str) -> str | None:
    """Extracts a clean versionless arXiv identifier from a citing_key like `arxiv/2612.12345v2`."""
    if not citing_key or not citing_key.startswith("arxiv/"):
        return None
    aid = re.sub(r"v\d+$", "", citing_key[6:].strip())
    return aid if re.match(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})$", aid) else None


def promotable_ai_target(target_id: str) -> tuple[str, str] | None:
    """Returns (source, key) when an unresolved target_id is a fetchable AI/formal/software work worth auto-indexing."""
    if not target_id or "/" not in target_id:
        return None
    src, key = target_id.split("/", 1)
    if src not in ("hexagon", "palomar", "openai-math", "cogentic", "yang-mills-group", "anthropic-science", "zenodo", "github"):
        return None
    if src == "github":
        repo = key.replace("__", "/", 1).lower()
        if repo in SW.LEAN_STDLIB_REPOS or repo in MONOREPO_ROOTS:
            return None
    return (src, key) if src in S.BY_NAME else None


def _upsert_promoted_entry(cur: Any, entry: dict[str, Any], item: dict[str, Any]) -> None:
    """Persists a promoted entry to open_index.entries and open_index.records in a single consistent shape."""
    if not store.get(item["id"]):
        try:
            store.save(store.Ref(item["id"]), entry)
        except store.Conflict:
            pass
    rec_json = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
    content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
    pub = item.get("published") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(item.get("published") or "")) else None
    cur.execute(
        """
        INSERT INTO open_index.records
          (id, source, url, title, authors, abstract, tags, subject, division, domain, published,
           category, origin, family, agent_ready, formalized, verified, withdrawn, gone, record, content_hash)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO NOTHING
        """,
        [
            item["id"], item["source"], item["url"], item["title"],
            "; ".join(item.get("authors") or []), item.get("summary") or "",
            " ".join(item.get("tags") or []), item.get("subject") or "", item.get("division") or "",
            item.get("domain") or "", pub, item.get("category") or "research", item.get("origin") or "",
            item.get("family") or "", bool(item.get("agent_ready")), bool(item.get("formalized")),
            bool(item.get("verified")), bool(item.get("withdrawn")), bool(item.get("gone")),
            Jsonb(item), content_hash,
        ],
    )


def cmd_index_citing_arxiv(args: argparse.Namespace) -> int:
    """Promotes unindexed human arXiv papers that cite AI/formal/code works into open_index.entries + open_index.records."""
    import index as I

    target_sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    c = store.conn()
    has_eligible = bool(c.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'open_index' AND table_name = 'citations' AND column_name = 'eligible'"
    ).fetchone())
    elig_sql = "AND c.eligible" if has_eligible else ""
    rows = c.execute(
        f"""
        SELECT DISTINCT c.citing_key
        FROM open_index.citations c
        JOIN open_index.records r ON r.id = c.cited_id
        WHERE c.citing_source = 'arxiv'
          AND c.citing_id IS NULL
          {elig_sql}
          AND (r.source = ANY(%s) OR r.origin = 'ai-generated')
        ORDER BY c.citing_key DESC
        LIMIT %s
        """,
        [target_sources, args.limit],
    ).fetchall()
    keys = [r[0] for r in rows if citing_arxiv_id_from_key(r[0])]
    print(f"Found {len(keys)} unindexed arXiv papers citing AI/formal/code works.", flush=True)
    if not keys:
        return 0

    arxiv, day = S.ArXiv(), S.today()
    added = backfilled = failed = 0
    existing = {r[0] for r in c.execute("SELECT id FROM open_index.records WHERE id = ANY(%s)", [keys]).fetchall()}
    to_fetch_keys: list[str] = []
    for key in keys:
        if key in existing:
            if not args.dry_run:
                c.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [key, key])
            backfilled += 1
        else:
            to_fetch_keys.append(key)

    aids = [aid for k in to_fetch_keys if (aid := citing_arxiv_id_from_key(k))]
    fetched: dict[str, dict[str, Any]] = {}
    if aids:
        try:
            fetched = arxiv.fetch_many(aids)
        except S.SourceError as err:
            print(f"  batch arXiv fetch failed ({err}); falling back per-id", file=sys.stderr)
            for aid in aids:
                try:
                    fetched[aid] = arxiv.fetch(aid)
                except (S.NotFound, S.SourceError):
                    continue

    for key in to_fetch_keys:
        aid = citing_arxiv_id_from_key(key)
        raw = fetched.get(aid or "")
        if not raw:
            print(f"  skip {key}: not returned by arXiv API", file=sys.stderr)
            failed += 1
            continue
        entry = {**raw, "added": day, "added_by": "harvest:citing-ai", "refreshed": day}
        item = I.to_item(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} — {item['title'][:75]}")
            added += 1
            continue
        with c.cursor() as cur:
            _upsert_promoted_entry(cur, entry, item)
            cur.execute("UPDATE open_index.citations SET citing_id = %s WHERE citing_key = %s AND citing_id IS NULL", [item["id"], key])
        added += 1
        print(f"  + indexed {item['id']} ({item.get('subject') or item.get('domain') or 'arxiv'}) — {item['title'][:70]}", flush=True)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} newly indexed, {backfilled} backfilled, {failed} failed.")
    return 0


def cmd_index_cited_ai(args: argparse.Namespace) -> int:
    """Auto-indexes unindexed AI/formal/software targets cited by records (including normal papers), then resolves those edges."""
    import citations as C
    import index as I

    c = store.conn()
    rows = c.execute(
        """
        SELECT target_id, count(DISTINCT citing_id)::int AS n_citing
        FROM open_index.record_references
        WHERE resolved_id IS NULL AND target_id IS NOT NULL
        GROUP BY target_id
        HAVING count(DISTINCT citing_id) >= %s
        ORDER BY n_citing DESC, target_id
        LIMIT %s
        """,
        [args.min_citations, args.limit],
    ).fetchall()
    candidates = [(tid, n, pair) for tid, n in rows if (pair := promotable_ai_target(tid))]
    print(f"Found {len(candidates)} unindexed AI/formal/software targets cited >= {args.min_citations} time(s).", flush=True)
    if not candidates:
        return 0
    day = S.today()
    added = failed = 0
    for tid, n_citing, (src, key) in candidates:
        if c.execute("SELECT 1 FROM open_index.records WHERE id = %s", [tid]).fetchone():
            continue
        try:
            entry = {**S.BY_NAME[src].fetch(key), "added": day, "added_by": "harvest:cited-ai", "refreshed": day}
        except (S.NotFound, S.SourceError) as err:
            print(f"  skip {tid}: {err}", file=sys.stderr)
            failed += 1
            continue
        item = I.to_item(entry)
        if not item:
            continue
        if args.dry_run:
            print(f"  [dry-run] would index {item['id']} (cited by {n_citing}) — {item['title'][:70]}")
            added += 1
            continue
        with c.cursor() as cur:
            _upsert_promoted_entry(cur, entry, item)
        added += 1
        print(f"  + indexed {item['id']} (cited by {n_citing}) — {item['title'][:70]}", flush=True)
    if added and not args.dry_run:
        C.cmd_resolve(argparse.Namespace(dry_run=False))
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Done: {added} cited AI/formal targets indexed, {failed} failed.")
    return 0
