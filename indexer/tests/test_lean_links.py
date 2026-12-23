#!/usr/bin/env python3
"""Unit tests for indexer/lean_links.py (Lean formalization links listed as formal reproductions)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import delphi.formal.artifacts as artifacts
import delphi.formal.corpora as corpora
import delphi.formal.evidence as evidence
import delphi.formal.links as links
import delphi.sources.arxiv_search as arxiv_search
import delphi.core as CC
import delphi.sources.base as SB
import delphi.db.citations as citation_db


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
        arts = artifacts.extract_artifacts("14 pages. Lean formalization available at https://github.com/Zelaron/bezout-counterexample-lean.")
        self.assertEqual(len(arts), 1)
        self.assertEqual(arts[0]["platform"], "github")
        self.assertEqual(arts[0]["repo"], "Zelaron/bezout-counterexample-lean")
        self.assertEqual(arts[0]["url"], "https://github.com/Zelaron/bezout-counterexample-lean")
        self.assertTrue(arts[0]["strong"])

    def test_tree_subpath_kept_and_infra_skipped(self) -> None:
        text = "Lean 4 code at https://github.com/foo/bar/tree/main/Proofs; uses https://github.com/leanprover-community/mathlib4"
        arts = artifacts.extract_artifacts(text)
        self.assertEqual([a["url"] for a in arts], ["https://github.com/foo/bar/tree/main/Proofs"])

    def test_proof_commit_in_statement_catalog_is_kept(self) -> None:
        root = "The Lean 4 formalization is at https://github.com/google-deepmind/formal-conjectures"
        self.assertEqual(artifacts.extract_artifacts(root), [])
        text = (
            "The Lean proof can be accessed at "
            "https://github.com/google-deepmind/formal-conjectures/pull/3675/commits/a13226b49fd3b897f4c409194f3bcbeb96a08515"
        )
        arts = artifacts.extract_artifacts(text)
        self.assertEqual(len(arts), 1)
        self.assertEqual(
            arts[0]["url"],
            "https://github.com/google-deepmind/formal-conjectures/pull/3675/commits/a13226b49fd3b897f4c409194f3bcbeb96a08515",
        )

    def test_no_lean_mention_means_no_artifact(self) -> None:
        self.assertEqual(artifacts.extract_artifacts("Code at https://github.com/foo/bar"), [])

    def test_weak_lean_mention_is_flagged(self) -> None:
        arts = artifacts.extract_artifacts("A lean implementation is at https://github.com/foo/bar")
        self.assertEqual(len(arts), 1)
        self.assertFalse(arts[0]["strong"])

    def test_ancillary_files(self) -> None:
        arts = artifacts.extract_artifacts("Lean 4/Mathlib formalisation included as ancillary files (anc/lean)", "2609.32140v1")
        self.assertEqual(arts, [{
            "platform": "arxiv-anc", "repo": "", "url": "https://arxiv.org/src/2609.32140/anc",
            "key": "arxiv-anc:2609.32140", "strong": True, "declared": False,
        }])

    def test_lean_certificates_and_encodings_in_ancillary_files(self) -> None:
        for text in (
            "Computational certificates and Lean certificate sources included as ancillary files",
            "Ancillary files include tiered JSONL benchmarks and Lean encodings",
            "Rust and Lean ancillary files",
            "Exact enumeration code, outputs and Lean companion in ancillary files",
            "Finite-check code and a Lean illustration included as ancillary files",
            "Ancillary files include reproducibility code and Lean/Coq formal checks",
            "Finite frame core code, tables, manifests, and Lean checks are ancillary material",
        ):
            with self.subTest(text=text):
                arts = artifacts.extract_artifacts(text, "2610.24022")
                self.assertEqual([a["key"] for a in arts], ["arxiv-anc:2610.24022"])
                self.assertTrue(arts[0]["strong"])


class FeedAndEvidenceTest(unittest.TestCase):
    def test_arxiv_query_covers_mathlib_titles_and_formalization_comments(self) -> None:
        import datetime as dt

        query = links.lean_query(dt.date(2026, 1, 1), dt.date(2026, 12, 31))
        for field in ("co:formalization", "co:formalisation", "co:formalized", "co:formalised", "ti:mathlib"):
            self.assertIn(field, query)

    @mock.patch("delphi.sources.arxiv_search.time.sleep")
    def test_search_does_not_sleep_after_the_final_page(self, sleep: mock.Mock) -> None:
        with mock.patch.object(SB, "get", return_value=FEED.encode()):
            rows, complete = arxiv_search.search_arxiv("ti:lean", max_results=6000, page_size=500)
        self.assertTrue(complete)
        self.assertEqual(len(rows), 2)
        sleep.assert_not_called()

    def test_parse_feed(self) -> None:
        total, rows = arxiv_search.parse_arxiv_feed(FEED)
        self.assertEqual(total, 2)
        self.assertEqual([r["id"] for r in rows], ["2612.13971", "2609.32140"])
        self.assertIn("kravitz-lean", rows[0]["comment"])

    def test_comment_evidence_confirms_weak_links_by_language(self) -> None:
        entries = [
            {"id": "2601.00001", "comment": "A lean implementation: https://github.com/a/notlean", "summary": ""},
            {"id": "2601.00002", "comment": "A lean implementation: https://github.com/b/islean", "summary": ""},
            {"id": "2601.00003", "comment": "Lean 4 formalization: https://github.com/c/unknown", "summary": ""},
            {"id": "2601.00004", "comment": "Lean 4 formalization: https://github.com/d/archive", "summary": ""},
        ]
        langs = {"a/notlean": False, "b/islean": True, "c/unknown": None, "d/archive": False}
        check = mock.Mock(side_effect=lambda repos: {r: langs[r] for r in repos})
        ev = evidence.comment_evidence(entries, lean_check=check)
        self.assertEqual(
            sorted(e["target_id"] for e in ev),
            ["arxiv/2601.00002", "arxiv/2601.00003", "arxiv/2601.00004"],
        )
        check.assert_called_once_with(["a/notlean", "b/islean"])  # the other two declare a Lean formalization

    def test_language_lookup_is_shared_but_only_required_for_undeclared_artifacts(self) -> None:
        entries = [
            {"id": "2601.00005", "comment": "Lean 4 formalization: https://github.com/X/Proof", "summary": ""},
            {"id": "2601.00006", "comment": "A lean implementation: https://github.com/x/proof", "summary": ""},
            {"id": "2601.00007", "comment": "A lean implementation: https://github.com/X/Proof", "summary": ""},
        ]
        check = mock.Mock(side_effect=lambda repos: dict.fromkeys(repos, False))
        ev = evidence.comment_evidence(entries, lean_check=check)
        self.assertEqual([e["target_id"] for e in ev], ["arxiv/2601.00005"])
        self.assertEqual([len(c.args[0]) for c in check.call_args_list], [1])

    def _with_github(self, graphql: mock.Mock, rest: mock.Mock, repos: list[str]) -> list[dict[str, bool | None]]:
        """Two lookups of the same repositories, sharing one new cache."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch("delphi.core.http.CACHE", Path(tmp)), \
                mock.patch.object(CC, "active_github_token", return_value="token"), \
                mock.patch.object(CC, "github_graphql", graphql), mock.patch("urllib.request.urlopen", rest):
            return [evidence.github_are_lean(repos) for _ in range(2)]

    def test_github_graphql_fills_the_rest_cache(self) -> None:
        def languages(*names: str) -> dict[str, object]:
            return {"languages": {"edges": [{"size": 1, "node": {"name": n}} for n in names]}}

        graphql = mock.Mock(return_value={
            "data": {"r0": languages("Lean", "Python"), "r1": languages("Python"), "r2": None},
            "errors": [{"type": "NOT_FOUND", "path": ["r2"]}],
        })
        first, second = self._with_github(graphql, mock.Mock(side_effect=AssertionError("REST")), ["a/lean", "b/python", "c/missing"])
        self.assertEqual(first, {"a/lean": True, "b/python": False, "c/missing": None})
        self.assertEqual(second, first)
        graphql.assert_called_once()

    def test_github_graphql_failure_falls_back_to_rest(self) -> None:
        def rest(req, timeout):
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = json.dumps({"Lean": 1} if "a/lean" in req.full_url else {"Python": 1}).encode()
            return reply

        first, _ = self._with_github(mock.Mock(side_effect=OSError("unavailable")), mock.Mock(side_effect=rest), ["a/lean", "b/python"])
        self.assertEqual(first, {"a/lean": True, "b/python": False})

    def test_comment_links_use_title_and_abstract_as_lean_context(self) -> None:
        entries = [
            {
                "id": "2612.13952",
                "title": "Primes Between Consecutive Cubes in Lean",
                "comment": "Github Reference: https://github.com/okcd00/primes-between-cubes",
                "summary": "We formalize in Lean 4 the assertion that a prime exists between consecutive cubes.",
            },
            {
                "id": "2612.17001",
                "title": "Threshold Amplitudes",
                "comment": "Formal verification, see https://github.com/Arendelle-ftl/twilight-moving-window-lean4",
                "summary": "The main results include Lean 4 verification.",
            },
        ]
        ev = evidence.comment_evidence(entries, lean_check=lambda repos: dict.fromkeys(repos, False))
        self.assertEqual({e["target_id"] for e in ev}, {"arxiv/2612.13952", "arxiv/2612.17001"})
        self.assertTrue(all(e["evidence"] == "arxiv-comment" for e in ev))

    def test_ancillary_link_can_be_in_abstract_with_lean_context_in_comment(self) -> None:
        entries = [
            {
                "id": "2612.09573",
                "title": "Finite Bases",
                "comment": "Additional Lean 4 files accompany this preprint",
                "summary": "Source files are included as ancillary material.",
            },
            {
                "id": "2601.06363",
                "title": "The Replicator-Optimization Mechanism",
                "comment": "Included in the source package is anc/technical-supplement_ROM.pdf",
                "summary": "Lean checks mapped algebraic identities and scalar monotonicities.",
            },
        ]
        ev = evidence.comment_evidence(entries, lean_check=lambda repos: dict.fromkeys(repos, False))
        self.assertEqual({e["key"] for e in ev}, {"arxiv-anc:2612.09573", "arxiv-anc:2601.06363"})
        self.assertEqual(
            {e["target_id"]: e["evidence"] for e in ev},
            {"arxiv/2612.09573": "arxiv-summary", "arxiv/2601.06363": "arxiv-comment"},
        )

    def test_generic_lean_software_and_unrelated_ancillary_files_stay_filtered(self) -> None:
        entries = [
            {
                "id": "2612.29792",
                "title": "Refuto: Testing Formalized Mathematics",
                "comment": "Code: https://github.com/pae-labs/Refuto",
                "summary": "We build Refuto, a Lean 4 auditor.",
            },
            {
                "id": "2607.23664",
                "title": "A graph counterexample",
                "comment": "Ancillary files include a standalone Python script that verifies every claim.",
                "summary": "The survey's Lean 4 appendix states the conjecture.",
            },
        ]
        ev = evidence.comment_evidence(entries, lean_check=lambda repos: dict.fromkeys(repos, False))
        self.assertEqual(ev, [])

    def test_formalization_comment_can_be_confirmed_by_repository_language(self) -> None:
        entries = [
            {
                "id": "2612.18084",
                "comment": "For the accompanying formalization code, see https://github.com/FrontierX-Lab/brownian-winding-formalization",
                "summary": "We prove almost sure convergence.",
            },
            {
                "id": "2611.00485",
                "comment": "A formalization is here: https://github.com/HamedMousaviMath/lean4-paper-On-Distribution-of-Prime-Squares-formalization/tree/main",
                "summary": "We prove a result about prime squares.",
            },
            {
                "id": "2604.01555",
                "comment": "Fixed issues in https://github.com/google-deepmind/formal-papers-2026/blob/main/arxiv/2604.01555/README.md#formalization-notes",
                "summary": "We certify quantum ground states.",
            },
            {
                "id": "2605.20531",
                "comment": "Code available at https://github.com/Slim205/pseudo-formalization",
                "summary": "Pseudo-formal proofs are written in natural language.",
            },
        ]
        langs = {
            "FrontierX-Lab/brownian-winding-formalization": True,
            "HamedMousaviMath/lean4-paper-On-Distribution-of-Prime-Squares-formalization": True,
            "google-deepmind/formal-papers-2026": True,
            "Slim205/pseudo-formalization": False,
        }
        ev = evidence.comment_evidence(entries, lean_check=lambda repos: {r: langs[r] for r in repos})
        self.assertEqual(
            {e["target_id"] for e in ev},
            {"arxiv/2612.18084", "arxiv/2611.00485", "arxiv/2604.01555"},
        )

    def test_machine_check_and_generated_code_declarations_survive_empty_language_stats(self) -> None:
        entries = [
            {
                "id": "2604.25962",
                "comment": "Code and proofs: https://github.com/BinRoot/b01t/tree/main/demos/rollout",
                "summary": "We machine-check the main results in Lean 4.",
            },
            {
                "id": "2602.17016",
                "comment": "",
                "summary": "The full generated Lean code is available at https://github.com/optsuite/ReasBook.git.",
            },
        ]
        ev = evidence.comment_evidence(entries, lean_check=lambda repos: dict.fromkeys(repos, False))
        self.assertEqual({e["target_id"] for e in ev}, {"arxiv/2604.25962", "arxiv/2602.17016"})

    def test_companion_relation_filter(self) -> None:
        tid = "arxiv/2612.00001"
        self.assertTrue(evidence.companion_formalizes_target(None, tid))
        self.assertTrue(evidence.companion_formalizes_target([{"record": tid, "relationship": "formalizes"}], tid))
        self.assertFalse(evidence.companion_formalizes_target([{"record": tid, "relationship": "adapts"}], tid))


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
        reports = links.build_reports(evidence, set())
        self.assertEqual(len(reports), 1)
        rep = reports[0]
        self.assertEqual(rep["outcome"], "reproduced")
        self.assertTrue(rep["verified"])
        self.assertEqual(rep["source_record_id"], "palomar/PALOMAR-2026-12-01-000001")
        self.assertEqual(rep["metrics"]["status"], "checked")
        self.assertEqual(rep["metrics"]["evidence"], ["palomar", "arxiv-comment"])
        self.assertEqual(rep["metrics"]["evidence_text"], "Lean formalization: ...")
        self.assertEqual(rep["metrics"]["kind"], "formal")
        self.assertEqual(rep["metrics"]["sync"], links.SYNC_TAG)

    def test_author_linked_repo_is_partial_and_unverified(self) -> None:
        evidence = [{"target_id": "arxiv/2612.2", "platform": "github", "repo": "y/lean-proof",
                     "url": "https://github.com/y/lean-proof", "key": "github:y/lean-proof", "evidence": "arxiv-comment"}]
        rep = links.build_reports(evidence, {"github/y__lean-proof"})[0]
        self.assertEqual(rep["outcome"], "partial")
        self.assertFalse(rep["verified"])
        self.assertEqual(rep["source_record_id"], "github/y__lean-proof")
        self.assertEqual(rep["metrics"]["status"], "linked")
        self.assertEqual(rep["metrics"]["platform_label"], "y/lean-proof")
        self.assertIn("not independently checked", rep["coverage"])

    def test_non_arxiv_paper_sources_included_in_lean_links(self) -> None:
        self.assertIn("openai-math", CC.PAPER_SOURCES)
        self.assertIn("hexagon", CC.PAPER_SOURCES)
        evidence = [
            {"target_id": "openai-math/A-two-dimensional-area-law-from-a-global-spectral-gap",
             "platform": "github", "repo": "LionSR/TNLean",
             "url": "https://github.com/LionSR/TNLean", "key": "github:lionsr/tnlean",
             "source_record_id": "github/LionSR__TNLean", "evidence": "companion-record"},
        ]
        rep = links.build_reports(evidence, {"github/LionSR__TNLean"})[0]
        self.assertEqual(rep["target_id"], "openai-math/A-two-dimensional-area-law-from-a-global-spectral-gap")
        self.assertEqual(rep["source_record_id"], "github/LionSR__TNLean")

    def test_upsert_reproductions_only_overwrite_sync_guard(self) -> None:

        calls: list[tuple[str, list]] = []

        class _FakeCur:
            rowcount = 1

            def execute(self, sql: str, params: list) -> None:
                calls.append((sql, list(params)))

        rep = links.build_reports([{
            "target_id": "arxiv/2612.2", "platform": "github", "repo": "y/lean-proof",
            "url": "https://github.com/y/lean-proof", "key": "github:y/lean-proof", "evidence": "arxiv-comment",
        }], set())[0]
        written = citation_db.upsert_reproductions([rep], cursor=_FakeCur(), only_overwrite_sync=links.SYNC_TAG)
        self.assertEqual(written, 1)
        self.assertEqual(len(calls), 1)
        self.assertIn("WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)", calls[0][0])
        self.assertEqual(calls[0][1][-1], links.SYNC_TAG)

        # Multi-row payloads batch via jsonb_to_recordset and deduplicate conflict keys inside the batch.
        calls.clear()
        rep2 = {**rep, "target_id": "arxiv/2612.3"}
        written_b = citation_db.upsert_reproductions([rep, rep, rep2], cursor=_FakeCur(), only_overwrite_sync=links.SYNC_TAG)
        self.assertEqual(len(calls), 1)
        self.assertIn("jsonb_to_recordset", calls[0][0])
        self.assertIn("WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)", calls[0][0])
        self.assertEqual(len(calls[0][1][0].obj), 2)
        self.assertGreaterEqual(written_b, 1)


