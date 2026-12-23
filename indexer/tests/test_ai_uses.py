from __future__ import annotations

import unittest

from delphi.ai_ack.uses import AI_USES, classify_ai_uses, needs_llm_review, normalize_ai_uses


class AiUsesClassifierTests(unittest.TestCase):
    def test_normalize_ai_uses_orders_and_filters_unknown(self) -> None:
        self.assertEqual(
            normalize_ai_uses(["writing", "reasoning", "bogus", "reasoning", "code"]),
            ["reasoning", "code", "writing"],
        )

    def test_classifies_multi_label_scientific_declarations(self) -> None:
        self.assertEqual(
            classify_ai_uses("AI assistants assisted with mathematical proof checking, numerical verification, Lean 4 finite certification, LaTeX transcription."),
            ["reasoning", "code", "writing", "formalization"],
        )
        self.assertEqual(
            classify_ai_uses("ChatGPT was used to generate the schematic illustration in Fig. 1 and to search the literature for related work."),
            ["code", "literature"],
        )
        self.assertEqual(
            classify_ai_uses("During the preparation of this work the author used AI to improve the wording and presentation."),
            ["writing"],
        )

    def test_respects_negated_clauses_and_inline_exclusions(self) -> None:
        self.assertEqual(
            classify_ai_uses("Claude was used for grammar polishing and LaTeX formatting, not for proofs or calculations."),
            ["writing"],
        )
        self.assertEqual(
            classify_ai_uses("We used ChatGPT for editing. No AI was used for derivations, proofs, or code."),
            ["writing"],
        )
        self.assertEqual(
            classify_ai_uses("All proofs and calculations were performed entirely by the authors; AI assisted only with phrasing."),
            ["writing"],
        )
        self.assertEqual(
            classify_ai_uses("Results and proofs obtained without AI; AI used only for language polishing."),
            ["writing"],
        )
        self.assertEqual(
            classify_ai_uses("AI tools were used to assist the automation of computational codes."),
            ["code"],
        )
        # Harness/product names like "Claude Code" and non-prose phrases like "writing code" / "Lean proofs were written" must not false-trigger.
        self.assertEqual(
            classify_ai_uses("The Lean proofs were written by Claude Opus 5.5 (Anthropic) in Claude Code."),
            ["reasoning", "formalization"],
        )
        self.assertEqual(
            classify_ai_uses("We acknowledge the use of Claude Code, primarily with Opus 5.5, for writing code used in the simulations."),
            ["code"],
        )
        self.assertEqual(
            classify_ai_uses("The project was carried out with Claude (Anthropic) through the Claude Code environment."),
            [],
        )
        self.assertEqual(
            classify_ai_uses(
                "Mathematical and cryptographic proof note drafted and formalized in Lean 4 by Claude in anthropics/crypto-notes."
            ),
            ["reasoning", "writing", "formalization"],
        )
        self.assertEqual(
            classify_ai_uses("Mathematical and cryptographic proof note drafted by Claude in anthropics/crypto-notes."),
            ["reasoning", "writing"],
        )

    def test_flags_negated_and_unmatched_quotes_for_llm_review(self) -> None:
        self.assertTrue(needs_llm_review("Used only for editing, not for proofs.", ["writing"]))
        self.assertTrue(needs_llm_review("ChatGPT helped explore ideas throughout the work.", []))
        self.assertFalse(needs_llm_review("Text declaration: Primarily AI-generated.", []))
        self.assertFalse(needs_llm_review("Claude assisted with Lean 4 formalization and Python plotting scripts.", ["code", "formalization"]))
        self.assertEqual(len(AI_USES), 5)


if __name__ == "__main__":
    unittest.main()
