#!/usr/bin/env python3
"""Unit tests for indexer/citations.py (parsing, canonicalization, resolution, same-group detection)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import citations as citations_cli
import delphi.citations.pipeline as pipeline_mod
import delphi.manifests as RP
import delphi.citations.external.arxiv_promote as arxiv_promote
import delphi.citations.external.proposals as proposals
import delphi.citations.extractors as extractors
import delphi.citations.resolver as resolver_mod
import delphi.citations.software as software_mod
import delphi.citations.storage as storage_mod
import delphi.core as CC


class TestCitations(unittest.TestCase):
    def test_canonical_target(self) -> None:
        self.assertEqual(
            CC.canonical_target(hex_id="2612.03822v2")[:2],
            ("hexagon/2612.03822", "https://hexagonmath.org/abs/2612.03822"),
        )
        self.assertEqual(
            CC.canonical_target(raw_text="K. Zhang, Elliptic Curve Discrete Logarithms, Hexagon 2612.02490v1 (2026)")[:1],
            ("hexagon/2612.02490",),
        )
        self.assertEqual(
            CC.canonical_target(arxiv_id="arXiv:2612.05960v2")[:2],
            ("arxiv/2612.05960", "https://arxiv.org/abs/2612.05960"),
        )
        self.assertEqual(
            CC.canonical_target(doi="10.48550/arXiv.2406.01234")[:2],
            ("arxiv/2406.01234", "https://arxiv.org/abs/2406.01234"),
        )
        self.assertEqual(
            CC.canonical_target(raw_text="See PALOMAR-2026-12-20-000113 for the Lean proof.")[:1],
            ("palomar/PALOMAR-2026-12-20-000113",),
        )
        self.assertEqual(
            CC.canonical_target(url="https://github.com/openai/math/tree/main/preprints/Tangent-flow-uniqueness-October-5-2026")[:1],
            ("openai-math/Tangent-flow-uniqueness",),
        )
        self.assertEqual(
            CC.canonical_target(raw_text="The Formal Conjectures Authors, FormalConjectures/OEIS/114137.lean")[:1],
            ("formal-conjectures/OEIS__114137",),
        )

    def test_parse_bibtex_and_tex_bibitems(self) -> None:
        bib = """
        @article{Test2026,
          author = {Alice Smith and Bob Jones},
          title  = {A {Clean} Result on {Entropy}},
          year   = {2026},
          doi    = {10.1000/xyz},
          eprint = {2601.12345},
          archivePrefix = {arXiv}
        }
        """
        entries = CC.parse_bibtex(bib)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["parsed"]["eprint"], "2601.12345")
        self.assertEqual(entries[0]["parsed"]["doi"], "10.1000/xyz")

        tex = r"""
        \begin{thebibliography}{9}
        \bibitem{A} A. Author, \emph{Title}, \url{https://arxiv.org/abs/2501.00001}.
        \bibitem[B26]{B} B. Author, \emph{Second}, https://hexagonmath.org/abs/2612.00001v1.
        \bibitem[C26]{C} C. Author, \emph{Third}, https://eprint.iacr.org/2026/001.
        \end{thebibliography}
        """
        items = CC.parse_tex_bibitems(tex)
        self.assertEqual(len(items), 3)
        self.assertEqual(CC.canonical_target(raw_text=items[0]["raw_text"])[0], "arxiv/2501.00001")
        self.assertEqual(CC.canonical_target(raw_text=items[1]["raw_text"])[0], "hexagon/2612.00001")
        self.assertEqual(CC.canonical_target(raw_text=items[2]["raw_text"])[0], "iacr/2026__001")

    def test_tex_bibitems_without_their_environment_or_behind_a_macro(self) -> None:
        bare = "\\bibitem{A} A. Author, First.\n\n\\bibitem[B26]{B} B. Author, Second.\n"
        self.assertEqual([i["parsed"]["citation_key"] for i in CC.parse_tex_bibitems(bare)], ["A", "B"])
        macro = r"""
        \newcommand{\refitem}[1]{\bibitem[#1]{#1}\MakeLinkTarget*{ref:#1}}
        \begin{document} Text.
        \begin{thebibliography}{Ok}
        \refitem{AG} J. Arthur and S. Gelbart, Lectures.
        \refitem{Wi95}A. Wiles, Modular elliptic curves.
        \end{thebibliography}
        """
        items = CC.parse_tex_bibitems(macro)
        self.assertEqual([i["parsed"]["citation_key"] for i in items], ["AG", "Wi95"])
        self.assertEqual(items[1]["raw_text"], "A. Wiles, Modular elliptic curves.")
        self.assertEqual(CC.parse_tex_bibitems(r"\newcommand{\refitem}[1]{\bibitem[#1]{#1}} No bibliography."), [])

    def test_openai_math_bibliography_is_read_before_the_sections(self) -> None:
        folder = "Sharp-nodal-length-September-23-2026"
        paths = [f"{folder}/build/{n}.tex" for n in ("a", "b", "c", "d", "paper", "bibliography")]

        def text(url: str, bucket: str, **kw: object) -> str:
            return "\\bibitem{Br78} J. Bruning, Knoten." if url.endswith("/bibliography.tex") else "Text."

        with mock.patch.object(extractors, "openai_math_tree", return_value={folder: paths}), mock.patch.object(CC, "cached_text", text):
            refs = extractors.extract_openai_math({"id": "openai-math/Sharp-nodal-length", "url": f"https://github.com/openai/math/tree/main/preprints/{folder}"})
        self.assertEqual([r["parsed"]["citation_key"] for r in refs], ["Br78"])

    def test_openai_math_part_has_its_own_references(self) -> None:
        folder = "The-arithmetic-tensor-curve-December-30-2026"
        paths = [f"{folder}/{part}/paper.tex" for part in ("I", "VII", "VII.A")]

        def text(url: str, bucket: str, **kw: object) -> str:
            return f"\\bibitem{{in-{url.split('/')[-2]}}} A. Author, Title."

        for part in ("I", "VII", "VII.A"):
            rec = {"id": f"openai-math/The-arithmetic-tensor-curve__{part}", "url": f"https://github.com/openai/math/tree/main/preprints/{folder}/{part}"}
            with mock.patch.object(extractors, "openai_math_tree", return_value={folder: paths}), mock.patch.object(CC, "cached_text", text):
                refs = extractors.extract_openai_math(rec)
            self.assertEqual([r["parsed"]["citation_key"] for r in refs], [f"in-{part}"])

    def test_parse_numbered_pdf_references(self) -> None:
        text = """
        References and prior art
           1. B. C. B. Symons, A. Rajput and D. E. Browne, Sequences of Bivariate Bicycle Codes from
              Covering Graphs, arXiv:2511.13560v3, Section 4.4, Conjecture 2.
              https://arxiv.org/abs/2511.13560.
           2. Chen-chy, BB double-cover distance counterexamples, existing binary counterexamples and
              distortion bounds. https://github.com/Chen-chy/bb-double-cover-distance-

              counterexamples.
           3. Dated public deposit of the strict family, version 0.2:
              https://doi.org/10.5281/zenodo.25306487.

        Contributions and review status
        This following section is not part of the bibliography.
        """
        refs = extractors.parse_reference_text(text)
        self.assertEqual([r["parsed"]["citation_key"] for r in refs], ["1", "2", "3"])
        self.assertEqual(CC.canonical_target(raw_text=refs[0]["raw_text"])[0], "arxiv/2511.13560")
        self.assertEqual(
            CC.canonical_target(raw_text=refs[1]["raw_text"])[0],
            "github/Chen-chy__bb-double-cover-distance-counterexamples",
        )
        self.assertEqual(CC.canonical_target(raw_text=refs[2]["raw_text"])[0], "zenodo/25306487")
        self.assertNotIn("Contributions and review status", refs[-1]["raw_text"])

        bracketed = extractors.parse_reference_text(
            "References\n[1] A sufficiently long first reference, https://arxiv.org/abs/2501.00001.\n"
            "[Author26] A sufficiently long second reference, https://arxiv.org/abs/2501.00002."
        )
        self.assertEqual([r["parsed"]["citation_key"] for r in bracketed], ["1", "Author26"])

    def test_extract_zenodo(self) -> None:
        rec = {"id": "zenodo/25308524"}
        data = {
            "metadata": {"references": None},
            "files": [
                {"key": "supplement.pdf", "links": {"self": "https://zenodo.org/supp.pdf"}},
                {"key": "manuscript_v03.pdf", "links": {"self": "https://zenodo.org/manuscript.pdf"}},
            ],
        }
        parsed = [{"raw_text": "A cited work, https://arxiv.org/abs/2511.13560.", "parsed": {"citation_key": "1"}}]
        with (
            mock.patch.object(CC, "cached_json", return_value=data),
            mock.patch.object(CC, "cached_bytes", return_value=b"pdf") as fetch_pdf,
            mock.patch.object(extractors, "parse_pdf_references", return_value=parsed),
        ):
            refs = extractors.extract_zenodo(rec)
        fetch_pdf.assert_called_once_with("https://zenodo.org/manuscript.pdf", "pdf", timeout=30)
        self.assertEqual(refs[0]["target_id"], "arxiv/2511.13560")
        self.assertEqual(refs[0]["extractor"], "pdf_refs")

        structured = {
            "metadata": {
                "references": [{
                    "reference": "Earlier version",
                    "identifier": "10.5281/zenodo.25306487",
                    "scheme": "doi",
                }],
            },
        }
        with mock.patch.object(CC, "cached_json", return_value=structured):
            refs = extractors.extract_zenodo(rec)
        self.assertEqual(refs[0]["target_id"], "doi/10.5281__zenodo.25306487")
        self.assertEqual(refs[0]["parsed"]["doi"], "10.5281/zenodo.25306487")
        self.assertEqual(refs[0]["extractor"], "zenodo_api")

    def test_resolver_and_same_group(self) -> None:
        rows = [
            ("openai-math/Exact-matrix-multiplication", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/Exact-matrix-multiplication",
             "Exact square and rectangular matrix multiplication exponents over every field",
             "OpenAI", "012", "2026-10-05", "", ""),
            ("openai-math/Other-result", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/Other-result",
             "Other unrelated theorem", "OpenAI", "013", "2026-10-06", "", ""),
            ("hexagon/2612.03822", "hexagon", "https://hexagonmath.org/abs/2612.03822",
             "Absolute arithmetic geometry and the Frobenius flow", "A.-A. Le Blanc", "", "2026-12-10", "10.9999/hex1", ""),
            ("hexagon/2612.04969", "hexagon", "https://hexagonmath.org/abs/2612.04969",
             "Follow-up on arithmetic geometry", "A.-A. Le Blanc", "", "2026-12-18", "", ""),
            ("palomar/PALOMAR-2026-12-20-000113", "palomar", "https://data.palomar-registry.org/entries/PALOMAR-2026-12-20-000113",
             "Formalization of matrix multiplication exponents", "Jane Doe", "", "2026-12-20", "", ""),
        ]
        res = resolver_mod.Resolver(rows)

        # Repo-root github/openai__math resolves by title to the exact openai-math record!
        rid, method, conf = res.resolve_one({
            "citing_id": "palomar/PALOMAR-2026-12-20-000113",
            "target_id": "github/openai__math",
            "target_url": "https://github.com/openai/math",
            "raw_text": "OpenAI. Exact square and rectangular matrix multiplication exponents over every field. https://github.com/openai/math",
            "parsed": {},
        })
        self.assertEqual(rid, "openai-math/Exact-matrix-multiplication")
        self.assertEqual(method, "title_fuzzy")
        self.assertGreaterEqual(conf, 0.85)

        # DOI fallback matches Hexagon record
        rid2, method2, _ = res.resolve_one({
            "citing_id": "palomar/PALOMAR-2026-12-20-000113",
            "target_id": "doi/10.9999__hex1",
            "raw_text": "10.9999/hex1",
            "parsed": {"doi": "10.9999/hex1"},
        })
        self.assertEqual(rid2, "hexagon/2612.03822")
        self.assertEqual(method2, "doi")

        # OpenAI slug mention without URL resolves deterministically
        rid3, method3, _ = res.resolve_one({
            "citing_id": "hexagon/2612.04969",
            "target_id": None,
            "raw_text": "OpenAI, Exact-matrix-multiplication Exact square and rectangular matrix multiplication, December 2026.",
            "parsed": {},
        })
        self.assertEqual(rid3, "openai-math/Exact-matrix-multiplication")
        self.assertEqual(method3, "slug")

        # OpenAI family number mention (lean/docs/012.md or "family 012") resolves deterministically
        rid4, method4, _ = res.resolve_one({
            "citing_id": "hexagon/2612.04969",
            "target_id": "github/openai__math",
            "raw_text": "OpenAI, matrix multiplication (/lean/docs/012.md), openai/math, family 012 (2026).",
            "parsed": {},
        })
        self.assertEqual(rid4, "openai-math/Exact-matrix-multiplication")
        self.assertEqual(method4, "family")

        # Bare 2612.NNNNN ID resolves when title/author overlaps
        rid5, method5, _ = res.resolve_one({
            "citing_id": "palomar/PALOMAR-2026-12-20-000113",
            "target_id": None,
            "raw_text": "A.-A. Le Blanc, Absolute arithmetic geometry and the Frobenius flow, 2612.03822v1 (2026).",
            "parsed": {},
        })
        self.assertEqual(rid5, "hexagon/2612.03822")
        self.assertEqual(method5, "bare_id")

        # Classic 2006 paper must NOT match a 2026 Palomar formalization in title_candidates
        cands = res.title_candidates("T. Tao, Matrix multiplication exponents over every field, JCTA (2006).", raw_year=2006)
        self.assertEqual(cands, [])

        # Shared monorepo repo URL must not collapse onto one arbitrary record, nor match by owner/repo title
        shared_res = resolver_mod.Resolver([
            ("palomar/P1", "palomar", "https://github.com/org/mono/tree/abc/A", "org/mono", "Alice", "", "2026-12-01", "", "https://github.com/org/mono", "Formal proof of Cuboid Conjecture"),
            ("palomar/P2", "palomar", "https://github.com/org/mono/tree/abc/B", "Proof B", "Bob", "", "2026-12-02", "", "https://github.com/org/mono", "Proof of something else"),
            ("open-problem-garden/the_hodge_conjecture", "open-problem-garden", "https://openproblemgarden.org/op/the_hodge_conjecture", "The Hodge conjecture", "", "", "2010-01-01", "", ""),
            ("openai-math/Beals-conjecture-and-primes", "openai-math", "https://github.com/openai/math/tree/main/preprints/Beals", "Beal's conjecture and primes of order three", "OpenAI", "385", "2026-12-14", "", ""),
            ("openai-math/EMW-powerful-progressions", "openai-math", "https://github.com/openai/math/tree/main/preprints/EMW", "The Erdos-Mollin-Walsh conjecture and gaps in powerful progressions", "OpenAI", "385", "2026-12-14", "", ""),
        ])
        self.assertEqual(shared_res.resolve_one({"citing_id": "hexagon/2612.00001", "target_url": "https://github.com/org/mono", "raw_text": "org/mono", "parsed": {}})[0], None)
        self.assertEqual(shared_res.title_candidates("The org/mono repository of formal conjectures (2026)"), [])
        # Authorless problem-list sources must not match classic book titles via title_exact
        self.assertEqual(shared_res.resolve_one({"citing_id": "palomar/P2", "raw_text": "The Hodge conjecture (Springer, 2016)", "parsed": {"title": "The Hodge conjecture"}})[0], None)
        # Multi-paper OpenAI family 385 with ambiguous wording must NOT pick an arbitrary sibling
        self.assertEqual(shared_res.resolve_one({"citing_id": "hexagon/2612.00001", "target_id": "github/openai__math", "raw_text": "OpenAI, Beal's conjecture and powerful progressions (lean/docs/385.md)", "parsed": {}})[0], None)
        # Explicit PALOMAR ID in raw_text takes precedence over a GitHub PR URL
        self.assertEqual(
            CC.canonical_target(url="https://github.com/google-deepmind/formal-conjectures/pull/7858", raw_text="PR 7858, PALOMAR-2026-11-09-000017")[0],
            "palomar/PALOMAR-2026-11-09-000017",
        )

        # Commit-pinned GitHub subpath resolves to branch-agnostic lean/ sub-project record
        lean_res = resolver_mod.Resolver([
            ("lean/anthropics__formal-math__lattices", "lean", "https://github.com/anthropics/formal-math/tree/main/lattices",
             "Four papers on lattices: a Lean 4 formalization", "Anthropic", "", "2026-11-01", "", "https://github.com/anthropics/formal-math"),
        ])
        self.assertEqual(
            lean_res.resolve_one({
                "citing_id": "hexagon/2612.00001",
                "target_id": "github/anthropics__formal-math",
                "target_url": "https://github.com/anthropics/formal-math/blob/deadbeef1234/lattices/README.md",
                "raw_text": "Anthropic formal-math lattices",
                "parsed": {},
            })[:2],
            ("lean/anthropics__formal-math__lattices", "url"),
        )

        # same_group: same openai-math source or shared human surname -> True; independent -> False
        self.assertTrue(res.same_group("openai-math/Other-result", "openai-math/Exact-matrix-multiplication"))
        self.assertTrue(res.same_group("hexagon/2612.04969", "hexagon/2612.03822"))
        self.assertFalse(res.same_group("palomar/PALOMAR-2026-12-20-000113", "openai-math/Exact-matrix-multiplication"))

    def test_lean_deps_parsers(self) -> None:
        toml_text = """
        name = "MyFormalProof"
        [[require]]
        name = "mathlib"
        scope = "leanprover-community"

        [[require]]
        name = "TNLean"
        git = "https://github.com/LionSR/TNLean"
        rev = "main"

        [[require]]
        name = "PrimeNumberTheoremAnd"
        scope = "AlexKontorovich"
        """
        deps_toml = RP.parse_lakefile_toml(toml_text)
        self.assertEqual([d["url"] for d in deps_toml], [
            "https://github.com/LionSR/TNLean",
            "https://github.com/AlexKontorovich/PrimeNumberTheoremAnd",
        ])

        lean_text = '''
        require mathlib from git "https://github.com/leanprover-community/mathlib4"
        require QICLean from git "https://github.com/LionSR/QICLean.git" @ "v0.1"
        require "leanprover-community" / "physlib"
        '''
        deps_lean = RP.parse_lakefile_lean(lean_text)
        self.assertEqual([d["url"] for d in deps_lean], [
            "https://github.com/LionSR/QICLean",
            "https://github.com/leanprover-community/physlib",
        ])

        manifest = """
        {
          "packages": [
            {"name": "mathlib", "url": "https://github.com/leanprover-community/mathlib4", "inherited": false},
            {"name": "batteries", "url": "https://github.com/leanprover-community/batteries", "inherited": true},
            {"name": "TransitiveLib", "url": "https://github.com/someone/TransitiveLib", "inherited": true},
            {"name": "TNLean", "url": "https://github.com/LionSR/TNLean", "rev": "abc123", "inherited": false}
          ]
        }
        """
        # Transitive (inherited=true) and stdlib deps are excluded; only direct research deps remain.
        deps_man = RP.parse_lake_manifest(manifest)
        self.assertEqual([d["name"] for d in deps_man], ["TNLean"])

    def test_citation_cff_pyproject_and_reproduction_manifest(self) -> None:
        cff = """
        cff-version: 1.2.0
        title: GaussianX
        preferred-citation:
          type: article
          title: Variational study of fermionic and bosonic systems with non-Gaussian states
          doi: 10.1016/j.aop.2018.04.004
          year: 2018
        references:
          - type: software
            title: CertifiedGaps
            repository-code: https://github.com/LionSR/CertifiedGaps
          - type: article
            title: Example arXiv reference
            identifiers:
              - type: other
                value: arXiv:2501.00001
        """
        refs = RP.parse_citation_cff_refs(cff, "github/LionSR__gaussianx", evidence_url="https://github.com/LionSR/gaussianx/blob/main/CITATION.cff")
        self.assertEqual([(r["target_id"], r["relation"]) for r in refs], [
            ("doi/10.1016__j.aop.2018.04.004", "cites"),
            ("github/LionSR__CertifiedGaps", "uses"),
            ("arxiv/2501.00001", "cites"),
        ])

        py = """
        [project]
        name = "downstream-sim"
        dependencies = [
          "numpy>=1.26",
          "jax>=0.4",
          "downstream-sim[extra]",
          "gaussianx>=0.2",
          "otherlib @ git+https://github.com/org/OtherLib.git@main"
        ]
        [project.optional-dependencies]
        dev = ["pytest>=8", "ruff", "devpkg"]
        benchmarks = ["fermix>=0.1", "scipy"]
        """
        py_refs = RP.parse_pyproject_deps(py, "github/alice__downstream-sim", self_repo="alice/downstream-sim")
        self.assertEqual(
            [(r["parsed"].get("package_name"), r["target_id"]) for r in py_refs],
            [("gaussianx", None), ("otherlib", "github/org__OtherLib"), ("fermix", None)],
        )

        repro = """
        library: github/LionSR__gaussianx
        reproductions:
          - paper: arXiv:1804.07241
            artifact: https://github.com/LionSR/gaussianx/pull/149
            coverage: "Figs. 2-5"
            outcome: reproduced
            compute: "1x A100"
            runtime: "12m"
            metrics:
              max_rel_err: 0.0001
        """
        r_refs, reports = RP.parse_reproduction_manifest(repro, "github/LionSR__gaussianx")
        self.assertEqual([(r["target_id"], r["relation"]) for r in r_refs], [("arxiv/1804.07241", "reproduces")])
        self.assertEqual(reports[0]["outcome"], "reproduced")
        self.assertEqual(reports[0]["coverage"], "Figs. 2-5")

    def test_reproduction_manifest_keeps_ai_version_and_claims_but_never_its_own_verification(self) -> None:
        text = """
        reproductions:
          - paper: arxiv/1604.07818
            version: v3
            kind: formal
            outcome: partial
            verified: true
            metrics: {max_rel_err: 0.001, checked_on: 2026-12-22, audited: true, sync: prove2me, platform: prove2me, mission_status: Disproved}
            ai:
              - {model: Example Model 1.2, agent: Example CLI, did: wrote the proof}
              - {agent: no model named}
            claims:
              - {target: Eq. 2.14, outcome: reproduced, evidence: code/Proof.lean}
              - {target: Fig. 3, outcome: not a real outcome}
          - paper: arxiv/2004.01015
            ai: none
        """
        _, (lean, numeric) = RP.parse_reproduction_manifest(
            text, "app/APP-1", manifest_url="https://github.com/org/repo/blob/main/reproduction.yaml",
        )
        self.assertEqual(lean["metrics"], {
            "max_rel_err": 0.001, "checked_on": "2026-12-22", "platform": "lean", "platform_label": "Lean",
            "status": "reported", "kind": "formal", "version": "v3",
            "ai": [{"model": "Example Model 1.2", "agent": "Example CLI", "did": "wrote the proof"}],
            "claims": [{"target": "Eq. 2.14", "outcome": "reproduced",
                        "evidence": "https://github.com/org/repo/blob/main/code/Proof.lean"}],
        })
        self.assertFalse(lean["verified"])
        self.assertEqual(numeric["metrics"], {"status": "reported", "ai": []})

    def test_two_letter_surnames_inplace_app_and_github_same_group(self) -> None:
        self.assertIn("lu", CC.surnames("Sirui Lu; Alice Smith"))
        self.assertIn("li", CC.surnames("Wei Li"))
        self.assertNotIn("jr", CC.surnames("John Smith Jr"))

        rows = [
            ("github/LionSR__CertifiedGaps", "github", "https://github.com/LionSR/CertifiedGaps", "CertifiedGaps",
             "LionSR", "", "2026-11-01", "", "https://github.com/LionSR/CertifiedGaps", "", "lionsr"),
            ("app/APP-261217-0000", "app", "https://agenticpapers.app/papers/APP-261217-0000/", "Certified spectral gaps",
             "Sirui Lu", "", "2026-12-17", "", "https://github.com/LionSR/CertifiedGaps", "", ""),
            ("github/LionSR__gaussianx", "github", "https://github.com/LionSR/gaussianx", "GaussianX",
             "Sirui Lu", "", "2026-12-18", "", "https://github.com/LionSR/gaussianx", "", "lionsr"),
            ("github/alice__sim", "github", "https://github.com/alice/sim", "Downstream Sim",
             "Alice Chen", "", "2026-12-20", "", "https://github.com/alice/sim", "", "alice"),
            ("github/leanprover-community__physlib", "github", "https://github.com/leanprover-community/physlib", "PhysLib",
             "Bob Jones", "", "2026-10-01", "", "https://github.com/leanprover-community/physlib", "", "leanprover-community"),
            ("github/leanprover-community__other", "github", "https://github.com/leanprover-community/other", "Other Lean",
             "Carol Wu", "", "2026-10-02", "", "https://github.com/leanprover-community/other", "", "leanprover-community"),
        ]
        res = resolver_mod.Resolver(rows, people_surnames={"lionsr": {"lu"}})
        # Single-project repo with in-place APP release resolves repo URL cleanly instead of dropping it
        self.assertEqual(
            res.resolve_one({"citing_id": "github/alice__sim", "target_url": "https://github.com/LionSR/CertifiedGaps", "raw_text": "CertifiedGaps", "parsed": {}})[:2],
            ("github/LionSR__CertifiedGaps", "url"),
        )
        # Unique package name from pyproject.toml resolves to indexed GitHub library
        self.assertEqual(
            res.resolve_one({"citing_id": "github/alice__sim", "raw_text": "gaussianx>=0.2", "parsed": {"package_name": "gaussianx"}})[:2],
            ("github/LionSR__gaussianx", "package"),
        )
        # same_group detects 2-letter surname ("lu"), same repo owner, and github <-> in-place APP release
        self.assertTrue(res.same_group("github/LionSR__CertifiedGaps", "app/APP-261217-0000"))
        self.assertTrue(res.same_group("github/LionSR__gaussianx", "app/APP-261217-0000"))
        # Independent author citing LionSR repo is NOT same_group; community org repos by different authors are NOT same_group
        self.assertFalse(res.same_group("github/alice__sim", "github/LionSR__gaussianx"))
        self.assertFalse(res.same_group("github/leanprover-community__other", "github/leanprover-community__physlib"))

    def test_openalex_and_proposal_verification(self) -> None:
        citing = CC.parse_openalex_citing_work({
            "id": "https://openalex.org/W111", "doi": "https://doi.org/10.48550/arXiv.2612.00001",
            "display_name": "Follow-up paper", "publication_date": "2026-12-19",
            "authorships": [{"author": {"display_name": "Jane Doe"}}],
        })
        self.assertEqual(citing["citing_key"], "arxiv/2612.00001")
        self.assertEqual(citing["citing_authors"], "Jane Doe")

        # Proposal verification: deterministic match on Lakefile / fork metadata
        v_lean = proposals.verify_proposal_evidence(
            {"citing_id": "github/alice__proof", "cited_id": "github/LionSR__TNLean", "relation": "uses"},
            {"id": "github/alice__proof"},
            {"id": "github/LionSR__TNLean", "source": "github", "url": "https://github.com/LionSR/TNLean", "repo": "https://github.com/LionSR/TNLean"},
            evidence_text='require TNLean from git "https://github.com/LionSR/TNLean"',
        )
        self.assertTrue(v_lean["verified"] and v_lean["deterministic"] and v_lean["eligible"])
        v_mirror = proposals.verify_proposal_evidence(
            {"citing_id": "github/bob__TNLean", "cited_id": "github/LionSR__TNLean", "relation": "adapts"},
            {"id": "github/bob__TNLean"},
            {"id": "github/LionSR__TNLean", "source": "github", "url": "https://github.com/LionSR/TNLean", "repo": "https://github.com/LionSR/TNLean"},
            github_meta={"fork": True, "created_at": "2026-12-20T10:00:00Z", "pushed_at": "2026-12-19T10:00:00Z", "parent": {"full_name": "LionSR/TNLean", "pushed_at": "2026-12-19T10:00:00Z"}},
        )
        self.assertTrue(v_mirror["verified"])
        self.assertFalse(v_mirror["eligible"])

    def test_latex_urls_diacritics_multi_url_and_plain_text_resolution(self) -> None:
        # Colon-less \arXiv macro, LaTeX URL tails (\\ and \newline), and glued URL ranges
        self.assertEqual(
            CC.canonical_target(raw_text=r"Alpöge, Buckmaster, Coiculescu. Preprint, \arXiv2611.26772")[:1],
            ("arxiv/2611.26772",),
        )
        self.assertEqual(
            CC.clean_url(r"https://x.com/__alpoge__/status/2130080183470411888\newline"),
            "https://x.com/__alpoge__/status/2130080183470411888",
        )
        self.assertEqual(
            CC.clean_url(r"https://twitter.com/__alpoge__/status/2130080183470411888\\"),
            "https://twitter.com/__alpoge__/status/2130080183470411888",
        )
        self.assertEqual(
            CC.extract_urls("Archive: https://alpo.ge/lean.tar.gz.part01--https://alpo.ge/lean.tar.gz.part14."),
            ["https://alpo.ge/lean.tar.gz.part01", "https://alpo.ge/lean.tar.gz.part14"],
        )

        # LaTeX diacritics and PDF-spaced accents fold cleanly without merging standalone words or dashes
        self.assertIn("alpoge", CC.fold_latex_text(r'L.~Alp\"oge and P.~Erd\H{o}s').lower())
        self.assertIn("erdos", CC.fold_latex_text(r'L.~Alp\"oge and P.~Erd\H{o}s').lower())
        self.assertIn("alpoge", CC.fold_latex_text("Levent Alp ö ge, Remark").lower())
        self.assertIn("slijepcevic", CC.fold_latex_text("Sini š a Slijep č evi ć").lower())
        self.assertIn("de a la", CC.fold_latex_text("de à la maison").lower())
        self.assertIn("foo — bar", CC.fold_latex_text("foo — bar"))

        rows = [
            ("web/alpoge-riemann-hypothesis", "web", "https://alpo.ge/remark.pdf",
             "Proof of the Riemann Hypothesis and Dirichlet GRH (Lean formalization)",
             "Levent Alpöge", "", "2026-11-20", "", "", "", "", "https://alpo.ge/remark.pdf"),
            ("web/alpoge-abc-41-statements", "web", "https://alpo.ge/statements_only.tar.gz",
             "Lean 4 proofs of 41 statements in arithmetic geometry and number theory",
             "Levent Alpöge", "", "2026-12-07", "", "", "", "", ""),
            ("web/alpoge-s6-complex-structure", "web", "https://alpo.ge/s6.pdf",
             "The (3,4,∞) modular family of 2-tori, completed at its three special points, is a complex structure on S^6",
             "Levent Alpöge; Claude", "", "2026-11-28", "", "", "", "", "https://alpo.ge/s6.pdf"),
            ("arxiv/2609.38442", "arxiv", "https://arxiv.org/abs/2609.38442",
             "Complex structures on S^6", "Philip Engel", "", "2026-09-25", "", "", "", "", ""),
            ("arxiv/2501.18774", "arxiv", "https://arxiv.org/abs/2501.18774",
             "Rank stability in quadratic extensions and Hilbert's tenth problem for the ring of integers of a number field",
             "Levent Alpöge; Manjul Bhargava; Wei Ho; Ari Shnidman", "", "2025-01-31", "", "", "", "", ""),
            ("web/alpoge-hadamard-668", "web", "https://x.com/__alpoge__/status/2087504785952182273",
             "Hadamard matrix of order 668", "Levent Alpöge", "", "2026-08-12", "", "", "", "", ""),
        ]
        res = resolver_mod.Resolver(rows)

        # Dirty LaTeX-tailed twitter URL still matches x.com canonical URL
        self.assertEqual(
            res.resolve_one({
                "citing_id": "hexagon/2612.00001",
                "target_url": r"https://twitter.com/__alpoge__/status/2087504785952182273\\",
                "raw_text": r"L. Alpöge, https://twitter.com/__alpoge__/status/2087504785952182273\\",
                "parsed": {},
            })[:2],
            ("web/alpoge-hadamard-668", "url"),
        )

        # www. prefix and scheme-less bare web URL both resolve cleanly
        self.assertEqual(
            res.resolve_one({
                "citing_id": "hexagon/2612.00001",
                "target_url": "https://www.alpo.ge/remark.pdf#page=4",
                "raw_text": "L. Alpöge, https://www.alpo.ge/remark.pdf#page=4",
                "parsed": {},
            })[:2],
            ("web/alpoge-riemann-hypothesis", "url"),
        )
        self.assertEqual(
            res.resolve_one({
                "citing_id": "github/QuantQJ__weil-gaussian-lean",
                "target_url": None,
                "raw_text": r"L.~Alp\"oge, Lean formalization of RH, \texttt{alpo.ge/remark.pdf}.",
                "parsed": {},
            })[:2],
            ("web/alpoge-riemann-hypothesis", "url"),
        )

        # Secondary URL in raw_text resolves when primary turl is an unindexed announcement link
        self.assertEqual(
            res.resolve_one({
                "citing_id": "hexagon/2612.01194",
                "target_url": r"https://twitter.com/__alpoge__/status/2130080183470411888\\",
                "raw_text": r"Announcement: https://twitter.com/__alpoge__/status/2130080183470411888\\ Archive: https://alpo.ge/statements_only.tar.gz",
                "parsed": {},
            })[:2],
            ("web/alpoge-abc-41-statements", "url"),
        )

        # Combined multi-paper bib item resolves BOTH arxiv/2609.38442 and web/alpoge-s6-complex-structure
        multi = res.resolve_all({
            "citing_id": "hexagon/2611.00742",
            "target_id": "arxiv/2609.38442",
            "target_url": "https://arxiv.org/abs/2609.38442",
            "raw_text": "The (3,4,\\infty) modular family of 2-tori... URL https://alpo.ge/s6.pdf. Philip Engel, Complex structures on S^6, https://arxiv.org/abs/2609.38442.",
            "parsed": {},
        })
        self.assertEqual([rid for rid, _, _ in multi], ["arxiv/2609.38442", "web/alpoge-s6-complex-structure"])

        # Plain-text URL-less bibliography with LaTeX diacritics resolves via exact distinctive title + author surname
        self.assertEqual(
            res.resolve_one({
                "citing_id": "hexagon/2611.01445",
                "target_url": None,
                "raw_text": r"L.~Alp\"oge, M.~Bhargava, W.~Ho, and A.~Shnidman, Rank stability in quadratic extensions and Hilbert's tenth problem for the ring of integers of a number field, Invent. Math. (2026).",
                "parsed": {},
            })[:2],
            ("arxiv/2501.18774", "title_exact"),
        )
        # Missing author surname must NOT match plain-text title phrase
        self.assertIsNone(
            res.resolve_one({
                "citing_id": "hexagon/2611.01445",
                "target_url": None,
                "raw_text": "Rank stability in quadratic extensions and Hilbert's tenth problem for the ring of integers of a number field, survey (2026).",
                "parsed": {},
            })[0],
        )
        # Trailing full-line BibTeX comments after an entry must not hijack resolution
        self.assertIsNone(
            res.resolve_one({
                "citing_id": "app/APP-260807-0000",
                "target_id": "doi/10.1038__other",
                "target_url": "https://doi.org/10.1038/other",
                "raw_text": "@article{bravyi2022, title={Unrelated}, year={2022}}\n% NOTE: distinct from arXiv:2609.38442",
                "parsed": {"title": "Unrelated"},
            })[0],
        )

    def test_openai_math_lean_paths_and_non_repo_github_filters(self) -> None:
        # Non-repo GitHub asset/system paths must never parse as github/ repositories
        self.assertIsNone(CC.norm_gh_repo("https://github.com/codespaces/badge.svg"))
        self.assertIsNone(CC.github_repo("https://github.com/user-attachments/assets/abc-123"))
        self.assertIsNone(arxiv_promote.promotable_ai_target("github/codespaces__badge.svg"))
        self.assertIsNone(arxiv_promote.promotable_ai_target("github/user-attachments__assets"))
        self.assertIsNone(arxiv_promote.promotable_ai_target("github/leanprover__elan"))
        self.assertEqual(CC.canonical_target(url="https://github.com/codespaces/badge.svg")[0], None)

        oai_res = resolver_mod.Resolver([
            ("openai-math/The-extended-Riemann-hypothesis-for-Dedekind-zeta-functions", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/ERH", "The extended Riemann hypothesis for Dedekind zeta functions",
             "OpenAI", "384", "2026-12-12", "", ""),
            ("openai-math/Vojtas-conjecture-and-strong-Bombieri-Lang", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/Vojta", "Vojta's conjecture and strong Bombieri-Lang",
             "OpenAI", "383", "2026-12-11", "", ""),
            ("openai-math/The-abc-conjecture", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/ABC", "The abc conjecture",
             "OpenAI", "383", "2026-12-11", "", ""),
            ("openai-math/Schanuels-conjecture", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/Schanuel", "Schanuel's conjecture",
             "OpenAI", "382", "2026-12-10", "", ""),
            ("openai-math/The-p-adic-Schanuel-conjecture", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/p-adic-Schanuel", "The p-adic Schanuel conjecture",
             "OpenAI", "382", "2026-12-10", "", ""),
            ("openai-math/Beals-conjecture-and-primes-of-order-three", "openai-math",
             "https://github.com/openai/math/tree/main/preprints/Beal", "Beal's conjecture and primes of order three",
             "OpenAI", "385", "2026-12-14", "", ""),
        ])
        self.assertEqual(
            oai_res.resolve_one({
                "citing_id": "palomar/PALOMAR-2026-12-18-000189",
                "target_id": "github/openai__math",
                "target_url": "https://github.com/openai/math/blob/0a7d702/lean/OAI/NumberTheory/ExtendedRiemannHypothesis/Main.lean",
                "raw_text": "Critical-line result for Dedekind zeta functions",
                "parsed": {},
            })[:2],
            ("openai-math/The-extended-Riemann-hypothesis-for-Dedekind-zeta-functions", "url"),
        )
        self.assertEqual(
            oai_res.resolve_one({
                "citing_id": "palomar/PALOMAR-2026-12-19-000026",
                "target_id": "github/openai__math",
                "target_url": "https://github.com/openai/math/blob/0a7d702/lean/OAI/NumberTheory/Vojta/Unbounded/LinearForms/Bounds.lean",
                "raw_text": "openai/math, family 383",
                "parsed": {},
            })[:2],
            ("openai-math/Vojtas-conjecture-and-strong-Bombieri-Lang", "url"),
        )
        self.assertEqual(
            oai_res.resolve_one({
                "citing_id": "palomar/PALOMAR-2026-12-19-000024",
                "target_id": "github/openai__math",
                "target_url": "https://github.com/openai/math/tree/0a7d702/lean",
                "raw_text": "OpenAI's complex Schanuel theorem OAI.NumberTheory.Transcendence.schanuel",
                "parsed": {},
            })[:2],
            ("openai-math/Schanuels-conjecture", "url"),
        )
        self.assertEqual(
            oai_res.resolve_one({
                "citing_id": "palomar/PALOMAR-2026-12-18-000163",
                "target_id": "github/openai__math",
                "target_url": "https://github.com/openai/math/tree/d8a83e9/lean/OAI/NumberTheory/Beal",
                "raw_text": "OpenAI, 2026-12-14",
                "parsed": {},
            })[:2],
            ("openai-math/Beals-conjecture-and-primes-of-order-three", "url"),
        )


class TestExtractKeepsGoing(unittest.TestCase):
    def test_lean_dependency_of_a_palomar_project(self) -> None:
        files = {"proj/lakefile.toml": '[[require]]\nname = "PrimeNumberTheoremAnd"\ngit = "https://github.com/AlexKontorovich/PrimeNumberTheoremAnd"\nrev = "v1"\n'}

        def text(url: str, bucket: str, **kw: object) -> str | None:
            return files.get(url.split("/abc123/", 1)[1])

        with mock.patch.object(CC, "cached_text", text):
            refs = software_mod.extract_lean_deps_from_repo("palomar/P", "ada/proofs", "abc123", subpath="proj")
        self.assertEqual([(r["target_id"], r["parsed"]["manifest"]) for r in refs],
                         [("github/AlexKontorovich__PrimeNumberTheoremAnd", "lakefile.toml")])

    def test_one_failing_record_does_not_stop_the_records_after_it(self) -> None:
        rows = {"palomar": [("palomar/bad", "palomar", "", {})], "cogentic": [("cogentic/good", "cogentic", "", {})]}
        ref = {"citing_id": "cogentic/good", "ref_index": 0}

        class Conn:
            def execute(self, sql: str, params: object = None) -> mock.Mock:
                found = [r for src, rs in rows.items() for r in rs if params and src in str(params)]
                return mock.Mock(fetchall=lambda: found, fetchone=lambda: None)

        out = io.StringIO()
        with mock.patch.object(pipeline_mod.store, "conn", Conn), mock.patch.object(pipeline_mod, "load_resolver"), \
                mock.patch.object(pipeline_mod, "load_shared_github_repos", return_value=set()), \
                mock.patch.object(pipeline_mod, "upsert_batch", return_value=(1, 1)) as upsert, \
                mock.patch.dict(pipeline_mod.EXTRACTORS, {"palomar": lambda rec: rec["nope"], "cogentic": lambda rec: [ref]}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            stored: list = []
            upsert.side_effect = lambda refs, *a, **kw: (stored.extend(refs), (len(refs), 0))[1]
            code = citations_cli.main(["extract", "--sources", "palomar,cogentic", "--force", "--workers", "2"])
        self.assertEqual(stored, [ref])
        self.assertEqual(code, 1)
        self.assertIn("failed palomar/bad: KeyError", out.getvalue())

    def test_a_record_the_database_refuses_does_not_hold_back_its_batch(self) -> None:
        rows = [(f"cogentic/{k}", "cogentic", "", {}) for k in ("a", "bad", "c")]
        stored: list[str] = []

        def upsert(refs: list[dict], *_: object, **__: object) -> tuple[int, int]:
            if any(r["citing_id"] == "cogentic/bad" for r in refs):
                raise pipeline_mod.psycopg.errors.ForeignKeyViolation("not present in table")
            stored.extend(r["citing_id"] for r in refs)
            return len(refs), 0

        class Conn:
            def execute(self, sql: str, params: object = None) -> mock.Mock:
                return mock.Mock(fetchall=lambda: rows if params else [], fetchone=lambda: None)

        out = io.StringIO()
        with mock.patch.object(pipeline_mod.store, "conn", Conn), mock.patch.object(pipeline_mod, "load_resolver"), \
                mock.patch.object(pipeline_mod, "load_shared_github_repos", return_value=set()), \
                mock.patch.object(pipeline_mod, "upsert_batch", upsert), \
                mock.patch.dict(pipeline_mod.EXTRACTORS, {"cogentic": lambda rec: [{"citing_id": rec["id"], "ref_index": n} for n in range(2)]}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = citations_cli.main(["extract", "--sources", "cogentic", "--force", "--workers", "2"])
        self.assertEqual(stored, ["cogentic/a", "cogentic/a", "cogentic/c", "cogentic/c"])
        self.assertEqual(code, 1)
        self.assertIn("failed cogentic/bad: ForeignKeyViolation", out.getvalue())


class TestSharedReadmeGuard(unittest.TestCase):
    def test_is_shared_readme_ref(self):
        shared = {"rajathgadagkar/conjectures"}
        self.assertTrue(
            storage_mod.is_shared_readme_ref(
                {
                    "extractor": "readme_url",
                    "evidence_url": "https://github.com/rajathgadagkar/conjectures/blob/main/README.md",
                },
                shared,
            )
        )
        # Case-insensitive repo match
        self.assertTrue(
            storage_mod.is_shared_readme_ref(
                {
                    "extractor": "readme_url",
                    "parsed": {"evidence_url": "https://github.com/RajathGadagkar/Conjectures/blob/main/README.md"},
                },
                shared,
            )
        )
        # Non-readme_url extractors (e.g. bibtex, pdf_refs) remain allowed
        self.assertFalse(
            storage_mod.is_shared_readme_ref(
                {
                    "extractor": "bibtex",
                    "evidence_url": "https://github.com/rajathgadagkar/conjectures/blob/main/refs.bib",
                },
                shared,
            )
        )
        # Non-shared repo readme_url remains allowed
        self.assertFalse(
            storage_mod.is_shared_readme_ref(
                {
                    "extractor": "readme_url",
                    "evidence_url": "https://github.com/someone/single-paper/blob/main/README.md",
                },
                shared,
            )
        )


if __name__ == "__main__":
    unittest.main()
