"""Unit tests for canonical code language, proof assistant, and scientific framework extraction."""

from __future__ import annotations

import delphi.code_languages as CL


def test_normalize_linguist_filters_boilerplate_and_shell() -> None:
    edges = [
        {"size": 90000, "node": {"name": "TeX"}},
        {"size": 45000, "node": {"name": "Python"}},
        {"size": 12000, "node": {"name": "Cuda"}},
        {"size": 5000, "node": {"name": "Shell"}},
        {"size": 1000, "node": {"name": "C++"}},
        {"size": 800, "node": {"name": "Makefile"}},
    ]
    # TeX/Makefile ignored, Shell dropped (<50% alongside real languages), C++ below 5% threshold.
    assert CL.normalize_linguist_languages(edges) == ["python", "cuda"]


def test_normalize_linguist_preserves_shell_when_primary() -> None:
    assert CL.normalize_linguist_languages({"Shell": 8000, "Python": 2000}) == ["shell", "python"]


def test_normalize_linguist_proof_assistants() -> None:
    assert CL.normalize_linguist_languages({"Lean": 50000, "Python": 6000}) == ["lean", "python"]
    assert CL.normalize_linguist_languages({"Rocq Prover": 40000, "OCaml": 10000}) == ["rocq", "ocaml"]
    assert CL.normalize_linguist_languages({"Coq": 40000}) == ["rocq"]
    assert CL.normalize_linguist_languages({"Wolfram Language": 12000}) == ["mathematica"]


def test_extract_code_stack_negation_and_disambiguation() -> None:
    # Negated language should be excluded.
    langs, tools = CL.extract_code_stack(
        "We used Claude to write Python and PyTorch simulation scripts, not Lean proofs or C++ kernels."
    )
    assert langs == ["python"]
    assert tools == ["pytorch"]

    # Domain false positives must not trigger GAP, Julia, R, C, Go, or Triton.
    langs2, tools2 = CL.extract_code_stack(
        "We study the spectral gap and Julia sets in Appendix C over R-matrices; the triton nucleus can go to zero."
    )
    assert langs2 == []
    assert tools2 == []

    # Explicit scientific languages & tools should match cleanly.
    langs3, tools3 = CL.extract_code_stack(
        "GPT-6 assisted with Mathematica symbolic checks, Julia scripts using ITensors.jl, TikZ diagrams, and Lean 4 formalization using Mathlib4."
    )
    assert set(langs3) == {"lean", "julia", "mathematica"}
    assert set(tools3) == {"mathlib", "itensor", "tikz"}


def test_extract_code_stack_solvers_and_quantum() -> None:
    langs, tools = CL.extract_code_stack(
        "Numerical experiments were written in Python with JAX, Qiskit, and verified with the Z3 SMT solver and CaDiCaL."
    )
    assert langs == ["python"]
    assert set(tools) == {"jax", "qiskit", "z3", "sat-solver"}


def test_merge_code_stack_provenance_precedence() -> None:
    # Rules never overwrite github or helium.
    assert CL.merge_code_stack(
        old_langs=["lean"], old_tools=["mathlib"], old_by="helium",
        new_langs=["python"], new_tools=[], new_by="rules",
    ) == (["lean"], ["mathlib"], "helium")

    # Helium merges cleanly onto GitHub Linguist, upgrading Jupyter -> Python and unioning tools.
    assert CL.merge_code_stack(
        old_langs=["jupyter", "cuda"], old_tools=[], old_by="github",
        new_langs=["python"], new_tools=["pytorch", "matplotlib"], new_by="helium",
    ) == (["cuda", "python"], ["pytorch", "matplotlib"], "github+helium")

    # GitHub Linguist sets primary ordering when arriving after Helium.
    assert CL.merge_code_stack(
        old_langs=["mathematica"], old_tools=["sympy"], old_by="helium",
        new_langs=["python", "cpp"], new_tools=["scipy"], new_by="github",
    ) == (["python", "cpp", "mathematica"], ["scipy", "sympy"], "github+helium")


def test_github_from_api_labels_languages_and_tools_on_fetch(monkeypatch) -> None:
    import delphi.sources as S

    def fake_get_json(url: str, max_age: int = 0):
        if url.endswith("/contents/"):
            return [{"name": "pyproject.toml"}, {"name": "README.md"}]
        if url.endswith("/languages"):
            return {"Python": 80000, "Cuda": 20000, "TeX": 50000, "Shell": 1000}
        raise S.NotFound(url)

    monkeypatch.setattr(S, "get_json", fake_get_json)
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
        "topics": ["pytorch", "qiskit", "quantum-computing"],
        "owner": {"login": "org"},
        "license": {"spdx_id": "MIT"},
    })
    assert entry["languages"] == ["python", "cuda"]
    assert entry["code_tools"] == ["pytorch", "qiskit"]
    assert entry["languages_by"] == "github"
