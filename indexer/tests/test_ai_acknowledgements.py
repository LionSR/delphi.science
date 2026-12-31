"""Offline unit tests for indexer/ai_acknowledgements.py (V2 llm-zoo versioned catalog)."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock


import delphi.ai_ack.arxiv as arxiv_mod
import delphi.ai_ack.cache as cache_mod
import delphi.ai_ack.catalog as catalog
import delphi.ai_ack.extract as extract_mod
import delphi.ai_ack.github_signals as github_signals
import delphi.ai_ack.lab_registries as lab_registries
import delphi.ai_ack.persist as persist_mod
import delphi.ai_ack.registries as registries
import delphi.core as CC
import delphi.core.inspire as inspire
import delphi.index.consolidate as consolidate
import delphi.sources as S


class TestDeclaredModelNormalization(unittest.TestCase):
    def test_strips_non_ai_software_and_normalizes_models(self) -> None:
        provs, mids, mods = catalog.normalize_declared_models([
            "Python",
            "SymPy",
            "SageMath",
            "Lean 4",
            "Mathlib",
            "python-flint with Arb",
            "GPT-6 Astra (ChatGPT Pro mode)",
            "Claude Opus 5.5 (effort max: this pdfLaTeX form)",
            "Gemini 4 Neon (extra high effort)",
            "Codex",
        ])
        self.assertEqual(provs, ["openai", "anthropic", "google"])
        self.assertIn("gpt-6-astra", mids)
        self.assertIn("claude-opus-5.5", mids)
        self.assertIn("gemini-4-neon", mids)
        self.assertIn("codex", mids)
        self.assertIn("GPT-6 Astra", mods)
        self.assertIn("Claude Opus 5.5", mods)
        self.assertIn("Gemini 4 Neon", mods)
        self.assertIn("Codex", mods)
        for tool in ("Python", "SymPy", "SageMath", "Lean 4", "Mathlib"):
            self.assertNotIn(tool, mods)

    def test_llm_zoo_aliases_and_versions(self) -> None:
        provs, mids, mods = catalog.normalize_declared_models([
            "claude-opus-5-5",
            "Astra 6.3",
            "Gemini Neon 4",
            "GLM-5.4",
            "MiniMax-M4",
            "Kimi K3.1 Pro",
            "Qwen 4 Max",
            "Muse Spark 1.3",
            "o3-pro",
        ])
        self.assertEqual(
            provs,
            ["openai", "anthropic", "google", "moonshot", "alibaba", "glm", "minimax", "meta"],
        )
        for expected in (
            "claude-opus-5.5",
            "gpt-6.3-astra",
            "gemini-4-neon",
            "glm-5.4",
            "minimax-m4",
            "kimi-k3.1-pro",
            "qwen4-max",
            "muse-spark-1.3",
            "o3-pro",
        ):
            self.assertIn(expected, mids)
        self.assertNotIn("o3", mids)
        self.assertNotIn("gpt-6-astra", mids)
        self.assertIn("GPT-6.3 Astra", mods)
        self.assertIn("Claude Opus 5.5", mods)
        self.assertIn("GLM-5.4", mods)

    def test_expand_index_model_ids_adds_parent_families(self) -> None:
        expanded = catalog.expand_index_model_ids(["gpt-6.3-astra", "claude-opus-5.5", "codex"])
        self.assertIn("gpt-6.3-astra", expanded)
        self.assertIn("gpt-6", expanded)
        self.assertIn("claude-opus-5.5", expanded)
        self.assertIn("claude-opus", expanded)
        self.assertIn("codex", expanded)

    def test_drops_generic_other_when_real_lab_present(self) -> None:
        provs, mids, _ = catalog.normalize_declared_models(["GPT-6.2 Astra", "Cursor", "Python"])
        self.assertEqual(provs, ["openai"])
        self.assertIn("gpt-6.2-astra", mids)
        self.assertIn("cursor", mids)

    def test_keeps_other_when_only_harness_present(self) -> None:
        provs, mids, mods = catalog.normalize_declared_models(["Cursor", "Bolzano"])
        self.assertEqual(provs, ["other"])
        self.assertEqual(mids, ["bolzano", "cursor"])
        self.assertEqual(mods, ["Bolzano", "Cursor"])

    def test_gpt_ada_and_claude_5_6_extraction(self) -> None:
        hit = extract_mod.extract_from_sections([
            (
                "Acknowledgements",
                "The results in this manuscript were obtained with the extensive assistance of GPT-Ada, "
                "the first model in the OpenAI Voyager program.",
            )
        ])
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["openai"])
        self.assertEqual(hit["ai_model_ids"], ["gpt-ada"])
        self.assertEqual(hit["ai_models"], ["GPT-Ada"])

        provs, mids, mods = catalog.normalize_declared_models(["Claude Opus 5.6", "Claude Sonnet 5.6"])
        self.assertEqual(provs, ["anthropic"])
        self.assertEqual(mids, ["claude-opus-5.6", "claude-sonnet-5.6"])
        self.assertEqual(mods, ["Claude Opus 5.6", "Claude Sonnet 5.6"])

    def test_anthropic_science_extracts_models_per_sentence_despite_negation_elsewhere(self) -> None:
        html_doc = (
            "<html><body><article>"
            "<p>I opened up Claude Code on our supercomputer and asked Claude Opus 5.5 to build the solver.</p>"
            "<p>This would have taken years without AI.</p>"
            "<p>Later I prompted Claude Fable 5.1 on the geometry duality.</p>"
            "</article></body></html>"
        )
        with mock.patch.object(CC, "cached_text", return_value=html_doc):
            out = lab_registries._extract_anthropic_science(
                {"title": "Will Claude discover dark matter?", "summary": "Guest post.", "url": "https://www.anthropic.com/research/test-dark-matter"},
                "test-dark-matter",
                allow_network=True,
                today="2026-12-23",
            )
        self.assertEqual(out["ai_providers"], ["anthropic"])
        self.assertEqual(out["ai_model_ids"], ["claude-fable-5.1", "claude-opus-5.5", "claude-code"])
        self.assertEqual(out["ai_models"], ["Claude Fable 5.1", "Claude Opus 5.5", "Claude Code"])


class TestFreeTextExtraction(unittest.TestCase):
    def test_texra_is_a_harness_even_when_a_model_is_also_named(self) -> None:
        providers, ids, _ = catalog.normalize_declared_models(
            ["TeXRA", "texra.ai", "GPT-5.6 Sol"]
        )
        self.assertEqual(providers, ["openai"])
        self.assertEqual(ids, ["gpt-5.6-sol", "texra"])
        for suffix in ("", " with GPT-5.6"):
            hit = extract_mod.extract_from_sections(
                [
                    (
                        "Use of AI",
                        f"The proofs were produced by AI agents using TeXRA{suffix}.",
                    )
                ]
            )
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertIn("texra", hit["ai_model_ids"])

    def test_arxiv_html_use_of_ai_section(self) -> None:
        page = """
        <!DOCTYPE html><html><body>
        <article>
          <h2>1 Introduction</h2>
          <p>We study spectral gaps.</p>
          <h2>Use of AI</h2>
          <p>The authors used the large language models GPT-6 Astra and GPT-6.1 Sol from OpenAI
          and Claude Opus 5.5 and Claude Fable 5.1 from Anthropic in preparing this paper.
          The authors verified every proof.</p>
          <section class="ltx_bibliography">
            <h2>References</h2>
            <ul class="ltx_biblist">
              <li class="ltx_bibitem">DeepSeek-R1 technical report and Gemini 4 benchmark.</li>
            </ul>
          </section>
        </article>
        </body></html>
        """
        sections = extract_mod.html_to_sections(page)
        hit = extract_mod.extract_from_sections(sections)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["openai", "anthropic"])
        self.assertIn("gpt-6-astra", hit["ai_model_ids"])
        self.assertIn("gpt-6.1-sol", hit["ai_model_ids"])
        self.assertIn("claude-opus-5.5", hit["ai_model_ids"])
        self.assertIn("claude-fable-5.1", hit["ai_model_ids"])
        self.assertIn("GPT-6 Astra", hit["ai_models"])
        self.assertIn("Claude Opus 5.5", hit["ai_models"])
        self.assertNotIn("deepseek", hit["ai_providers"])
        self.assertNotIn("google", hit["ai_providers"])
        self.assertIn("GPT-6 Astra", hit["quote"])

    def test_free_text_human_aliases_and_specific_versions(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>We used Anthropic's Opus 5.5, OpenAI's o3-pro and Astra 6.3, plus Gemini Neon 4
        and Zhipu's GLM-5.4 via Claude Code for formalization assistance.</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["openai", "anthropic", "google", "glm"])
        for mid in ("claude-opus-5.5", "claude-code", "o3-pro", "gpt-6.3-astra", "gemini-4-neon", "glm-5.4"):
            self.assertIn(mid, hit["ai_model_ids"])
        self.assertNotIn("o3", hit["ai_model_ids"])
        self.assertNotIn("claude", hit["ai_model_ids"])

    def test_rejects_person_name_collisions_for_claude(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>We thank Claude Shannon's foundational work, Claude Chevalley, Jean-Claude,
        Claude Cohen-Tannoudji, and our colleague Claude for helpful discussions on quantum optics.</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNone(hit)

    def test_accepts_bare_claude_with_ai_context_in_ack(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>We thank Anthropic's Claude and OpenAI's Codex for assistance with the Lean 4 formalization.</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["openai", "anthropic"])
        self.assertIn("codex", hit["ai_model_ids"])
        self.assertIn("claude", hit["ai_model_ids"])

    def test_rejects_gemini_observatory_and_greek_aristotle(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>Based on observations obtained at the international Gemini Observatory (Gemini North and Gemini-S).
        As Aristotle argued in his Physics, motion requires a mover. We also consulted the Codex Leicester.
        Our estimator achieves the minimax theorem bound and improves the generalized linear model (GLM) loss.</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNone(hit)

    def test_accepts_harmonic_aristotle_with_lean(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>Parts of the Lean 4 formalization were completed with the help of Aristotle (Harmonic).</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["harmonic"])
        self.assertEqual(hit["ai_model_ids"], ["aristotle"])
        self.assertEqual(hit["ai_models"], ["Aristotle"])

    def test_rejects_explicit_negation_and_funding_only(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>This work was funded by a Google Research Scholar Award and an OpenAI grant.
        No generative AI, ChatGPT, Claude, or Gemini tools were used in preparing this paper.</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNone(hit)

    def test_rejects_ml_benchmark_evaluation_in_body(self) -> None:
        page = """
        <html><body>
        <h2>3 Experiments</h2>
        <p>We evaluate GPT-4o, Claude 3.5 Sonnet, and Gemini 2.5 Pro on our math benchmark.
        Our method outperforms GPT-4o by 4.2 points.</p>
        </body></html>
        """
        hit = extract_mod.extract_from_sections(extract_mod.html_to_sections(page), is_ml_paper=True)
        self.assertIsNone(hit)

    def test_tex_source_extraction_strips_bibliography(self) -> None:
        tex = r"""
        \section{Introduction}
        Main theorem.
        \begin{acknowledgements}
        We used Gemini 4 Neon and DeepSeek-R1 to check intermediate algebraic steps.
        \end{acknowledgements}
        \begin{thebibliography}{9}
        \bibitem{x} OpenAI, GPT-4 Technical Report, 2023.
        \end{thebibliography}
        """
        hit = extract_mod.extract_from_sections(extract_mod.tex_to_sections(tex))
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["google", "deepseek"])
        self.assertIn("gemini-4-neon", hit["ai_model_ids"])
        self.assertIn("deepseek-r1", hit["ai_model_ids"])
        self.assertNotIn("openai", hit["ai_providers"])

    def test_palomar_ignores_reviewer_models(self) -> None:
        pal_cache = {
            "PALOMAR-2026-11-12-000007": {
                "id": "PALOMAR-2026-11-12-000007",
                "abstract": "A Lean 4 formalization of Hilton-Zhao's graph theorem.",
                "review": {"reviewer_models": ["codex:gpt-6-sol"]},
            }
        }
        rec = {"id": "palomar/PALOMAR-2026-11-12-000007", "source": "palomar", "url": "https://example.com"}
        res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache=pal_cache, allow_network=False)
        self.assertIsNone(res)

    def test_exact_case_github_and_palomar_readme_cache_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp)
            gh_dir = cache_root / "github-files"
            gh_dir.mkdir(parents=True, exist_ok=True)
            raw_url = "https://raw.githubusercontent.com/AndrewVSutherland/Alpoge-Claude/abc123/README.md"
            key = hashlib.sha256(raw_url.encode("utf-8")).hexdigest()[:24]
            (gh_dir / key).write_text(
                "# Formalization\n\nThis Lean 4 proof was built with Claude Opus 5.5 and Claude Code.\n",
                encoding="utf-8",
            )
            pal_cache = {
                "PALOMAR-2026-12-01-000042": {
                    "id": "PALOMAR-2026-12-01-000042",
                    "abstract": "A formal proof in Lean 4.",
                    "source": {
                        "repository": "https://github.com/AndrewVSutherland/Alpoge-Claude",
                        "commit": "abc123",
                    },
                }
            }
            rec = {"id": "palomar/PALOMAR-2026-12-01-000042", "source": "palomar", "url": "https://example.com"}
            with mock.patch.object(CC, "CACHE", cache_root):
                res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache=pal_cache, allow_network=False)
            self.assertIsNotNone(res)
            assert res is not None
            self.assertEqual(res["ai_providers"], ["anthropic"])
            self.assertIn("claude-opus-5.5", res["ai_model_ids"])
            self.assertIn("claude-code", res["ai_model_ids"])
            self.assertEqual(res["ai_acknowledgement"]["source"], "readme")

    def test_hexagon_provenance_fallback_when_tools_empty(self) -> None:
        hex_cache = {
            "2610.00334": {
                "identifier": "2610.00334",
                "tools": [],
                "provenance": (
                    "Text declaration: Primarily AI-generated.\n"
                    "Additional provenance: The research was directed by the author with substantial assistance "
                    "from GPT-6 Astra (OpenAI). OpenAI Codex assisted packaging."
                ),
            }
        }
        rec = {"id": "hexagon/2610.00334", "source": "hexagon", "url": "https://hexagonmath.org/abs/2610.00334"}
        res = registries.extract_for_non_arxiv_record(rec, hex_cache=hex_cache, pal_cache={}, allow_network=False)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_providers"], ["openai"])
        self.assertIn("gpt-6-astra", res["ai_model_ids"])
        self.assertIn("codex", res["ai_model_ids"])
        self.assertIn("GPT-6 Astra", res["ai_models"])
        self.assertIn("Codex", res["ai_models"])
        self.assertEqual(res["ai_acknowledgement"]["source"], "hexagon_provenance")
        self.assertEqual(res["ai_disclosure"], "declared")


class TestThreeStateAiDisclosure(unittest.TestCase):
    def test_explicit_no_ai_in_acknowledgements_captures_quote(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>This work was funded by a Google Research Scholar Award.
        No generative AI, ChatGPT, Claude, or Gemini tools were used in preparing this paper.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "explicit_none")
        self.assertEqual(res["ai_providers"], [])
        self.assertIn("No generative AI", res["quote"])
        self.assertEqual(res["section"], "Acknowledgements")

    def test_explicit_no_ai_concise_none_in_ai_disclosure_heading(self) -> None:
        page = """
        <html><body>
        <h2>AI Disclosure</h2>
        <p>None.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "explicit_none")
        self.assertEqual(res["quote"], "None.")

    def test_generic_positive_ai_disclosure_without_named_lab(self) -> None:
        page = """
        <html><body>
        <h2>Use of Generative AI</h2>
        <p>The authors used large language models to polish the English exposition and check typos.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["other"])
        self.assertIn("large language models", res["quote"])

    def test_partial_negation_with_exception_prefers_declared_not_explicit_none(self) -> None:
        page = """
        <html><body>
        <h2>AI Disclosure</h2>
        <p>No AI was used to generate proofs, except for grammar checking with large language models.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertNotEqual(res["ai_disclosure"], "explicit_none")

    def test_compound_exception_with_named_models_extracts_declared_models(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>No generative AI was used in writing the main text of the paper except Gemini and Claude to generate the figures.
        Claude was used to review some background materials in the appendix.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["anthropic", "google"])

    def test_mixed_section_positive_and_negative_prefers_declared(self) -> None:
        page = """
        <html><body>
        <h2>Declaration of Generative AI and AI-assisted technologies in the writing process</h2>
        <p>During the preparation of this work, the author did not use any generative AI or AI-assisted technologies in the research and concept.
        The author take full responsibility for the content of the publication.
        The author use AI assistant for structuring the manuscript only in latex.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["other"])

    def test_research_field_mention_of_llm_assisted_is_not_generic_declared(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>Open access to benchmarks and reference results is essential for transparent and cumulative progress
        in LLM-assisted quantum software development, and this work would not have been possible without those contributions.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "none_found")

    def test_adjacent_paragraph_ai_heading_enables_bare_gemini_extraction(self) -> None:
        page = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>Declaration of Generative AI and AI-assisted technologies in the writing process</p>
        <p>During the preparation of this work the authors used Gemini (Google) in order to improve the English language expression.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["google"])

    def test_axiomprover_in_ai_disclosure_matches_axiom(self) -> None:
        page = """
        <html><body>
        <h2>Declaration of generative AI and AI-assisted technologies in the manuscript preparation process</h2>
        <p>As described in the preceding Appendix, AxiomProver (an AI tool under development) was used to produce a formal proof of Theorem 1.1. The paper was written without AI.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["axiom"])
        self.assertIn("axiomprover", res["ai_model_ids"])

    def test_hexagon_mixed_provenance_never_marks_explicit_none(self) -> None:
        hex_cache = {
            "2612.02384": {
                "identifier": "2612.02384",
                "tools": [],
                "provenance": (
                    "Text declaration: A mix of human-written and AI-generated.\n"
                    "Additional provenance: The results of this paper emerged primarily from sustained and intensive "
                    "interactions between the authors and a large language model (LLM). "
                    "(1) Earlier work was carried out without the assistance of an LLM."
                ),
            }
        }
        rec = {"id": "hexagon/2612.02384", "source": "hexagon", "origin": "ai-generated", "url": "https://hexagonmath.org/abs/2612.02384"}
        res = registries.extract_for_non_arxiv_record(rec, hex_cache=hex_cache, pal_cache={}, allow_network=False)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["other"])

    def test_date_windows_splits_full_year_into_bounded_chunks(self) -> None:
        wins = inspire.date_windows("2026-01-01", "2026-08-01", chunk_days=62)
        self.assertEqual(wins[0][0], "2026-01-01")
        self.assertEqual(wins[-1][1], "2026-08-01")
        self.assertGreaterEqual(len(wins), 3)
        for i in range(len(wins) - 1):
            self.assertEqual(wins[i][1], wins[i + 1][0])

    def test_rejects_narrow_task_scoped_negations_as_explicit_none(self) -> None:
        # Methods section negating only dataset construction
        methods_page = """
        <html><body>
        <h2>2 Methods</h2>
        <p>We did not use AI to construct the dataset for this study.</p>
        </body></html>
        """
        r1 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(methods_page))
        self.assertIsNotNone(r1)
        assert r1 is not None
        self.assertEqual(r1["ai_disclosure"], "none_found")

        # AI disclosure section negating only figure generation
        fig_page = """
        <html><body>
        <h2>AI Disclosure</h2>
        <p>No AI tools were used to generate the figures.</p>
        </body></html>
        """
        r2 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(fig_page))
        self.assertIsNotNone(r2)
        assert r2 is not None
        self.assertEqual(r2["ai_disclosure"], "none_found")

        # Whole-manuscript denial that also mentions figures remains explicit_none
        whole_page = """
        <html><body>
        <h2>AI Disclosure</h2>
        <p>The author declares that no generative AI or AI-assisted technologies were used to write the manuscript or to generate figures or analytical results.</p>
        </body></html>
        """
        r3 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(whole_page))
        self.assertIsNotNone(r3)
        assert r3 is not None
        self.assertEqual(r3["ai_disclosure"], "explicit_none")

    def test_zenodo_unreadable_pdf_stays_unchecked_not_none_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp)
            zdir = cache_root / "zenodo"
            pdir = cache_root / "pdf"
            zdir.mkdir(parents=True)
            pdir.mkdir(parents=True)
            zurl = "https://zenodo.org/api/records/1234567"
            purl = "https://zenodo.org/api/records/1234567/files/paper.pdf/content"
            (zdir / hashlib.sha256(zurl.encode()).hexdigest()[:24]).write_text(
                '{"metadata":{"description":"A paper on quantum groups."},"files":[{"key":"paper.pdf","links":{"self":"' + purl + '"}}]}',
                encoding="utf-8",
            )
            (pdir / hashlib.sha256(purl.encode()).hexdigest()[:24]).write_bytes(b"not a valid pdf")
            rec = {"id": "zenodo/1234567", "source": "zenodo", "url": "https://zenodo.org/records/1234567", "summary": "A paper on quantum groups."}
            with mock.patch.object(CC, "CACHE", cache_root), mock.patch.object(cache_mod, "_CACHE_OVERRIDE", None):
                res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache={}, allow_network=False)
            self.assertIsNone(res)

    def test_filter_candidates_by_date_applies_since_and_until(self) -> None:
        pub = {"2601.00001": "2026-01-15", "2607.00002": "2026-07-31", "2608.00003": "2026-08-01", "2612.00004": "2026-12-10"}
        kept = arxiv_mod.filter_candidates_by_date(pub.keys(), pub, since="2026-01-01", until="2026-08-01")
        self.assertEqual(sorted(kept), ["2601.00001", "2607.00002"])

    def test_merge_paper_duplicates_replaces_negative_ack_when_upgraded_to_declared(self) -> None:

        canonical = {
            "id": "arxiv/2612.10001",
            "source": "arxiv",
            "title": "Sample Theorem",
            "ai_disclosure": "explicit_none",
            "ai_acknowledgement": {"source": "arxiv_html", "quote": "No AI was used."},
        }
        dup = {
            "id": "hexagon/2612.10001",
            "source": "hexagon",
            "title": "Sample Theorem",
            "ai_disclosure": "declared",
            "ai_providers": ["openai"],
            "ai_model_ids": ["chatgpt"],
            "ai_models": ["ChatGPT"],
            "ai_acknowledgement": {"source": "hexagon_provenance", "quote": "We used ChatGPT for lemmas."},
        }
        merged = consolidate.merge_paper_duplicates(canonical, [dup])
        self.assertEqual(merged["ai_disclosure"], "declared")
        self.assertEqual(merged["ai_providers"], ["openai"])
        self.assertEqual(merged["ai_acknowledgement"]["quote"], "We used ChatGPT for lemmas.")

        # And if the declared duplicate has no ack, drop the stale negative ack rather than keeping a contradiction
        dup_no_ack = {k: v for k, v in dup.items() if k != "ai_acknowledgement"}
        merged2 = consolidate.merge_paper_duplicates(canonical, [dup_no_ack])
        self.assertEqual(merged2["ai_disclosure"], "declared")
        self.assertNotIn("ai_acknowledgement", merged2)

        # Same check for merge_palomar_into_github
        merged_gh = consolidate.merge_palomar_into_github(canonical, [dup])
        self.assertEqual(merged_gh["ai_disclosure"], "declared")
        self.assertEqual(merged_gh["ai_acknowledgement"]["quote"], "We used ChatGPT for lemmas.")

    def test_body_non_manuscript_negation_does_not_false_positive_explicit_none(self) -> None:
        page = """
        <html><body>
        <h2>2 Method</h2>
        <p>Unlike prior approaches, our numerical solver does not use AI or large language models at runtime.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "none_found")

    def test_body_manuscript_prep_negation_marks_explicit_none(self) -> None:
        page = """
        <html><body>
        <h2>1 Introduction</h2>
        <p>This paper was written entirely without the use of generative AI or large language models.</p>
        </body></html>
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "explicit_none")
        self.assertIn("without the use of generative AI", res["quote"])

    def test_merge_ai_payload_preserves_monotonic_precedence(self) -> None:
        declared_existing = {
            "ai_providers": ["openai"],
            "ai_model_ids": ["gpt-6-astra"],
            "ai_models": ["GPT-6 Astra"],
            "ai_acknowledgement": {"source": "hexagon_tools", "section": "Hexagon tools"},
        }
        merged, changed = persist_mod.merge_ai_payload(declared_existing, {"ai_disclosure": "none_found"})
        self.assertTrue(changed)
        self.assertEqual(merged["ai_disclosure"], "declared")
        self.assertEqual(merged["ai_providers"], ["openai"])

        # Upgrade none_found -> explicit_none -> declared
        m1, c1 = persist_mod.merge_ai_payload({}, {"ai_disclosure": "none_found"})
        self.assertTrue(c1)
        self.assertEqual(m1["ai_disclosure"], "none_found")

        m2, c2 = persist_mod.merge_ai_payload(m1, {
            "ai_disclosure": "explicit_none",
            "ai_acknowledgement": {"source": "arxiv_html", "quote": "No AI was used."},
        })
        self.assertTrue(c2)
        self.assertEqual(m2["ai_disclosure"], "explicit_none")
        self.assertEqual(m2["ai_acknowledgement"]["quote"], "No AI was used.")

        m3, c3 = persist_mod.merge_ai_payload(m2, {
            "ai_disclosure": "declared",
            "ai_providers": ["anthropic"],
            "ai_model_ids": ["claude-opus-5.5"],
            "ai_models": ["Claude Opus 5.5"],
            "ai_acknowledgement": {"source": "arxiv_html", "quote": "We used Claude Opus 5.5."},
        })
        self.assertTrue(c3)
        self.assertEqual(m3["ai_disclosure"], "declared")
        self.assertEqual(m3["ai_acknowledgement"]["quote"], "We used Claude Opus 5.5.")