class FormalizationYamlAndCorporaTest(unittest.TestCase):
    def test_parse_formalization_yaml_respects_relationship_role_and_skip_targets(self) -> None:
        import delphi.manifests as RP

        yaml_text = """
version: "v0.4"
repository:
  role: "substantive-development"
sources:
  - title: "Main Paper"
    id: "https://arxiv.org/abs/2601.14411"
    relationship: "formalizes"
  - title: "Background Paper"
    id: "https://arxiv.org/abs/2502.17655"
    relationship: "background"
  - title: "Adapted Paper"
    id: "https://arxiv.org/abs/2411.19826"
    relationship: "adapts"
  - title: "The Lean Mathematical Library"
    id: "https://arxiv.org/abs/1910.09336"
    relationship: "formalizes"
"""
        refs = RP.parse_formalization_yaml_refs(yaml_text)
        by_tid = {r["target_id"]: r["relation"] for r in refs}
        self.assertEqual(by_tid["arxiv/2601.14411"], "formalizes")
        self.assertEqual(by_tid["arxiv/2502.17655"], "cites")
        self.assertEqual(by_tid["arxiv/2411.19826"], "adapts")
        self.assertEqual(by_tid["arxiv/1910.09336"], "cites")

        stmt_only = """
repository:
  role: "conjecture-collection"
sources:
  - title: "Open Conjecture"
    id: "https://arxiv.org/abs/2605.12345"
    relationship: "formalizes"
"""
        stmt_refs = RP.parse_formalization_yaml_refs(stmt_only)
        self.assertEqual(stmt_refs[0]["relation"], "cites")

    def test_parse_formalization_yaml_meta_epistemic_bar(self) -> None:
        import delphi.manifests as RP

        agent_yaml = """
status:
  sorry_count: 0
  sorry_in_definitions: 0
  axioms: [propext, Classical.choice, Quot.sound]
review:
  status: "agent-reviewed"
automation:
  methods:
    - models: ["Gemini 4"]
"""
        m_agent = RP.parse_formalization_yaml_meta(agent_yaml)
        self.assertFalse(m_agent["verified_by_yaml"])
        self.assertEqual(m_agent["models"], ["Gemini 4"])
        self.assertEqual(m_agent["extra_axioms"], [])

        comp_yaml = """
status:
  sorry_count: 0
  sorry_in_definitions: 0
  axioms: [propext, Classical.choice, Quot.sound]
  main_results:
    - declaration: "MyPkg.main_thm"
      file: "Solution.lean"
      comparator_config: "comparator.json"
review:
  status: "author-verified"
"""
        m_comp = RP.parse_formalization_yaml_meta(comp_yaml)
        self.assertTrue(m_comp["verified_by_yaml"])
        self.assertTrue(m_comp["has_comparator"])

        mega_yaml = """
status:
  sorry_count: 0
  axioms: [propext, Classical.choice, Quot.sound, PaperLib.SomeMegatheorem]
review:
  status: "author-verified"
"""
        m_mega = RP.parse_formalization_yaml_meta(mega_yaml)
        self.assertFalse(m_mega["verified_by_yaml"])
        self.assertEqual(m_mega["extra_axioms"], ["PaperLib.SomeMegatheorem"])

    def test_enrich_yaml_citation_evidence_drops_background_and_upgrades_verified(self) -> None:
        yaml_by_repo = {
            "proj/kakeya": """
sources:
  - id: "https://arxiv.org/abs/2601.14411"
    relationship: "formalizes"
  - id: "https://arxiv.org/abs/2502.17655"
    relationship: "background"
status:
  sorry_count: 0
  axioms: [propext, Classical.choice, Quot.sound]
  main_results:
    - declaration: "Kakeya.main"
      comparator_config: "comparator.json"
review:
  status: "author-verified"
"""
        }
        evs = [
            {"target_id": "arxiv/2601.14411", "platform": "github", "repo": "proj/kakeya",
             "url": "https://github.com/proj/kakeya", "key": "github:proj/kakeya",
             "evidence": "formalizes-citation", "yaml_url": ""},
            {"target_id": "arxiv/2502.17655", "platform": "github", "repo": "proj/kakeya",
             "url": "https://github.com/proj/kakeya", "key": "github:proj/kakeya",
             "evidence": "formalizes-citation", "yaml_url": ""},
        ]
        enriched = evidence.enrich_yaml_citation_evidence(evs, yaml_fetch=lambda repo, _u: yaml_by_repo.get(repo, ""))
        self.assertEqual([e["target_id"] for e in enriched], ["arxiv/2601.14411"])
        self.assertTrue(enriched[0]["checked"])
        self.assertEqual(enriched[0]["goal_titles"], ["Kakeya.main"])

    def test_build_formal_paper_report_and_lean_pool_report(self) -> None:
        rep_agent = corpora.build_formal_paper_report(
            target_id="arxiv/2601.00032",
            year="2026",
            pkg_rel_dir="arxiv/2601.00032",
            meta={"verified_by_yaml": False, "sorry_count": 0, "extra_axioms": ["PaperLib.Mega"], "models": ["Gemini 4"], "review_status": "agent-reviewed"},
            source_record_id="github/google-deepmind__formal-papers-2026",
        )
        self.assertFalse(rep_agent["verified"])
        self.assertEqual(rep_agent["outcome"], "partial")
        self.assertEqual(rep_agent["metrics"]["status"], "linked")
        self.assertEqual(rep_agent["metrics"]["megatheorem_count"], 1)
        self.assertIn("not human-audited", rep_agent["coverage"])

        rep_lp = corpora.build_lean_pool_report(
            target_id="openai-math/The-abc-conjecture",
            pkg_rel_dir="LeanPool/ABCConjecture",
            meta={"verified_by_yaml": False, "project_name": "The abc conjecture", "extra_axioms": [], "main_results": []},
        )
        self.assertEqual(rep_lp["metrics"]["sync"], corpora.LEAN_POOL_SYNC_TAG)
        self.assertEqual(rep_lp["artifact_url"], "https://github.com/LeanPool/lean-pool/tree/main/LeanPool/ABCConjecture")

    def test_curated_manifest_is_valid_and_unique(self) -> None:
        import delphi.formal.curated as FCUR

        data = FCUR.load_curated_reports()
        self.assertGreaterEqual(len(data), 50)
        seen: set[tuple[str, str]] = set()
        for item in data:
            self.assertIn("target_id", item)
            self.assertIn("artifact_url", item)
            self.assertTrue(item["artifact_url"].startswith("https://"))
            self.assertEqual(item["metrics"]["kind"], "formal")
            self.assertEqual(item["metrics"]["sync"], FCUR.CURATED_SYNC_TAG)
            key = (item["target_id"], item["artifact_url"])
            self.assertNotIn(key, seen)
            seen.add(key)

        with self.assertRaises(ValueError):
            FCUR.expand_curated_manifest({"repos": {}, "links": [{"repo": "missing/repo", "target_id": "arxiv/1", "file": "A.lean", "coverage": "x"}]})

    def test_resolve_yaml_targets_shared_across_corpora(self) -> None:
        import delphi.formal.corpora as FC

        indexed = {"arxiv/2601.00032", "openai-math/The-abc-conjecture", "arxiv/2501.99999"}
        doi_to_id = {"10.1234/example": "arxiv/2501.99999"}
        self.assertEqual(
            FC.resolve_yaml_targets("arxiv/2601.00032v2", "", indexed, doi_to_id, allow_arxiv_dir=True),
            ["arxiv/2601.00032"],
        )
        yaml_txt = """
sources:
  - title: "The abc conjecture"
    id: "https://github.com/openai/math/blob/abc/preprints/The-abc-conjecture-December-11-2026/paper.pdf"
    relationship: "formalizes"
  - title: "DOI paper"
    id: "https://doi.org/10.1234/example"
    relationship: "formalizes"
  - title: "Background"
    id: "https://arxiv.org/abs/2601.00032"
    relationship: "background"
  - title: "Mathlib"
    id: "https://arxiv.org/abs/1910.09336"
    relationship: "formalizes"
"""
        self.assertEqual(
            FC.resolve_yaml_targets("LeanPool/Test", yaml_txt, indexed, doi_to_id, allow_arxiv_dir=False),
            ["arxiv/2501.99999", "openai-math/The-abc-conjecture"],
        )

    def test_store_add_record_formalizations_dedupes_and_batches(self) -> None:
        import delphi.db.store as store

        calls: list[tuple[str, list]] = []

        class _FakeCur:
            rowcount = 2

            def execute(self, sql: str, params: list) -> None:
                calls.append((sql, list(params)))

        updated = store.add_record_formalizations(
            _FakeCur(),
            [
                ("arxiv/1", "https://example.org/a", False),
                ("arxiv/1", "https://example.org/a", True),
                ("arxiv/2", "https://example.org/b", False),
            ],
        )
        self.assertEqual(updated, 2)
        self.assertEqual(len(calls), 2)
        # Deduped to 2 pairs and monotonically kept True for arxiv/1
        rids, urls, vers = calls[0][1]
        self.assertEqual(rids, ["arxiv/1", "arxiv/2"])
        self.assertEqual(urls, ["https://example.org/a", "https://example.org/b"])
        self.assertEqual(vers, [True, False])


