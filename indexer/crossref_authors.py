#!/usr/bin/env python3
"""Pilot Crossref authorship/ORCID and reference ingestion into Delphi's local graph.

    python3 indexer/crossref_authors.py 10.1038/nature14539 --dry-run
    python3 indexer/crossref_authors.py 10.1038/nature14539 --record-id doi/10.1038__nature14539
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from typing import Any

from psycopg.types.json import Jsonb

import citation_common as CC
import sources as S
import store

CROSSREF_REF_BASE = 1_000_000
normalize_doi = CC.normalize_doi
normalize_orcid = CC.normalize_orcid


def crossref_url(doi: str) -> str:
    return f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='/')}"


def parse_crossref_author(author: dict[str, Any], position: int) -> dict[str, Any] | None:
    given = S.clean(str(author.get("given") or ""))
    family = S.clean(str(author.get("family") or ""))
    literal = S.clean(str(author.get("name") or author.get("literal") or ""))
    name = literal or f"{given} {family}".strip()
    if not name:
        return None
    affiliations = [S.clean(str(a.get("name") or "")) for a in author.get("affiliation") or [] if isinstance(a, dict)]
    return {
        "position": position,
        "name": name,
        "raw_byline": name,
        "kind": "organization" if literal and not (given or family) else "person",
        "orcid": normalize_orcid(str(author.get("ORCID") or author.get("orcid") or "")),
        "verified": bool(author.get("authenticated-orcid")),
        "affiliations": [a for a in affiliations if a],
        "raw_metadata": author,
    }


def parse_crossref_reference(ref: dict[str, Any], index: int, record_id: str, evidence_url: str) -> dict[str, Any]:
    doi = normalize_doi(str(ref.get("DOI") or ref.get("doi") or ""))
    title = S.clean(str(ref.get("article-title") or ref.get("series-title") or ref.get("volume-title") or ""))
    raw = S.clean(str(ref.get("unstructured") or title or doi or ref.get("key") or "Crossref reference"))
    parsed = {k: ref.get(k) for k in ("key", "author", "year", "journal-title", "volume", "first-page") if ref.get(k)}
    if title:
        parsed["title"] = title
    if doi:
        parsed["doi"] = doi
    return {
        "citing_id": record_id,
        "ref_index": CROSSREF_REF_BASE + index,
        "raw_text": raw[:1200],
        "parsed": parsed,
        "target_id": f"doi/{doi.replace('/', '__')}" if doi else None,
        "target_url": f"https://doi.org/{doi}" if doi else None,
        "relation": "cites",
        "extractor": "crossref",
        "evidence_url": evidence_url,
    }


def parse_crossref_work(work: dict[str, Any], record_id: str = "") -> dict[str, Any]:
    doi = normalize_doi(str(work.get("DOI") or ""))
    evidence_url = crossref_url(doi) if doi else ""
    raw_title = work.get("title")
    title = raw_title[0] if isinstance(raw_title, list) and raw_title else raw_title if isinstance(raw_title, str) else ""
    authors = [parsed for i, a in enumerate(work.get("author") or [])
               if isinstance(a, dict) and (parsed := parse_crossref_author(a, i + 1))]
    references = [parse_crossref_reference(ref, i, record_id, evidence_url)
                  for i, ref in enumerate(work.get("reference") or []) if isinstance(ref, dict)]
    return {
        "doi": doi,
        "title": S.clean(str(title)),
        "authors": authors,
        "references": references,
        "is_referenced_by_count": int(work.get("is-referenced-by-count") or 0),
        "evidence_url": evidence_url,
    }


def fetch_crossref(doi: str) -> dict[str, Any]:
    normalized = normalize_doi(doi)
    if not normalized:
        raise ValueError(f"invalid DOI {doi!r}")
    url = crossref_url(normalized)
    mailto = os.environ.get("CROSSREF_MAILTO", "admin@delphi.science")
    data = CC.cached_json(f"{url}?{urllib.parse.urlencode({'mailto': mailto})}", "crossref", timeout=25)
    message = (data or {}).get("message")
    if not isinstance(message, dict):
        raise RuntimeError(f"Crossref returned no work for {normalized}")
    return message


def _author_id(cur: Any, author: dict[str, Any]) -> int | None:
    orcid = author["orcid"]
    if orcid:
        row = cur.execute("SELECT author_id FROM open_index.author_identifiers WHERE scheme = 'orcid' AND value = %s", [orcid]).fetchone()
        if row:
            return row[0]
    key, sql_kind = cur.execute(
        "SELECT open_index.author_key(%s), open_index.author_kind(%s)",
        [author["name"], author["name"]],
    ).fetchone()
    if not key or (author["kind"] != "organization" and sql_kind == "unknown"):
        return None
    kind = "organization" if author["kind"] == "organization" else sql_kind
    row = cur.execute("SELECT id FROM open_index.authors WHERE key = %s", [key]).fetchone()
    if row:
        author_id = row[0]
    else:
        author_id = cur.execute(
            "INSERT INTO open_index.authors (key, name, kind) VALUES (%s, %s, %s) RETURNING id",
            [key, author["name"], kind],
        ).fetchone()[0]
    if orcid:
        cur.execute(
            """INSERT INTO open_index.author_identifiers (author_id, scheme, value, source, verified, synced_at)
               VALUES (%s, 'orcid', %s, 'crossref', %s, now())
               ON CONFLICT (scheme, value) DO UPDATE SET
                 source = excluded.source, verified = excluded.verified OR open_index.author_identifiers.verified,
                 synced_at = excluded.synced_at""",
            [author_id, orcid, author["verified"]],
        )
    return author_id


def sync_crossref(record_id: str, work: dict[str, Any]) -> tuple[int, int, int]:
    parsed = parse_crossref_work(work, record_id)
    c = store.conn()
    with c.transaction():
        with c.cursor() as cur:
            if not cur.execute("SELECT 1 FROM open_index.records WHERE id = %s FOR UPDATE", [record_id]).fetchone():
                raise ValueError(f"no local record {record_id}")
            cur.execute("DELETE FROM open_index.record_authors WHERE record_id = %s", [record_id])
            seen: set[int] = set()
            orcids = 0
            for author in parsed["authors"]:
                author_id = _author_id(cur, author)
                if author_id is None or author_id in seen:
                    continue
                seen.add(author_id)
                if author["orcid"]:
                    orcids += 1
                cur.execute(
                    """INSERT INTO open_index.record_authors
                         (record_id, author_id, position, byline, raw_byline, raw_orcid, affiliations,
                          raw_metadata, evidence_source, evidence_url, synced_at)
                       VALUES (%s, %s, %s, open_index.normalize_author_name(%s), %s, %s, %s, %s,
                               'crossref', %s, now())""",
                    [record_id, author_id, author["position"], author["name"], author["raw_byline"], author["orcid"],
                     Jsonb(author["affiliations"]), Jsonb(author["raw_metadata"]), parsed["evidence_url"]],
                )
    reference_count = 0
    if parsed["references"]:
        import citations as C
        reference_count = C.upsert_batch(parsed["references"], C.load_resolver(), False)[0]
    return len(seen), orcids, reference_count


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("doi")
    ap.add_argument("--record-id", help="existing local record to enrich; required unless --dry-run")
    ap.add_argument("--dry-run", action="store_true", help="fetch and print Crossref metadata without database writes")
    ap.add_argument("--json", action="store_true", help="include parsed authorship and references in the preview")
    args = ap.parse_args(argv)
    work = fetch_crossref(args.doi)
    record_id = args.record_id or f"doi/{normalize_doi(args.doi).replace('/', '__')}"
    parsed = parse_crossref_work(work, record_id)
    print(f"{parsed['title']} ({parsed['doi']})")
    print(f"Crossref: {len(parsed['authors'])} authors, {sum(bool(a['orcid']) for a in parsed['authors'])} with ORCID, "
          f"{len(parsed['references'])} deposited references, {parsed['is_referenced_by_count']} Crossref citations.")
    for author in parsed["authors"]:
        print(f"  {author['position']:2d}. {author['name']} ({author['kind']})"
              + (f" — {author['orcid']}" if author["orcid"] else ""))
    if args.json:
        print(json.dumps(parsed, indent=2, ensure_ascii=False))
    if args.dry_run:
        return 0
    authors, orcids, references = sync_crossref(record_id, work)
    print(f"Stored locally for {record_id}: {authors} authorships, {orcids} ORCID assertions, {references} references.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError) as err:
        raise SystemExit(str(err))
