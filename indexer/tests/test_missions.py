#!/usr/bin/env python3
"""Unit tests for indexer/missions.py (mission.yaml, gaussianx queue/benchmarks, CertifiedGaps records.yml)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import missions as M  # noqa: E402
import schema  # noqa: E402


class TestMissions(unittest.TestCase):
    def test_parse_mission_manifest_conforms_to_openapi_schema(self) -> None:
        raw = """
        title: "Open DMRG Benchmarks"
        kind: reproduction
        summary: "Reproduce and audit high-bond-dimension DMRG tables."
        queue_url: https://example.org/queue
        contribute_url: https://example.org/contribute
        protocol_url: https://example.org/protocol
        forum_topic: 42
        skill: AGENTS.md
        prompt: "Read AGENTS.md and pick an unclaimed target."
        queue:
          - arxiv/2401.00001
        tasks:
          - id: hubbard-4x16
            title: "4x16 doped Hubbard cylinder"
            paper: arxiv/2401.00001
            kind: compute
            group: Hubbard
            url: https://example.org/queue#hubbard-4x16
            summary: "Converge truncation error below 1e-6."
        stats:
          open_tasks: 5
          completed: 12
          discrepancies: 2
        """
        m = M.parse_mission_manifest(raw)
        self.assertEqual(schema.problems(m, {"$ref": "#/components/schemas/Mission"}, "mission"), [])
        self.assertEqual(m["kind"], "reproduction")
        self.assertEqual(m["forum_topic"], 42)
        self.assertEqual(m["tasks"][0]["id"], "hubbard-4x16")
        self.assertEqual(m["stats"]["discrepancies"], 2)

    def test_gaussianx_paper_and_queue_adapters(self) -> None:
        paper_yml = """
        title: Polarons, spin impurities and the Holstein model
        nav_title: Polarons and impurities
        papers:
          - arxiv: 1707.05902v1
            tags: [unconfirmed]
            authors: Shi, Demler & Cirac (2018)
            comparison: Figs. 1–13
            coverage: 50-site polarons and 2D Holstein lattices.
          - arxiv: 1801.00001
            tags: [full]
            comparison: Figs. 1–4
            coverage: Exact match across all panels.
          - arxiv: 1901.00002
            tags: [theory-paper]
            comparison: Analytic only
        notes:
          - id: note-peak-heights
            note: Peak heights and widths in Fig. 5
            tags: [s3, c4, inferred]
          - id: note-variance-minima
            note: Variance minima in Figs. 6 and 7
            tags: [s2, c3]
        """
        reports, refs, page_map = M.parse_benchmark_paper_yaml(
            paper_yml,
            "docs/benchmarks/electron_phonon/shi_2018_ngs.yml",
            citing_id="github/LionSR__gaussianx",
            owner_repo="LionSR/gaussianx",
            site_url="https://sirui-lu.com/gaussianx",
        )
        # theory-paper is skipped; unconfirmed + severity notes -> discrepancy; full -> reproduced.
        self.assertEqual([(r["target_id"], r["outcome"]) for r in reports], [
            ("arxiv/1707.05902", "discrepancy"),
            ("arxiv/1801.00001", "reproduced"),
        ])
        self.assertIn("Peak heights and widths in Fig. 5", reports[0]["discrepancy"])
        self.assertEqual(reports[0]["artifact_url"], "https://sirui-lu.com/gaussianx/benchmarks/electron_phonon/shi_2018_ngs/")
        self.assertEqual(reports[0]["coverage"], "Figs. 1–13")
        self.assertEqual(reports[0]["metrics"]["paper_status"], "unconfirmed")
        self.assertEqual(reports[0]["metrics"]["max_severity"], 3)
        self.assertEqual(reports[0]["metrics"]["max_confidence"], 4)
        self.assertEqual(reports[0]["metrics"]["discrepancies"], [
            {
                "id": "note-peak-heights",
                "title": "Peak heights and widths in Fig. 5",
                "url": "https://sirui-lu.com/gaussianx/benchmarks/electron_phonon/shi_2018_ngs/#note-peak-heights",
                "severity": 3,
                "confidence": 4,
            },
            {
                "id": "note-variance-minima",
                "title": "Variance minima in Figs. 6 and 7",
                "url": "https://sirui-lu.com/gaussianx/benchmarks/electron_phonon/shi_2018_ngs/#note-variance-minima",
                "severity": 2,
                "confidence": 3,
            },
        ])
        self.assertNotIn("discrepancies", reports[1]["metrics"])
        self.assertTrue(all(r["relation"] == "reproduces" for r in refs))

        # Single-paper full/partial records also preserve severity & confidence scores (e.g. S5/C5 findings).
        scored_partial_yml = """
        papers:
          - arxiv: 1907.04837v2
            tags: [partial]
            anchor: fig-6-response
            comparison: Figs. 2–6
        notes:
          - id: note-zero-mom
            note: Density response at zero momentum
            tags: [s5, c5, parameters]
          - id: note-norm
            note: Normalization of the zero-momentum pair
            tags: [s3, c5, convention]
        """
        sp_reps, _, _ = M.parse_benchmark_paper_yaml(
            scored_partial_yml,
            "docs/benchmarks/bosonic_geometry/guaita_2019_bose_hubbard.yml",
            citing_id="github/LionSR__gaussianx",
            owner_repo="LionSR/gaussianx",
            site_url="https://sirui-lu.com/gaussianx",
        )
        self.assertEqual(sp_reps[0]["outcome"], "partial")
        self.assertEqual(sp_reps[0]["artifact_url"], "https://sirui-lu.com/gaussianx/benchmarks/bosonic_geometry/guaita_2019_bose_hubbard/#fig-6-response")
        self.assertEqual(sp_reps[0]["metrics"]["max_severity"], 5)
        self.assertEqual(sp_reps[0]["metrics"]["max_confidence"], 5)
        self.assertEqual([(d["severity"], d["confidence"]) for d in sp_reps[0]["metrics"]["discrepancies"]], [(5, 5), (3, 5)])

        # Multi-paper benchmark pages scope each discrepancy note and part-level score to the paper owning its refs,
        # and preserve unscored reason-tagged findings after scored findings on unconfirmed papers.
        multi_yml = """
        papers:
          - arxiv: 1705.06673v3
            tags: [unconfirmed]
            comparison: PRL Fig. 1
            references:
              prl-fig1: S0.F1
              prl-eq2: S0.E2
          - arxiv: 1705.06677v3
            tags: [unconfirmed]
            comparison: PRA Fig. 4
            references:
              pra-fig4: S0.F4
        notes:
          - id: note-prl-offset
            note: Offset in PRL Fig. 1
            tags: [s2, c3]
            refs: [prl-fig1(a)]
          - id: note-prl-formula
            note: Sign convention in PRL Eq. (2)
            tags: [formula]
            refs: [prl-eq2]
          - id: note-shared-parts
            note: Cross-paper comparison
            parts:
              - key: prl
                refs: [prl-fig1]
                tags: [s1, c2]
              - key: pra
                refs: [pra-fig4(d,e)]
                tags: [s5, c5]
        """
        multi_reps, _, _ = M.parse_benchmark_paper_yaml(
            multi_yml,
            "docs/benchmarks/cavity_qed/structured_bath.yml",
            citing_id="github/LionSR__gaussianx",
            owner_repo="LionSR/gaussianx",
            site_url="https://sirui-lu.com/gaussianx",
        )
        # Paper 0 gets S2/C3 (and S1/C2 from its own part, NOT S5/C5 from paper 1's part) plus the unscored formula note last.
        self.assertEqual(multi_reps[0]["metrics"]["max_severity"], 2)
        self.assertEqual(multi_reps[0]["metrics"]["max_confidence"], 3)
        self.assertEqual([d["id"] for d in multi_reps[0]["metrics"]["discrepancies"]], [
            "note-prl-offset",
            "note-shared-parts",
            "note-prl-formula",
        ])
        self.assertEqual(multi_reps[0]["metrics"]["discrepancies"][1]["severity"], 1)
        self.assertNotIn("severity", multi_reps[0]["metrics"]["discrepancies"][2])
        # Paper 1 gets S5/C5 strictly from its own part.
        self.assertEqual(multi_reps[1]["metrics"]["max_severity"], 5)
        self.assertEqual(multi_reps[1]["metrics"]["max_confidence"], 5)
        self.assertEqual([d["id"] for d in multi_reps[1]["metrics"]["discrepancies"]], ["note-shared-parts"])

        queue_yml = """
        title: Reproduction queue
        intro: Choose a task and share verifiable evidence.
        groups:
          electron-phonon: Electron–phonon models
        runs:
          polaron-linewidths:
            group: electron-phonon
            page: polarons-and-impurities
            anchor: arxiv1707.05902-fig5
            refs: [1707-fig5]
            needs: source
            observables: [peak height, linewidth]
            compare: Recalculate Fig. 5 peaks with the original window and damping.
        """
        mission = M.parse_benchmark_queue_yaml(
            queue_yml,
            owner_repo="LionSR/gaussianx",
            site_url="https://sirui-lu.com/gaussianx",
            page_to_papers=page_map,
            all_papers=["arxiv/1707.05902", "arxiv/1801.00001"],
            completed_count=2,
            discrepancy_count=1,
        )
        self.assertEqual(schema.problems(mission, {"$ref": "#/components/schemas/Mission"}, "gaussianx"), [])
        self.assertEqual(mission["kind"], "reproduction")
        self.assertEqual(mission["tasks"][0]["id"], "polaron-linewidths")
        self.assertEqual(mission["tasks"][0]["paper"], "arxiv/1707.05902")
        self.assertEqual(mission["tasks"][0]["kind"], "source")
        self.assertEqual(mission["stats"], {"open_tasks": 1, "completed": 2, "discrepancies": 1})

    def test_certified_gaps_records_adapter(self) -> None:
        records_yml = """
        families:
          - key: spin1-open
            name: Spin-1 Heisenberg open chain with endpoint fields
          - key: spin2-heisenberg
            name: Spin-2 Heisenberg chain
        challenges:
          - id: open-chain-boundary-field
            family: spin1-open
            title: The open spin-1 chain
            need: Certify four finite bounds from the boundary-field preprint by computer.
            link: https://github.com/openai/math/blob/main/preprints/A-boundary-field-gap-for-the-spin-one-Heisenberg-chain-September-24-2026/paper.pdf
          - id: spin1-small-seed
            family: spin1-open
            title: A small seed for spin-1
            need: Check the trace tables inside the Lean 4 kernel so the bound becomes unconditional.
            link: code/models/lean_seeds/README.md
        records:
          - id: spin1-certified-1
            family: spin1-open
            tier: certified
          - id: spin1-lean-1
            family: spin1-open
            tier: lean-unconditional
          - id: target-spin2
            family: spin2-heisenberg
            parameter: periodic ring
            tier: target
            estimate:
              text: "One trace bound is not certified yet: Z_256(64) <= 1.08"
        """
        mission = M.parse_certified_gaps_records_yaml(
            records_yml,
            owner_repo="LionSR/CertifiedGaps",
            site_url="https://sirui-lu.com/CertifiedGaps",
        )
        self.assertEqual(schema.problems(mission, {"$ref": "#/components/schemas/Mission"}, "certifiedgaps"), [])
        self.assertEqual(mission["kind"], "certification")
        self.assertEqual([t["id"] for t in mission["tasks"]], [
            "open-chain-boundary-field",
            "spin1-small-seed",
            "target-spin2",
        ])
        self.assertEqual(mission["tasks"][0]["paper"], "openai-math/A-boundary-field-gap-for-the-spin-one-Heisenberg-chain")
        self.assertEqual(mission["tasks"][1]["kind"], "lean")
        self.assertEqual(mission["tasks"][1]["url"], "https://github.com/LionSR/CertifiedGaps/blob/main/code/models/lean_seeds/README.md")
        self.assertEqual(mission["stats"], {"open_tasks": 3, "completed": 2, "families": 2})

    def test_discover_repo_reproductions_assigns_noncolliding_ref_indexes_across_files(self) -> None:
        files = {
            "docs/benchmarks/cat_a/paper1.yml": "papers:\n  - arxiv: 1707.05902\n    tags: [full]\n    comparison: Fig. 1\n",
            "docs/benchmarks/cat_b/paper2.yml": "papers:\n  - arxiv: 1305.4577\n    tags: [partial]\n    comparison: Table I\n",
        }
        reps, refs, _ = M.discover_repo_reproductions(
            "github/LionSR__gaussianx",
            "LionSR/gaussianx",
            "main",
            {"docs"},
            lambda p: files.get(p),
            list_benchmark_ymls=lambda: list(files.keys()),
        )
        self.assertEqual([r["target_id"] for r in reps], ["arxiv/1707.05902", "arxiv/1305.4577"])
        self.assertEqual([r["ref_index"] for r in refs], [0, 1])

        m = M.parse_mission_manifest("tasks:\n  - id: t1\n    arxiv: 1707.05902v1\n  - id: t2\n    paper: doi:10.1000/abc\n")
        self.assertEqual([t["paper"] for t in m["tasks"]], ["arxiv/1707.05902", "doi/10.1000__abc"])

    def test_gaussianx_audit_verdict_and_methods_compute(self) -> None:
        passed_yml = """
        papers:
          - arxiv: 2108.13730v2
            tags: [partial]
            comparison: Figs. 1–3, S1–S6
        methods:
          - name: Method and code
            compute: |-
              Ran in float64 on CPU cluster nodes (`1–16 cores` per task); see [profile](https://example.org/prof).
        audit:
          date: 2026-12-20
          by: Antigravity (independent subagent)
          verdict: passed
          report: https://github.com/LionSR/gaussianx/pull/239#issuecomment-1
          digest: sha256:abc123
        """
        findings_yml = """
        papers:
          - arxiv: 1901.00001
            tags: [full]
            comparison: Figs. 1–2
        audit:
          date: 2026-12-19
          by: OpenAI Codex
          verdict: findings
          report: https://github.com/LionSR/gaussianx/pull/237
        """
        reps_ok, _, _ = M.parse_benchmark_paper_yaml(
            passed_yml,
            "docs/benchmarks/electron_phonon/knoerzer_2021_ions.yml",
            citing_id="github/LionSR__gaussianx",
            owner_repo="LionSR/gaussianx",
            site_url="https://sirui-lu.com/gaussianx",
        )
        self.assertEqual(len(reps_ok), 1)
        self.assertTrue(reps_ok[0]["verified"])
        self.assertEqual(reps_ok[0]["outcome"], "partial")
        self.assertIn("CPU cluster nodes (1–16 cores per task); see profile.", reps_ok[0]["compute"])
        self.assertEqual(reps_ok[0]["metrics"]["audit"]["verdict"], "passed")

        reps_find, _, _ = M.parse_benchmark_paper_yaml(
            findings_yml,
            "docs/benchmarks/bosonic_geometry/sample.yml",
            citing_id="github/LionSR__gaussianx",
            owner_repo="LionSR/gaussianx",
            site_url="https://sirui-lu.com/gaussianx",
        )
        self.assertEqual(len(reps_find), 1)
        self.assertFalse(reps_find[0]["verified"])
        self.assertEqual(reps_find[0]["metrics"]["audit"]["verdict"], "findings")


if __name__ == "__main__":
    unittest.main()
