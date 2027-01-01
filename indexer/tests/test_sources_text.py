from __future__ import annotations

import unittest

import delphi.core.taxonomy as TX
from delphi.sources import AnthropicCryptoNotes, Source, clean, detect, markdown_text, normalize_paragraphs, normalize_summary, normalize_title, trim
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

        currency = "A grant of $500 supports " + "experimental work " * 40
        out3 = trim(currency, 600)
        self.assertTrue(out3.startswith("A grant of $500 supports experimental work"))
        self.assertGreater(len(out3), 500)

    def test_physics_problem_domains_map_to_arxiv_codes(self) -> None:
        for domain in (
            "High-energy physics", "Gravitation", "Astrophysics", "Nuclear physics", "Cosmology",
            "Quantum information", "Quantum physics", "Optics & photonics", "Atomic & molecular",
            "Condensed matter", "Statistical physics", "Plasma physics", "Soft matter", "Materials",
            "Mathematical physics", "Fluid dynamics", "Nonlinear dynamics", "Biophysics", "Interdisciplinary",
            "Mathematical QM & spectral theory", "Quantum many-body theory", "Entanglement theory",
            "Computability & undecidability", "quantum many-body physics",
            "Black holes & semiclassical gravity", "Quantum gravity & cosmology",
            "Holography & gravitational complexity", "Renormalization group & critical phenomena",
            "Quantum computing › Photonic resource states", "Mathematical physics › Electron gas",
            "Condensed matter › Frustrated quantum magnets", "Celestial mechanics › Three-body problem",
            "Discrete geometry › Sphere packings",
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

    def test_source_entry_and_normalize_title_strip_markdown_and_latex_at_ingestion(self) -> None:
        self.assertEqual(
            normalize_title("**Winding number forces universal synchronisation**"),
            "Winding number forces universal synchronisation",
        )
        self.assertEqual(
            normalize_title("** Spaced bold title **"),
            "Spaced bold title",
        )
        self.assertEqual(
            normalize_title("Calculating the floor of y**(1/m)"),
            "Calculating the floor of y**(1/m)",
        )
        self.assertEqual(
            normalize_title("\\textbf{A \\textit{b}-Mass Function in Melrose's \\textit{b}-Geometry} (D\\`ebes-Deschamps, R.~Clark)"),
            "A b-Mass Function in Melrose's b-Geometry (Dèbes-Deschamps, R. Clark)",
        )
        self.assertEqual(
            normalize_title("The Quasi-Riemann Hypothesis: $`\\Re s\\gt 7/8`$"),
            "The Quasi-Riemann Hypothesis: $\\Re s\\gt 7/8$",
        )

        class DummySource(Source):
            name = "dummy"

        rec = DummySource().entry(
            "1",
            title="**Bold** `code` and \\emph{italic}",
            summary="## Summary\n**Recovered question.** Let $`x^2`$ be positive.",
            problem={"statement": "First **para**.\n\n```math\nF_{jk}=\\tfrac12\n```\n\nSecond *para*."},
        )
        self.assertEqual(rec["title"], "Bold code and italic")
        self.assertEqual(rec["summary"], "Summary Recovered question. Let $x^2$ be positive.")
        self.assertEqual(rec["problem"]["statement"], "First para.\n\n$$F_{jk}=\\tfrac12$$\n\nSecond para.")
        self.assertEqual(normalize_paragraphs("A **bold** line.\n\nSecond `code` line."), "A bold line.\n\nSecond code line.")
        self.assertEqual(
            normalize_summary("The identity is\n\n```math\nx^2 + y^2 = z^2\n```"),
            "The identity is $$x^2 + y^2 = z^2$$",
        )

    def test_anthropic_crypto_notes_detect_and_parse(self) -> None:
        src, key = detect("https://github.com/anthropics/crypto-notes/tree/main/notes/000018-pke-from-three-xors")
        self.assertEqual(src.name, "anthropic-crypto-notes")
        self.assertEqual(key, "000018-pke-from-three-xors")

        adapter = AnthropicCryptoNotes()
        adapter.__dict__["_subjects"] = {
            "000210-gowers-u4-polynomial-inverse": "math.NT",
            "000220-quantum-entropy-new-inequality": "quant-ph",
        }
        rec = adapter._parse_readme(
            "000018-pke-from-three-xors",
            "# 000018: Public-key encryption from three XORs and an AND gate\n\n"
            "By Claude.\n\n"
            "In a secret string *s* of *n* bits, five positions are picked. "
            "See [the paper](pke-from-three-xors.pdf) and [lean/](lean).\n\n"
            "## Details\nMore text.",
        )
        self.assertEqual(rec["title"], "Public-key encryption from three XORs and an AND gate")
        self.assertEqual(rec["authors"], ["Anthropic"])
        self.assertEqual(rec["ai_models"], ["Claude"])
        self.assertEqual(rec["domain"], "cs.CR")
        self.assertEqual(rec["origin"], "ai-generated")
        self.assertTrue(rec["formalized"])
        self.assertEqual(
            rec["pdf"],
            "https://github.com/anthropics/crypto-notes/blob/main/notes/000018-pke-from-three-xors/pke-from-three-xors.pdf",
        )
        self.assertTrue(rec["summary"].startswith("In a secret string s of n bits"))

        qrec = adapter._parse_readme(
            "000220-quantum-entropy-new-inequality",
            "# 000220: An inequality for quantum entropy beyond strong subadditivity\n\n"
            "By Claude.\n\n"
            "We prove an inequality on 28 finite-dimensional systems. See [the paper](quantum-entropy-new-inequality.pdf).\n",
        )
        self.assertEqual(qrec["domain"], "quant-ph")
        self.assertNotIn("formalized", qrec)

    def test_harvest_deadline_aborts_source_reads(self) -> None:
        import time
        import delphi.sources as S
        import delphi.sources.base as SB

        prev = SB.DEADLINE
        SB.DEADLINE = time.monotonic() - 1.0
        try:
            with self.assertRaises(S.HarvestDeadline):
                S.get("https://example.invalid/unreachable", cache=False)
        finally:
            SB.DEADLINE = prev

    def test_html_sup_sub_and_nested_markdown_normalization(self) -> None:
        self.assertEqual(
            normalize_title("The sum of two public permutations is a random function, to almost 2<sup>n</sup> queries"),
            "The sum of two public permutations is a random function, to almost $2^{n}$ queries",
        )
        self.assertEqual(
            normalize_title("Monotone circuits for perfect matching need size 2<sup>Ω(n)</sup>"),
            "Monotone circuits for perfect matching need size $2^{\\Omega(n)}$",
        )
        self.assertEqual(
            normalize_title("Factoring polynomials over finite fields deterministically in time *n*<sup>O(log log *n*)</sup>, under GRH"),
            "Factoring polynomials over finite fields deterministically in time $n^{O(\\log \\log n)}$, under GRH",
        )
        self.assertEqual(
            normalize_title("Polyhedra have diameter *n*<sup>O(√log *d*)</sup>"),
            "Polyhedra have diameter $n^{O(\\sqrt{\\log d})}$",
        )
        self.assertEqual(
            normalize_title("Random 3-CNFs are hard for resolution over parities, up to nearly *n*² clauses"),
            "Random 3-CNFs are hard for resolution over parities, up to nearly n² clauses",
        )
        self.assertEqual(
            normalize_title("Our 1<sup>st</sup> and 2<sup>nd</sup> theorems on *s*<sub>i</sub> and 2^(*n*<sup>0.8</sup>)"),
            "Our 1st and 2nd theorems on $s_{i}$ and $2^{n^{0.8}}$",
        )
        self.assertEqual(
            normalize_summary("> **Theorem.** We push the bound from 3*n* to **5.23*n*** and **3*n*/2 − O(log *n*)**."),
            "Theorem. We push the bound from 3n to 5.23n and 3n/2 − O(log n).",
        )

    def test_markdown_wrapping_math_spans_is_stripped_without_corrupting_math(self) -> None:
        self.assertEqual(
            normalize_summary(
                "**If every algorithm needs time $N^{1.9}$ on some inputs, then Merkle's protocol takes time $M^{1.66}$ to break.**"
            ),
            "If every algorithm needs time $N^{1.9}$ on some inputs, then Merkle's protocol takes time $M^{1.66}$ to break.",
        )
        self.assertEqual(
            normalize_summary("**The \\(K\\)-theory of Johnson--Wilson theory.** Compute \\(\\mathrm{TC}\\)."),
            "The \\(K\\)-theory of Johnson--Wilson theory. Compute \\(\\mathrm{TC}\\).",
        )
        self.assertEqual(
            normalize_summary("**Rdim of \\(D^b Sing\\)** and *italicized $x^2$ phrase*."),
            "Rdim of \\(D^b Sing\\) and italicized $x^2$ phrase.",
        )
        self.assertEqual(
            normalize_summary(
                "For a Banach space $X$, $B_X$ is not a retract of $B_{X^{**}}$ and $\\mathcal{A}^{**}$ has two Arens products."
            ),
            "For a Banach space $X$, $B_X$ is not a retract of $B_{X^{**}}$ and $\\mathcal{A}^{**}$ has two Arens products.",
        )
        self.assertEqual(
            normalize_title("Calculating the floor of y**(1/m)"),
            "Calculating the floor of y**(1/m)",
        )

    def test_openai_math_nested_parts_and_oqp_multiline_entries_parse(self) -> None:
        from unittest.mock import patch
        from delphi.sources import identity
        from delphi.sources.registries import OpenAIMath
        from delphi.sources.problems_physics import OpenQuantumProblems

        pad = "".join(
            f"&emsp;[Paper {i}](preprints/Paper-{i}-December-30-2026/paper.pdf) Summary {i}.</td></tr></tbody>\n"
            for i in range(100)
        )
        contents = (
            "**389. The arithmetic tensor curve.**</td></tr></tbody>\n"
            "&emsp;[I. First part](preprints/The-arithmetic-tensor-curve-December-30-2026/I/paper.pdf) Summary I.</td></tr></tbody>\n"
            "&emsp;[VII.A. Companion](preprints/The-arithmetic-tensor-curve-December-30-2026/VII.A/paper.pdf) Summary VII.A.</td></tr></tbody>\n"
            + pad
        )
        overview = r"\cataloguesection{Number Theory}{1}\resultentry{389}"
        lean = "id: ../preprints/The-arithmetic-tensor-curve-December-30-2026/I/paper.pdf\n"
        history = "**Withdrawals**\n**Fixes**\n"

        def fake_om_text(url: str, max_age: int = 0) -> str:
            if url.endswith("CONTENTS.md"):
                return contents
            if url.endswith("overview.tex"):
                return overview
            if url.endswith("formalization.yaml"):
                return lean
            if url.endswith("history.md"):
                return history
            raise AssertionError(url)

        with patch("delphi.sources.registries.SB.get_text", side_effect=fake_om_text):
            oai = OpenAIMath()
            cat = oai.catalogue
        self.assertEqual(len(cat), 102)
        for key, rec in cat.items():  # a part's page and PDF both lead back to that part
            self.assertEqual([identity(rec["url"]), identity(rec["pdf"])], [f"openai-math/{key}"] * 2)
        self.assertEqual([k for k, rec in cat.items() if rec.get("formalized")], ["The-arithmetic-tensor-curve__I"])
        self.assertIn("The-arithmetic-tensor-curve__I", cat)
        self.assertIn("The-arithmetic-tensor-curve__VII.A", cat)
        self.assertTrue(
            cat["The-arithmetic-tensor-curve__VII.A"]["pdf"].endswith(
                "/preprints/The-arithmetic-tensor-curve-December-30-2026/VII.A/paper.pdf"
            )
        )

        cat_js = (
            'const CATEGORIES = [{ slug: "c", name: "Complexity", code: "A" }];\n'
            'const LITERATURE_UPDATES = [];\n'
            'const PROBLEMS = [\n'
            '  { id: "A60", title: "One", statement: `S1` },\n'
            '  {\n    id: "A61", title: "Two", statement: `S2`\n  },\n'
            '];\n'
        )
        sitemap = "<loc>https://openquantumproblems.com/p/A60</loc><loc>https://openquantumproblems.com/p/A61</loc>"

        def fake_oqp_text(url: str, max_age: int = 0) -> str:
            if url.endswith("problems.js"):
                return cat_js
            if url.endswith("crossrefs.js"):
                return ""
            if url.endswith("sitemap.xml"):
                return sitemap
            if url.endswith("cat-c.js"):
                return cat_js
            raise AssertionError(url)

        with patch("delphi.sources.problems_physics.SB.get_text", side_effect=fake_oqp_text):
            oqp_cat = OpenQuantumProblems()._catalog()
        self.assertEqual(sorted(oqp_cat.keys()), ["A60", "A61"])


if __name__ == "__main__":
    unittest.main()
