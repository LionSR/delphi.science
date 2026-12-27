"""Unit tests for canonical work identity grouping (indexer/works.py)."""

from __future__ import annotations

import json
import re
import unittest
from typing import Any
from unittest.mock import Mock


from delphi.works import edges as WE
from delphi.works import graph as WG
from delphi.works import matching as WM
import delphi.db.store as store
import delphi.works.graph as graph_mod
import delphi.works.matching as matching_mod
from tests.test_index import database


class WorkGroupingTests(unittest.TestCase):
    def test_norm_title_handles_latex_and_greek(self) -> None:
        self.assertEqual(matching_mod.norm_title("Ridout's theorem for $π$"), matching_mod.norm_title(r"Ridout's theorem for $\pi$"))
        self.assertEqual(
            matching_mod.norm_title("The local character of $G$-closure for nonconvex integral functionals}"),
            matching_mod.norm_title("The Local Character of G-Closure for Nonconvex Integral Functionals"),
        )
        self.assertEqual(
            matching_mod.norm_title("Trifferent codes have exponential growth strictly below $3/2$"),
            matching_mod.norm_title("Trifferent codes have exponential growth strictly below 3/2"),
        )

    def test_full_work_inputs_remain_usable_by_library_callers(self) -> None:
        row = ("web/paper", "web", "A result", None, None, None, [], [], [], "research", None, None, "https://example.org/paper", "A short abstract.")
        conn = Mock()
        conn.execute.return_value.fetchall.side_effect = [[row], []]
        records, citations = graph_mod.fetch_inputs(conn)
        self.assertEqual(records[0]["url"], row[-2])
        self.assertEqual(records[0]["summary"], row[-1])
        self.assertEqual(graph_mod.build_work_groups(records, citations), ([], []))

    def test_summary_matching_after_batched_fetch(self) -> None:
        rows = [
            ("arxiv/2601.12345", "arxiv", "A long formula for π", "Alex Howard", None, None, None, None, None, "research", None, None),
            ("hexagon/2612.77771", "hexagon", r"A long formula for $\pi$", "Sam Wilson", None, None, None, None, None, "research", None, None),
            ("arxiv/2601.12346", "arxiv", "A different calculation", "Sam Wilson", None, None, None, None, None, "research", None, None),
        ]
        summary = "An explicit new estimate for the remainder of the series is obtained by integration by parts."
        conn = Mock()
        conn.execute.return_value.fetchall.side_effect = [rows, [(row[0], summary) for row in rows[:2]], []]
        by_id, citations = WG._grouping_inputs(conn)
        groups, evidence = WG._group_normalized(by_id, citations)
        self.assertEqual({rid for rid, _ in groups[0].members}, {row[0] for row in rows[:2]})
        self.assertEqual(evidence[0].detail, "summary match")

    def test_person_author_match_handles_variants_and_rejects_common_surname_collision(self) -> None:
        self.assertTrue(matching_mod.person_author_match("Lin Hanlin; Zheng Hao", "Hanlin Lin; Hao Zheng"))
        self.assertTrue(matching_mod.person_author_match("Francisco J. Fernández", "Fernández Fernández Francisco Javier"))
        self.assertTrue(matching_mod.person_author_match("Michael Reale, Ph.D.", "Michael Reale"))
        self.assertTrue(matching_mod.person_author_match("V. Shakhmurov R. Shahmurov", "Rishad Shahmurov; Veli Shakhmurov"))
        self.assertTrue(matching_mod.person_author_match("Baiying Liu", "liubaiying101", "", "liubaiying101"))
        self.assertTrue(matching_mod.person_author_match("Tao Hu; Quanyu Tang", "taohu-hub; QuanyuTang"))
        # Common surname with different given names MUST NOT match!
        self.assertFalse(matching_mod.person_author_match("Mengyu Cao; Hong Liu", "Heng Li; Xizhi Liu"))
        self.assertFalse(matching_mod.person_author_match("Zhi-Wei Sun", "OpenAI"))
        self.assertFalse(matching_mod.person_author_match("Georgios Papas", "Manvir Jaswal"))

    def test_groups_companion_repos_and_exact_title_mirrors(self) -> None:
        records = [
            # 1. Paper + companion repo (same authors + named prefix)
            {"id": "arxiv/2607.09632", "source": "arxiv", "title": "Lean-QIT: Towards a Formal Infrastructure for Quantum Information Theory",
             "authors": "Chengkai Zhu; Xin Wang", "published": "2026-07-10"},
            {"id": "github/QuAIR__Lean-QIT", "source": "github", "title": "Lean-QIT",
             "authors": "Chengkai Zhu; Xin Wang", "published": "2026-07-01", "repo": "https://github.com/QuAIR/Lean-QIT"},
            # 2. Paper + org-authored companion repo (named prefix + citation)
            {"id": "arxiv/2610.30216", "source": "arxiv", "title": "Lean-QuantumAlg: A Framework for AI Agents to Produce Quantum Algorithms",
             "authors": "Lei Zhang; Xin Wang", "published": "2026-10-20"},
            {"id": "github/QudeLeap__Lean-QuantumAlg", "source": "github", "title": "QuantumAlg",
             "authors": "QudeLeap", "published": "2026-10-15", "repo": "https://github.com/QudeLeap/Lean-QuantumAlg"},
            # 3. Cross-venue paper mirror with reversed East Asian author order
            {"id": "arxiv/2612.20629", "source": "arxiv", "title": "Fusion categories without pivotal structures",
             "authors": "Lin Hanlin; Zheng Hao", "published": "2026-12-10"},
            {"id": "hexagon/2612.02220", "source": "hexagon", "title": "Fusion categories without pivotal structures",
             "authors": "Hanlin Lin; Hao Zheng", "published": "2026-12-08"},
            # 4. Multi-repo CITATION.cff sharing one paper (TNLean + QICLean -> 2607.07857): MUST STAY SEPARATE
            {"id": "arxiv/2607.07857", "source": "arxiv", "title": "Multi-agent Autoformalization of Tensor Network Theory",
             "authors": "Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "published": "2026-07-05"},
            {"id": "github/LionSR__TNLean", "source": "github", "title": "TNLean",
             "authors": "Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "published": "2026-02-07", "repo": "https://github.com/LionSR/TNLean"},
            {"id": "github/LionSR__QICLean", "source": "github", "title": "QICLean",
             "authors": "Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "published": "2026-05-01", "repo": "https://github.com/LionSR/QICLean"},
            # 4b. Strictly 1-to-1 CITATION.cff repo -> paper: SHOULD UNIFY
            {"id": "arxiv/2608.55555", "source": "arxiv", "title": "Single Companion Formalization Paper",
             "authors": "Alice Example", "published": "2026-08-05"},
            {"id": "github/alice__unique-companion", "source": "github", "title": "Unique Companion",
             "authors": "Alice Example", "published": "2026-08-01", "repo": "https://github.com/alice/unique-companion"},
            # 5. Distinct author tool citing paper (MUST STAY SEPARATE)
            {"id": "github/LionSR__TeXRA", "source": "github", "title": "TeXRA: An AI Theorist",
             "authors": "Sirui Lu", "published": "2026-01-01", "repo": "https://github.com/LionSR/TeXRA"},
            # 6. Official lab announcement + official repo
            {"id": "web/openai-navier-stokes", "source": "web", "title": "On the Navier–Stokes Millennium Prize Problem",
             "authors": "", "published": "2026-11-01"},
            {"id": "github/openai__NavierStokesAndEuler", "source": "github", "title": "NavierStokesAndEuler",
             "authors": "openai", "published": "2026-11-01", "repo": "https://github.com/openai/NavierStokesAndEuler"},
            # 7. Hexagon org paper with declared Palomar formalization (Nous Research)
            {"id": "hexagon/2612.03575", "source": "hexagon", "title": "Uniform Exterior-Quotient Instanton Symbols for Three Classical Compact Symmetric-Space Families",
             "authors": "Nous Research", "published": "2026-12-12",
             "formalizations": ["https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-11-000046&version=1"]},
            {"id": "palomar/PALOMAR-2026-12-11-000046", "source": "palomar", "title": "Uniform Exterior-Quotient Instanton Symbols for Three Classical Compact Symmetric-Space Families",
             "authors": "Jeffrey Quesnelle", "published": "2026-12-11",
             "summary": "Proves four uniform real flat-space exterior-quotient instanton symbols."},
            # 8. NEGATIVE: Different authors sharing exact conjecture title MUST NOT merge
            {"id": "arxiv/2609.04176", "source": "arxiv", "title": "Catalan's constant is irrational",
             "authors": "Zhi-Wei Sun", "published": "2026-09-05"},
            {"id": "openai-math/Catalans-constant-is-irrational", "source": "openai-math", "title": "Catalan's constant is irrational",
             "authors": "OpenAI", "published": "2026-10-05"},
            # 9. NEGATIVE: Third-party Palomar formalization of another author's paper MUST NOT merge
            {"id": "hexagon/2612.02623", "source": "hexagon", "title": "Stable trailing digits of Graham's number in arbitrary radices",
             "authors": "Marco Ripà", "published": "2026-12-10",
             "formalizations": ["https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-14-000065"]},
            {"id": "palomar/PALOMAR-2026-12-14-000065", "source": "palomar", "title": "Stable trailing digits of Graham's number in arbitrary radices",
             "authors": "Aldo Roberto Pessolano", "published": "2026-12-14",
             "summary": "A Lean formalization of Marco Ripà's number-theoretic argument."},
            # 10. NEGATIVE: Multi-paper umbrella repo MUST NOT collapse its child papers
            {"id": "github/roos-j__lean-spherical", "source": "github", "title": "Lean Spherical",
             "authors": "Joris Roos", "repo": "https://github.com/roos-j/lean-spherical"},
            {"id": "arxiv/2602.17613", "source": "arxiv", "title": "Power weight inequalities for spherical maximal functions",
             "authors": "Marco Fraccaroli; Joris Roos; Andreas Seeger", "repo": "https://github.com/roos-j/lean-spherical"},
            {"id": "arxiv/2610.18316", "source": "arxiv", "title": "Endpoint power weight inequalities for spherical maximal functions",
             "authors": "Marco Fraccaroli; Joris Roos; Andreas Seeger", "repo": "https://github.com/roos-j/lean-spherical"},
            # 11. NEGATIVE: Different paper by same author sharing 2 generic topic words (navier-stokes) without citation
            {"id": "github/tristanbuckmaster__navier-stokes", "source": "github", "title": "Navier Stokes",
             "authors": "tristanbuckmaster", "repo": "https://github.com/tristanbuckmaster/navier-stokes"},
            {"id": "hexagon/2611.00143", "source": "hexagon", "title": "Non-Uniqueness of Leray-Hopf Solutions to the Unforced Three-Dimensional Navier-Stokes Equations",
             "authors": "Tristan Buckmaster; Matei Coiculescu; Chen Li"},
            # 12. NEGATIVE: General topic library formalizing one paper MUST NOT merge into that paper
            {"id": "github/igor-kortchemski__random-trees-lean", "source": "github", "title": "Random Trees in Lean",
             "authors": "Igor Kortchemski", "repo": "https://github.com/igor-kortchemski/random-trees-lean"},
            {"id": "hexagon/2611.00820", "source": "hexagon", "title": "The speed of biased random walk on leafless Bienaymé trees is monotone",
             "authors": "Igor Kortchemski"},
            # 13. NEGATIVE: Palomar entry formalizing two distinct papers MUST NOT merge into one of them
            {"id": "arxiv/2602.18719", "source": "arxiv", "title": "Constructive discretization and approximation in reproducing kernel Hilbert spaces",
             "authors": "Abdellah Chkifa; Mario Ullrich",
             "formalizations": ["https://palomar-registry.org/entry.html?id=PALOMAR-2026-10-14-000002"]},
            {"id": "palomar/PALOMAR-2026-10-14-000002", "source": "palomar", "title": "The sparsification theorem of Batson, Spielman and Srivastava",
             "authors": "Mario Ullrich",
             "formalizes": [
                 {"title": "Twice-Ramanujan sparsifiers", "identifier": "arXiv:0808.0163", "relationship": "formalizes"},
                 {"title": "Constructive discretization", "record": "arxiv/2602.18719", "identifier": "arXiv:2602.18719", "relationship": "formalizes"},
             ]},
            # 14. Cited distinctive slug (3 tokens) when repo also cites a prerequisite paper by the same author
            {"id": "github/telaviv__four-exponentials-cm-periods", "source": "github", "title": "Four Exponentials Cm Periods",
             "authors": "Shawn Krisman", "repo": "https://github.com/telaviv/four-exponentials-cm-periods"},
            {"id": "hexagon/2611.00170", "source": "hexagon", "title": "A Lean formalization of Waldschmidt's subgroup theorem with period term for groups with elliptic factors",
             "authors": "Shawn Krisman"},
            {"id": "hexagon/2611.00171", "source": "hexagon", "title": "Four exponentials at CM and Beta periods",
             "authors": "Shawn Krisman"},
            # 15. NEGATIVE: 2026 Lean formalization repo formalizing a 2020 paper with 1 shared co-author MUST NOT merge
            {"id": "arxiv/2009.12982", "source": "arxiv", "title": "Quantum soundness of the classical low individual degree test",
             "authors": "Zhengfeng Ji; Anand Natarajan; Thomas Vidick; John Wright; Henry Yuen", "published": "2020-09-28"},
            {"id": "github/LionSR__LDT-comparator", "source": "github", "title": "LDT-comparator: Comparator Challenge for the Quantum Low Individual-Degree Test",
             "authors": "Sirui Lu; Ruixuan Deng; Zhengfeng Ji", "published": "2026-08-18", "repo": "https://github.com/LionSR/LDT-comparator"},
            # 16. Same-source duplicates: Hexagon re-upload, OpenAI Math date-stamped revision, Palomar identical summary
            {"id": "hexagon/2612.01363", "source": "hexagon", "title": "A solution to the Motzkin-Schmidt strip problem",
             "authors": "Romain Speciel", "published": "2026-12-08"},
            {"id": "hexagon/2612.01543", "source": "hexagon", "title": "A solution to the Motzkin-Schmidt strip problem",
             "authors": "Romain Speciel", "published": "2026-12-09"},
            {"id": "openai-math/Finite-ordinary-mmp", "source": "openai-math", "title": "Finite ordinary minimal model programs on compact Kähler fourfolds",
             "authors": "OpenAI", "published": "2026-09-24"},
            {"id": "openai-math/Finite-ordinary-mmp-September-24-2026", "source": "openai-math", "title": "Finite ordinary minimal model programs on compact Kähler fourfolds",
             "authors": "OpenAI", "published": "2026-09-24"},
            {"id": "palomar/PALOMAR-2026-08-31-000007", "source": "palomar", "title": "MaxWellApexLab/BicausalOT-palomar",
             "authors": "KT. Wu", "published": "2026-08-31",
             "summary": "A Lean 4 formalization of the Bellman value representation for bicausal optimal transport over finite horizon discrete probability spaces."},
            {"id": "palomar/PALOMAR-2026-08-31-000009", "source": "palomar", "title": "MaxWellApexLab/BicausalOT-palomar",
             "authors": "KT. Wu", "published": "2026-08-31",
             "summary": "A Lean 4 formalization of the Bellman value representation for bicausal optimal transport over finite horizon discrete probability spaces."},
            # 17. NEGATIVE same-source: different authors with same Hexagon title MUST NOT merge
            {"id": "hexagon/2612.02146", "source": "hexagon", "title": "The sphere packing problem in dimension 4",
             "authors": "Kevin Li", "published": "2026-12-10"},
            {"id": "hexagon/2612.02584", "source": "hexagon", "title": "The sphere packing problem in dimension 4",
             "authors": "Manvir Jaswal", "published": "2026-12-11"},
            # 18. NEGATIVE same-source: Palomar owner/repo entries with DIFFERENT summaries MUST NOT merge
            {"id": "palomar/PALOMAR-2026-08-19-000005", "source": "palomar", "title": "dcposch/jc2-lean",
             "authors": "Dan Clemens Posch", "published": "2026-08-19",
             "summary": "Lean 4 / Mathlib formalization of Theorem A (ODE rigidity, all weights positive on finite interval)."},
            {"id": "palomar/PALOMAR-2026-08-20-000001", "source": "palomar", "title": "dcposch/jc2-lean",
             "authors": "Dan Clemens Posch", "published": "2026-08-20",
             "summary": "Lean 4 / Mathlib formalization of the vertex-gap obstruction at (k, d2) for planar degree bounds."},
        ]
        citations = [
            {"citing_id": "github/QuAIR__Lean-QIT", "cited_id": "arxiv/2607.09632", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/QudeLeap__Lean-QuantumAlg", "cited_id": "arxiv/2610.30216", "relation": "cites", "same_group": False, "context": ""},
            {"citing_id": "arxiv/2609.05157", "cited_id": "github/LionSR__TNLean", "relation": "cites", "same_group": False, "context": "Cites companion paper arXiv:2607.07857 (OpenAlex)"},
            {"citing_id": "arxiv/2609.05157", "cited_id": "github/LionSR__QICLean", "relation": "cites", "same_group": False, "context": "Cites companion paper arXiv:2607.07857 (OpenAlex)"},
            {"citing_id": "arxiv/2609.05157", "cited_id": "github/alice__unique-companion", "relation": "cites", "same_group": False, "context": "Cites companion paper arXiv:2608.55555 (OpenAlex)"},
            {"citing_id": "github/LionSR__TeXRA", "cited_id": "arxiv/2607.07857", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/roos-j__lean-spherical", "cited_id": "arxiv/2602.17613", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/roos-j__lean-spherical", "cited_id": "arxiv/2610.18316", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/igor-kortchemski__random-trees-lean", "cited_id": "hexagon/2611.00820", "relation": "formalizes", "same_group": True, "context": ""},
            {"citing_id": "github/telaviv__four-exponentials-cm-periods", "cited_id": "hexagon/2611.00170", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/telaviv__four-exponentials-cm-periods", "cited_id": "hexagon/2611.00171", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/LionSR__LDT-comparator", "cited_id": "arxiv/2009.12982", "relation": "formalizes", "same_group": True, "context": ""},
        ]

        groups, _ = graph_mod.build_work_groups(records, citations)
        by_wid = {g.work_id: dict(g.members) for g in groups}

        self.assertEqual(by_wid.get("arxiv/2607.09632"), {
            "arxiv/2607.09632": "primary",
            "github/QuAIR__Lean-QIT": "code",
        })
        self.assertEqual(by_wid.get("arxiv/2610.30216"), {
            "arxiv/2610.30216": "primary",
            "github/QudeLeap__Lean-QuantumAlg": "code",
        })
        self.assertEqual(by_wid.get("arxiv/2612.20629"), {
            "arxiv/2612.20629": "primary",
            "hexagon/2612.02220": "version",
        })
        self.assertEqual(by_wid.get("arxiv/2608.55555"), {
            "arxiv/2608.55555": "primary",
            "github/alice__unique-companion": "code",
        })
        self.assertEqual(by_wid.get("web/openai-navier-stokes"), {
            "web/openai-navier-stokes": "primary",
            "github/openai__NavierStokesAndEuler": "code",
        })
        self.assertEqual(by_wid.get("hexagon/2612.03575"), {
            "hexagon/2612.03575": "primary",
            "palomar/PALOMAR-2026-12-11-000046": "formalization",
        })
        self.assertEqual(by_wid.get("hexagon/2611.00171"), {
            "hexagon/2611.00171": "primary",
            "github/telaviv__four-exponentials-cm-periods": "code",
        })
        self.assertEqual(by_wid.get("hexagon/2612.01363"), {
            "hexagon/2612.01363": "primary",
            "hexagon/2612.01543": "version",
        })
        self.assertEqual(by_wid.get("openai-math/Finite-ordinary-mmp"), {
            "openai-math/Finite-ordinary-mmp": "primary",
            "openai-math/Finite-ordinary-mmp-September-24-2026": "version",
        })
        self.assertEqual(by_wid.get("palomar/PALOMAR-2026-08-31-000007"), {
            "palomar/PALOMAR-2026-08-31-000007": "primary",
            "palomar/PALOMAR-2026-08-31-000009": "formalization",
        })

        # Negative assertions: multi-repo CITATION.cff (2607.07857/TNLean/QICLean), TeXRA, Catalan, Ripà/Pessolano, Roos umbrella, Buckmaster, Kortchemski library, Ullrich multi-formalize MUST NOT merge
        all_grouped = {rid for g in groups for rid, _ in g.members}
        for singleton in (
            "arxiv/2607.07857",
            "github/LionSR__TNLean",
            "github/LionSR__QICLean",
            "github/LionSR__TeXRA",
            "arxiv/2609.04176",
            "openai-math/Catalans-constant-is-irrational",
            "hexagon/2612.02623",
            "palomar/PALOMAR-2026-12-14-000065",
            "github/roos-j__lean-spherical",
            "arxiv/2602.17613",
            "arxiv/2610.18316",
            "github/tristanbuckmaster__navier-stokes",
            "hexagon/2611.00143",
            "github/igor-kortchemski__random-trees-lean",
            "hexagon/2611.00820",
            "arxiv/2602.18719",
            "palomar/PALOMAR-2026-10-14-000002",
            "hexagon/2611.00170",
            "arxiv/2009.12982",
            "github/LionSR__LDT-comparator",
            "hexagon/2612.02146",
            "hexagon/2612.02584",
            "palomar/PALOMAR-2026-08-19-000005",
            "palomar/PALOMAR-2026-08-20-000001",
        ):
            self.assertNotIn(singleton, all_grouped, f"{singleton} must remain a distinct work")

    def test_decomposed_matching_helpers(self) -> None:
        # record_gh_slug_and_owner: repo URL preferred, github/ record ID fallback
        self.assertEqual(
            WM.record_gh_slug_and_owner("arxiv/2607.09632", "https://github.com/QuAIR/Lean-QIT.git/"),
            ("quair/lean-qit", "quair"),
        )
        self.assertEqual(
            WM.record_gh_slug_and_owner("github/LionSR__TNLean", ""),
            ("lionsr/tnlean", "lionsr"),
        )
        self.assertEqual(WM.record_gh_slug_and_owner("arxiv/2607.09632", ""), ("", ""))

        # Multi-word, single-token, and handle matching helpers
        self.assertTrue(WM._multiword_entries_match(["lin", "hanlin"], ["hanlin", "lin"]))
        self.assertTrue(WM._multiword_entries_match(["v", "shakhmurov", "r", "shahmurov"], ["veli", "shakhmurov"]))
        self.assertTrue(WM._multiword_entries_match(["alex", "shakhmurov"], ["alexander", "shakhmurov"]))
        self.assertFalse(WM._multiword_entries_match(["v", "shakhmurov"], ["veli", "shakhmurov"]))
        self.assertFalse(WM._multiword_entries_match(["hong", "liu"], ["xizhi", "liu"]))
        self.assertTrue(WM._single_token_entry_match(["arthur"], ["arthur", "freitas", "ramos"], "arthurfreitasramos"))
        self.assertFalse(WM._single_token_entry_match(["openai"], ["openai", "team"], "openaiteam"))
        self.assertTrue(WM._handle_matches_entries({"liubaiying101"}, [(["baiying", "liu"], "baiyingliu")]))
        self.assertFalse(WM._handle_matches_entries({"openai"}, [(["open", "ai"], "openai")]))
        self.assertTrue(WM._has_distinctive_handle_overlap({"alicehandle"}, {"alicehandle"}))
        self.assertFalse(WM._has_distinctive_handle_overlap({"short"}, {"short"}))
        self.assertFalse(WM._has_distinctive_handle_overlap({"openai"}, {"openai"}))

        # Shared author counting and slug/title helpers
        self.assertEqual(
            WM.count_shared_person_authors("Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "Erickson Tjoa; Lu Sirui"),
            2,
        )
        self.assertEqual(WM._distinctive_slug_tokens("Lean4-QIT-Formalization-MPS"), ["qit", "mps"])
        self.assertEqual(WM._pub_year("2026-07-10"), 2026)
        self.assertIsNone(WM._pub_year("unknown"))
        self.assertGreater(
            WM._title_token_jaccard(
                WM.norm_title("Spectral gap for frustration free spin chains"),
                WM.norm_title("Spectral gap of frustration free spin models"),
            ),
            0.5,
        )

    def test_decomposed_edge_and_graph_helpers(self) -> None:
        normalized = WE._normalize_live_records([
            {"id": "arxiv/2607.00001", "source": "arxiv", "title": "Alpha", "authors": ["Alice A", "Bob B"]},
            {"id": "arxiv/2607.00002", "source": "arxiv", "title": "Gone", "gone": True},
            {"id": "problem/1", "source": "web", "title": "Open", "problem": True},
            {"id": "github/Owner__MyRepo", "source": "github", "title": "MyRepo", "authors": "Alice A"},
        ])
        self.assertEqual(set(normalized), {"arxiv/2607.00001", "github/Owner__MyRepo"})
        self.assertEqual(normalized["arxiv/2607.00001"]["authors"], "Alice A; Bob B")
        self.assertEqual(normalized["github/Owner__MyRepo"]["gh_slug"], "owner/myrepo")
        self.assertEqual(normalized["github/Owner__MyRepo"]["rname"], "MyRepo")

        self.assertTrue(WE._is_explicit_palomar_formalization(
            "arxiv/2602.18719",
            {"formalizes": [{"identifier": "arXiv:2602.18719", "relationship": "formalizes"}]},
        ))
        self.assertFalse(WE._is_explicit_palomar_formalization(
            "arxiv/2602.18719",
            {"formalizes": [
                {"identifier": "arXiv:2602.18719", "relationship": "formalizes"},
                {"identifier": "arXiv:0808.0163", "relationship": "formalizes"},
            ]},
        ))

        # Guardrail: _assemble_work_groups blocks merging two papers with distinct normalized titles
        by_id = WE._normalize_live_records([
            {"id": "arxiv/2601.00001", "source": "arxiv", "title": "First Distinct Theorem", "published": "2026-01-01"},
            {"id": "arxiv/2601.00002", "source": "arxiv", "title": "Second Distinct Theorem", "published": "2026-01-02"},
            {"id": "github/alice__first-code", "source": "github", "title": "First Code", "published": "2026-01-03"},
        ])
        groups, accepted = WG._assemble_work_groups(by_id, [
            WM.LinkEvidence("arxiv/2601.00001", "github/alice__first-code", "repo_1to1", "alice/first-code"),
            WM.LinkEvidence("arxiv/2601.00002", "github/alice__first-code", "companion_repo_title", "ambiguous"),
        ])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(groups[0].work_id, "arxiv/2601.00001")
        self.assertEqual(dict(groups[0].members), {
            "arxiv/2601.00001": "primary",
            "github/alice__first-code": "code",
        })

    def test_talks_iacr_and_curated_work_links(self) -> None:
        records = [
            # IACR + arXiv exact-title pair -> arxiv is master, iacr is version
            {"id": "arxiv/2603.11111", "source": "arxiv", "title": "Succinct Arguments from Lattices",
             "authors": "Alice Example", "published": "2026-03-01", "category": "research"},
            {"id": "iacr/2026__222", "source": "iacr", "title": "Succinct Arguments from Lattices",
             "authors": "Alice Example", "published": "2026-02-15", "category": "research"},
            # APP master + differently titled talk linked via curated work_of
            {"id": "app/APP-261217-0000", "source": "app", "title": "Bridging Gaps with Tensor Networks",
             "authors": "Sirui Lu", "published": "2026-12-17", "category": "research"},
            {"id": "web/kitp__tensor-networks-talk", "source": "web", "title": "KITP Colloquium: Tensor Network Gaps",
             "authors": "Sirui Lu", "published": "2026-12-10", "category": "talk",
             "work_of": "app/APP-261217-0000", "work_relation": "talk"},
            # Even if someone points a paper at a talk, the talk must never become master
            {"id": "arxiv/2612.88888", "source": "arxiv", "title": "A Different Paper With Talk",
             "authors": "Bob Example", "published": "2026-12-01", "category": "research",
             "work_of": "web/bob__talk"},
            {"id": "web/bob__talk", "source": "web", "title": "Overview Talk",
             "authors": "Bob Example", "published": "2026-11-01", "category": "talk"},
            # Curated work_of target makes GitHub the preferred master over Palomar
            {"id": "github/teorth__pfr", "source": "github", "title": "PFR",
             "authors": "Terence Tao", "published": "2026-09-01", "category": "library"},
            {"id": "palomar/PALOMAR-2026-09-06-000006", "source": "palomar", "title": "Polynomial Freiman-Ruzsa",
             "authors": "Terence Tao", "published": "2026-09-06", "category": "research",
             "work_of": "github/teorth__pfr", "work_relation": "formalization"},
        ]
        groups, _ = graph_mod.build_work_groups(records, [])
        by_wid = {g.work_id: dict(g.members) for g in groups}
        self.assertEqual(by_wid.get("arxiv/2603.11111"), {
            "arxiv/2603.11111": "primary",
            "iacr/2026__222": "version",
        })
        self.assertEqual(by_wid.get("app/APP-261217-0000"), {
            "app/APP-261217-0000": "primary",
            "web/kitp__tensor-networks-talk": "talk",
        })
        self.assertEqual(by_wid.get("arxiv/2612.88888"), {
            "arxiv/2612.88888": "primary",
            "web/bob__talk": "talk",
        })
        self.assertEqual(by_wid.get("github/teorth__pfr"), {
            "github/teorth__pfr": "primary",
            "palomar/PALOMAR-2026-09-06-000006": "formalization",
        })
        self.assertEqual(graph_mod.WORK_PRIMARY_PRIORITY["anthropic-crypto-notes"], 2)

    def test_promote_cross_source_merged_skips_same_source_and_problems(self) -> None:
        merged_rows = [
            ("arxiv/2611.11049", {"key": "2611.11049", "source": "arxiv", "url": "https://arxiv.org/abs/2611.11049", "title": "Paper", "merged_into": "app/APP-261217-0000"}),
            ("palomar/PALOMAR-1", {"key": "PALOMAR-1", "source": "palomar", "url": "https://palomar-registry.org/entry.html?id=PALOMAR-1", "title": "Formal", "merged_into": "github/org__repo"}),
            ("palomar/PALOMAR-DUP", {"key": "PALOMAR-DUP", "source": "palomar", "url": "https://palomar-registry.org/entry.html?id=PALOMAR-DUP", "title": "Dup", "merged_into": "palomar/PALOMAR-1"}),
            ("tnlean/peps-01", {"key": "peps-01", "source": "tnlean", "url": "https://example.org/peps-01", "title": "PEPS", "merged_into": "physics-open-problems/001"}),
        ]
        live_masters = [
            ("app/APP-261217-0000", "Master Paper"),
            ("github/org__repo", "Master Repo"),
        ]
        conn = Mock()
        conn.execute.return_value.fetchall.side_effect = [merged_rows, live_masters]
        res = graph_mod.promote_cross_source_merged(conn, dry_run=True)
        self.assertEqual(res["candidates"], 2)
        self.assertEqual(res["promoted"], 0)
        self.assertEqual(res["pairs"], [
            ("arxiv/2611.11049", "app/APP-261217-0000", "version"),
            ("palomar/PALOMAR-1", "github/org__repo", "formalization"),
        ])

    def test_link_work_member_validation(self) -> None:
        conn = Mock()
        with self.assertRaises(ValueError):
            graph_mod.link_work_member(conn, "app/1", "app/1", relation="talk")
        conn.execute.return_value.fetchone.side_effect = [
            ("app/1", "Paper", "app", "research", False),
            ("web/t1", "Talk", "web", "talk", False),
        ]
        with self.assertRaises(ValueError):
            graph_mod.link_work_member(conn, "app/1", "web/t1", relation="bogus")


class CandidateRecordTests(unittest.TestCase):
    """Which records can belong to a work, read from a test database."""

    def setUp(self) -> None:
        database()
        self.conn = store.conn()
        self.conn.execute("TRUNCATE open_index.records, open_index.entries CASCADE")
        self.addCleanup(self.conn.execute, "TRUNCATE open_index.records, open_index.entries CASCADE")

    def record(self, rid: str, title: str, published: str = "2026-02-01", citations: int = 0, category: str = "research", gone: bool = False) -> None:
        source = rid.split("/")[0]
        self.conn.execute(
            """INSERT INTO open_index.records (id, source, url, title, abstract, published, category, citations_count, gone, record, content_hash)
               VALUES (%s, %s, %s, %s, 'Summary', %s, %s, %s, %s, '{}', %s)""",
            (rid, source, f"https://example.org/{rid}", title, published, category, citations, gone, rid),
        )

    def entry(self, rid: str, **fields: str) -> None:
        self.conn.execute(
            "INSERT INTO open_index.entries (id, entry) VALUES (%s, %s::jsonb)",
            (rid, json.dumps({"source": rid.split("/")[0], "key": rid.split("/")[1], **fields})),
        )

    def test_a_record_is_a_candidate_for_each_of_its_links(self) -> None:
        self.record("arxiv/1", "An early paper that nothing refers to")
        self.record("arxiv/2", "An early paper with a citation", citations=1)
        self.record("arxiv/3", "A recent paper", published="2026-07-01")
        self.record("arxiv/4", "An early paper with a talk")
        self.record("arxiv/5", "  A Title Shared with Another Source ")
        self.record("arxiv/6", "Short title")
        self.record("web/shared", "A title shared with another source")
        self.record("web/short", "short title")
        self.record("web/talk", "The talk")
        self.record("web/gone", "An early paper that nothing refers to", gone=True)
        self.record("web/problem", "An early paper that nothing refers to", category="problem")
        self.conn.execute(
            """INSERT INTO open_index.record_problems (id, source, category, subject, division, formalized, verified, gone)
               VALUES ('web/problem', 'web', 'problem', '', '', false, false, false) ON CONFLICT DO NOTHING"""
        )
        self.entry("arxiv/1", title="An early paper that nothing refers to")
        self.entry("web/talk", work_of="arxiv/4", work_relation="talk")
        self.entry("web/shared", work_relation="announcement")

        plans: list[str] = []

        def execute(sql: str) -> Any:
            plans.append("\n".join(row[0] for row in self.conn.execute(f"EXPLAIN {sql}").fetchall()))
            return self.conn.execute(sql)

        for full in (False, True):
            with self.subTest(full=full):
                found = list(graph_mod._candidate_records(Mock(execute=execute), full=full))
                self.assertEqual([r["id"] for r in found], ["arxiv/2", "arxiv/3", "arxiv/4", "arxiv/5", "web/shared", "web/short", "web/talk"])
                by_id = {r["id"]: r for r in found}
                self.assertEqual((by_id["web/talk"]["work_of"], by_id["web/talk"]["work_relation"]), ("arxiv/4", "talk"))
                self.assertEqual((by_id["web/shared"]["work_of"], by_id["web/shared"]["work_relation"]), ("", "announcement"))
                self.assertEqual(by_id["arxiv/3"].get("summary"), "Summary" if full else None)
                self.assertEqual(by_id["arxiv/3"].get("url"), "https://example.org/arxiv/3" if full else None)
                # Each of the two large tables is read once.
                self.assertEqual(len(re.findall(r" on records\b", plans[-1])), 1, plans[-1])
                self.assertEqual(len(re.findall(r" on entries\b", plans[-1])), 1, plans[-1])


if __name__ == "__main__":
    unittest.main()
