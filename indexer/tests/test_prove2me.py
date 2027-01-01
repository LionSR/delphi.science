#!/usr/bin/env python3
"""Unit tests for indexer/delphi/prove2me (Prove2me Lean 4 verification and discrepancy adapter)."""

from __future__ import annotations

import io
import json
import unittest
import urllib.error
from pathlib import Path
from typing import Any

import delphi.citations.external.backfill as backfill
import delphi.citations.resolver as resolver_mod
import delphi.db.store as store
import delphi.prove2me.client as client_mod
import delphi.prove2me.matching as matching_mod
import delphi.prove2me.parse as parse_mod
import delphi.prove2me.persist as persist_mod
import delphi.prove2me.reports as reports_mod
import delphi.prove2me.urls as urls_mod
import delphi.db.citations as citation_db


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _rsc_html(payload: str, extra_html: str = "") -> str:
    escaped = json.dumps(payload)[1:-1]
    return f'<html><head><title>Test · Prove2Me</title></head><body>{extra_html}<script>self.__next_f.push([1,"{escaped}"])</script></body></html>'


class TestProve2me(unittest.TestCase):
    def test_proved_mission_maps_to_verified_formal_reproduction(self) -> None:
        mission = {
            "id": "m-proved-1",
            "name": "Sensitivity Conjecture",
            "description": "Formalize Huang's proof of the Sensitivity Conjecture.",
            "status": "Proved",
            "visibility": "public",
            "goals": [
                {
                    "theorem_id": "thm-1",
                    "theorem_name": "sensitivity_conjecture",
                    "theorem_title": "Sensitivity >= sqrt(deg)",
                    "status": "Proved",
                    "mathlib_rev": "0df444a360eaa60ab8c11dca51a86af692955474",
                }
            ],
        }
        resources = [
            {"type": "paper", "title": "Induced subgraphs of hypercubes", "url": "https://arxiv.org/abs/1907.00847v1"},
        ]
        milestones = [
            {"id": "ms-1", "title": "Cauchy interlacing step", "completed": True, "theorem": {"id": "thm-ms-1", "status": "Proved"}},
        ]
        envs = {
            "0df444a360eaa60ab8c11dca51a86af692955474": {"toolchain": "leanprover/lean4:v4.33.1"},
        }
        reports = reports_mod.mission_to_reproduction_reports(mission, resources, milestones, environments=envs)
        self.assertEqual(len(reports), 1)
        rep = reports[0]
        self.assertEqual(rep["target_id"], "arxiv/1907.00847")
        self.assertEqual(rep["outcome"], "reproduced")
        self.assertTrue(rep["verified"])
        self.assertTrue(rep["mark_formalized"])
        self.assertTrue(rep["mark_verified"])
        self.assertEqual(rep["artifact_url"], "https://prove2.me/missions/m-proved-1")
        self.assertEqual(rep["metrics"]["kind"], "formal")
        self.assertEqual(rep["metrics"]["platform"], "prove2me")
        self.assertEqual(rep["metrics"]["toolchain"], "leanprover/lean4:v4.33.1")
        self.assertEqual(rep["metrics"]["goals"], {"proved": 1, "disproved": 0, "open": 0, "total": 1})
        self.assertEqual(rep["metrics"]["milestones"], {"completed": 1, "disproved": 0, "total": 1})
        self.assertNotIn("discrepancies", rep["metrics"])

    def test_disproved_goal_and_milestone_history_emit_linked_discrepancies(self) -> None:
        mission = {
            "id": "m-disc-2",
            "name": "Bounded Spectral Gap Claim",
            "description": "Check Theorem 2 from hexagonmath.org/abs/2612.03822.",
            "status": "Disproved",
            "visibility": "public",
            "goals": [
                {"theorem_id": "thm-bad", "theorem_name": "main_bound", "theorem_title": "Theorem 2 bound", "status": "Disproved"},
            ],
        }
        milestones = [
            {"id": "ms-gap", "title": "Lemma 3.2", "completed": False, "theorem": None},
        ]
        histories = {
            "ms-gap": [
                {
                    "id": 42,
                    "changed_fields": ["theorem_id"],
                    "reason": "hypothesis stronger than the original lemma — not faithful",
                }
            ]
        }
        reports = reports_mod.mission_to_reproduction_reports(mission, [], milestones, milestone_histories=histories)
        self.assertEqual(len(reports), 1)
        rep = reports[0]
        self.assertEqual(rep["target_id"], "hexagon/2612.03822")
        self.assertEqual(rep["outcome"], "discrepancy")
        self.assertTrue(rep["verified"])
        self.assertFalse(rep["mark_verified"])
        self.assertEqual(rep["metrics"]["discrepancies"], [
            {
                "id": "disproved-thm-bad",
                "title": "Disproved in Lean 4: Theorem 2 bound",
                "url": "https://prove2.me/theorems/thm-bad",
            },
            {
                "id": "milestone-ms-gap-42",
                "title": "Lemma 3.2: hypothesis stronger than the original lemma — not faithful",
                "url": "https://prove2.me/missions/m-disc-2",
            },
        ])
        self.assertIn("Disproved in Lean 4: Theorem 2 bound", rep["discrepancy"])

    def test_partial_mission_and_private_mission_filtering(self) -> None:
        private = {
            "id": "m-priv",
            "name": "Private draft",
            "status": "Proved",
            "visibility": "private",
            "goals": [{"theorem_id": "t1", "status": "Proved"}],
        }
        self.assertEqual(
            reports_mod.mission_to_reproduction_reports(private, [{"type": "paper", "url": "https://arxiv.org/abs/2501.00001"}], []),
            [],
        )

        partial = {
            "id": "m-open",
            "name": "Half-formalized paper",
            "status": "Open",
            "visibility": "public",
            "goals": [
                {"theorem_id": "t1", "status": "Proved"},
                {"theorem_id": "t2", "status": "Open"},
            ],
        }
        reports = reports_mod.mission_to_reproduction_reports(
            partial,
            [{"type": "paper", "url": "https://arxiv.org/abs/2501.00001"}],
            [{"id": "ms-1", "title": "Step 1", "completed": True}, {"id": "ms-2", "title": "Step 2", "completed": False}],
        )
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["outcome"], "partial")
        self.assertTrue(reports[0]["verified"])
        self.assertTrue(reports[0]["mark_formalized"])
        self.assertFalse(reports[0]["mark_verified"])
        self.assertIn("1/2 goals proved in Lean 4", reports[0]["coverage"])
        self.assertIn("1/2 milestones completed", reports[0]["coverage"])

    def test_mission_url_parsing_fallback_target_and_theorem_mathlib_enrichment(self) -> None:
        self.assertEqual(urls_mod.mission_id_from_url("https://prove2.me/missions/abc-123/?tab=goals"), "abc-123")
        self.assertEqual(urls_mod.mission_id_from_url("https://prove2.me/theorems/thm-1"), "")

        mission = {
            "id": "abc-123",
            "name": "Hexagon linked mission",
            "description": "No URL in description",
            "status": "Proved",
            "visibility": "public",
            "goals": [{"theorem_id": "thm-9", "status": "Proved"}],
        }
        looked_up: list[str] = []

        def fake_lookup(tid: str) -> dict[str, Any]:
            looked_up.append(tid)
            return {"id": tid, "mathlib_rev": "deadbeef1234567"}

        reports = reports_mod.mission_to_reproduction_reports(
            mission,
            [],
            [],
            environments={"deadbeef1234567": {"toolchain": "leanprover/lean4:v4.34.0"}},
            theorem_lookup=fake_lookup,
            fallback_targets=["hexagon/2612.09999"],
        )
        self.assertEqual(looked_up, ["thm-9"])
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["target_id"], "hexagon/2612.09999")
        self.assertEqual(reports[0]["metrics"]["mathlib_rev"], "deadbeef1234567")
        self.assertEqual(reports[0]["metrics"]["toolchain"], "leanprover/lean4:v4.34.0")

    def test_client_pagination_retry_and_stale_key_pruning(self) -> None:
        calls: list[str] = []
        sleeps: list[float] = []
        fail_once = {"429": True}

        def fake_urlopen(req: Any, timeout: int = 20) -> _FakeResponse:
            calls.append(req.full_url)
            if req.full_url.endswith("/agent/refresh"):
                return _FakeResponse({"access_token": "tok-1", "expires_at": 9999999999})
            if "/resources?" in req.full_url:
                if fail_once["429"]:
                    fail_once["429"] = False
                    raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "1"}, io.BytesIO(b""))
                if "offset=0" in req.full_url:
                    return _FakeResponse({"resources": [{"id": f"r{i}"} for i in range(100)]})
                return _FakeResponse({"resources": [{"id": "r100"}]})
            if "/milestones?" in req.full_url:
                if "offset=0" in req.full_url:
                    return _FakeResponse({"milestones": [{"id": f"ms{i}"} for i in range(100)]})
                return _FakeResponse({"milestones": [{"id": "ms100"}, {"id": "ms101"}]})
            return _FakeResponse({})

        client = client_mod.Prove2meClient("pk_test", sleep_fn=sleeps.append, urlopen_fn=fake_urlopen)
        resources = client.mission_resources("m-big")
        milestones = client.mission_milestones("m-big")
        self.assertEqual(len(resources), 101)
        self.assertEqual(len(milestones), 102)
        self.assertEqual(sleeps, [1.0])

        stale = urls_mod.stale_prove2me_keys(
            [
                ("arxiv/1907.00847", "https://prove2.me/missions/m-1"),
                ("arxiv/2001.00001", "https://prove2.me/missions/m-old"),
            ],
            {("arxiv/1907.00847", "https://prove2.me/missions/m-1")},
        )
        self.assertEqual(stale, [("arxiv/2001.00001", "https://prove2.me/missions/m-old")])

    def test_shared_reproduction_and_store_persistence_helpers(self) -> None:
        import delphi.db.store as store

        class _FakeCur:
            def __init__(self) -> None:
                self.calls: list[tuple[str, list[Any]]] = []
                self.rowcount = 1

            def execute(self, sql: str, params: list[Any]) -> None:
                self.calls.append((sql, params))

        cur = _FakeCur()
        n = citation_db.upsert_reproductions(
            [{
                "target_id": "arxiv/1907.00847",
                "artifact_url": "https://prove2.me/missions/m-1",
                "outcome": "reproduced",
                "coverage": "1/1 goals proved",
                "metrics": {"kind": "formal", "platform": "prove2me"},
                "verified": True,
            }],
            cursor=cur,
        )
        self.assertEqual(n, 1)
        self.assertEqual(len(cur.calls), 1)
        self.assertIn("INSERT INTO open_index.reproductions", cur.calls[0][0])

        pruned = citation_db.prune_manifest_reproductions(
            platform="prove2me",
            keep_keys=[("arxiv/1907.00847", "https://prove2.me/missions/m-1")],
            cursor=cur,
        )
        self.assertEqual(pruned, 1)
        self.assertIn("metrics->>'platform' = %s", cur.calls[1][0])

        with self.assertRaises(ValueError):
            citation_db.prune_manifest_reproductions(keep_keys=[], cursor=cur)

        self.assertTrue(store.patch_record_json(cur, "github/LionSR__gaussianx", {"mission": {"kind": "reproduction"}}))
        self.assertTrue(store.add_record_formalization(cur, "arxiv/1907.00847", "https://prove2.me/missions/m-1", mark_verified=True))
        # Verify both records and entries are updated by dual-table helpers.
        sql_blob = "\n".join(sql for sql, _ in cur.calls[2:])
        self.assertIn("UPDATE open_index.records", sql_blob)
        self.assertIn("UPDATE open_index.entries", sql_blob)

    def test_slug_encoding_uuid_mission_url_and_canonical_urls(self) -> None:
        name = "Gadjev (2026): two-sided estimates for the finite Hardy constant in l_p"
        slug = urls_mod.encode_mission_slug(name)
        self.assertEqual(slug, "Gadjev_(2026)%3A_two-sided_estimates_for_the_finite_Hardy_constant_in_l~up")
        self.assertEqual(urls_mod.decode_mission_slug(slug), name)
        self.assertEqual(
            urls_mod._mission_url("0207574b-726e-468d-ab32-e32578652546", name),
            f"https://prove2.me/missions/{slug}",
        )
        self.assertEqual(
            urls_mod.canonical_prove2me_url("https://www.prove2.me/missions/Test_Mission?invite=1#goal"),
            "https://prove2.me/missions/Test_Mission",
        )
        self.assertEqual(urls_mod.canonical_prove2me_url("https://example.org/missions/Foo"), "")

    def test_norm_title_handles_latex_backticks_and_greek(self) -> None:
        self.assertEqual(
            parse_mod.norm_title(r"Sharp even frame potentials\\[2pt]with a prescribed second moment"),
            "sharp even frame potentials with a prescribed second moment",
        )
        self.assertEqual(
            parse_mod.norm_title(r"The Quasi-Riemann Hypothesis: A Zero-Free Half-Plane $`\mathrm{Re}(s) > 1/2`$"),
            parse_mod.norm_title(r"The Quasi-Riemann Hypothesis: A Zero-Free Half-Plane $\mathrm{Re}(s) > 1/2$"),
        )
        self.assertEqual(
            parse_mod.norm_title(r"Exact derandomization of logarithmic space: $\mathsf{L} = \mathsf{RL} = \mathsf{BPL}$"),
            parse_mod.norm_title("Exact derandomization of logarithmic space: L = RL = BPL"),
        )

    def test_public_catalog_and_detail_parsers(self) -> None:
        mission = {
            "id": "0207574b-726e-468d-ab32-e32578652546",
            "name": "Gadjev (2026): two-sided estimates in l_p",
            "description": "Formalizes arXiv:2612.13332.",
            "missionType": "ResearchPaper",
            "captain": "alice",
            "completed": True,
            "theoremCount": 42,
            "contributorCount": 5,
            "audited": True,
        }
        cat_payload = (
            '18:["$","$L34","id",{"mission":' + json.dumps(mission, separators=(",", ":")) + '}]\n'
            '31:["$","span",null,{"children":["Page ",2," of ",10]}]'
        )
        extra = '<a href="/missions/Gadjev_(2026)%3A_two-sided_estimates_in_l~up">link</a>'
        ms, cur, total = parse_mod.parse_catalog_page(_rsc_html(cat_payload, extra))
        self.assertEqual((cur, total, len(ms)), (2, 10, 1))
        self.assertEqual(ms[0]["url"], "https://prove2.me/missions/Gadjev_(2026)%3A_two-sided_estimates_in_l~up")

        desc = (
            "## Motivation\n\nFormalizes Theorem 1.2 of https://arxiv.org/abs/2608.06345.\n\n"
            "## References\n\n- Background https://arxiv.org/abs/1509.07127\n"
            "- Platform https://arxiv.org/abs/2608.28433\n"
        )
        goal_code = "namespace DimFreeShadow\n/-- Theorem 1.2 (arXiv:2608.06345). -/\ntheorem main : True := by sorry\n"
        det_payload = (
            f'24:T{len(desc.encode("utf-8")):x},{desc}\n'
            f'2a:T{len(goal_code.encode("utf-8")):x},{goal_code}\n'
            '26:["$","section",null,{"children":[["$","div",null,{"children":["Goal"," · ",["$","$L29",null,{"text":"Theorem 1.2 — shadow tomography"}]]}],'
            '["$","span",null,{"className":"h-mh-status h-mh-status-proved","children":"PROVED"}]]}]'
        )
        det = parse_mod.parse_mission_detail(_rsc_html(det_payload), "https://prove2.me/missions/Shadow")
        self.assertEqual(det["outcome"], "proved")
        self.assertEqual(det["goals"], ["Theorem 1.2 — shadow tomography"])
        self.assertEqual(det["goal_ids"]["arxivs"], ["2608.06345"])
        self.assertEqual(det["primary_ids"]["arxivs"], ["2608.06345"])
        self.assertEqual(det["all_ids"]["arxivs"], ["2608.06345", "1509.07127"])

        thm_payload = '["$","span",null,{"className":"h-pedia-status h-pedia-status-proved","children":"Proved"}]'
        self.assertEqual(parse_mod.parse_theorem_detail(_rsc_html(thm_payload), "https://prove2.me/theorems/t1")["outcome"], "proved")

    def test_verify_match_guards_and_public_report_generation(self) -> None:
        empty_ids = {"arxivs": [], "dois": [], "hexagons": [], "openai_paths": [], "gh_repos": []}
        # 1. Exact title + author corroboration (e.g. STOC submission without arXiv ID in mission text).
        ok, reason = matching_mod.verify_match(
            {"id": "m1", "name": "Quantum circuit compilation with constant overhead", "missionType": "ResearchPaper"},
            {"outcome": "proved", "goal_ids": empty_ids, "primary_ids": empty_ids, "all_ids": empty_ids,
             "primary_text": "Zhang, Tan, Kothari, Gosset and Gidney (STOC 2027).",
             "full_text": "Zhang, Tan, Kothari, Gosset and Gidney (STOC 2027)."},
            {"id": "arxiv/2609.39092", "source": "arxiv", "title": "Quantum circuit compilation with constant overhead",
             "authors": ["Chenyi Zhang", "Xinyu Tan", "Robin Kothari"]},
            "exact_title",
        )
        self.assertTrue(ok)
        self.assertTrue(reason.startswith("title+author"))

        # 2. Distinct OpenAI papers (Spherical vs Ising) must NOT cross-match.
        oai_ids = {**empty_ids, "openai_paths": ["preprints/The-free-energy-of-the-spherical-random-perceptron/paper.pdf"]}
        ok_ising, _ = matching_mod.verify_match(
            {"id": "m2", "name": "The free energy of the spherical random perceptron", "missionType": "ResearchPaper"},
            {"outcome": "proved", "goal_ids": empty_ids, "primary_ids": oai_ids, "all_ids": oai_ids,
             "primary_text": "OpenAI spherical random perceptron.", "full_text": "OpenAI spherical random perceptron."},
            {"id": "openai-math/The-free-energy-of-the-Ising-random-perceptron", "source": "openai-math",
             "url": "https://github.com/openai/math/tree/main/preprints/The-free-energy-of-the-Ising-random-perceptron",
             "title": "The free energy of the Ising random perceptron", "authors": ["OpenAI"]},
            "token_overlap",
        )
        self.assertFalse(ok_ising)

        # A paper in parts: a mission on part I does not match part VII.A.
        folder = "preprints/The-arithmetic-tensor-curve-December-30-2026"
        part_ids = {**empty_ids, "openai_paths": [f"{folder}/I/paper.pdf"]}
        for part, expected in (("I", True), ("VII.A", False)):
            ok_part, _ = matching_mod.verify_match(
                {"id": "m2b", "name": "The arithmetic tensor curve I", "missionType": "ResearchPaper"},
                {"outcome": "proved", "goal_ids": empty_ids, "primary_ids": part_ids, "all_ids": part_ids,
                 "primary_text": "OpenAI tensor curve.", "full_text": "OpenAI tensor curve."},
                {"id": f"openai-math/The-arithmetic-tensor-curve__{part}", "source": "openai-math",
                 "url": f"https://github.com/openai/math/tree/main/{folder}/{part}", "title": f"{part}. A part", "authors": ["OpenAI"]},
                "token_overlap",
            )
            self.assertEqual(ok_part, expected, part)

        # 3. OpenAI mission must not match an unrelated non-OpenAI arXiv paper mentioned in References.
        ok_cat, reason_cat = matching_mod.verify_match(
            {"id": "m3", "name": "Catalan’s constant is irrational — OpenAI Lean", "missionType": "ResearchPaper"},
            {"outcome": "proved", "goal_ids": empty_ids, "primary_ids": empty_ids,
             "all_ids": {**empty_ids, "arxivs": ["2609.04176"]}, "primary_text": "OpenAI Lean proof.", "full_text": "Ref: 2609.04176."},
            {"id": "arxiv/2609.04176", "source": "arxiv", "title": "Catalan's constant is irrational", "authors": ["Jane Doe"]},
            "qualified_title",
        )
        self.assertFalse(ok_cat)
        self.assertEqual(reason_cat, "openai_mission_non_openai_record")

        # 4. Public proved match produces audited Prove2Me reproduction report and strips ?invite=1 from formalizations.
        rep = reports_mod.public_match_to_reproduction_report(
            "arxiv/2608.06345",
            {"id": "u1", "name": "Shadow Tomography", "url": "https://prove2.me/missions/Shadow_Tomography",
             "audited": True, "theoremCount": 53, "contributorCount": 13, "captain": "Iris Ye"},
            {"url": "https://prove2.me/missions/Shadow_Tomography", "outcome": "proved",
             "goal_statuses": ["PROVED"], "goals": ["Theorem 1.2"]},
        )
        self.assertEqual(rep["outcome"], "reproduced")
        self.assertTrue(rep["mark_verified"])
        self.assertEqual(rep["metrics"]["audited"], True)
        self.assertEqual(rep["metrics"]["theorems"], 53)
        self.assertEqual(rep["metrics"]["contributors"], 13)
        self.assertEqual(rep["metrics"]["captain"], "Iris Ye")
        self.assertEqual(rep["metrics"]["goal_titles"], ["Theorem 1.2"])
        self.assertEqual(
            urls_mod.merge_formalizations_list(["https://prove2.me/missions/Shadow_Tomography?invite=1"], "https://prove2.me/missions/Shadow_Tomography"),
            ["https://prove2.me/missions/Shadow_Tomography"],
        )

    def test_backfill_preverification_rejects_background_citations(self) -> None:
        mission = {
            "id": "m-goldbach",
            "name": "Every Odd Number Greater Than 1 is the Sum of at Most Five Primes",
            "missionType": "ResearchPaper",
            "url": "https://prove2.me/missions/Every_Odd_Number_Greater_Than_1_is_the_Sum_of_at_Most_Five_Primes",
        }
        ids = {"arxivs": ["1201.6656", "1312.7748"], "dois": [], "hexagons": [], "openai_paths": [], "gh_repos": []}
        empty_ids = {"arxivs": [], "dois": [], "hexagons": [], "openai_paths": [], "gh_repos": []}
        detail = {
            "url": mission["url"],
            "outcome": "proved",
            "goal_ids": empty_ids,
            "primary_ids": ids,
            "all_ids": ids,
            "primary_text": "Formalizes Terence Tao's 2012 paper (arXiv:1201.6656); Helfgott later proved the ternary Goldbach conjecture (arXiv:1312.7748).",
            "full_text": "Formalizes Terence Tao's 2012 paper (arXiv:1201.6656); Helfgott later proved the ternary Goldbach conjecture (arXiv:1312.7748).",
        }
        tao_rec = {
            "id": "arxiv/1201.6656",
            "source": "arxiv",
            "title": "Every odd number greater than 1 is the sum of at most five primes",
            "authors": ["Terence Tao"],
        }
        helfgott_rec = {
            "id": "arxiv/1312.7748",
            "source": "arxiv",
            "title": "The ternary Goldbach conjecture is true",
            "authors": ["Harald Andres Helfgott"],
        }
        ok_tao, _ = matching_mod.verify_match(mission, detail, tao_rec, "detail_arxiv")
        ok_helf, _ = matching_mod.verify_match(mission, detail, helfgott_rec, "detail_arxiv")
        self.assertTrue(ok_tao)
        self.assertFalse(ok_helf)

    def test_long_uuid_mission_url_uses_untruncated_name_and_year_guard_blocks_predecessor(self) -> None:
        long_name = "A" * 160 + " Final Theorem"
        reports = reports_mod.mission_to_reproduction_reports(
            {
                "id": "0207574b-726e-468d-ab32-e32578652546",
                "name": long_name,
                "status": "Proved",
                "visibility": "public",
                "goals": [{"theorem_id": "t1", "status": "Proved"}],
            },
            [{"type": "paper", "url": "https://arxiv.org/abs/2608.06345"}],
            [],
        )
        self.assertEqual(len(reports), 1)
        self.assertNotIn("…", reports[0]["artifact_url"])
        self.assertNotIn("%E2%80%A6", reports[0]["artifact_url"])
        self.assertTrue(reports[0]["artifact_url"].endswith("Final_Theorem"))
        self.assertTrue(reports[0]["metrics"]["mission_name"].endswith("…"))

        empty = {"arxivs": [], "dois": [], "hexagons": [], "openai_paths": [], "gh_repos": []}
        ok, reason = matching_mod.verify_match(
            {"id": "m-jepa", "name": "Platonic Representation Theorem for JEPAs (Balestriero–LeCun 2026)", "missionType": "ResearchPaper"},
            {
                "outcome": "proved",
                "goal_ids": empty,
                "primary_ids": {**empty, "arxivs": ["2405.07987"]},
                "all_ids": {**empty, "arxivs": ["2405.07987"]},
                "primary_text": "Builds on the Platonic Representation Hypothesis (arXiv:2405.07987).",
                "full_text": "Builds on the Platonic Representation Hypothesis (arXiv:2405.07987).",
            },
            {
                "id": "arxiv/2405.07987",
                "source": "arxiv",
                "title": "The Platonic Representation Hypothesis",
                "authors": ["Minyoung Huh", "Brian Cheung", "Tongzhou Wang", "Phillip Isola"],
                "published": "2024-05-13",
            },
            "detail_arxiv",
        )
        self.assertFalse(ok)
        self.assertTrue(reason.startswith("mission_year_conflict:"))

    def test_select_backfill_batch_advances_across_days_and_skips_freshly_cached_misses(self) -> None:
        import datetime as dt
        import tempfile

        missions = [{"id": f"m{i}", "url": f"https://prove2.me/missions/Mission_{i}"} for i in range(10)]
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td)
            day1 = matching_mod.select_backfill_batch(missions, 4, cache_dir=cdir, today=dt.date(2026, 12, 21))
            day2 = matching_mod.select_backfill_batch(missions, 4, cache_dir=cdir, today=dt.date(2026, 12, 22))
            self.assertEqual(len(day1), 4)
            self.assertEqual(len(day2), 4)
            self.assertNotEqual([m["id"] for m in day1], [m["id"] for m in day2])

            (cdir / "mission").mkdir(parents=True, exist_ok=True)
            for m in missions[:6]:
                cp = client_mod._mission_detail_cache_path(m["url"], cache_dir=cdir)
                assert cp is not None
                cp.write_text("{}")
            picked = matching_mod.select_backfill_batch(missions, 4, cache_dir=cdir, today=dt.date(2026, 12, 21))
            self.assertEqual(sorted(m["id"] for m in picked), ["m6", "m7", "m8", "m9"])

    def test_prune_stale_prove2me_missions_keeps_emitted_and_skips_empty_or_dry_run(self) -> None:
        class _FakeResult:
            def __init__(self, rows: list[tuple[str, str]]) -> None:
                self._rows = rows

            def fetchall(self) -> list[tuple[str, str]]:
                return self._rows

        class _FakeCur:
            def __init__(self) -> None:
                self.deleted: list[tuple[str, str]] = []
                self.rowcount = 1

            def __enter__(self) -> _FakeCur:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def execute(self, sql: str, params: list[Any]) -> None:
                if "DELETE FROM open_index.reproductions" in sql:
                    self.deleted.append((params[0], params[1]))

        class _FakeConn:
            def __init__(self) -> None:
                self.cur = _FakeCur()
                self.commits = 0

            def execute(self, sql: str) -> _FakeResult:
                return _FakeResult([
                    ("arxiv/1", "https://prove2.me/missions/Active"),
                    ("arxiv/2", "https://prove2.me/missions/Reopened"),
                ])

            def cursor(self) -> _FakeCur:
                return self.cur

            def commit(self) -> None:
                self.commits += 1

        conn = _FakeConn()
        self.assertEqual(persist_mod._prune_stale_prove2me_missions(conn, set(), dry_run=False), 0)
        self.assertEqual(persist_mod._prune_stale_prove2me_missions(conn, {("arxiv/1", "https://prove2.me/missions/Active")}, dry_run=True), 0)
        pruned = persist_mod._prune_stale_prove2me_missions(conn, {("arxiv/1", "https://prove2.me/missions/Active")}, dry_run=False)
        self.assertEqual(pruned, 1)
        self.assertEqual(conn.cur.deleted, [("arxiv/2", "https://prove2.me/missions/Reopened")])
        self.assertEqual(conn.commits, 1)

    def test_backfill_formalized_arxiv_preserves_adapts_relationship_and_same_group(self) -> None:
        from unittest import mock

        class _Res:
            def __init__(self, rows: list[Any]) -> None:
                self._rows = rows

            def fetchall(self) -> list[Any]:
                return self._rows

        class _Cur:
            def __init__(self) -> None:
                self.repro_inserts: list[list[Any]] = []
                self.record_updates: list[list[Any]] = []
                self.rowcount = 1

            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def execute(self, sql: str, params: list[Any]) -> None:
                if "INSERT INTO open_index.reproductions" in sql:
                    self.repro_inserts.append(list(params))
                elif "formalized_by" in sql:
                    self.record_updates.append(list(params))

        class _Conn:
            def __init__(self) -> None:
                self.cur = _Cur()

            def execute(self, sql: str, params: Any = None) -> _Res:
                if "r.record->'formalizes'" in sql:
                    return _Res([(
                        "palomar/PAL-1",
                        "palomar",
                        "Variant proof",
                        "https://palomar-registry.org/entries/PAL-1",
                        True,
                        "2026-10-01",
                        [{"identifier": "arXiv:2401.00001", "relationship": "adapts"}],
                    )])
                if "SELECT id, title FROM open_index.records" in sql:
                    return _Res([("arxiv/2401.00001", "Original Paper")])
                return _Res([])

            def cursor(self) -> _Cur:
                return self.cur

        class _FakeResolver:
            def same_group(self, a: str, b: str) -> bool:
                return a == "palomar/PAL-1" and b == "arxiv/2401.00001"

        conn = _Conn()
        captured_cits: list[dict[str, Any]] = []
        with mock.patch.object(store, "conn", return_value=conn), \
             mock.patch.object(backfill, "promote_arxiv_targets", return_value=[]), \
             mock.patch.object(resolver_mod, "load_resolver", return_value=_FakeResolver()), \
             mock.patch.object(citation_db, "upsert_citations", side_effect=lambda rows, **kw: (captured_cits.extend(rows), len(rows))[1]):
            rc = backfill.backfill_formalized_arxiv(limit=10, dry_run=False)
        self.assertEqual(rc, 0)
        # Adaptation must NOT mark original record formalized/verified, nor emit outcome='reproduced'/verified=True.
        self.assertEqual(conn.cur.record_updates[0][:4], [False, False, False, False])
        self.assertEqual(len(conn.cur.repro_inserts), 1)
        self.assertEqual(conn.cur.repro_inserts[0][5], "partial")
        self.assertFalse(conn.cur.repro_inserts[0][7])
        # Citation edge preserves relation='adapts' and computed same_group=True.
        self.assertEqual(len(captured_cits), 1)
        self.assertEqual(captured_cits[0]["relation"], "adapts")
        self.assertTrue(captured_cits[0]["same_group"])

    def test_persist_reports_upserts_repros_and_patches_records_and_entries(self) -> None:
        from psycopg.types.json import Jsonb

        class _Res:
            def __init__(self, rows: list[Any]) -> None:
                self._rows = rows

            def fetchall(self) -> list[Any]:
                return self._rows

        class _Cur:
            def __init__(self) -> None:
                self.repro_batches: list[list[Any]] = []
                self.entry_batches: list[list[Any]] = []
                self.record_batches: list[list[Any]] = []
                self.rowcount = 1

            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def execute(self, sql: str, params: list[Any]) -> None:
                if "INSERT INTO open_index.reproductions" in sql:
                    self.repro_batches.append(list(params))
                elif "UPDATE open_index.entries" in sql:
                    self.entry_batches.append(list(params))
                elif "UPDATE open_index.records" in sql:
                    self.record_batches.append(list(params))

        entry = {
            "key": "2601.00001",
            "source": "arxiv",
            "title": "A formally proved theorem",
            "url": "https://arxiv.org/abs/2601.00001",
            "authors": ["A. Author"],
            "added": "2026-01-02",
        }
        rec = {
            "id": "arxiv/2601.00001",
            "source": "arxiv",
            "title": "A formally proved theorem",
            "url": "https://arxiv.org/abs/2601.00001",
            "formalizations": ["https://prove2.me/missions/Test_Mission?invite=1"],
        }

        class _Conn:
            def __init__(self) -> None:
                self.cur = _Cur()

            def execute(self, sql: str, params: Any = None) -> _Res:
                if "FROM open_index.reproductions" in sql:
                    return _Res([])
                if "FROM open_index.entries" in sql:
                    return _Res([("arxiv/2601.00001", 3, entry)])
                if "FROM open_index.records" in sql:
                    return _Res([("arxiv/2601.00001", False, False, rec)])
                return _Res([])

            def cursor(self) -> _Cur:
                return self.cur

        rep = reports_mod.public_match_to_reproduction_report(
            "arxiv/2601.00001",
            {"id": "m-1", "name": "Test Mission", "url": "https://prove2.me/missions/Test_Mission"},
            {"url": "https://prove2.me/missions/Test_Mission", "outcome": "proved", "goal_statuses": ["PROVED"], "goals": ["Main"]},
        )
        conn = _Conn()
        synced, rec_p, ent_p = persist_mod._persist_reports(conn, [rep], dry_run=False)
        self.assertEqual((synced, rec_p, ent_p), (1, 1, 1))
        self.assertIsInstance(conn.cur.repro_batches[0][5][0], Jsonb)
        self.assertEqual(conn.cur.record_batches[0][2][0].obj["formalizations"], ["https://prove2.me/missions/Test_Mission"])
        self.assertTrue(conn.cur.record_batches[0][2][0].obj["verified"])
        self.assertTrue(conn.cur.entry_batches[0][2][0].obj["formalized"])


if __name__ == "__main__":
    unittest.main()
