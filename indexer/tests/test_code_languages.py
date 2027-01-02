"""Unit tests for canonical code language, proof assistant, and scientific framework extraction."""

from __future__ import annotations

import unittest
from unittest import mock

import delphi.code_languages as CL
import delphi.sources as S


class CodeLanguages(unittest.TestCase):
    def test_normalize_linguist_languages(self) -> None:
        mostly_tex = [{"size": size, "node": {"name": name}} for name, size in (
            ("TeX", 90000), ("Python", 45000), ("Cuda", 12000), ("Shell", 5000), ("C++", 1000), ("Makefile", 800))]
        cases = [
            # TeX and Makefile ignored, Shell dropped (under 50% beside real languages), C++ under the 5% threshold.
            (mostly_tex, ["python", "cuda"]),
            ({"Shell": 8000, "Python": 2000}, ["shell", "python"]),
            ({"Lean": 50000, "Python": 6000}, ["lean", "python"]),
            ({"Rocq Prover": 40000, "OCaml": 10000}, ["rocq", "ocaml"]),
            ({"Coq": 40000}, ["rocq"]),
            ({"Wolfram Language": 12000}, ["mathematica"]),
        ]
        for given, want in cases:
            with self.subTest(given=given):
                self.assertEqual(CL.normalize_linguist_languages(given), want)

    def test_extract_code_stack_negation_and_disambiguation(self) -> None:
        # Negated language should be excluded.
        langs, tools = CL.extract_code_stack(
            "We used Claude to write Python and PyTorch simulation scripts, not Lean proofs or C++ kernels."
        )
        self.assertEqual(langs, ["python"])
        self.assertEqual(tools, ["pytorch"])

        # Domain false positives must not trigger GAP, Julia, R, C, Go, or Triton.
        langs2, tools2 = CL.extract_code_stack(
            "We study the spectral gap and Julia sets in Appendix C over R-matrices; the triton nucleus can go to zero."
        )
        self.assertEqual(langs2, [])
        self.assertEqual(tools2, [])

        # Explicit scientific languages & tools should match cleanly.
        langs3, tools3 = CL.extract_code_stack(
            "GPT-6 assisted with Mathematica symbolic checks, Julia scripts using ITensors.jl, TikZ diagrams, and Lean 4 formalization using Mathlib4."
        )
        self.assertEqual(set(langs3), {"lean", "julia", "mathematica"})
        self.assertEqual(set(tools3), {"mathlib", "itensor", "tikz"})

    def test_extract_code_stack_solvers_and_quantum(self) -> None:
        langs, tools = CL.extract_code_stack(
            "Numerical experiments were written in Python with JAX, Qiskit, and verified with the Z3 SMT solver and CaDiCaL."
        )
        self.assertEqual(langs, ["python"])
        self.assertEqual(set(tools), {"jax", "qiskit", "z3", "sat-solver"})

    def test_merge_code_stack_provenance_precedence(self) -> None:
        # Rules never overwrite github or helium.
        self.assertEqual(CL.merge_code_stack(
            old_langs=["lean"], old_tools=["mathlib"], old_by="helium",
            new_langs=["python"], new_tools=[], new_by="rules",
        ), (["lean"], ["mathlib"], "helium"))

        # Helium merges cleanly onto GitHub Linguist, upgrading Jupyter -> Python and unioning tools.
        self.assertEqual(CL.merge_code_stack(
            old_langs=["jupyter", "cuda"], old_tools=[], old_by="github",
            new_langs=["python"], new_tools=["pytorch", "matplotlib"], new_by="helium",
        ), (["cuda", "python"], ["pytorch", "matplotlib"], "github+helium"))

        # GitHub Linguist sets primary ordering when arriving after Helium.
        self.assertEqual(CL.merge_code_stack(
            old_langs=["mathematica"], old_tools=["sympy"], old_by="helium",
            new_langs=["python", "cpp"], new_tools=["scipy"], new_by="github",
        ), (["python", "cpp", "mathematica"], ["scipy", "sympy"], "github+helium"))

    def test_github_from_api_labels_languages_and_tools_on_fetch(self) -> None:
        def fake_get_json(url: str, max_age: int = 0):
            if url.endswith("/contents/"):
                return [{"name": "pyproject.toml"}, {"name": "README.md"}]
            raise S.NotFound(url)

        with mock.patch.object(S, "get_json", fake_get_json):
            entry = S.GitHub().from_api({
                "full_name": "org/sim-lab",
                "name": "sim-lab",
                "html_url": "https://github.com/org/sim-lab",
                "description": "Fast quantum tensor network simulator.",
                "default_branch": "main",
                "created_at": "2026-10-01T00:00:00Z",
                "pushed_at": "2026-11-01T00:00:00Z",
                "stargazers_count": 42,
                "language": "Python",
                "topics": ["cuda", "pytorch", "qiskit", "quantum-computing"],
                "owner": {"login": "org"},
                "license": {"spdx_id": "MIT"},
            })
        self.assertEqual(entry["languages"], ["python", "cuda"])
        self.assertEqual(entry["code_tools"], ["pytorch", "qiskit"])
        self.assertEqual(entry["languages_by"], "github")


if __name__ == "__main__":
    unittest.main()
