#!/usr/bin/env python3
"""Unit tests for indexer/lean_links.py (Lean formalization links listed as formal reproductions)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lean_links as L  # noqa: E402


FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
  <opensearch:totalResults>2</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2612.13971v2</id>
    <published>2026-12-15T10:00:00Z</published>
    <title>Kravitz bounds</title>
    <summary>We prove a bound.</summary>
    <arxiv:comment>Lean formalization: https://github.com/muchenju-math/kravitz-lean</arxiv:comment>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2609.32140v1</id>
    <published>2026-09-20T10:00:00Z</published>
    <title>Another paper</title>
    <summary>Abstract.</summary>
    <arxiv:comment>13 pages. Lean 4/Mathlib formalisation included as ancillary files (anc/lean)</arxiv:comment>
  </entry>
</feed>"""


class ExtractArtifactsTest(unittest.TestCase):
    def test_github_repo_from_comment(self) -> None:
        arts = L.extract_artifacts("14 pages. Lean formalization available at https://github.com/Zelaron/bezout-counterexample-lean.")
        self.assertEqual(len(arts), 1)
        self.assertEqual(arts[0]["platform"], "github")
        self.assertEqual(arts[0]["repo"], "Zelaron/bezout-counterexample-lean")
        self.assertEqual(arts[0]["url"], "https://github.com/Zelaron/bezout-counterexample-lean")
        self.assertTrue(arts[0]["strong"])

    def test_tree_subpath_kept_and_infra_skipped(self) -> None:
        text = "Lean 4 code at https://github.com/foo/bar/tree/main/Proofs; uses https://github.com/leanprover-community/mathlib4"
        arts = L.extract_artifacts(text)
        self.assertEqual([a["url"] for a in arts], ["https://github.com/foo/bar/tree/main/Proofs"])

    def test_no_lean_mention_means_no_artifact(self) -> None:
        self.assertEqual(L.extract_artifacts("Code at https://github.com/foo/bar"), [])

    def test_weak_lean_mention_is_flagged(self) -> None:
        arts = L.extract_artifacts("A lean implementation is at https://github.com/foo/bar")
        self.assertEqual(len(arts), 1)
        self.assertFalse(arts[0]["strong"])

    def test_ancillary_files(self) -> None:
        arts = L.extract_artifacts("Lean 4/Mathlib formalisation included as ancillary files (anc/lean)", "2609.32140v1")
        self.assertEqual(arts, [{
            "platform": "arxiv-anc", "repo": "", "url": "https://arxiv.org/src/2609.32140/anc",
            "key": "arxiv-anc:2609.32140", "strong": True,
        }])


class FeedAndEvidenceTest(unittest.TestCase):
    def test_parse_feed(self) -> None:
        total, rows = L.parse_arxiv_feed(FEED)
        self.assertEqual(total, 2)
        self.assertEqual([r["id"] for r in rows], ["2612.13971", "2609.32140"])
        self.assertIn("kravitz-lean", rows[0]["comment"])

    def test_comment_evidence_confirms_weak_links_by_language(self) -> None:
        entries = [
            {"id": "2601.00001", "comment": "A lean implementation: https://github.com/a/notlean", "summary": ""},
            {"id": "2601.00002", "comment": "A lean proof sketch: https://github.com/b/islean", "summary": ""},
            {"id": "2601.00003", "comment": "Lean 4 formalization: https://github.com/c/unknown", "summary": ""},
        ]
        langs = {"a/notlean": False, "b/islean": True, "c/unknown": None}
        ev = L.comment_evidence(entries, lean_check=lambda repo: langs[repo], workers=1)
        self.assertEqual(sorted(e["target_id"] for e in ev), ["arxiv/2601.00002", "arxiv/2601.00003"])

    def test_companion_relation_filter(self) -> None:
        tid = "arxiv/2612.00001"
        self.assertTrue(L.companion_formalizes_target(None, tid))
        self.assertTrue(L.companion_formalizes_target([{"record": tid, "relationship": "formalizes"}], tid))
        self.assertFalse(L.companion_formalizes_target([{"record": tid, "relationship": "adapts"}], tid))