class TestRound2RecallImprovements(unittest.TestCase):
    def test_parenthetical_claude_models_and_bare_gemini_in_acknowledgements(self) -> None:
        # Regression: 2606.18167
        page1 = """
        <html><body>
        <h2>Acknowledgment</h2>
        <p>The author(s) acknowledge the use of Claude (Sonnet 4.6, Opus 4.6) for code generation and code presentation for a few parts of the codebase.</p>
        </body></html>
        """
        r1 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page1))
        self.assertIsNotNone(r1)
        assert r1 is not None
        self.assertEqual(r1["ai_disclosure"], "declared")
        self.assertEqual(r1["ai_providers"], ["anthropic"])
        self.assertIn("claude-sonnet-4.6", r1["ai_model_ids"])
        self.assertIn("claude-opus-4.6", r1["ai_model_ids"])

        # Regression: 2603.13712
        page2 = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>We acknowledge the use of Gemini to assist in the proof of Theorem III.</p>
        </body></html>
        """
        r2 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page2))
        self.assertIsNotNone(r2)
        assert r2 is not None
        self.assertEqual(r2["ai_disclosure"], "declared")
        self.assertEqual(r2["ai_providers"], ["google"])
        self.assertIn("gemini", r2["ai_model_ids"])

    def test_claude_anthropic_copilot_and_would_like_to_thank(self) -> None:
        # Regression: 2602.05521
        page1 = """
        <html><body>
        <h3>AI statement</h3>
        <p>Claude Anthropic has been used to shorten the proof of Theorem 1.</p>
        </body></html>
        """
        r1 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page1))
        self.assertIsNotNone(r1)
        assert r1 is not None
        self.assertEqual(r1["ai_disclosure"], "declared")
        self.assertEqual(r1["ai_providers"], ["anthropic"])

        # Regression: 2601.20488 (Copilot editing) vs 2602.04072 (Quantum Computing Copilots)
        page2 = """
        <html><body>
        <h2>Acknowledgements</h2>
        <p>Copilot (online version "Smart", 2025) has been used for editing this paper.</p>
        </body></html>
        """
        r2 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page2))
        self.assertIsNotNone(r2)
        assert r2 is not None
        self.assertEqual(r2["ai_disclosure"], "declared")
        self.assertIn("github-copilot", r2["ai_model_ids"])

        page_non_ai = """
        <html><body>
        <h1>Data Verification is the Future of Quantum Computing Copilots</h1>
        <p>We discuss quantum computing copilots for hardware calibration.</p>
        </body></html>
        """
        r_non_ai = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page_non_ai))
        self.assertIsNotNone(r_non_ai)
        assert r_non_ai is not None
        self.assertEqual(r_non_ai["ai_disclosure"], "none_found")

        # Regression: 2602.10141 (Igor Rivin thanking Claude Code without heading)
        page3 = """
        <html><body>
        <h2>3 Closing remarks</h2>
        <p>The author would like to thank Claude Code for the enormous help in bringing these ideas to life.</p>
        </body></html>
        """
        r3 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page3))
        self.assertIsNotNone(r3)
        assert r3 is not None
        self.assertEqual(r3["ai_disclosure"], "declared")
        self.assertEqual(r3["ai_providers"], ["anthropic"])
        self.assertIn("claude-code", r3["ai_model_ids"])

    def test_gemini_deep_think_aletheia_and_generic_ai_variants(self) -> None:
        # Regression: 2601.22401 (Gemini Deep Think; should ignore Discussion of other systems)
        page_dt = """
        <html><body>
        <h2>1.1 A semi-autonomous effort based on Gemini Deep Think</h2>
        <p>From December 2-9 (2025), we deployed a custom mathematics research agent built upon Gemini Deep Think, internally codenamed Aletheia at Google DeepMind.</p>
        <h2>1.5 Discussion of other systems</h2>
        <p>Other teams used GPT-5.2 Pro and Aristotle on separate benchmarks.</p>
        </body></html>
        """
        r_dt = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page_dt))
        self.assertIsNotNone(r_dt)
        assert r_dt is not None
        self.assertEqual(r_dt["ai_disclosure"], "declared")
        self.assertEqual(r_dt["ai_providers"], ["google"])
        self.assertEqual(r_dt["ai_model_ids"], ["gemini-2.5-deep-think"])

        # Should reject related-work citation and experiment ablation sections in tier 3
        page_rel = """
        <html><body>
        <h2>LLMs in Mathematics and Science.</h2>
        <p>Most recently, Guevara et al. [91] used a frontier LLM (GPT-5.2 Pro) to conjecture an expression.</p>
        <h2>4 Experiments</h2>
        <p>We remove 8/32 blocks from Llama-3.1-8B-Instruct and 12/40 blocks from Qwen3-14B.</p>
        </body></html>
        """
        r_rel = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page_rel))
        self.assertIsNotNone(r_rel)
        assert r_rel is not None
        self.assertEqual(r_rel["ai_disclosure"], "none_found")

        # Should reject ML experimental generic-LLM statements in Experiments / Method sections
        page_ml_exp = """
        <html><body>
        <h2>3 Experiments</h2>
        <p>We used large language models for language modeling.</p>
        <h2>4 Method</h2>
        <p>We used LLMs for translation of the benchmark sentences.</p>
        </body></html>
        """
        r_ml_exp = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page_ml_exp), is_ml_paper=True)
        self.assertIsNotNone(r_ml_exp)
        assert r_ml_exp is not None
        self.assertEqual(r_ml_exp["ai_disclosure"], "none_found")

        # Regressions: hyphenated Generative-AI, LLM Compliant Acknowledgement, Author Contribution Statement, AI-based tools, Use of LLMs (LLMs)
        cases = [
            ("Use of Generative-AI tools declaration", "The authors used generative-AI tools for language editing and/or formatting assistance."),
            ("LLM Compliant Acknowledgement", "The author acknowledges the use of a large language model (LLM) as a writing assistant to help improve the clarity."),
            ("Author Contribution Statement", "KEB framed the idea. Generative AI tools were used during manuscript preparation to assist with drafting."),
            ("9 Acknowledgements", "While acknowledging use of AI tools for language polishing, I take full responsibility for the scientific content of the paper."),
            ("Acknowledgement", "The authors thank colleagues and acknowledge the use of AI-based tools for language polishing and code debugging assistance."),
            ("Use of large language models (LLMs):", "LLMs were used throughout this work. They assisted in drafting and editing the manuscript."),
        ]
        for heading, body in cases:
            with self.subTest(heading=heading):
                res = extract_mod.extract_disclosure_from_sections([(heading, body)])
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res["ai_disclosure"], "declared")
                self.assertEqual(res["ai_providers"], ["other"])

    def test_tex_thanks_and_arxiv_comment_disclosure(self) -> None:
        tex = r"""
        \title{A note on graph coloring\thanks{We thank ChatGPT and Claude Opus 4.6 for assistance with proofreading.}}
        \begin{document}
        \section{Introduction}
        We prove Theorem 1.
        \end{document}
        """
        res = extract_mod.extract_disclosure_from_sections(extract_mod.tex_to_sections(tex))
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["openai", "anthropic"])

        # arXiv comment upgrades a paper whose HTML had no disclosure
        cmt_hit = arxiv_mod.extract_arxiv_comment_disclosure("13 pages. Found and written up with GPT 5.6 Sol, Claude Fable 5.", is_ml=False)
        self.assertIsNotNone(cmt_hit)
        assert cmt_hit is not None
        self.assertEqual(cmt_hit["ai_disclosure"], "declared")
        self.assertEqual(cmt_hit["ai_providers"], ["openai", "anthropic"])

        cmt_bench = arxiv_mod.extract_arxiv_comment_disclosure("Preprint v2. 14 pages. Multi-model evaluation (Gemini, GPT-5, Claude).", is_ml=True)
        self.assertIsNone(cmt_bench)

    def test_aixiv_online_and_hexagon_origin_fallback(self) -> None:
        rec_hex = {
            "id": "hexagon/2612.05118",
            "source": "hexagon",
            "origin": "ai-generated",
            "url": "https://hexagonmath.org/abs/2612.05118",
        }
        r_hex = registries.extract_for_non_arxiv_record(rec_hex, hex_cache={}, pal_cache={}, allow_network=False)
        self.assertIsNotNone(r_hex)
        assert r_hex is not None
        self.assertEqual(r_hex["ai_disclosure"], "declared")
        self.assertEqual(r_hex["ai_providers"], ["other"])

        rec_aixiv = {
            "id": "aixiv-online/2612.07486",
            "source": "aixiv-online",
            "origin": "ai-generated",
            "ai_models": ["Claude Opus 5.5", "Python"],
            "url": "https://aixiv.online/abs/2612.07486",
        }
        r_aixiv = registries.extract_for_non_arxiv_record(rec_aixiv, hex_cache={}, pal_cache={}, allow_network=False)
        self.assertIsNotNone(r_aixiv)
        assert r_aixiv is not None
        self.assertEqual(r_aixiv["ai_disclosure"], "declared")
        self.assertEqual(r_aixiv["ai_providers"], ["anthropic"])
        self.assertIn("claude-opus-5.5", r_aixiv["ai_model_ids"])


class TestRound3RecallAndBisection(unittest.TestCase):
    def test_framed_ltx_p_box_and_sentence_final_gpt_56_aliases(self) -> None:
        page_box = """
        <html><body>
        <h1>Main Paper</h1>
        <p>Intro text.</p>
        <div class="ltx_framed ltx_framed_rectangle">
          <span class="ltx_para"><span class="ltx_p"><span class="ltx_text ltx_font_bold">AI Disclosure</span>: We used ChatGPT using GPT-5.6 Sol Pro and Codex at ultra reasoning effort to assist with proofs.</span></span>
        </div>
        </body></html>
        """
        r_box = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections(page_box))
        self.assertIsNotNone(r_box)
        assert r_box is not None
        self.assertEqual(r_box["ai_disclosure"], "declared")
        self.assertEqual(r_box["ai_providers"], ["openai"])
        self.assertIn("gpt-5.6-sol", r_box["ai_model_ids"])
        self.assertIn("codex", r_box["ai_model_ids"])

        for heading, text in (
            ("Proof of Theorem 1.5.", "ChatGPT 5.6 assisted in the preparation of this manuscript, including producing spectral certificates."),
            ("Acknowledgments", "The construction was developed with the assistance of GPT-5.6."),
            ("5. Acknowledgements", "We acknowledge useful conversations with GPT-5.6."),
            ("Acknowledgements", "We verified Lemma 2 using Claude Opus 4.6."),
        ):
            with self.subTest(text=text[:40]):
                r = extract_mod.extract_disclosure_from_sections([(heading, text)])
                self.assertIsNotNone(r)
                assert r is not None
                self.assertEqual(r["ai_disclosure"], "declared")

    def test_lab_only_disclosures_and_aug_headings(self) -> None:
        r1 = extract_mod.extract_disclosure_from_sections([
            ("Use of Artificial Intelligence", "The authors used OpenAI to assist with language editing and LaTeX formatting.")
        ])
        self.assertIsNotNone(r1)
        assert r1 is not None
        self.assertEqual(r1["ai_disclosure"], "declared")
        self.assertEqual(r1["ai_providers"], ["openai"])

        r2 = extract_mod.extract_disclosure_from_sections([
            ("Acknowledgments", "During the writing stage of this work, we made use of large language models from OpenAI and Anthropic.")
        ])
        self.assertIsNotNone(r2)
        assert r2 is not None
        self.assertEqual(r2["ai_disclosure"], "declared")
        self.assertEqual(r2["ai_providers"], ["openai", "anthropic"])

        r3 = extract_mod.extract_disclosure_from_sections(extract_mod.html_to_sections("""
            <html><body><h2>End</h2>
            <p><span class="ltx_font_italic">Tool Disclosure &amp; Code Availability.</span> The authors made use of Mathematica 14.3 and ChatGPT 5.6 Sol for symbolic analysis.</p>
            </body></html>
        """))
        self.assertIsNotNone(r3)
        assert r3 is not None
        self.assertEqual(r3["ai_disclosure"], "declared")
        self.assertIn("gpt-5.6-sol", r3["ai_model_ids"])

        r4 = extract_mod.extract_disclosure_from_sections([
            ("VII Acknowledgement of AI-Generated Content", "Portions of this manuscript were prepared with the assistance of large language model (LLM) tools.")
        ])
        self.assertIsNotNone(r4)
        assert r4 is not None
        self.assertEqual(r4["ai_disclosure"], "declared")
        self.assertEqual(r4["ai_providers"], ["other"])

        r5 = extract_mod.extract_disclosure_from_sections([
            ("AI use statement", "Generative AI tools were used as research assistants in developing and checking proof arguments.")
        ])
        self.assertIsNotNone(r5)
        assert r5 is not None
        self.assertEqual(r5["ai_disclosure"], "declared")
        self.assertEqual(r5["ai_providers"], ["other"])

        r_fund = extract_mod.extract_disclosure_from_sections([
            ("Acknowledgements", "This research was supported in part by an OpenAI grant and a Google Research Scholar Award.")
        ])
        self.assertIsNotNone(r_fund)
        assert r_fund is not None
        self.assertEqual(r_fund["ai_disclosure"], "none_found")

    def test_inspire_bisects_when_window_exceeds_page_cap(self) -> None:
        import delphi.ai_ack.arxiv as AA_ARXIV

        calls: list[str] = []

        def fake_cached_json(url: str, *_args, **_kwargs):
            calls.append(url)
            if "2026-10-01" in url and "2026-10-05" in url:
                return {"hits": {"total": 350, "hits": []}}
            if "2026-10-01" in url and "2026-10-03" in url:
                return {"hits": {"total": 1, "hits": [{"metadata": {"arxiv_eprints": [{"value": "2610.00001"}]}}]}}
            if "2026-10-03" in url and "2026-10-05" in url:
                return {"hits": {"total": 1, "hits": [{"metadata": {"arxiv_eprints": [{"value": "2610.00002"}]}}]}}
            return {"hits": {"total": 0, "hits": []}}

        with (
            mock.patch.object(AA_ARXIV, "INSPIRE_ACK_QUERIES", ('ft "claude"',)),
            mock.patch.object(AA_ARXIV.CC, "cached_json", side_effect=fake_cached_json),
            mock.patch.object(inspire.time, "sleep", lambda _s: None),
        ):
            found = arxiv_mod.discover_inspire_arxiv_candidates(
                {"2610.00001", "2610.00002"},
                since="2026-10-01",
                until="2026-10-05",
                max_pages=2,
                mode="positive",
            )
        self.assertEqual(sorted(found.keys()), ["2610.00001", "2610.00002"])
        self.assertEqual(len(calls), 3)

    def test_a_paper_that_could_not_be_read_is_read_again(self) -> None:
        page = "<h2>Acknowledgements</h2><p>We thank our colleagues.</p>"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cache_mod, "_CACHE_OVERRIDE", Path(tmp)):
            with mock.patch.object(arxiv_mod.CC, "cached_bytes", return_value=None):  # arXiv does not answer
                self.assertIsNone(arxiv_mod.inspect_arxiv_paper("2601.99998"))
            self.assertEqual(list((Path(tmp) / "ai-ack" / "parsed").iterdir()), [])
            with mock.patch.object(arxiv_mod, "fetch_arxiv_html", return_value=(page, "https://arxiv.org/html/2601.99998")) as fetch:
                first = arxiv_mod.inspect_arxiv_paper("2601.99998")
                self.assertEqual(arxiv_mod.inspect_arxiv_paper("2601.99998"), first)
                fetch.assert_called_once()

    def test_inspect_arxiv_falls_back_to_pdf_when_eprint_is_pdf(self) -> None:
        import delphi.ai_ack.arxiv as AA_ARXIV

        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp)
            with (
                mock.patch.object(cache_mod, "_CACHE_OVERRIDE", cache_root),
                mock.patch.object(AA_ARXIV, "fetch_arxiv_html", return_value=(None, "https://arxiv.org/html/2601.99999")),
                mock.patch.object(AA_ARXIV, "fetch_arxiv_tex", return_value=(None, "https://arxiv.org/e-print/2601.99999", b"%PDF-1.7 fake")),
                mock.patch.object(
                    AA_ARXIV,
                    "extract_pdf_ack",
                    return_value={
                        "ai_disclosure": "declared",
                        "ai_providers": ["anthropic"],
                        "ai_model_ids": ["claude-opus-4.6"],
                        "ai_models": ["Claude Opus 4.6"],
                        "quote": "We used Claude Opus 4.6.",
                        "section": "Acknowledgements",
                    },
                ) as mock_pdf,
            ):
                res = arxiv_mod.inspect_arxiv_paper("2601.99999", subject="math.CO", offline=True)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_acknowledgement"]["source"], "arxiv_pdf")
        mock_pdf.assert_called_once_with(b"%PDF-1.7 fake", is_ml_paper=False)

    def test_coordinated_lab_names_require_usage_context(self) -> None:
        for funding_text in (
            "This work was supported by OpenAI and Anthropic.",
            "We acknowledge financial support from OpenAI and Anthropic.",
            "This project was funded by OpenAI and Google DeepMind.",
        ):
            res = extract_mod.extract_disclosure_from_sections([("Acknowledgements", funding_text)])
            self.assertEqual(res["ai_disclosure"], "none_found", msg=funding_text)
            self.assertEqual(res["ai_providers"], [], msg=funding_text)

        for usage_text in (
            "We used models from OpenAI and Anthropic for editing this manuscript.",
            "We used models from Anthropic and OpenAI to assist with writing.",
            "We used OpenAI and Anthropic to assist with proofreading.",
            "OpenAI and Anthropic models contributed to the mathematical arguments and Lean formalization.",
            "Generative AI tools developed by OpenAI and Anthropic were used for manuscript preparation.",
            "We acknowledge the use of OpenAI and Anthropic in preparing this manuscript.",
        ):
            res = extract_mod.extract_disclosure_from_sections([("Acknowledgements", usage_text)])
            self.assertEqual(res["ai_disclosure"], "declared", msg=usage_text)
            self.assertEqual(res["ai_providers"], ["openai", "anthropic"], msg=usage_text)

    def test_arxiv_comments_paginate_and_bisect(self) -> None:
        import urllib.parse
        import delphi.ai_ack.arxiv as AA_ARXIV

        def _feed(total: int, entries: list[tuple[str, str]]) -> bytes:
            body = "".join(
                f"<entry><id>http://arxiv.org/abs/{aid}v1</id><arxiv:comment>{cmt}</arxiv:comment></entry>"
                for aid, cmt in entries
            )
            return f"<feed><opensearch:totalResults>{total}</opensearch:totalResults>{body}</feed>".encode("utf-8")

        calls: list[tuple[str, int]] = []

        def fake_bytes(url: str, *args, **kwargs):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            sq = qs["search_query"][0]
            start = int(qs["start"][0])
            calls.append((sq, start))
            # Unbisected 4-day window exceeds cap (max_results=1 * max_pages=2 = 2) -> bisect
            if "202610010000 TO 202610042359" in sq:
                return _feed(5, [("2610.99999", "Claude")])
            # First half has 2 hits -> paginates start=0 and start=1
            if "202610010000 TO 202610022359" in sq:
                if start == 0:
                    return _feed(2, [("2610.00001", "Written with Claude")])
                return _feed(2, [("2610.00002", "Edited with ChatGPT")])
            # Second half has 1 hit -> single page
            return _feed(1, [("2610.00003", "Assisted by Gemini")])

        comments_out: dict[str, str] = {}
        with (
            mock.patch.object(AA_ARXIV, "ARXIV_COMMENT_POSITIVE_QUERIES", ("(co:Claude OR co:ChatGPT)",)),
            mock.patch.object(CC, "cached_bytes", side_effect=fake_bytes),
        ):
            found = arxiv_mod.discover_arxiv_comment_candidates(
                {"2610.00001", "2610.00002", "2610.00003"},
                since="2026-10-01",
                until="2026-10-05",
                max_results=1,
                max_pages=2,
                mode="positive",
                comments_out=comments_out,
            )
        self.assertEqual(sorted(found.keys()), ["2610.00001", "2610.00002", "2610.00003"])
        self.assertEqual(comments_out["2610.00002"], "Edited with ChatGPT")
        self.assertEqual(len(calls), 4)


class TestGitHubAICoauthors(unittest.TestCase):
    def test_maps_only_recognized_ai_bot_contributors(self) -> None:
        contributors = [
            {"login": "claude[bot]", "type": "Bot", "contributions": 12},
            {"login": "chatgpt-codex-connector[bot]", "type": "Bot", "contributions": 3},
            {"login": "dependabot[bot]", "type": "Bot", "contributions": 100},
            {"login": "copilot-swe-agent[bot]", "type": "User", "contributions": 8},
            {"login": "researcher", "type": "User", "contributions": 50},
        ]
        rec = {
            "id": "github/example__proof",
            "source": "github",
            "url": "https://github.com/example/proof",
            "repo": "https://github.com/example/proof",
        }
        def fake_json(url: str, bucket: str, **_kwargs):
            if bucket == "gh-contributors":
                return contributors
            return []

        with (
            mock.patch.object(github_signals, "cached_github_texts", return_value=[]),
            mock.patch.object(CC, "cached_json", side_effect=fake_json) as fetch,
        ):
            res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache={}, allow_network=True)

        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["openai", "anthropic"])
        self.assertEqual(res["ai_model_ids"], ["codex", "claude-code"])
        self.assertEqual(res["ai_models"], ["Codex", "Claude Code"])
        self.assertEqual(res["ai_acknowledgement"]["source"], "github_contributors")
        self.assertEqual(res["ai_acknowledgement"]["url"], "https://github.com/example/proof/graphs/contributors")
        self.assertIn("claude[bot] (Claude Code, 12 contributions)", res["ai_acknowledgement"]["quote"])
        self.assertNotIn("dependabot", res["ai_acknowledgement"]["quote"])
        fetch.assert_any_call(
            "https://api.github.com/repos/example/proof/contributors?per_page=100",
            "gh-contributors",
            timeout=15,
            cache_root=cache_mod.ai_cache(),
            user_agent=S.USER_AGENT,
            offline=False,
        )

    def test_reads_contributor_cache_in_offline_mode(self) -> None:
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp)
            url = "https://api.github.com/repos/example/proof/contributors?per_page=100"
            key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
            cache_dir = cache_root / "gh-contributors"
            cache_dir.mkdir(parents=True)
            (cache_dir / key).write_text(
                '[{"login":"cursor[bot]","type":"Bot","contributions":1}]',
                encoding="utf-8",
            )
            with (
                mock.patch.object(github_signals, "ai_cache", return_value=cache_root),
                mock.patch("urllib.request.urlopen") as fetch,
            ):
                hit = github_signals.github_ai_coauthors(["example/proof"], allow_network=False)

        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_model_ids"], ["cursor"])
        self.assertIn("cursor[bot] (Cursor, 1 contribution)", hit["ai_acknowledgement"]["quote"])
        fetch.assert_not_called()

    def test_combines_readme_models_and_prefers_readme_provenance(self) -> None:
        rec = {
            "id": "github/example__proof",
            "source": "github",
            "url": "https://github.com/example/proof",
        }
        readme_url = "https://raw.githubusercontent.com/example/proof/main/README.md"
        contributors = [{"login": "codex[bot]", "type": "Bot", "contributions": 2}]
        with (
            mock.patch.object(
                github_signals,
                "cached_github_texts",
                return_value=[("# Proof\n\nBuilt with Claude Code.\n", readme_url)],
            ),
            mock.patch.object(
                CC,
                "cached_json",
                side_effect=lambda _u, bucket, **_kw: contributors if bucket == "gh-contributors" else [],
            ),
        ):
            res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache={}, allow_network=True)

        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_model_ids"], ["codex", "claude-code"])
        self.assertEqual(res["ai_acknowledgement"]["source"], "readme")
        bot_only = {
            "ai_disclosure": "declared",
            "ai_model_ids": ["codex"],
            "ai_acknowledgement": {
                "source": "github_contributors",
                "quote": "codex[bot] (Codex, 2 contributions).",
            },
        }
        merged, changed = persist_mod.merge_ai_payload(bot_only, res)
        self.assertTrue(changed)
        self.assertEqual(merged["ai_acknowledgement"]["source"], "readme")

    def test_ignores_non_ai_bots(self) -> None:
        with mock.patch.object(
            CC,
            "cached_json",
            return_value=[{"login": "dependabot[bot]", "type": "Bot", "contributions": 20}],
        ):
            hit = github_signals.github_ai_coauthors(["example/proof"], allow_network=True)
        self.assertIsNone(hit)

    def test_negation_has_been_used_and_without_ai_assistance(self) -> None:
        for text in (
            "No generative AI has been used throughout this research, nor in the preparation of the manuscript.",
            "All formulas in both versions were written and typeset by the author without AI assistance.",
            "All material in the paper was written by the authors without AI assistance.",
        ):
            res = extract_mod.extract_disclosure_from_sections([("AI Disclosure", text)])
            self.assertIsNotNone(res, text)
            self.assertEqual(res["ai_disclosure"], "explicit_none", text)
            self.assertEqual(res["ai_providers"], [], text)
        for text in (
            "This work was done without AI except that AI (ChatGPT-6 Astra) was used to check the manuscript for errors, which led to minor corrections.",
            "Disclosure of AI use— The central ideas of this work were initially conceived by the author without AI assistance, several months before the author found that GPT-5.6 Pro could induce them.",
            "Results and proofs obtained without AI; AI used only for language polishing.",
        ):
            res = extract_mod.extract_disclosure_from_sections([("AI Disclosure", text)])
            self.assertIsNotNone(res, text)
            self.assertEqual(res["ai_disclosure"], "declared", text)


class TestGitHubCommitsAndFormalizationYaml(unittest.TestCase):
    def test_extract_commit_message_ai_models_handles_footers_trailers_and_avoids_math_fp(self) -> None:
        msg = "\n".join([
            "feat(MeasureTheory): harmonic analysis and curvature model volumes (#64595)",
            "",
            "Roadmap: RealVariableHarmonicAnalysis",
            "🤖 Generated with [Claude Code](https://claude.com/claude-code) and Codex",
            "Co-authored-by: Jane Doe <jane@example.org>",
            "Co-authored-by: Claude <claude.dupont@gmail.com>",
            "Co-authored-by: Claude Opus 4.6 <noreply@anthropic.com>",
        ])
        mids = github_signals.extract_commit_message_ai_models(msg)
        self.assertEqual(mids, ["codex", "claude-opus-4.6", "claude-code"])
        self.assertNotIn("aristotle", mids)

        # Bare mathematical body with no provenance trailer yields nothing.
        plain_math = (
            "feat(Harmonic): bound normal ball covers by curvature model volumes\n\n"
            "Roadmap: RealVariableHarmonicAnalysis\n"
            "Co-authored-by: Claude <claude.martin@university.edu>\n"
        )
        self.assertEqual(github_signals.extract_commit_message_ai_models(plain_math), [])

        # Human employees at AI labs must not be misclassified as AI coauthors,
        # while explicit automated/noreply model coauthors are recognized.
        human_lab_employees = (
            "feat: polish theorem\n\n"
            "Co-authored-by: Jane Doe <jane@anthropic.com>\n"
            "Co-authored-by: John Smith <john@openai.com>\n"
            "Co-authored-by: Alex Lee <alex@harmonic.fun>\n"
        )
        self.assertEqual(github_signals.extract_commit_message_ai_models(human_lab_employees), [])
        self.assertEqual(
            github_signals.extract_commit_message_ai_models("feat: fix\n\nCo-authored-by: Claude <noreply@anthropic.com>"),
            ["claude"],
        )

        # Aristotle bot trailer and inline provenance sentence.
        ar_msg = "Proved lemma\n\nCo-authored-by: aristotle-harmonic[bot] <123+aristotle-harmonic[bot]@users.noreply.github.com>"
        self.assertEqual(github_signals.extract_commit_message_ai_models(ar_msg), ["aristotle"])

        inline_msg = "Only Lean source changes are included. Prepared with Codex using the ChatGPT subscription."
        self.assertEqual(github_signals.extract_commit_message_ai_models(inline_msg), ["chatgpt", "codex"])

    def test_aixiv_preserves_formalization_yaml_provenance_and_palomar_scopes_commits(self) -> None:
        yaml_url = "https://raw.githubusercontent.com/example/aixiv-repo/main/formalization.yaml"
        yaml_text = "version: 'v0.2'\nautomation:\n  method: autonomous\n  models: []\nreview:\n  status: agent-reviewed\n"
        rec_aixiv = {
            "id": "aixiv-online/2612.99999",
            "source": "aixiv-online",
            "repo": "https://github.com/example/aixiv-repo",
            "url": "https://aixiv.online/abs/2612.99999",
        }
        with (
            mock.patch.object(github_signals, "cached_github_texts", return_value=[(yaml_text, yaml_url)]),
            mock.patch.object(github_signals, "github_ai_commit_models", return_value=None),
        ):
            res_aixiv = registries.extract_for_non_arxiv_record(rec_aixiv, hex_cache={}, pal_cache={}, allow_network=False)

        self.assertIsNotNone(res_aixiv)
        assert res_aixiv is not None
        self.assertEqual(res_aixiv["ai_disclosure"], "declared")
        self.assertEqual(res_aixiv["ai_providers"], ["other"])
        self.assertEqual(res_aixiv["ai_acknowledgement"]["source"], "formalization_yaml")
        self.assertEqual(res_aixiv["ai_acknowledgement"]["url"], yaml_url)
        self.assertIn("automation.method=autonomous", res_aixiv["ai_acknowledgement"]["quote"])

        # Palomar submission passes source.commit and source.project_path into github_ai_commit_models.
        pal_cache = {
            "pal-123": {
                "id": "pal-123",
                "abstract": "Formal proof of theorem X.",
                "source": {
                    "repository": "https://github.com/example/monorepo",
                    "commit": "deadbeef1234",
                    "project_path": "subproj/proof",
                },
            }
        }
        rec_pal = {
            "id": "palomar/pal-123",
            "source": "palomar",
            "url": "https://palomar-registry.org/pal-123",
        }
        seen_urls: list[str] = []

        def fake_json(url: str, bucket: str, **_kw):
            seen_urls.append(url)
            if bucket == "gh-commits":
                return [{"commit": {"message": "feat: finish subproj\n\n🤖 Prepared with Codex"}}]
            return []

        with (
            mock.patch.object(github_signals, "cached_github_texts", return_value=[]),
            mock.patch.object(CC, "cached_json", side_effect=fake_json),
        ):
            res_pal = registries.extract_for_non_arxiv_record(rec_pal, hex_cache={}, pal_cache=pal_cache, allow_network=True)

        self.assertIsNotNone(res_pal)
        assert res_pal is not None
        self.assertEqual(res_pal["ai_model_ids"], ["codex"])
        self.assertEqual(
            res_pal["ai_acknowledgement"]["url"],
            "https://github.com/example/monorepo/commits/deadbeef1234/subproj/proof",
        )
        self.assertIn(
            "https://api.github.com/repos/example/monorepo/commits?per_page=100&sha=deadbeef1234&path=subproj%2Fproof",
            seen_urls,
        )

    def test_github_ai_commit_models_aggregates_tauceti_style_commits(self) -> None:
        commits = [
            {"commit": {"message": "feat: A\n\n🤖 Prepared with Claude Code"}},
            {"commit": {"message": "feat: B\n\n🤖 Prepared with Claude Code"}},
            {"commit": {"message": "feat: C\n\n🤖 Prepared with Antigravity"}},
            {"commit": {"message": "feat: D\n\nCompleted by Gemini 4 Neon in TEHarness (discovered via ToolsEnabled HALO)"}},
            {"commit": {"message": "feat: E\n\n🤖 Prepared with deepseek-v4.1-flash in Open Math OS"}},
            {"commit": {"message": "feat: F\n\nPrepared with assistance from Claude, Codex, and Muse Spark."}},
            {"commit": {"message": "chore: bump mathlib\n\nRoadmap: RealVariableHarmonicAnalysis"}},
        ]
        rec = {
            "id": "github/TauCetiProject__TauCeti",
            "source": "github",
            "url": "https://github.com/TauCetiProject/TauCeti",
            "repo": "https://github.com/TauCetiProject/TauCeti",
        }
        tau_yaml = (
            "version: 'v0.2'\n"
            "project:\n  name: Tau Ceti\n"
            "automation:\n  method: autonomous\n  models: []\n"
            "review:\n  status: agent-reviewed\n"
        )
        with (
            mock.patch.object(
                github_signals,
                "cached_github_texts",
                return_value=[
                    ("# Tau Ceti\n\nA Lean library downstream of Mathlib.\n", "https://raw.githubusercontent.com/TauCetiProject/TauCeti/main/README.md"),
                    (tau_yaml, "https://raw.githubusercontent.com/TauCetiProject/TauCeti/main/formalization.yaml"),
                ],
            ),
            mock.patch.object(
                CC,
                "cached_json",
                side_effect=lambda _u, bucket, **_kw: commits if bucket == "gh-commits" else [],
            ),
        ):
            res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache={}, allow_network=True)

        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["openai", "anthropic", "google", "deepseek", "meta"])
        for expected in ("claude-code", "codex", "antigravity", "gemini-4-neon", "deepseek-flash", "muse-spark"):
            self.assertIn(expected, res["ai_model_ids"])
        self.assertEqual(res["ai_acknowledgement"]["source"], "github_commits")
        self.assertEqual(res["ai_acknowledgement"]["url"], "https://github.com/TauCetiProject/TauCeti/commits")
        self.assertIn("6 of 7", res["ai_acknowledgement"]["quote"])
        self.assertIn("Claude Code (2)", res["ai_acknowledgement"]["quote"])

    def test_formalization_yaml_v02_declares_autonomous_repo_even_offline(self) -> None:
        tau_yaml = (
            "version: 'v0.2'\n"
            "project:\n  name: Tau Ceti\n"
            "automation:\n"
            "  method: autonomous\n"
            "  models: []\n"
            "  notes: Open multi-agent library.\n"
            "review:\n  status: agent-reviewed\n"
        )
        rec = {
            "id": "github/TauCetiProject__TauCeti",
            "source": "github",
            "url": "https://github.com/TauCetiProject/TauCeti",
        }
        with (
            mock.patch.object(
                github_signals,
                "cached_github_texts",
                return_value=[
                    ("# Tau Ceti\n\nA Lean library.\n", "https://raw.githubusercontent.com/TauCetiProject/TauCeti/main/README.md"),
                    (tau_yaml, "https://raw.githubusercontent.com/TauCetiProject/TauCeti/main/formalization.yaml"),
                ],
            ),
            mock.patch.object(github_signals, "ai_cache", return_value=Path("/nonexistent-cache-for-test")),
        ):
            res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache={}, allow_network=False)

        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["other"])
        self.assertEqual(res["ai_acknowledgement"]["source"], "formalization_yaml")

    def test_formalization_yaml_declared_models_and_offline_commit_cache(self) -> None:
        import hashlib
        yaml_text = (
            "version: 'v0.2'\n"
            "automation:\n"
            "  method: ai-assisted\n"
            "  models:\n"
            "    - Claude Opus 4.6\n"
            "  framework: Aristotle\n"
        )
        hit = github_signals.extract_formalization_yaml_ai(yaml_text, url="https://example.org/formalization.yaml")
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["ai_providers"], ["anthropic", "harmonic"])
        self.assertEqual(hit["ai_model_ids"], ["claude-opus-4.6", "aristotle"])

        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp)
            url = "https://api.github.com/repos/example/leanlib/commits?per_page=100"
            key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
            cache_dir = cache_root / "gh-commits"
            cache_dir.mkdir(parents=True)
            (cache_dir / key).write_text(
                '[{"commit":{"message":"feat: prove theorem\\n\\n🤖 Prepared with Antigravity"}}]',
                encoding="utf-8",
            )
            with (
                mock.patch.object(github_signals, "ai_cache", return_value=cache_root),
                mock.patch("urllib.request.urlopen") as fetch,
            ):
                commit_hit = github_signals.github_ai_commit_models(["example/leanlib"], allow_network=False)

        self.assertIsNotNone(commit_hit)
        assert commit_hit is not None
        self.assertEqual(commit_hit["ai_model_ids"], ["antigravity"])
        self.assertIn("Antigravity (1)", commit_hit["ai_acknowledgement"]["quote"])
        fetch.assert_not_called()

    def test_aixiv_online_reads_ai_process_statement_and_contribution_level(self) -> None:
        rec = {
            "id": "aixiv-online/2612.07486",
            "source": "aixiv-online",
            "url": "https://aixiv.online/abs/2612.07486",
        }
        stmt = "AI tools assisted with literature verification and Lean 4.37.1 formalization."
        with mock.patch.object(
            CC,
            "cached_json",
            return_value={
                "ai_process": {
                    "models": None,
                    "contribution_level": "ai-assisted",
                    "statement": stmt,
                }
            },
        ):
            res = registries.extract_for_non_arxiv_record(rec, hex_cache={}, pal_cache={}, allow_network=True)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["ai_disclosure"], "declared")
        self.assertEqual(res["ai_providers"], ["other"])
        self.assertEqual(res["ai_acknowledgement"]["source"], "aixiv_process")
        self.assertIn("AI tools assisted", res["ai_acknowledgement"]["quote"])

        rec2 = {
            "id": "aixiv-online/2612.03865",
            "source": "aixiv-online",
            "url": "https://aixiv.online/abs/2612.03865",
        }
        with mock.patch.object(
            CC,
            "cached_json",
            return_value={
                "ai_process": {
                    "models": "Lean 4.16.0 (Init-only core), Python 3 stdlib",
                    "contribution_level": "ai-assisted",
                    "statement": None,
                }
            },
        ):
            res2 = registries.extract_for_non_arxiv_record(rec2, hex_cache={}, pal_cache={}, allow_network=True)
        self.assertIsNotNone(res2)
        assert res2 is not None
        self.assertEqual(res2["ai_disclosure"], "declared")
        self.assertEqual(res2["ai_providers"], ["other"])
        self.assertEqual(res2["ai_acknowledgement"]["source"], "aixiv_process")



class TestReleaseDateAuditRegressions(unittest.TestCase):
    def test_dot_boundary_prevents_fractional_model_misclassification(self) -> None:
        # "GPT5.6-Sol" must not match "6-Sol" -> gpt-6-sol; "Gemini (2.5 Pro)" must not match "5 Pro" -> gpt-5-pro.
        _, mids1, _ = catalog.match_free_text_models(
            "GPT5.6-Sol and GPT6-Astra on High effort and Claude Fable-5.1 on Higher effort were used.",
            force_ai_ctx=True,
        )
        self.assertEqual(set(mids1), {"gpt-5.6-sol", "gpt-6-astra", "claude-fable-5.1"})
        self.assertNotIn("gpt-6-sol", mids1)

        _, mids2, _ = catalog.match_free_text_models(
            "ChatGPT (5.5 and 5.6 Pro Sol) and Gemini (2.5 Pro) were used to help generate TikZ.",
            force_ai_ctx=True,
        )
        self.assertIn("gpt-5.5", mids2)
        self.assertIn("gpt-5.6-sol", mids2)
        self.assertIn("gemini-2.5-pro", mids2)
        self.assertNotIn("gpt-5-pro", mids2)

        _, mids3, _ = catalog.match_free_text_models(
            "The TikZ code was written with Gemini 1.5 Pro (Google) and GPT-5.6 Luna (OpenAI).",
            force_ai_ctx=True,
        )
        self.assertIn("gpt-5.6-luna", mids3)
        self.assertIn("gemini", mids3)
        self.assertNotIn("gpt-5-pro", mids3)

        _, mids4, _ = catalog.match_free_text_models(
            "GPT5.5 Pro and Claude Opus 4.8 derived an initial version of the estimates.",
            force_ai_ctx=True,
        )
        self.assertEqual(set(mids4), {"gpt-5.5-pro", "claude-opus-4.8"})
        self.assertNotIn("gpt-5-pro", mids4)

        _, mids5, _ = catalog.match_free_text_models(
            "The authors used ChatGPT (v5.6 Sol and v6 Astra) as a sounding board.",
            force_ai_ctx=True,
        )
        self.assertIn("gpt-5.6-sol", mids5)
        self.assertIn("gpt-6-astra", mids5)
        self.assertNotIn("gpt-6-sol", mids5)

        # Dotted identifiers (e.g. Lean lemma labels like "e.grok") must not match model names.
        _, mids6, _ = catalog.match_free_text_models(
            "A few cite lemmas by label: a.CFS, e.grok, e.Euc.by.tilt.",
            force_ai_ctx=True,
        )
        self.assertEqual(mids6, [])

        # Re-extracting Hexagon with cached work data must not carry forward stale false-positive ai_models.
        hex_work = {
            "identifier": "2611.00217",
            "tools": [{"name": "Claude Opus 5.5", "provider": "Anthropic"}],
            "provenance": "Proved LP duality and the minimax theorem with Claude Opus 5.5.",
        }
        res_hex = registries.extract_for_non_arxiv_record(
            {"id": "hexagon/2611.00217", "source": "hexagon", "ai_models": ["Claude Opus 5.5", "MiniMax"]},
            hex_cache={"2611.00217": hex_work},
            pal_cache={},
            allow_network=False,
        )
        self.assertIsNotNone(res_hex)
        assert res_hex is not None
        self.assertEqual(res_hex["ai_model_ids"], ["claude-opus-5.5"])
        self.assertNotIn("minimax", res_hex["ai_model_ids"])

    def test_glued_dot_zero_and_shorthand_version_lists(self) -> None:
        _, m_zero, _ = catalog.match_free_text_models(
            "In an earlier version, ChatGPT-6.0, Claude Opus 5.0, and Claude Fable 5.0 were used.",
            force_ai_ctx=True,
        )
        self.assertEqual(set(m_zero), {"gpt-6-astra", "claude-opus-5", "claude-fable-5"})

        _, m_codex_list, _ = catalog.match_free_text_models(
            "We acknowledge GPT Codex 5.5/6.0/6.1 and Claude Fable 5.1 and 5.2.",
            force_ai_ctx=True,
        )
        for expected in ("gpt-5.5", "gpt-6-astra", "gpt-6.1-sol", "codex", "claude-fable-5.1", "claude-fable-5.2"):
            self.assertIn(expected, m_codex_list)

        _, m_astra_list, _ = catalog.match_free_text_models(
            "We used GPT-6.2/6.3 Astra for verification.",
            force_ai_ctx=True,
        )
        self.assertEqual(set(m_astra_list), {"gpt-6.2-astra", "gpt-6.3-astra"})

        # Ensure adjacent numbers followed by nouns do not invent versions.
        _, m_guard, _ = catalog.match_free_text_models(
            "We used GPT-5 and 4 human reviewers to verify the proof.",
            force_ai_ctx=True,
        )
        self.assertEqual(m_guard, ["gpt-5"])

    def test_prefilter_and_declared_aliases_cover_anthropic_google_autoresearch_hermes_glm_qwq(self) -> None:
        for raw, expected in (
            (["Anthropic"], ["claude"]),
            (["Google AI models"], ["gemini"]),
            (["AutoResearch 2.0 2.0"], ["autoresearch"]),
            (["Nous Research Hermes Agent (hermes-proof-finder) 2026-12"], ["hermes-agent"]),
            (["GLM5.3"], ["glm-5.3"]),
            (["QwQ-32B"], ["qwq"]),
            (["DeepSeek-V3.2", "Kimi K2"], ["deepseek-v3", "kimi-k2"]),
        ):
            _, mids, _ = catalog.normalize_declared_models(raw)
            self.assertEqual(set(mids), set(expected), raw)
        # Ensure "Anthropic" alone in free text still requires AI context (remains declared-only).
        self.assertEqual(catalog.match_free_text_models("Anthropic", force_ai_ctx=False)[1], [])

    def test_bare_llms_and_benchmark_sections_are_rejected(self) -> None:
        for heading, body, is_ml in (
            (
                "LLMs",
                "We evaluate six models in three groups: large models (GPT-6.1 Sol [OpenAI, 2026a], Qwen3.8 Max [Qwen Team, 2026b], and Kimi K3.1 Pro [Moonshot AI, 2026]).",
                True,
            ),
            (
                "LLMs",
                "We evaluate ten LLMs, including five open-source and five closed-source: GPT-5-mini, GPT-5.5, DeepSeek-V3.2-FP4, DeepSeek-V4-Flash.",
                False,
            ),
            (
                "Backbone LLMs",
                "Our study uses three backbone LLMs popular for coding tasks: claude-opus-4-7 (Claude) [4], DeepSeek-V4-Flash (DeepSeek) [32], and llama4-maverick-17b (Llama) [18].",
                True,
            ),
            (
                "Dataset.",
                "The original dataset comprises 3.2M CoT solutions, all generated by DeepSeek-R1 [46] and QwQ-32B [2].",
                False,
            ),
            (
                "B.6 AI for Optimization Theory",
                "Jang & Ryu (2026) leverage GPT-5 Pro to assist in proving point convergence.",
                False,
            ),
        ):
            self.assertIsNone(
                extract_mod.extract_from_sections([(heading, body)], is_ml_paper=is_ml),
                f"Expected None for heading={heading!r}",
            )

    def test_release_date_metadata_and_retroactive_palomar_consolidation(self) -> None:
        self.assertEqual(catalog.model_release_date("gpt-5.5"), "2026-04-23")
        self.assertEqual(catalog.model_release_date("gpt-6-sol"), "2026-09-22")
        self.assertTrue(catalog.is_prerelease_model("gpt-6-sol", "2026-09-08"))
        self.assertFalse(catalog.is_prerelease_model("gpt-6-sol", "2026-09-24"))

        old_paper = {
            "id": "arxiv/1804.10183",
            "source": "arxiv",
            "title": "Critical Cauchy condensation",
            "published": "2018-04-26",
        }
        retro_palomar = {
            "id": "palomar/PALOMAR-2026-12-22-000127",
            "source": "palomar",
            "title": "Critical Cauchy condensation",
            "published": "2026-12-22",
            "formalized": True,
            "verified": True,
            "ai_disclosure": "declared",
            "ai_providers": ["openai", "anthropic"],
            "ai_model_ids": ["gpt-6.3-astra", "claude-opus-5.5"],
            "ai_models": ["GPT-6.3 Astra", "Claude Opus 5.5"],
            "ai_acknowledgement": {"source": "readme", "quote": "Formalized in 2026 using GPT-6.3 Astra."},
        }
        merged = consolidate.merge_paper_duplicates(old_paper, [retro_palomar])
        self.assertTrue(merged["formalized"])
        self.assertTrue(merged["verified"])
        self.assertEqual(merged["same_as"], ["palomar/PALOMAR-2026-12-22-000127"])
        self.assertNotIn("ai_model_ids", merged)
        self.assertNotIn("ai_providers", merged)
        self.assertNotIn("ai_acknowledgement", merged)

    def test_catalog_invariants_prevent_future_regressions(self) -> None:
        import datetime as _dt
        import re as _re
        from collections import defaultdict

        by_nk: dict[str, set[str]] = defaultdict(set)
        by_nl: dict[str, set[str]] = defaultdict(set)
        unsafe_digit = _re.compile(r"^\d+(?:\.\d+)?[\s-]+(?:pro|mini|nano|turbo|flash|max|codex|thinking)\b", _re.I)

        for m in catalog.MODELS:
            mid = m["id"]
            for raw in (mid, m["label"], *([m["ref"]] if m.get("ref") else []), *(m.get("aliases") or [])):
                nk = catalog.norm_key(raw)
                nl = catalog.norm_loose(raw)
                by_nk[nk].add(mid)
                by_nl[nl].add(mid)
                self.assertFalse(unsafe_digit.match(nk), f"Unsafe digit-leading alias {raw!r} on {mid}")
                if "/" not in nk and len(nk) >= 3 and nk not in catalog._PREFILTER_STOPWORDS:
                    self.assertIsNotNone(
                        catalog.FAST_MODEL_PREFILTER_RE.search(raw),
                        f"Alias {raw!r} on {mid} is blocked by FAST_MODEL_PREFILTER_RE",
                    )
            if m.get("ref") and m.get("released"):
                dm = _re.search(r"(202\d)-?(\d{2})-?(\d{2})", m["ref"])
                if dm:
                    ref_d = _dt.date(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)))
                    rel_d = _dt.date.fromisoformat(m["released"])
                    self.assertLessEqual(
                        (rel_d - ref_d).days,
                        15,
                        f"{mid} released={m['released']} lags ref={m['ref']} by >15d",
                    )

        exact_collisions = {k: sorted(v) for k, v in by_nk.items() if len(v) > 1}
        loose_collisions = {k: sorted(v) for k, v in by_nl.items() if len(v) > 1 and len(by_nk.get(k, ())) <= 1}
        self.assertEqual(exact_collisions, {})
        self.assertEqual(loose_collisions, {})

    def test_merge_ai_payload_allow_downgrade_clears_false_positive(self) -> None:
        existing = {
            "id": "arxiv/2611.30361",
            "ai_disclosure": "declared",
            "ai_providers": ["openai"],
            "ai_model_ids": ["gpt-6.1-sol"],
            "ai_models": ["GPT-6.1 Sol"],
            "ai_acknowledgement": {"source": "arxiv_html", "section": "LLMs", "quote": "We evaluate six models..."},
        }
        payload = {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []}
        kept, changed_default = persist_mod.merge_ai_payload(existing, payload, allow_downgrade=False)
        self.assertFalse(changed_default)
        self.assertEqual(kept["ai_disclosure"], "declared")

        cleared, changed_down = persist_mod.merge_ai_payload(existing, payload, allow_downgrade=True)
        self.assertTrue(changed_down)
        self.assertEqual(cleared["ai_disclosure"], "none_found")
        self.assertNotIn("ai_providers", cleared)
        self.assertNotIn("ai_model_ids", cleared)
        self.assertNotIn("ai_models", cleared)
        self.assertNotIn("ai_acknowledgement", cleared)


class TestAdaptiveVerification(unittest.TestCase):
    def test_review_reasons_flags_only_ambiguous_records(self) -> None:
        from delphi.ai_ack import verify as verify_mod

        # Clean Tier-1 AI Disclosure with versioned post-release model -> no review needed
        clean = {
            "id": "arxiv/2612.00001",
            "published": "2026-12-10",
            "ai_disclosure": "declared",
            "ai_providers": ["openai"],
            "ai_model_ids": ["gpt-6.3-astra"],
            "ai_acknowledgement": {
                "source": "arxiv_html",
                "section": "AI Disclosure",
                "quote": "We used GPT-6.3 Astra for proofreading.",
            },
        }
        self.assertEqual(verify_mod.review_reasons(clean), [])

        # Tier-3 body section in benchmark paper -> tier3_body
        tier3 = {
            **clean,
            "ai_acknowledgement": {
                "source": "arxiv_html",
                "section": "IV-A B1 Results: State-Preparation",
                "quote": "GPT-6.3 Astra reached its ceiling at 184 stabilizers.",
            },
        }
        self.assertEqual(verify_mod.review_reasons(tier3), ["tier3_body"])

        # Other-provider with real quote -> other_provider; boilerplate quote -> skipped
        other = {
            "id": "hexagon/2612.00002",
            "published": "2026-12-10",
            "ai_disclosure": "declared",
            "ai_providers": ["other"],
            "ai_model_ids": [],
            "ai_acknowledgement": {
                "source": "hexagon_provenance",
                "section": "Hexagon provenance",
                "quote": "Proofs developed with Kimi-3.1 Pro and DeepSeek 4.",
            },
        }
        self.assertEqual(verify_mod.review_reasons(other), ["other_provider"])

        boilerplate = {
            **other,
            "ai_acknowledgement": {
                "source": "hexagon_provenance",
                "section": "Hexagon authorship declaration",
                "quote": "Declared as AI-assisted or AI-generated on Hexagon.",
            },
        }
        self.assertEqual(verify_mod.review_reasons(boilerplate), [])

        # Generic model with version hint in quote + pre-release date
        gen_pre = {
            "id": "arxiv/2601.00003",
            "published": "2026-01-10",
            "ai_disclosure": "declared",
            "ai_providers": ["openai", "google"],
            "ai_model_ids": ["gpt-6.3-astra", "gemini"],
            "ai_acknowledgement": {
                "source": "arxiv_html",
                "section": "Acknowledgments",
                "quote": "We used Google Gemini Pro 3.0 and GPT-6.3 Astra to verify Lemma 2.",
            },
        }
        self.assertEqual(verify_mod.review_reasons(gen_pre), ["prerelease", "generic_with_version"])

        # Already LLM-verified with matching source_hash -> skipped; changed quote -> re-queued
        verified = {
            **other,
            "ai_acknowledgement": {
                **other["ai_acknowledgement"],
                "models_by": "deepseek",
                "source_hash": persist_mod.ack_source_hash("Hexagon provenance", other["ai_acknowledgement"]["quote"]),
            },
        }
        self.assertEqual(verify_mod.review_reasons(verified), [])
        changed_quote = {
            **verified,
            "ai_acknowledgement": {**verified["ai_acknowledgement"], "quote": "Updated v2: used DeepSeek 4 and Claude."},
        }
        self.assertEqual(verify_mod.review_reasons(changed_quote), ["other_provider"])

    def test_parse_verification_items_validates_against_catalog(self) -> None:
        from delphi.ai_ack import verify as verify_mod

        parsed = verify_mod.parse_verification_items(
            [
                {
                    "id": "arxiv/2609.35581",
                    "verdict": "benchmark_only",
                    "model_ids": ["gpt-5.4"],
                },
                {
                    "id": "hexagon/2612.00002",
                    "verdict": "declared",
                    "model_ids": ["deepseek-v4", "hallucinated-model-99"],
                    "alias_mappings": [
                        {"raw": "DeepSeek 4", "model_id": "deepseek-v4"},
                        {"raw": "5 pro", "model_id": "gpt-5.4"},
                        {"raw": "GPT-6.3 Astra", "model_id": "gpt-6.3-astra"},
                    ],
                    "unlisted_models": ["NovaReasoner 1.0", "GPT-6.3 Astra"],
                },
            ],
            verifier="deepseek",
        )
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["verdict"], "none_found")
        self.assertEqual(parsed[0]["ai_model_ids"], [])
        self.assertEqual(parsed[1]["verdict"], "declared")
        self.assertEqual(parsed[1]["ai_model_ids"], ["deepseek-v4"])
        self.assertEqual(parsed[1]["alias_mappings"], [{"raw": "DeepSeek 4", "model_id": "deepseek-v4"}])
        self.assertEqual(parsed[1]["unlisted_models"], ["NovaReasoner 1.0"])

    def test_sticky_llm_verdict_survives_rule_recrawl_and_fits_schema(self) -> None:
        from delphi.ai_ack import verify as verify_mod
        from delphi.core import schema as entry_schema

        base = {
            "id": "arxiv/2604.21287",
            "source": "arxiv",
            "title": "Benchmark paper",
            "url": "https://arxiv.org/abs/2604.21287",
            "ai_disclosure": "declared",
            "ai_providers": ["openai"],
            "ai_model_ids": ["gpt-5.2"],
            "ai_models": ["GPT-5.2"],
            "ai_acknowledgement": {
                "source": "arxiv_html",
                "section": "IV-A Results",
                "quote": "GPT-5.2 made no further gains beyond 174.",
            },
        }
        verdict = verify_mod.parse_verification_items(
            [{"id": "arxiv/2604.21287", "verdict": "benchmark_only", "model_ids": []}],
            verifier="deepseek",
        )[0]
        down_payload = verify_mod.verdict_to_payload(verdict, base, today="2026-12-23")
        downgraded, changed = persist_mod.merge_ai_payload(base, down_payload, replace_models=True, allow_downgrade=True)
        self.assertTrue(changed)
        self.assertEqual(downgraded["ai_disclosure"], "none_found")
        self.assertEqual(downgraded["ai_acknowledgement"]["models_by"], "deepseek")
        self.assertNotIn("quote", downgraded["ai_acknowledgement"])
        entry_schema.check(downgraded["ai_acknowledgement"], "AiAcknowledgement", "test")

        # Re-crawling the exact same benchmark quote via deterministic rules does NOT re-promote it.
        rule_recrawl = {
            "ai_disclosure": "declared",
            "ai_providers": ["openai"],
            "ai_model_ids": ["gpt-5.2"],
            "ai_models": ["GPT-5.2"],
            "ai_acknowledgement": base["ai_acknowledgement"],
        }
        preserved, changed2 = persist_mod.merge_ai_payload(downgraded, rule_recrawl)
        self.assertFalse(changed2)
        self.assertEqual(preserved["ai_disclosure"], "none_found")

        # A genuinely new disclosure in v2 has a new source_hash and IS accepted.
        v2_disclosure = {
            "ai_disclosure": "declared",
            "ai_providers": ["anthropic"],
            "ai_model_ids": ["claude-opus-5.5"],
            "ai_models": ["Claude Opus 5.5"],
            "ai_acknowledgement": {
                "source": "arxiv_html",
                "section": "AI Disclosure",
                "quote": "We used Claude Opus 5.5 to edit the v2 revision.",
            },
        }
        upgraded, changed3 = persist_mod.merge_ai_payload(downgraded, v2_disclosure)
        self.assertTrue(changed3)
        self.assertEqual(upgraded["ai_disclosure"], "declared")
        self.assertEqual(upgraded["ai_model_ids"], ["claude-opus-5.5"])

    def test_candidate_aggregation_and_alias_promotion(self) -> None:
        import json as _json
        from delphi.ai_ack import verify as verify_mod

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "candidates.jsonl"
            aliases_path = Path(tmp) / "learned-aliases.json"
            verify_mod.record_candidates(
                [
                    {
                        "id": "r/1",
                        "verifier": "deepseek",
                        "alias_mappings": [
                            {"raw": "DeepSeek 4", "model_id": "deepseek-v4"},
                            {"raw": "AmbigModel", "model_id": "o1"},
                        ],
                        "unlisted_models": ["NovaReasoner 1.0"],
                    },
                    {
                        "id": "r/2",
                        "verifier": "deepseek",
                        "alias_mappings": [
                            {"raw": "DeepSeek 4", "model_id": "deepseek-v4"},
                            {"raw": "AmbigModel", "model_id": "o3"},
                        ],
                        "unlisted_models": ["NovaReasoner 1.0"],
                    },
                ],
                path=log_path,
            )
            # Duplicate same record shouldn't inflate count for AmbigModel
            verify_mod.record_candidates(
                [{"id": "r/1", "verifier": "deepseek", "alias_mappings": [{"raw": "AmbigModel", "model_id": "o1"}]}],
                path=log_path,
            )
            summary = verify_mod.summarize_candidates(path=log_path, min_records=2)
            self.assertEqual(summary["promotable_aliases"], {"deepseek-v4": ["DeepSeek 4"]})
            self.assertEqual(summary["unlisted_models"][0]["name"], "NovaReasoner 1.0")
            self.assertEqual(summary["unlisted_models"][0]["count"], 2)

            added, out_path = verify_mod.promote_learned_aliases(summary["promotable_aliases"], target_path=aliases_path)
            self.assertEqual(added, 1)
            self.assertEqual(_json.loads(out_path.read_text(encoding="utf-8")), {"deepseek-v4": ["DeepSeek 4"]})
            added_again, _ = verify_mod.promote_learned_aliases(summary["promotable_aliases"], target_path=aliases_path)
            self.assertEqual(added_again, 0)


if __name__ == "__main__":
    unittest.main()
