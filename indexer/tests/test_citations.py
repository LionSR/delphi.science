#!/usr/bin/env python3
"""Unit tests for indexer/citations.py (parsing, canonicalization, resolution, same-group detection)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import citations as C  # noqa: E402


class TestCitations(unittest.TestCase):
    def test_canonical_target(self) -> None:
        self.assertEqual(
            C.canonical_target(hex_id="2612.03822v2")[:2],
            ("hexagon/2612.03822", "https://hexagonmath.org/abs/2612.03822"),
        )
        self.assertEqual(
            C.canonical_target(raw_text="K. Zhang, Elliptic Curve Discrete Logarithms, Hexagon 2612.02490v1 (2026)")[:1],
            ("hexagon/2612.02490",),
        )
        self.assertEqual(
            C.canonical_target(arxiv_id="arXiv:2612.05960v2")[:2],
            ("arxiv/2612.05960", "https://arxiv.org/abs/2612.05960"),
        )
        self.assertEqual(
            C.canonical_target(doi="10.48550/arXiv.2406.01234")[:2],
            ("arxiv/2406.01234", "https://arxiv.org/abs/2406.01234"),
        )
        self.assertEqual(
            C.canonical_target(raw_text="See PALOMAR-2026-12-20-000113 for the Lean proof.")[:1],
            ("palomar/PALOMAR-2026-12-20-000113",),
        )
        self.assertEqual(
            C.canonical_target(url="https://github.com/openai/math/tree/main/preprints/Tangent-flow-uniqueness-October-5-2026")[:1],
            ("openai-math/Tangent-flow-uniqueness",),
        )
        self.assertEqual(
            C.canonical_target(raw_text="The Formal Conjectures Authors, FormalConjectures/OEIS/114137.lean")[:1],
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
        entries = C.parse_bibtex(bib)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["parsed"]["eprint"], "2601.12345")
        self.assertEqual(entries[0]["parsed"]["doi"], "10.1000/xyz")

        tex = r"""
        \begin{thebibliography}{9}
        \bibitem{A} A. Author, \emph{Title}, \url{https://arxiv.org/abs/2501.00001}.
        \bibitem[B26]{B} B. Author, \emph{Second}, https://hexagonmath.org/abs/2612.00001v1.
        \end{thebibliography}
        """
        items = C.parse_tex_bibitems(tex)
        self.assertEqual(len(items), 2)
        self.assertEqual(C.canonical_target(raw_text=items[0]["raw_text"])[0], "arxiv/2501.00001")
        self.assertEqual(C.canonical_target(raw_text=items[1]["raw_text"])[0], "hexagon/2612.00001")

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
        res = C.Resolver(rows)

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
        shared_res = C.Resolver([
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
            C.canonical_target(url="https://github.com/google-deepmind/formal-conjectures/pull/7858", raw_text="PR 7858, PALOMAR-2026-11-09-000017")[0],
            "palomar/PALOMAR-2026-11-09-000017",
        )

        # Commit-pinned GitHub subpath resolves to branch-agnostic lean/ sub-project record
        lean_res = C.Resolver([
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


if __name__ == "__main__":
    unittest.main()