class CategoricalFormalizationTest(unittest.TestCase):
    def test_parse_yaml_meta_per_result_sorries_axioms_and_per_target(self) -> None:
        import delphi.manifests as RP

        # Per-result sorry_count: 0 with comparator & standard axioms (no top-level sorry_count)
        per_result_ok = """
sources:
  - title: "Global Markov property of quantum Gibbs states"
    id: "hexagon:2612.03328v1"
    relationship: "formalizes"
    location: "Theorems 1-3 & Prop 1"
    file: "QICLean/ManyBody/Entropy/GibbsMarkov/GlobalMarkov.lean"
    declarations: ["ManyBody.GlobalMarkov.gibbsState_conditionalMutualInformation_le"]
status:
  main_results:
    - declaration: "QOS.main"
      file: "Solutions/Main.lean"
      comparator_config: "comparator/main.json"
      sorry_count: 0
      axioms: [propext, Classical.choice, Quot.sound]
review:
  status: "agent-reviewed"
  audit_url: "https://example.org/audit"
"""
        meta = RP.parse_formalization_yaml_meta(per_result_ok)
        self.assertTrue(meta["verified_by_yaml"])
        self.assertEqual(meta["sorry_count"], 0)
        self.assertEqual(meta["extra_axioms"], [])
        self.assertEqual(meta["audit_url"], "https://example.org/audit")
        self.assertIn("hexagon/2612.03328", meta["per_target"])
        pt = meta["per_target"]["hexagon/2612.03328"]
        self.assertEqual(pt["location"], "Theorems 1-3 & Prop 1")
        self.assertEqual(pt["file"], "QICLean/ManyBody/Entropy/GibbsMarkov/GlobalMarkov.lean")
        self.assertEqual(pt["declarations"], ["ManyBody.GlobalMarkov.gibbsState_conditionalMutualInformation_le"])

        # Per-result extra axiom without top-level axioms must NOT verify
        per_result_cond = """
status:
  main_results:
    - declaration: "PrimeGap186.main"
      comparator_config: "comparator/main.json"
      sorry_count: 0
      axioms: [propext, Classical.choice, Quot.sound, PrimeGap186.kloosterman_bound]
review:
  status: "author-verified"
"""
        meta_cond = RP.parse_formalization_yaml_meta(per_result_cond)
        self.assertFalse(meta_cond["verified_by_yaml"])
        self.assertEqual(meta_cond["extra_axioms"], ["PrimeGap186.kloosterman_bound"])

    def test_extract_readme_formalizes_arxiv_and_hexagon_with_guards(self) -> None:
        import delphi.manifests as RP

        # Anthropic 3sum-apsp style README
        readme_3sum = """
# Truly Subquadratic 3SUM and Truly Subcubic APSP: a Lean 4 formalization

This formalization accompanies the paper *Truly Subquadratic 3SUM and Truly Subcubic APSP* (arXiv:2610.06783v1).

## References
- Background paper https://arxiv.org/abs/1910.09336
- Another reference https://arxiv.org/abs/2501.00001
"""
        refs = RP.extract_readme_formalizes(readme_3sum, is_lean_repo=True)
        self.assertEqual([r["target_id"] for r in refs], ["arxiv/2610.06783"])
        self.assertEqual(refs[0]["relation"], "formalizes")
        self.assertEqual(RP.extract_readme_formalizes(readme_3sum, is_lean_repo=False), [])

        # Hexagon formalization README
        readme_hex = """
# Four Exponentials

A Lean 4 formalization of [*Four exponentials at CM and Beta periods*](https://hexagonmath.org/2611.00171v1).
"""
        hex_refs = RP.extract_readme_formalizes(readme_hex, is_lean_repo=True)
        self.assertEqual([r["target_id"] for r in hex_refs], ["hexagon/2611.00171"])

        # Multi-paper survey lead (> 4 papers) must be skipped to avoid false positives
        survey = (
            "Lean 4 formalization of five papers: arXiv:2601.00001, arXiv:2601.00002, "
            "arXiv:2601.00003, arXiv:2601.00004, arXiv:2601.00005."
        )
        self.assertEqual(RP.extract_readme_formalizes(survey, is_lean_repo=True), [])

    def test_enrich_yaml_upgrades_comment_and_blocks_unrelated_target(self) -> None:
        yaml_by_repo = {
            "AxiomMath/LogNarayana": """
sources:
  - title: "Log-Concavity in Narayana Transforms"
    id: "https://arxiv.org/abs/2611.13479"
    location: "Theorems 1.1-1.4"
    file: "Solution/Basic.lean"
    relationship: "formalizes"
status:
  sorry_count: 0
  axioms: [propext, Classical.choice, Quot.sound]
  main_results:
    - declaration: "LogNarayana.main"
      comparator_config: "comparator.json"
review:
  status: "author-verified"
"""
        }
        evs = [
            # Genuine author-linked arXiv comment -> MUST upgrade to checked + exact file URL
            {"target_id": "arxiv/2611.13479", "platform": "github", "repo": "AxiomMath/LogNarayana",
             "url": "https://github.com/AxiomMath/LogNarayana", "key": "github:axiommath/lognarayana",
             "evidence": "arxiv-comment"},
            # Unrelated paper citing the same repo -> MUST NOT be upgraded to verified
            {"target_id": "arxiv/2611.99999", "platform": "github", "repo": "AxiomMath/LogNarayana",
             "url": "https://github.com/AxiomMath/LogNarayana", "key": "github:axiommath/lognarayana",
             "evidence": "arxiv-comment"},
        ]
        enriched = evidence.enrich_yaml_citation_evidence(evs, yaml_fetch=lambda repo, _u: yaml_by_repo.get(repo, ""))
        by_tid = {e["target_id"]: e for e in enriched}
        self.assertTrue(by_tid["arxiv/2611.13479"].get("checked"))
        self.assertEqual(by_tid["arxiv/2611.13479"]["url"], "https://github.com/AxiomMath/LogNarayana/blob/main/Solution/Basic.lean")
        self.assertEqual(by_tid["arxiv/2611.13479"]["location"], "Theorems 1.1-1.4")
        self.assertFalse(by_tid["arxiv/2611.99999"].get("checked", False))

    def test_companion_ev_preserves_lean_subpath(self) -> None:
        ev = evidence._companion_ev(
            "arxiv/2610.06783",
            "lean/anthropics__formal-math__3sum-apsp",
            "lean",
            "https://github.com/anthropics/formal-math/tree/main/3sum-apsp",
            "https://github.com/anthropics/formal-math",
            False,
            "3SUM and APSP",
            "",
            evidence="companion-record",
        )
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertEqual(ev["url"], "https://github.com/anthropics/formal-math/tree/main/3sum-apsp")
        self.assertEqual(ev["key"], "github:anthropics/formal-math/3sum-apsp")
        self.assertEqual(artifacts._github_subpath(ev["url"]), "3sum-apsp")

    def test_non_arxiv_paper_evidence_confirms_lean_repos(self) -> None:
        class _FakeConn:
            def execute(self, _sql, _params):
                class _Res:
                    def fetchall(self_inner):
                        return [
                            ("hexagon/2612.00001", "hexagon", "Lean proof", "https://hexagonmath.org/abs/2612.00001", "https://github.com/alice/lean-proof", "Formalized in Lean 4."),
                            ("aixiv-online/2612.00002", "aixiv-online", "Python sim", "https://aixiv.online/abs/2612.00002", "https://github.com/bob/python-sim", "Numerical experiment."),
                        ]
                return _Res()

        langs = {"alice/lean-proof": True, "bob/python-sim": False}
        evs = evidence.non_arxiv_paper_evidence(_FakeConn(), lean_check=lambda repos: {r: langs[r] for r in repos})
        self.assertEqual([(e["target_id"], e["repo"]) for e in evs], [("hexagon/2612.00001", "alice/lean-proof")])

    def test_formalization_yaml_discovery_helper(self) -> None:
        from unittest import mock
        import delphi.sources.general as GEN

        fake_search = {
            "items": [
                {"repository": {"full_name": "AxiomMath/LogNarayana", "fork": False, "private": False}},
                {"repository": {"full_name": "someone/forked", "fork": True, "private": False}},
                {"repository": {"full_name": "LeanPool/lean-pool", "fork": False, "private": False}},
                {"repository": {"full_name": "AxiomMath/AlreadyStored", "fork": False, "private": False}},
            ]
        }
        with (
            mock.patch.object(SB, "get_json", return_value=fake_search),
            mock.patch.object(GEN, "_claimed_github_repos", return_value=set()),
        ):
            repos = GEN._formalization_yaml_repos(limit=10, stored={"github/AxiomMath__AlreadyStored"})
        self.assertEqual(repos, ["AxiomMath/LogNarayana"])

    def test_github_cited_harvest_preserves_non_lean_repos(self) -> None:
        from unittest import mock
        import delphi.sources.general as GEN

        gh = GEN.GitHub()
        repo_payload = {
            "full_name": "lab/py-solver",
            "name": "py-solver",
            "html_url": "https://github.com/lab/py-solver",
            "default_branch": "main",
            "language": "Python",
            "description": "Fast tensor-network solver for 2D Hamiltonians",
            "topics": ["physics", "tensor-networks"],
            "stargazers_count": 42,
            "created_at": "2026-01-10T00:00:00Z",
            "pushed_at": "2026-05-01T00:00:00Z",
            "owner": {"login": "lab"},
            "private": False,
            "fork": False,
        }

        def fake_json(url: str, **_kw):
            if url.endswith("/repos/lab/py-solver"):
                return repo_payload
            if url.endswith("/contents/"):
                return [{"name": "pyproject.toml"}]
            if "/users/" in url:
                return {"name": "Lab"}
            raise AssertionError(f"unexpected URL {url}")

        with (
            mock.patch.object(GEN, "_cited_github_repos", return_value=["lab/py-solver"]),
            mock.patch.object(SB, "get_json", side_effect=fake_json),
        ):
            entries = list(gh.harvest("cited:3", limit=5))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["key"], "lab__py-solver")
        self.assertFalse(entries[0]["formalized"])

    def test_github_from_api_respects_yaml_exclusions_over_readme(self) -> None:
        from unittest import mock
        import delphi.sources.general as GEN

        gh = GEN.GitHub()
        base_repo = {
            "full_name": "lab/conjectures",
            "name": "conjectures",
            "html_url": "https://github.com/lab/conjectures",
            "default_branch": "main",
            "language": "Lean",
            "description": "Open conjecture statements",
            "topics": ["lean4"],
            "stargazers_count": 10,
            "created_at": "2026-01-10T00:00:00Z",
            "pushed_at": "2026-05-01T00:00:00Z",
            "owner": {"login": "lab"},
        }
        readme = "# Conjectures\n\nA Lean 4 formalization of arXiv:2610.06783.\n"
        stmt_yaml = (
            "repository:\n  role: conjecture-collection\n"
            "sources:\n  - id: https://arxiv.org/abs/2610.06783\n    relationship: formalizes\n"
        )
        bg_yaml = (
            "sources:\n  - id: https://arxiv.org/abs/2610.06783\n    relationship: background\n"
        )

        def run_case(files: list[str], texts: dict[str, str]) -> dict:
            def fake_json(url: str, **_kw):
                if url.endswith("/contents/"):
                    return [{"name": n} for n in files]
                if "/users/" in url:
                    return {"name": "Lab"}
                raise AssertionError(url)

            def fake_text(url: str, **_kw):
                for name, body in texts.items():
                    if url.endswith("/" + name):
                        return body
                raise GEN.NotFound(url)

            with (
                mock.patch.object(SB, "get_json", side_effect=fake_json),
                mock.patch.object(SB, "get_text", side_effect=fake_text),
            ):
                return gh.from_api(base_repo)

        # Explicit statement-only or background-only YAML must NOT be overridden by README fallback.
        e_stmt = run_case(["formalization.yaml", "README.md"], {"formalization.yaml": stmt_yaml, "README.md": readme})
        self.assertNotIn("formalizes", e_stmt)
        e_bg = run_case(["formalization.yaml", "README.md"], {"formalization.yaml": bg_yaml, "README.md": readme})
        self.assertNotIn("formalizes", e_bg)
        # Without formalization.yaml, README lead fallback still extracts the target.
        e_no_yaml = run_case(["lakefile.toml", "README.md"], {"README.md": readme})
        self.assertEqual([f["record"] for f in e_no_yaml["formalizes"]], ["arxiv/2610.06783"])

    def test_fetch_formalization_yaml_falls_back_to_root_for_source_file_urls(self) -> None:
        from unittest import mock

        root_yaml = """
sources:
  - title: "Global Markov property"
    id: "hexagon:2612.03328v1"
    location: "Theorems 1-3"
    file: "QICLean/ManyBody/GlobalMarkov.lean"
    relationship: "formalizes"
status:
  sorry_count: 0
  axioms: [propext, Classical.choice, Quot.sound]
  main_results:
    - declaration: "GlobalMarkov.main"
      comparator_config: "comparator.json"
review:
  status: "author-verified"
"""
        root_url = "https://raw.githubusercontent.com/LionSR/QICLean/main/formalization.yaml"
        seen_urls: list[str] = []

        def fake_cached_text(url: str, *_a, **_kw) -> str:
            seen_urls.append(url)
            return root_yaml if url == root_url else ""

        file_url = "https://github.com/LionSR/QICLean/blob/main/QICLean/ManyBody/GlobalMarkov.lean"
        with mock.patch.object(CC, "cached_text", side_effect=fake_cached_text):
            # Sync pass 2 starts from the persisted source-file URL via record-link and must remain checked.
            enriched = evidence.enrich_yaml_citation_evidence(
                [{
                    "target_id": "hexagon/2612.03328",
                    "platform": "github",
                    "repo": "LionSR/QICLean",
                    "url": file_url,
                    "key": "github:lionsr/qiclean",
                    "evidence": "record-link",
                }],
                workers=1,
            )
        self.assertEqual(len(enriched), 1)
        self.assertTrue(enriched[0].get("checked"))
        self.assertEqual(enriched[0]["url"], file_url)
        self.assertEqual(enriched[0]["location"], "Theorems 1-3")
        self.assertIn(root_url, seen_urls)
        self.assertIn("https://raw.githubusercontent.com/LionSR/QICLean/main/QICLean/ManyBody/formalization.yaml", seen_urls)


