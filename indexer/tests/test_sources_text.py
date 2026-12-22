from __future__ import annotations

import unittest

import delphi.core.taxonomy as TX
from delphi.sources import clean, markdown_text, trim
from delphi.sources.problems_physics import PhysicsOpenProblems


class SourcesTextTests(unittest.TestCase):
    def test_clean_preserves_math_inequalities_while_stripping_html_tags(self) -> None:
        self.assertEqual(
            clean("We prove <em>strictly</em> that 0 < r <= 1 and 1671/2000 < C_{13b} < 1."),
            "We prove strictly that 0 < r <= 1 and 1671/2000 < C_{13b} < 1.",
        )
        self.assertEqual(
            clean('<p>See <a href="https://example.org">paper</a> for $x<y$ and $y>z$.</p>'),
            "See paper for $x<y$ and $y>z$.",
        )

    def test_markdown_text_strips_headings_emphasis_and_code_without_breaking_math(self) -> None:
        self.assertEqual(
            clean(markdown_text("Furstenberg's `times p, times q` conjectures")),
            "Furstenberg's times p, times q conjectures",
        )
        self.assertEqual(
            clean(markdown_text("## Plain-Language Summary\n**Recovered question.** Compare \\(\\Delta\\)-resolutions and $\\mathrm{ex}^*_k(n, H)$.")),
            "Plain-Language Summary Recovered question. Compare \\(\\Delta\\)-resolutions and $\\mathrm{ex}^*_k(n, H)$.",
        )
        self.assertEqual(
            clean(markdown_text("Elliptic curve $`E/\\mathbb Q`$ over $\\mathbb{Q}$.")),
            "Elliptic curve $E/\\mathbb Q$ over $\\mathbb{Q}$.",
        )

    def test_trim_backs_up_before_unclosed_math(self) -> None:
        text = "A " * 20 + "The bound is $\\phi_{\\mathrm{cong}}(T) \\le 99997/100000$ in all cases."
        out = trim(text, 65)
        self.assertEqual(out, "A " * 20 + "The bound is…")

        text2 = "A " * 20 + "Worst-case time \\[ L_q[1/2, \\sqrt{12}] \\] holds."
        out2 = trim(text2, 70)
        self.assertEqual(out2, "A " * 20 + "Worst-case time…")

    def test_physics_problem_domains_map_to_arxiv_codes(self) -> None:
        for domain in (
            "High-energy physics", "Gravitation", "Astrophysics", "Nuclear physics", "Cosmology",
            "Quantum information", "Quantum physics", "Optics & photonics", "Atomic & molecular",
            "Condensed matter", "Statistical physics", "Plasma physics", "Soft matter", "Materials",
            "Mathematical physics", "Fluid dynamics", "Nonlinear dynamics", "Biophysics", "Interdisciplinary",
            "Mathematical QM & spectral theory", "Quantum many-body theory", "Entanglement theory",
            "Computability & undecidability", "quantum many-body physics",
        ):
            code = TX.subject_of(domain)
            self.assertTrue(TX.is_code(code), f"{domain!r} did not map to a valid arXiv code: {code!r}")

        for area in (
            "Density functional theory and atomic asymptotics",
            "Quantum lattice systems and certified computation",
            "Glassy dynamics and stochastic processes",
            "Moiré materials and spectral theory",
            "Tensor networks and topological matter",
        ):
            code = PhysicsOpenProblems._area_code(area)
            self.assertTrue(TX.is_code(code), f"{area!r} did not map to a valid arXiv code: {code!r}")


if __name__ == "__main__":
    unittest.main()
