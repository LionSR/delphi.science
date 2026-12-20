#!/usr/bin/env python3
"""Unit tests for indexer/prove2me.py (Prove2me Lean 4 verification and discrepancy adapter)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import prove2me as P  # noqa: E402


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
        reports = P.mission_to_reproduction_reports(mission, resources, milestones, environments=envs)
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
        reports = P.mission_to_reproduction_reports(mission, [], milestones, milestone_histories=histories)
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
            P.mission_to_reproduction_reports(private, [{"type": "paper", "url": "https://arxiv.org/abs/2501.00001"}], []),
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
        reports = P.mission_to_reproduction_reports(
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


if __name__ == "__main__":
    unittest.main()