class DiscrepancyProtocolTest(unittest.TestCase):
    def test_curated_discrepancies_manifest_loads_and_attaches_cleanly(self) -> None:
        import delphi.formal as F

        repos, by_key = F.load_discrepancy_manifest()
        self.assertIn("LionSR/MIPStarRE", repos)
        self.assertIn("LionSR/QICLean", repos)
        self.assertIn("LionSR/TNLean", repos)
        self.assertEqual(len(by_key[("LionSR/MIPStarRE", "arxiv/2009.12982")]), 25)

        reports = F.load_curated_reports()
        mip = next(
            r for r in reports
            if r["target_id"] == "arxiv/2009.12982" and r["source_record_id"] == "github/LionSR__MIPStarRE"
        )
        # All 25 MIPStarRE gaps were judged minor by Zhengfeng Ji (max S3/C5), so outcome stays proved ("reproduced").
        # Only substantive source findings (S2+) surface on Delphi (11); S1 nitpicks (7) and formalization notes (7) stay in the repo archive.
        self.assertEqual(mip["outcome"], "reproduced")
        self.assertEqual(mip["metrics"]["max_severity"], 3)
        self.assertEqual(mip["metrics"]["max_confidence"], 5)
        self.assertEqual(mip["metrics"]["source_finding_count"], 11)
        self.assertEqual(mip["metrics"]["minor_note_count"], 7)
        self.assertEqual(mip["metrics"]["formalization_note_count"], 7)
        self.assertEqual(len(mip["metrics"]["discrepancies"]), 11)
        self.assertTrue(all(d["target"] == "source" and d["severity"] >= 2 for d in mip["metrics"]["discrepancies"]))
        self.assertTrue(mip["discrepancy"].startswith("[S3/C5]"))
        k_bound = next(d for d in mip["metrics"]["discrepancies"] if d["id"] == "issue-906-main-formal-k-bound")
        self.assertEqual(k_bound["source_url"], "https://arxiv.org/html/2009.12982v1#S6.Thmtheorem1")
        self.assertEqual(k_bound["location"], "Thm 6.1")

        # arXiv PDF page and HTML text-fragment fallback URLs resolve cleanly too.
        self.assertEqual(
            F.resolve_source_url({"id": "p", "source_page": 42}, target_id="arxiv/2009.12982", source_version="v1"),
            "https://arxiv.org/pdf/2009.12982v1#page=42",
        )
        self.assertEqual(
            F.resolve_source_url({"id": "q", "source_quote": "k >= md"}, target_id="arxiv/2009.12982", source_version="arXiv:2009.12982v1"),
            "https://arxiv.org/html/2009.12982v1#:~:text=k%20%3E%3D%20md",
        )

        alvv = next(
            r for r in reports
            if r["target_id"] == "arxiv/1602.08828" and r["source_record_id"] == "github/LionSR__TNLean"
        )
        self.assertEqual(alvv["outcome"], "reproduced")
        self.assertEqual(alvv["metrics"]["max_severity"], 3)
        self.assertEqual(alvv["metrics"]["max_confidence"], 3)

    def test_discrepancy_outcome_gating_and_target_filtering(self) -> None:
        import delphi.formal as F

        base = {
            "target_id": "arxiv/2601.00001",
            "source_record_id": "github/lab__lean",
            "library_id": "github/lab__lean",
            "artifact_url": "https://github.com/lab/lean/blob/main/Main.lean",
            "coverage": "Main theorem proved",
            "outcome": "reproduced",
            "verified": True,
            "metrics": {"kind": "formal"},
        }
        # Formalization-side notes never attach to paper discrepancies or flip outcome.
        only_formal = F.attach_discrepancies_to_report(base, [
            F.normalize_finding({
                "id": "internal-1", "repo": "lab/lean", "target_id": "arxiv/2601.00001",
                "target": "formalization", "severity": 5, "confidence": 5, "title": "Internal refactor",
            }),
        ])
        self.assertEqual(only_formal["outcome"], "reproduced")
        self.assertNotIn("discrepancies", only_formal["metrics"])
        self.assertEqual(only_formal["metrics"]["formalization_note_count"], 1)

        # High severity with low AI-only confidence (C2) must NOT promote outcome to "discrepancy".
        low_conf = F.attach_discrepancies_to_report(base, [
            F.normalize_finding({
                "id": "ai-1", "repo": "lab/lean", "target_id": "arxiv/2601.00001",
                "target": "source", "severity": 4, "confidence": 2, "confirmed_by": "none",
                "title": "Unaudited AI counterexample",
            }),
        ])
        self.assertEqual(low_conf["outcome"], "reproduced")

        # High severity (S4) with human check (C3) promotes outcome to "discrepancy".
        confirmed_major = F.attach_discrepancies_to_report(base, [
            F.normalize_finding({
                "id": "major-1", "repo": "lab/lean", "target_id": "arxiv/2601.00001",
                "target": "source", "severity": 4, "confidence": 3, "confirmed_by": "formalizer",
                "title": "Main theorem loses headline regime",
            }),
        ])
        self.assertEqual(confirmed_major["outcome"], "discrepancy")
        self.assertEqual(confirmed_major["metrics"]["max_severity"], 4)
        self.assertEqual(confirmed_major["metrics"]["max_confidence"], 3)

        # An unaudited S5/C1 note must NOT suppress an S4/C5 confirmed major finding's badge score.
        mixed_major = F.attach_discrepancies_to_report(base, [
            F.normalize_finding({
                "id": "ai-s5", "repo": "lab/lean", "target_id": "arxiv/2601.00001",
                "target": "source", "severity": 5, "confidence": 1, "confirmed_by": "none",
                "title": "Unaudited S5 AI claim",
            }),
            F.normalize_finding({
                "id": "confirmed-s4", "repo": "lab/lean", "target_id": "arxiv/2601.00001",
                "target": "source", "severity": 4, "confidence": 5, "confirmed_by": "author",
                "title": "Author-confirmed S4 restriction",
            }),
        ])
        self.assertEqual(mixed_major["outcome"], "discrepancy")
        self.assertEqual(mixed_major["metrics"]["max_severity"], 4)
        self.assertEqual(mixed_major["metrics"]["max_confidence"], 5)
        self.assertEqual(mixed_major["metrics"]["discrepancies"][0]["id"], "confirmed-s4")

    def test_formal_papers_divergence_parsing_and_muted_c1_linking(self) -> None:
        import delphi.manifests as RP

        yaml_ref_only = """
sources:
  - id: "https://arxiv.org/abs/2601.00032"
    relationship: "formalizes"
    arxiv_version: "v1"
    author_endorsement: "not-contacted"
status:
  sorry_count: 0
  axioms: [propext, Classical.choice, Quot.sound]
fidelity:
  divergences: "See README.md#formalization-notes"
review:
  status: "agent-reviewed"
"""
        meta = RP.parse_formalization_yaml_meta(yaml_ref_only)
        self.assertEqual(meta["divergences"], "See README.md#formalization-notes")
        self.assertEqual(meta["source_version"], "v1")
        self.assertEqual(meta["author_endorsement"], "not-contacted")

        rep = corpora.build_formal_paper_report(
            target_id="arxiv/2601.00032",
            year="2026",
            pkg_rel_dir="arxiv/2601.00032",
            meta=meta,
            source_record_id="github/google-deepmind__formal-papers-2026",
        )
        self.assertEqual(rep["outcome"], "partial")
        self.assertEqual(
            rep["metrics"]["notes_url"],
            "https://github.com/google-deepmind/formal-papers-2026/blob/main/arxiv/2601.00032/README.md#formalization-notes",
        )
        self.assertEqual(rep["metrics"]["source_version"], "v1")
        self.assertNotIn("discrepancies", rep["metrics"])

        meta_inline = {
            **meta,
            "divergences": "Minor repairable binomial sign omission in Section 2; see ## Formalization Notes in README.md.",
        }
        rep_inline = corpora.build_formal_paper_report(
            target_id="arxiv/2601.01019",
            year="2026",
            pkg_rel_dir="arxiv/2601.01019",
            meta=meta_inline,
            source_record_id="github/google-deepmind__formal-papers-2026",
        )
        self.assertEqual(rep_inline["outcome"], "partial")
        self.assertEqual(rep_inline["metrics"]["divergences"], "Minor repairable binomial sign omission in Section 2")
        self.assertEqual(rep_inline["metrics"]["max_confidence"], 1)
        self.assertEqual(rep_inline["metrics"]["discrepancies"][0]["confidence"], 1)
        self.assertEqual(rep_inline["metrics"]["discrepancies"][0]["confirmed_by"], "none")

        # Explicit "None..." declarations emit neither notes_url nor inline discrepancies.
        rep_none = corpora.build_formal_paper_report(
            target_id="arxiv/2601.00916",
            year="2026",
            pkg_rel_dir="arxiv/2601.00916",
            meta={**meta, "divergences": "None for arXiv:2601.00916v4; see README.md#formalization-notes."},
            source_record_id="github/google-deepmind__formal-papers-2026",
        )
        self.assertNotIn("notes_url", rep_none["metrics"])
        self.assertNotIn("divergences", rep_none["metrics"])

        # Boilerplate "See README.md (Formalization Notes)" emits notes_url only (no redundant inline discrepancy).
        rep_paren = corpora.build_formal_paper_report(
            target_id="arxiv/2601.01962",
            year="2026",
            pkg_rel_dir="arxiv/2601.01962",
            meta={**meta, "divergences": "See README.md (Formalization Notes)"},
            source_record_id="github/google-deepmind__formal-papers-2026",
        )
        self.assertIn("notes_url", rep_paren["metrics"])
        self.assertNotIn("divergences", rep_paren["metrics"])
        self.assertNotIn("discrepancies", rep_paren["metrics"])

        # Background references must not leak arxiv_version / author_endorsement onto the formalized target.
        yaml_multi = """
sources:
  - id: "https://arxiv.org/abs/1901.00001"
    relationship: "background"
    arxiv_version: "v7"
    author_endorsement: "confirmed"
  - id: "https://arxiv.org/abs/2601.00032"
    relationship: "formalizes"
    arxiv_version: "v1"
    author_endorsement: "not-contacted"
  - id: "https://arxiv.org/abs/2601.00099"
    relationship: "formalizes"
    arxiv_version: "v3"
    author_endorsement: "author-verified"
status:
  sorry_count: 0
  axioms: [propext, Classical.choice, Quot.sound]
fidelity:
  divergences: "See README.md#formalization-notes"
review:
  status: "agent-reviewed"
"""
        meta_multi = RP.parse_formalization_yaml_meta(yaml_multi)
        rep_a = corpora.build_formal_paper_report(
            target_id="arxiv/2601.00032", year="2026", pkg_rel_dir="arxiv/2601.00032",
            meta=meta_multi, source_record_id="github/google-deepmind__formal-papers-2026",
        )
        rep_b = corpora.build_formal_paper_report(
            target_id="arxiv/2601.00099", year="2026", pkg_rel_dir="arxiv/2601.00099",
            meta=meta_multi, source_record_id="github/google-deepmind__formal-papers-2026",
        )
        self.assertEqual(rep_a["metrics"]["source_version"], "v1")
        self.assertEqual(rep_a["metrics"]["author_endorsement"], "not-contacted")
        self.assertEqual(rep_b["metrics"]["source_version"], "v3")
        self.assertEqual(rep_b["metrics"]["author_endorsement"], "author-verified")


if __name__ == "__main__":
    unittest.main()
