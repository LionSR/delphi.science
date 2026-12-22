#!/usr/bin/env python3
"""Offline tests for the Crossref authorship and reference pilot."""

from __future__ import annotations

import atexit
import subprocess
import sys
import unittest
from pathlib import Path

from psycopg.types.json import Jsonb

INDEXER = Path(__file__).resolve().parent.parent
ROOT = INDEXER.parent
sys.path.insert(0, str(INDEXER))
import delphi.hygiene.crossref as CA  # noqa: E402
from delphi.core import normalize_orcid  # noqa: E402
import delphi.db.store as store  # noqa: E402

_server: subprocess.Popen[str] | None = None

WORK = {
    "DOI": "10.1234/Crossref-Pilot",
    "title": ["Crossref pilot work"],
    "author": [
        {
            "given": "Ada", "family": "Lovelace", "sequence": "first",
            "ORCID": "https://orcid.org/0000-0002-1825-0097", "authenticated-orcid": True,
            "affiliation": [{"name": "Example University"}],
        },
        {"name": "Example Collaboration", "affiliation": []},
    ],
    "reference": [
        {"key": "ref1", "DOI": "10.48550/arXiv.1706.03762", "article-title": "Attention Is All You Need"},
        {"key": "ref2", "DOI": "10.1234/not-indexed", "unstructured": "An unindexed cited work"},
    ],
    "is-referenced-by-count": 42,
}


def database() -> None:
    global _server
    if _server is None:
        _server = subprocess.Popen(
            ["node", "--experimental-strip-types", "scripts/db.ts"], cwd=ROOT / "site",
            stdout=subprocess.PIPE, text=True,
        )
        atexit.register(_server.terminate)
        url = _server.stdout.readline().strip() if _server.stdout else ""
        if not url.startswith("postgresql://"):
            raise RuntimeError("site/scripts/db.ts did not start")
        store.use(url)


class CrossrefPilot(unittest.TestCase):
    def test_orcid_validation_and_work_parsing(self) -> None:
        self.assertEqual(normalize_orcid("0000-0002-1825-0097"), "https://orcid.org/0000-0002-1825-0097")
        self.assertEqual(normalize_orcid("0000-0002-1825-0098"), "")
        parsed = CA.parse_crossref_work(WORK, "doi/10.1234__crossref-pilot")
        self.assertEqual(parsed["doi"], "10.1234/crossref-pilot")
        self.assertEqual(parsed["is_referenced_by_count"], 42)
        self.assertEqual(len(parsed["authors"]), 2)
        self.assertEqual(parsed["authors"][0]["orcid"], "https://orcid.org/0000-0002-1825-0097")
        self.assertEqual(parsed["authors"][0]["affiliations"], ["Example University"])
        self.assertEqual(parsed["authors"][1]["kind"], "organization")
        self.assertEqual(parsed["references"][0]["target_id"], "doi/10.48550__arxiv.1706.03762")
        self.assertEqual(parsed["references"][1]["ref_index"], CA.CROSSREF_REF_BASE + 1)

    def test_local_authorship_orcid_and_citation_ingestion_is_idempotent(self) -> None:
        database()
        c = store.conn()
        citing_id = "doi/10.1234__crossref-pilot"
        target_id = "arxiv/1706.03762"
        for rid, source, title, authors, record in [
            (citing_id, "doi", "Crossref pilot work", "Ada Lovelace; Example Collaboration", WORK),
            (target_id, "arxiv", "Attention Is All You Need", "Ashish Vaswani", {"id": target_id, "title": "Attention Is All You Need"}),
        ]:
            c.execute(
                """INSERT INTO open_index.records (id, source, url, title, authors, record, content_hash)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
                [rid, source, f"https://example.org/{rid}", title, authors, Jsonb(record), rid],
            )
        counts = CA.sync_crossref(citing_id, WORK)
        self.assertEqual(counts, (2, 1, 2))
        counts = CA.sync_crossref(citing_id, WORK)
        self.assertEqual(counts, (2, 1, 2))

        ada = c.execute(
            """SELECT ra.byline, ra.raw_byline, ra.raw_orcid, ra.affiliations,
                      ra.raw_metadata->>'given' AS deposited_given, ra.evidence_source,
                      ai.scheme, ai.value, ai.verified
               FROM open_index.record_authors ra
               JOIN open_index.author_identifiers ai ON ai.author_id = ra.author_id
               WHERE ra.record_id = %s""",
            [citing_id],
        ).fetchone()
        self.assertEqual(ada, (
            "Ada Lovelace", "Ada Lovelace", "https://orcid.org/0000-0002-1825-0097",
            ["Example University"], "Ada", "crossref", "orcid", "https://orcid.org/0000-0002-1825-0097", True,
        ))
        self.assertEqual(c.execute("SELECT count(*) FROM open_index.record_authors WHERE record_id = %s", [citing_id]).fetchone()[0], 2)
        self.assertEqual(c.execute("SELECT count(*) FROM open_index.record_references WHERE citing_id = %s", [citing_id]).fetchone()[0], 2)
        edge = c.execute(
            "SELECT cited_id, extractor, evidence_url FROM open_index.citations WHERE citing_id = %s",
            [citing_id],
        ).fetchone()
        self.assertEqual(edge, (target_id, "crossref", "https://api.crossref.org/works/10.1234/crossref-pilot"))
        raw_reference = c.execute(
            "SELECT raw_text, resolved_id FROM open_index.record_references WHERE citing_id = %s AND ref_index = %s",
            [citing_id, CA.CROSSREF_REF_BASE + 1],
        ).fetchone()
        self.assertEqual(raw_reference, ("An unindexed cited work", None))

        # A later plain records.authors refresh must not wipe Crossref ORCID/affiliations.
        c.execute("UPDATE open_index.records SET authors = %s WHERE id = %s", ["Ada Lovelace; Example Collab", citing_id])
        preserved = c.execute(
            "SELECT raw_orcid, affiliations, evidence_source FROM open_index.record_authors WHERE record_id = %s AND raw_orcid <> ''",
            [citing_id],
        ).fetchone()
        self.assertEqual(preserved, ("https://orcid.org/0000-0002-1825-0097", ["Example University"], "crossref"))


if __name__ == "__main__":
    unittest.main()
