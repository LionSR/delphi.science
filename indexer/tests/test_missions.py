#!/usr/bin/env python3
"""Unit tests for indexer/delphi/missions (mission.yaml, gaussianx queue/benchmarks, CertifiedGaps records.yml)."""

from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

import delphi.citations.resolver as resolver_mod
import delphi.citations.software as SW
import delphi.core.schema as schema
import delphi.manifests as RP
import delphi.missions as M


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
            uses: [ladder, ladder, hubbard-4x16, LionSR/sykx#syk-large-n]
            adds: "A contraction for wide cylinders."
            why: "The reference for ground states of the doped model."
        id: hubbard
        reading:
          - paper: 1008.3477
            title: "DMRG in the age of matrix product states"
            covers: "Matrix product states."
          - paper: arxiv/1008.3477
          - title: "No paper"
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
        self.assertEqual(m["tasks"][0]["uses"], ["ladder", "LionSR/sykx#syk-large-n"])
        self.assertEqual(m["tasks"][0]["adds"], "A contraction for wide cylinders.")
        self.assertEqual(m["tasks"][0]["why"], "The reference for ground states of the doped model.")
        self.assertEqual(m["id"], "hubbard")
        self.assertEqual(m["reading"], [{"paper": "arxiv/1008.3477", "title": "DMRG in the age of matrix product states", "covers": "Matrix product states."}])
        self.assertEqual(m["stats"]["discrepancies"], 2)

    def test_task_says_when_it_is_done_and_keeps_the_answers(self) -> None:
        raw = """
        title: SYK
        tasks:
          - id: basics
            summary: "Solve the equations."
            done_when: "Every formula has a test."
            missing: "The grid."
            size: Small
            answers:
              - {report: "https://github.com/octocat/syk", version: 1.0, answer: added, library: "https://github.com/LionSR/sykx/pull/1", left: "Fig. 2."}
              - {report: hubot/syk, version: 1.0.0, answer: Not accepted, note: "Fig. 1 differs.", left: "All."}
              - {report: hubot/other, answer: maybe}
              - {report: "https://github.com/LionSR/sykx/pull/2", answer: this paper only, note: "Fine."}
          - id: old
            summary: "%s Done when: every figure is compared."
            size: huge
        """ % ("word " * 80).strip()
        m = M.parse_mission_manifest(raw)
        self.assertEqual(schema.problems(m, {"$ref": "#/components/schemas/Mission"}, "mission"), [])
        basics, old = m["tasks"]
        self.assertEqual((basics["done_when"], basics["missing"], basics["size"]), ("Every formula has a test.", "The grid.", "small"))
        self.assertEqual(basics["answers"], [
            {"report": "octocat/syk", "version": "1.0", "answer": "added", "library": "https://github.com/LionSR/sykx/pull/1", "left": "Fig. 2."},
            {"report": "hubot/syk", "version": "1.0.0", "answer": "not accepted", "note": "Fig. 1 differs."},
            {"report": "https://github.com/LionSR/sykx/pull/2", "answer": "this paper only", "note": "Fine."},
        ])
        # The end of a long summary is not cut off, and an unknown size is left out.
        self.assertEqual(old["done_when"], "every figure is compared.")
        self.assertTrue(old["summary"].endswith("…"))
        self.assertNotIn("size", old)

    def test_report_names_its_tasks_and_its_version(self) -> None:
        manifest = """
        reproductions:
          - {paper: arxiv/1604.07818, task: "LionSR/sykx#syk-large-n", outcome: Partial, coverage: Fig. 1}
          - {paper: arxiv/1604.07818, outcome: reproduced}
          - {paper: arxiv/1604.07818, task: "not an address", outcome: reproduced}
        solutions:
          - {task: "LionSR/sykx#syk-exponent", outcome: solved, answer: "Equation (3)."}
        """
        report = RP.parse_report(manifest, "---\nprotocol: x\nversion: \"1.2.0\"\n---\n\n# I am\n", "https://example.org/r.yaml")
        self.assertEqual(report, {"version": "1.2.0", "url": "https://example.org/r.yaml", "items": [
            {"task": "LionSR/sykx#syk-large-n", "outcome": "partial", "coverage": "Fig. 1"},
            {"task": "not an address", "outcome": "reproduced"},
            {"task": "LionSR/sykx#syk-exponent", "outcome": "solved", "coverage": "Equation (3)."},
        ]})
        self.assertEqual(schema.problems({**report, "since": "2026-12-24"}, {"$ref": "#/components/schemas/TaskReport"}, "report"), [])
        self.assertEqual(RP.parse_report("reproductions: []", ""), {"items": []})
        self.assertIsNone(RP.parse_report("bad: [yaml", ""))

    def test_sync_keeps_the_day_a_version_of_a_report_was_first_read(self) -> None:
        rid = "github/octocat__syk"
        files = {"reproduction.yaml": "reproductions:\n  - {paper: doi:10.1103/x, task: 'LionSR/sykx#a', outcome: partial}\n", "AGENTS.md": "---\nversion: 1.0.0\n---\n"}

        def sync(old: dict[str, object]) -> list[dict[str, object]]:
            conn = mock.MagicMock()
            conn.execute.return_value.fetchall.return_value = [(rid, "github", "https://github.com/octocat/syk", old)]
            listing = [{"name": n, "type": "file"} for n in files]
            with mock.patch.object(SW.store, "conn", return_value=conn), \
                 mock.patch.object(SW.CC, "cached_json", side_effect=lambda url, *_a, **_k: listing if url.endswith("/contents") else {"default_branch": "main"}), \
                 mock.patch.object(SW.CC, "cached_text", side_effect=lambda url, *_a, **_k: files[url.rsplit("/", 1)[-1]]), \
                 mock.patch.object(resolver_mod, "load_resolver", return_value=mock.Mock(by_id={}, resolve_one=lambda _r: ("", "", 0.0))), \
                 mock.patch.object(SW.citation_db, "upsert_citations", return_value=0), \
                 mock.patch.object(SW.store, "patch_record_json") as patch:
                SW.sync_reproductions(ids=rid)
            return [c.args[2]["task_report"] for c in patch.call_args_list]

        # The paper is not in the index, and the report is kept all the same.
        [first] = sync({})
        self.assertEqual((first["items"], first["version"], first["since"]), ([{"task": "LionSR/sykx#a", "outcome": "partial"}], "1.0.0", dt.date.today().isoformat()))
        self.assertEqual(sync({"task_report": {**first, "since": "2026-12-01"}}), [])
        files["AGENTS.md"] = "---\nversion: 1.1.0\n---\n"
        self.assertEqual(sync({"task_report": {**first, "since": "2026-12-01"}})[0]["since"], dt.date.today().isoformat())
        files["reproduction.yaml"] = "bad: [yaml"
        self.assertEqual(sync({"task_report": first}), [])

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

    def test_mission_manifest_sanitization_and_dict_queue_entries(self) -> None:
        raw = """
        title: "Structured Queue"
        description: "Fallback summary field."
        kind: invalid_kind
        forum_topic: true
        targets:
          - arxiv/2401.00001
          - id: custom-task
            name: "Custom Task"
            arxiv: 2402.00002v3
            needs: compute
            family: SpinChains
            link: https://example.org/t
            notes: "Run DMRG."
        tasks:
          - id: custom-task
            title: "Duplicate should be ignored"
        stats:
          open_tasks: 2
          completed: -1
          discrepancies: false
        """
        m = M.parse_mission_manifest(raw)
        self.assertEqual(schema.problems(m, {"$ref": "#/components/schemas/Mission"}, "sanitized"), [])
        self.assertEqual(m["summary"], "Fallback summary field.")
        self.assertNotIn("kind", m)
        self.assertNotIn("forum_topic", m)
        self.assertEqual(m["queue"], ["arxiv/2401.00001", "custom-task"])
        self.assertEqual(len(m["tasks"]), 1)
        self.assertEqual(m["tasks"][0]["paper"], "arxiv/2402.00002")
        self.assertEqual(m["tasks"][0]["group"], "SpinChains")
        self.assertEqual(m["stats"], {"open_tasks": 2})
        self.assertEqual(M.parse_mission_manifest("bad: [yaml"), {})

    def test_benchmark_helpers_and_queue_paper_inference(self) -> None:
        meas = {"gap": {"metric": "spectral-gap", "local": 0.41, "paper": 0.4105}}
        self.assertEqual(M._expand_measurements("Value {measurement:gap.local} vs {measurement:gap.paper}", meas), "Value 0.41 vs 0.4105")
        self.assertEqual(M._expand_measurements("{measurement:gap}", meas), "0.41 vs 0.4105 spectral gap")
        self.assertEqual(M._first_sentence("See Fig. 2 for details. Second sentence."), "See Fig. 2 for details.")
        self.assertEqual(M._first_sentence("1x A100 · 12 min runtime"), "1x A100")

        pmap = {"bose-hubbard": ["arxiv/1907.04837"], "polaron": ["arxiv/1707.05902"]}
        known = ["1005.1234", "1910.00001", "1910.00002"]
        # Anchor hint
        self.assertEqual(M._infer_queue_run_paper({"anchor": "arxiv_2401.00001-fig1"}, pmap=pmap, known_arxiv=known), "arxiv/2401.00001")
        # Unique YYMM ref prefix
        self.assertEqual(M._infer_queue_run_paper({"refs": ["1005-fig3"]}, pmap=pmap, known_arxiv=known), "arxiv/1005.1234")
        # Ambiguous YYMM prefix falls through to page map
        self.assertEqual(M._infer_queue_run_paper({"refs": ["1910-fig2"], "page": "bose-hubbard"}, pmap=pmap, known_arxiv=known), "arxiv/1907.04837")
        # Trailing token match
        self.assertEqual(M._infer_queue_run_paper({"page": "holstein-polaron"}, pmap=pmap, known_arxiv=known), "arxiv/1707.05902")

        doi_yml = """
        papers:
          - doi: 10.1103/PhysRevX.9.011001
            tags: [calculated]
            coverage: "Computed Table II. Additional context."
        """
        reps, refs, _ = M.parse_benchmark_paper_yaml(
            doi_yml,
            "docs/benchmarks/spin/doi_case.yml",
            citing_id="github/org__lib",
            owner_repo="org/lib",
        )
        self.assertEqual(reps[0]["target_id"], "doi/10.1103__PhysRevX.9.011001")
        self.assertEqual(reps[0]["outcome"], "partial")
        self.assertEqual(reps[0]["metrics"]["paper_status"], "calculated")
        self.assertEqual(refs[0]["target_id"], "doi/10.1103__PhysRevX.9.011001")

    def test_discover_repo_mission_merging_and_autodetection(self) -> None:
        files = {
            "mission.yaml": """
            title: "Custom Override Title"
            queue_file: "custom/queue.yml"
            stats:
              completed: 99
            """,
            "custom/queue.yml": """
            title: "Default Queue Title"
            runs:
              task-a:
                page: demo
                needs: compute
                observables: [energy]
            """,
            "home_page/_data/records.yml": """
            families:
              - key: fam1
                name: Family 1
            records:
              - id: r1
                family: fam1
                tier: certified
              - id: t1
                family: fam1
                parameter: J=1
                tier: target
            """,
        }
        # Explicit mission.yaml overrides title & merges stats with queue_file tasks.
        mfile, mission = M.discover_repo_mission(
            "org/repo",
            "main",
            {"mission.yaml"},
            lambda p: files.get(p),
            homepage="https://example.org",
            completed_count=5,
        )
        self.assertEqual(mfile, "mission.yaml")
        self.assertEqual(mission["title"], "Custom Override Title")
        self.assertEqual(mission["tasks"][0]["id"], "task-a")
        self.assertEqual(mission["stats"], {"open_tasks": 1, "completed": 99})

        # A manifest that lists its own tasks does not take over the count of the queue.
        files["own.yaml"] = files["mission.yaml"] + "tasks: [{id: a}, {id: b}]\n"
        _, own = M.discover_repo_mission("org/repo", "main", {"mission.yaml"}, lambda p: files.get("own.yaml" if p == "mission.yaml" else p), completed_count=5)
        self.assertEqual(([t["id"] for t in own["tasks"]], own["stats"]), (["a", "b"], {"completed": 99}))

        # CertifiedGaps auto-detection when home_page is present without mission.yaml.
        mfile_cg, mission_cg = M.discover_repo_mission(
            "LionSR/CertifiedGaps",
            "main",
            {"home_page"},
            lambda p: files.get(p),
        )
        self.assertEqual(mfile_cg, "home_page/_data/records.yml")
        self.assertEqual(mission_cg["kind"], "certification")
        self.assertEqual(mission_cg["stats"], {"open_tasks": 1, "completed": 1, "families": 1})

    def test_discover_repo_reproductions_merges_manifest_and_skips_meta_ymls(self) -> None:
        files = {
            "reproduction.yaml": """
            reproductions:
              - paper: arXiv:1707.05902
                artifact: https://example.org/benchmarks/cat_a/paper1/
                coverage: "Fig. 1"
                outcome: reproduced
            """,
            "docs/benchmarks/cat_a/paper1.yml": "papers:\n  - arxiv: 1707.05902\n    tags: [full]\n",
            "docs/benchmarks/queue.yml": "runs: {}\n",
            "docs/benchmarks/cat_a/index.yml": "papers:\n  - arxiv: 9999.99999\n",
        }
        reps, refs, _ = M.discover_repo_reproductions(
            "github/org__repo",
            "org/repo",
            "main",
            {"reproduction.yaml", "docs"},
            lambda p: files.get(p),
            list_benchmark_ymls=lambda: [
                "docs/benchmarks/cat_a/paper1.yml",
                "docs/benchmarks/queue.yml",
                "docs/benchmarks/cat_a/index.yml",
            ],
            homepage="https://example.org",
        )
        # Duplicate (target_id, artifact_url) across reproduction.yaml & paper1.yml is deduplicated; index.yml/queue.yml skipped.
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["target_id"], "arxiv/1707.05902")
        self.assertEqual(len(refs), 1)


if __name__ == "__main__":
    unittest.main()
