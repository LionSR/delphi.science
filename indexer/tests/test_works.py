"""Unit tests for canonical work identity grouping (indexer/works.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

INDEXER = Path(__file__).resolve().parents[1]
if str(INDEXER) not in sys.path:
    sys.path.insert(0, str(INDEXER))

import works as W


class WorkGroupingTests(unittest.TestCase):
    def test_norm_title_handles_latex_and_greek(self) -> None:
        self.assertEqual(W.norm_title("Ridout's theorem for $π$"), W.norm_title(r"Ridout's theorem for $\pi$"))
        self.assertEqual(
            W.norm_title("The local character of $G$-closure for nonconvex integral functionals}"),
            W.norm_title("The Local Character of G-Closure for Nonconvex Integral Functionals"),
        )
        self.assertEqual(
            W.norm_title("Trifferent codes have exponential growth strictly below $3/2$"),
            W.norm_title("Trifferent codes have exponential growth strictly below 3/2"),
        )

    def test_person_author_match_handles_variants_and_rejects_common_surname_collision(self) -> None:
        self.assertTrue(W.person_author_match("Lin Hanlin; Zheng Hao", "Hanlin Lin; Hao Zheng"))
        self.assertTrue(W.person_author_match("Francisco J. Fernández", "Fernández Fernández Francisco Javier"))
        self.assertTrue(W.person_author_match("Michael Reale, Ph.D.", "Michael Reale"))
        self.assertTrue(W.person_author_match("V. Shakhmurov R. Shahmurov", "Rishad Shahmurov; Veli Shakhmurov"))
        self.assertTrue(W.person_author_match("Baiying Liu", "liubaiying101", "", "liubaiying101"))
        self.assertTrue(W.person_author_match("Tao Hu; Quanyu Tang", "taohu-hub; QuanyuTang"))
        # Common surname with different given names MUST NOT match!
        self.assertFalse(W.person_author_match("Mengyu Cao; Hong Liu", "Heng Li; Xizhi Liu"))
        self.assertFalse(W.person_author_match("Zhi-Wei Sun", "OpenAI"))
        self.assertFalse(W.person_author_match("Georgios Papas", "Manvir Jaswal"))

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
            # 4. CITATION.cff companion repos for one paper
            {"id": "arxiv/2607.07857", "source": "arxiv", "title": "Multi-agent Autoformalization of Tensor Network Theory",
             "authors": "Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "published": "2026-07-05"},
            {"id": "github/LionSR__TNLean", "source": "github", "title": "TNLean",
             "authors": "Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "published": "2026-02-07", "repo": "https://github.com/LionSR/TNLean"},
            {"id": "github/LionSR__QICLean", "source": "github", "title": "QICLean",
             "authors": "Sirui Lu; Erickson Tjoa; J. Ignacio Cirac", "published": "2026-05-01", "repo": "https://github.com/LionSR/QICLean"},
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
        ]
        citations = [
            {"citing_id": "github/QuAIR__Lean-QIT", "cited_id": "arxiv/2607.09632", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/QudeLeap__Lean-QuantumAlg", "cited_id": "arxiv/2610.30216", "relation": "cites", "same_group": False, "context": ""},
            {"citing_id": "arxiv/2609.05157", "cited_id": "github/LionSR__TNLean", "relation": "cites", "same_group": False, "context": "Cites companion paper arXiv:2607.07857 (OpenAlex)"},
            {"citing_id": "arxiv/2609.05157", "cited_id": "github/LionSR__QICLean", "relation": "cites", "same_group": False, "context": "Cites companion paper arXiv:2607.07857 (OpenAlex)"},
            {"citing_id": "github/LionSR__TeXRA", "cited_id": "arxiv/2607.07857", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/roos-j__lean-spherical", "cited_id": "arxiv/2602.17613", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/roos-j__lean-spherical", "cited_id": "arxiv/2610.18316", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/igor-kortchemski__random-trees-lean", "cited_id": "hexagon/2611.00820", "relation": "formalizes", "same_group": True, "context": ""},
            {"citing_id": "github/telaviv__four-exponentials-cm-periods", "cited_id": "hexagon/2611.00170", "relation": "cites", "same_group": True, "context": ""},
            {"citing_id": "github/telaviv__four-exponentials-cm-periods", "cited_id": "hexagon/2611.00171", "relation": "cites", "same_group": True, "context": ""},
        ]

        groups, _ = W.build_work_groups(records, citations)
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
        self.assertEqual(by_wid.get("arxiv/2607.07857"), {
            "arxiv/2607.07857": "primary",
            "github/LionSR__QICLean": "code",
            "github/LionSR__TNLean": "code",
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

        # Negative assertions: TeXRA, Catalan, Ripà/Pessolano, Roos umbrella, Buckmaster, Kortchemski library, Ullrich multi-formalize MUST NOT merge
        all_grouped = {rid for g in groups for rid, _ in g.members}
        for singleton in (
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
        ):
            self.assertNotIn(singleton, all_grouped, f"{singleton} must remain a distinct work")


if __name__ == "__main__":
    unittest.main()
