#!/usr/bin/env python3
"""Pilot Crossref authorship/ORCID and reference ingestion into Delphi's local graph.

    python3 indexer/crossref_authors.py 10.1038/nature14539 --dry-run
    python3 indexer/crossref_authors.py 10.1038/nature14539 --record-id doi/10.1038__nature14539
"""

from __future__ import annotations

import argparse
import json
import sys

from delphi.hygiene.crossref import (
    CROSSREF_REF_BASE,
    _author_id,
    crossref_url,
    fetch_crossref,
    normalize_doi,
    normalize_orcid,
    parse_crossref_author,
    parse_crossref_reference,
    parse_crossref_work,
    sync_crossref,
)

__all__ = [
    "CROSSREF_REF_BASE",
    "_author_id",
    "crossref_url",
    "fetch_crossref",
    "main",
    "normalize_doi",
    "normalize_orcid",
    "parse_crossref_author",
    "parse_crossref_reference",
    "parse_crossref_work",
    "sync_crossref",
]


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