class BuildReportsTest(unittest.TestCase):
    def test_palomar_checked_wins_over_comment_for_same_repo(self) -> None:
        evidence = [
            {"target_id": "arxiv/2612.1", "platform": "github", "repo": "x/proof", "url": "https://github.com/x/proof",
             "key": "github:x/proof", "evidence": "arxiv-comment", "evidence_text": "Lean formalization: ..."},
            {"target_id": "arxiv/2612.1", "platform": "palomar", "repo": "x/proof",
             "url": "https://palomar-registry.org/entry?id=PALOMAR-2026-12-01-000001", "key": "github:x/proof",
             "source_record_id": "palomar/PALOMAR-2026-12-01-000001", "title": "Main theorem", "checked": True,
             "evidence": "palomar", "commit": "abc123"},
        ]
        reports = L.build_reports(evidence, set())
        self.assertEqual(len(reports), 1)
        rep = reports[0]
        self.assertEqual(rep["outcome"], "reproduced")
        self.assertTrue(rep["verified"])
        self.assertEqual(rep["source_record_id"], "palomar/PALOMAR-2026-12-01-000001")
        self.assertEqual(rep["metrics"]["status"], "checked")
        self.assertEqual(rep["metrics"]["evidence"], ["palomar", "arxiv-comment"])
        self.assertEqual(rep["metrics"]["evidence_text"], "Lean formalization: ...")
        self.assertEqual(rep["metrics"]["kind"], "formal")
        self.assertEqual(rep["metrics"]["sync"], L.SYNC_TAG)

    def test_author_linked_repo_is_partial_and_unverified(self) -> None:
        evidence = [{"target_id": "arxiv/2612.2", "platform": "github", "repo": "y/lean-proof",
                     "url": "https://github.com/y/lean-proof", "key": "github:y/lean-proof", "evidence": "arxiv-comment"}]
        rep = L.build_reports(evidence, {"github/y__lean-proof"})[0]
        self.assertEqual(rep["outcome"], "partial")
        self.assertFalse(rep["verified"])
        self.assertEqual(rep["source_record_id"], "github/y__lean-proof")
        self.assertEqual(rep["metrics"]["status"], "linked")
        self.assertEqual(rep["metrics"]["platform_label"], "y/lean-proof")
        self.assertIn("not independently checked", rep["coverage"])

    def test_non_arxiv_paper_sources_included_in_lean_links(self) -> None:
        self.assertIn("openai-math", L.PAPER_SOURCES)
        self.assertIn("hexagon", L.PAPER_SOURCES)
        evidence = [
            {"target_id": "openai-math/A-two-dimensional-area-law-from-a-global-spectral-gap",
             "platform": "github", "repo": "LionSR/TNLean",
             "url": "https://github.com/LionSR/TNLean", "key": "github:lionsr/tnlean",
             "source_record_id": "github/LionSR__TNLean", "evidence": "companion-record"},
        ]
        rep = L.build_reports(evidence, {"github/LionSR__TNLean"})[0]
        self.assertEqual(rep["target_id"], "openai-math/A-two-dimensional-area-law-from-a-global-spectral-gap")
        self.assertEqual(rep["source_record_id"], "github/LionSR__TNLean")

    def test_upsert_reproductions_only_overwrite_sync_guard(self) -> None:
        import citation_common as CC

        calls: list[tuple[str, list]] = []

        class _FakeCur:
            rowcount = 1

            def execute(self, sql: str, params: list) -> None:
                calls.append((sql, list(params)))

        rep = L.build_reports([{
            "target_id": "arxiv/2612.2", "platform": "github", "repo": "y/lean-proof",
            "url": "https://github.com/y/lean-proof", "key": "github:y/lean-proof", "evidence": "arxiv-comment",
        }], set())[0]
        written = CC.upsert_reproductions([rep], cursor=_FakeCur(), only_overwrite_sync=L.SYNC_TAG)
        self.assertEqual(written, 1)
        self.assertEqual(len(calls), 1)
        self.assertIn("WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)", calls[0][0])
        self.assertEqual(calls[0][1][-1], L.SYNC_TAG)


if __name__ == "__main__":
    unittest.main()
