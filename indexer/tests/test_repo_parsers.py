#!/usr/bin/env python3
"""Unit tests for indexer/repo_parsers.py and indexer/delphi/manifests/*."""

from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import repo_parsers as RP  # noqa: E402
from delphi.manifests import citation_cff, formalization, lake, software, yaml_util  # noqa: E402


class TestYamlUtil(unittest.TestCase):
    def test_safe_yaml_load_and_dict_handle_valid_falsy_and_invalid_inputs(self) -> None:
        self.assertEqual(yaml_util.safe_yaml_load("a: 1\nb: [2, 3]\n"), {"a": 1, "b": [2, 3]})
        self.assertEqual(yaml_util.safe_yaml_load("0"), 0)
        self.assertIs(yaml_util.safe_yaml_load("false"), False)
        self.assertEqual(yaml_util.safe_yaml_load("[]"), [])
        self.assertIsNone(yaml_util.safe_yaml_load(""))
        self.assertIsNone(yaml_util.safe_yaml_load("   # comment only\n"))
        self.assertEqual(yaml_util.safe_yaml_load("a: [unclosed", default={}), {})
        self.assertEqual(yaml_util.safe_yaml_load(None, default="fallback"), "fallback")  # type: ignore[arg-type]

        self.assertEqual(yaml_util.safe_yaml_dict("k: v\n"), {"k": "v"})
        self.assertEqual(yaml_util.safe_yaml_dict("- a\n- b\n"), {})
        self.assertEqual(yaml_util.safe_yaml_dict("just a scalar"), {})
        self.assertEqual(yaml_util.safe_yaml_dict("bad: [unclosed"), {})

    def test_safe_yaml_load_falls_back_to_safeloader_when_csafeloader_missing(self) -> None:
        import yaml

        fake_yaml = types.SimpleNamespace(SafeLoader=yaml.SafeLoader, load=yaml.load)
        with mock.patch.dict(sys.modules, {"yaml": fake_yaml}):
            self.assertEqual(yaml_util.safe_yaml_load("x: 42\n"), {"x": 42})


class TestLakeParsers(unittest.TestCase):
    def test_lakefile_toml_and_lean_and_refs(self) -> None:
        toml_text = """
        name = "Demo"

        [[require]]
        name = "mathlib"
        git = "https://github.com/leanprover-community/mathlib4.git"

        [[require]]
        name = "QICLean"
        git = "https://github.com/LionSR/QICLean.git/"
        rev = "v0.2"

        [[require]]
        name = "PrimeNumberTheoremAnd"
        scope = "AlexKontorovich"
        """
        deps_toml = lake.parse_lakefile_toml(toml_text)
        self.assertEqual(deps_toml, [
            {"name": "QICLean", "url": "https://github.com/LionSR/QICLean", "rev": "v0.2", "source": "lakefile.toml"},
            {
                "name": "PrimeNumberTheoremAnd",
                "url": "https://github.com/AlexKontorovich/PrimeNumberTheoremAnd",
                "rev": "",
                "source": "lakefile.toml",
            },
        ])
        self.assertEqual(lake.parse_lakefile_toml("not valid toml = ["), [])

        lean_text = '''
        require mathlib from git "https://github.com/leanprover-community/mathlib4"
        require "TNLean" from git "https://github.com/LionSR/TNLean.git" @ "main"
        require TNLeanDup from git "https://github.com/LionSR/TNLean" @ "other"
        require "leanprover-community" / "physlib" @ git "v1.0"
        '''
        deps_lean = lake.parse_lakefile_lean(lean_text)
        self.assertEqual(deps_lean, [
            {"name": "TNLean", "url": "https://github.com/LionSR/TNLean", "rev": "main", "source": "lakefile.lean"},
            {
                "name": "physlib",
                "url": "https://github.com/leanprover-community/physlib",
                "rev": "v1.0",
                "source": "lakefile.lean",
            },
        ])

        refs = lake.parse_lakefile_refs(
            lean_text,
            self_repo="LionSR/TNLean",
            evidence_url="https://github.com/LionSR/TNLean/blob/main/lakefile.lean",
        )
        self.assertEqual([r["target_id"] for r in refs], ["github/leanprover-community__physlib"])
        self.assertEqual(refs[0]["parsed"]["rev"], "v1.0")
        self.assertEqual(refs[0]["evidence_url"], "https://github.com/LionSR/TNLean/blob/main/lakefile.lean")

    def test_lake_manifest_direct_transitive_and_direct_names(self) -> None:
        manifest = json.dumps({
            "packages": [
                {"type": "git", "name": "mathlib", "url": "https://github.com/leanprover-community/mathlib4", "rev": "000", "inherited": False},
                {"type": "path", "name": "localpkg", "url": "https://github.com/org/localpkg", "inherited": False},
                {"type": "git", "name": "QICLean", "url": "https://github.com/LionSR/QICLean.git", "rev": "1234567890abcdef", "inherited": False},
                {"type": "git", "name": "MIPStarRE", "url": "https://github.com/LionSR/MIPStarRE", "rev": "fedcba9876543210", "inherited": True},
                {"type": "git", "name": "SelfPkg", "url": "https://github.com/LionSR/SelfPkg", "rev": "aaa", "inherited": False},
            ]
        })
        self.assertEqual([d["name"] for d in lake.parse_lake_manifest(manifest)], ["QICLean", "SelfPkg"])
        self.assertEqual(
            [d["name"] for d in lake.parse_lake_manifest(manifest, direct_names={"mipstarre"})],
            ["QICLean", "MIPStarRE", "SelfPkg"],
        )
        refs = lake.parse_lake_manifest_refs(manifest, self_repo="LionSR/SelfPkg", evidence_url="https://example.org/lake-manifest.json")
        self.assertEqual([(r["target_id"], r["extractor"]) for r in refs], [
            ("github/LionSR__QICLean", "lake_manifest"),
            ("github/LionSR__MIPStarRE", "lake_manifest_transitive"),
        ])
        self.assertEqual(refs[0]["parsed"]["rev"], "1234567890ab")
        self.assertEqual(refs[1]["evidence_url"], "https://example.org/lake-manifest.json")
        self.assertEqual(lake.parse_lake_manifest_entries("{bad json"), [])


class TestCitationCffParsers(unittest.TestCase):
    def test_metadata_companion_and_refs(self) -> None:
        cff = """
        cff-version: 1.2.0
        title: "Quantum Demo"
        abstract: "Fast variational solver."
        license: Apache-2.0
        identifiers:
          - type: doi
            value: "https://doi.org/10.5281/zenodo.99999"
        authors:
          - given-names: "Sirui"
            family-names: "Lu"
          - given-names: "Jan"
            name-particle: "van"
            family-names: "Dijk"
            name-suffix: "Jr."
          - name: "Open Quantum Lab"
        keywords:
          - quantum
          - Lean 4
        preferred-citation:
          type: article
          title: "Companion Preprint"
          year: 2026
          doi: "10.1000/companion"
          identifiers:
            - type: other
              value: "2607.07857v2"
          authors:
            - given-names: "Sirui"
              family-names: "Lu"
        references:
          - type: software
            title: "UpstreamLib"
            repository-code: "https://github.com/org/UpstreamLib"
          - type: software
            title: "Self Repo"
            repository-code: "https://github.com/LionSR/QuantumDemo"
          - type: article
            title: "URL arXiv Ref"
            url: "https://arxiv.org/abs/2501.00001v3"
        """
        meta = citation_cff.parse_citation_cff_metadata(cff)
        self.assertEqual(meta["title"], "Quantum Demo")
        self.assertEqual(meta["authors"], ["Sirui Lu", "Jan van Dijk Jr.", "Open Quantum Lab"])
        self.assertEqual(meta["doi"], "10.5281/zenodo.99999")
        self.assertEqual(meta["license"], "Apache-2.0")
        self.assertEqual(meta["keywords"], ["quantum", "Lean 4"])

        comp, refs = citation_cff.parse_citation_cff_companion_and_refs(
            cff,
            citing_id="github/LionSR__QuantumDemo",
            self_repo="LionSR/QuantumDemo",
            evidence_url="https://github.com/LionSR/QuantumDemo/blob/main/CITATION.cff",
        )
        self.assertEqual(comp["doi"], "https://doi.org/10.5281/zenodo.99999")
        self.assertEqual(comp["paper_arxiv"], "2607.07857")
        self.assertEqual(comp["paper_doi"], "10.1000/companion")
        self.assertEqual(comp["paper_title"], "Companion Preprint")
        self.assertEqual([(r["target_id"], r["relation"]) for r in refs], [
            ("arxiv/2607.07857", "cites"),
            ("github/org__UpstreamLib", "uses"),
            ("arxiv/2501.00001", "cites"),
        ])
        self.assertTrue(refs[0]["parsed"]["preferred_citation"])
        self.assertEqual(refs[0]["citing_id"], "github/LionSR__QuantumDemo")

        only_refs = citation_cff.parse_citation_cff_refs(cff, "github/LionSR__QuantumDemo")
        self.assertEqual(len(only_refs), 3)
        self.assertEqual(citation_cff.parse_citation_cff_metadata("bad: [yaml"), {})
        self.assertEqual(citation_cff.parse_citation_cff_companion_and_refs(""), ({}, []))

    def test_metadata_falls_back_to_preferred_citation_doi(self) -> None:
        cff = """
        title: "Fallback DOI"
        preferred-citation:
          title: "Paper"
          doi: "https://doi.org/10.1000/pref"
        """
        meta = citation_cff.parse_citation_cff_metadata(cff)
        self.assertEqual(meta["doi"], "10.1000/pref")

    def test_whitespace_only_doi_identifier_does_not_block_later_doi(self) -> None:
        cff = """
        title: "Blank DOI First"
        identifiers:
          - type: doi
            value: "   "
          - type: doi
            value: "https://doi.org/10.5281/zenodo.12345"
        """
        meta = citation_cff.parse_citation_cff_metadata(cff)
        self.assertEqual(meta["doi"], "10.5281/zenodo.12345")
        comp, _ = citation_cff.parse_citation_cff_companion_and_refs(cff)
        self.assertEqual(comp["doi"], "https://doi.org/10.5281/zenodo.12345")


class TestFormalizationParsers(unittest.TestCase):
    def test_formalization_yaml_meta_and_refs(self) -> None:
        yaml_text = """
        project:
          name: "QuantumDemoLean"
          audit_url: "https://fallback.example/audit"
        repository:
          role: "substantive-development"
        sources:
          - title: "Main Result Paper"
            id: "https://arxiv.org/abs/2601.14411"
            relationship: "formalizes"
            location: "Theorem 1.1"
            file: "/Demo/Main.lean"
            declarations: ["d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8", "d9"]
            audit_url: "https://audit.example/paper"
            author_endorsement: "confirmed"
          - title: "Prior Formalization"
            id: "https://arxiv.org/abs/2411.19826"
            relationship: "extends"
          - title: "Mathlib"
            id: "https://arxiv.org/abs/1910.09336"
            relationship: "formalizes"
        status:
          sorry_count: 0
          sorry_in_definitions: 0
          axioms: [propext, Classical.choice, Quot.sound]
          main_results:
            - declaration: "Demo.main"
              file: "Demo/Main.lean"
              comparator_config: "comparator.json"
              sorry_count: 0
        review:
          status: "peer-reviewed"
          audit_url: "https://review.example/report"
        automation:
          methods:
            - models: ["Gemini 4", "Claude 4", "Gemini 4"]
        """
        meta = formalization.parse_formalization_yaml_meta(yaml_text)
        self.assertTrue(meta["verified_by_yaml"])
        self.assertEqual(meta["project_name"], "QuantumDemoLean")
        self.assertEqual(meta["models"], ["Gemini 4", "Claude 4"])
        self.assertEqual(meta["audit_url"], "https://review.example/report")
        pt = meta["per_target"]["arxiv/2601.14411"]
        self.assertEqual(pt["file"], "Demo/Main.lean")
        self.assertEqual(len(pt["declarations"]), 8)
        self.assertEqual(pt["audit_url"], "https://audit.example/paper")
        self.assertEqual(pt["author_endorsement"], "confirmed")
        self.assertNotIn("arxiv/2411.19826", meta["per_target"])

        refs = formalization.parse_formalization_yaml_refs(yaml_text, evidence_url="https://example.org/formalization.yaml")
        self.assertEqual([(r["target_id"], r["relation"]) for r in refs], [
            ("arxiv/2601.14411", "formalizes"),
            ("arxiv/2411.19826", "adapts"),
            ("arxiv/1910.09336", "cites"),
        ])
        self.assertEqual(refs[0]["evidence_url"], "https://example.org/formalization.yaml")

    def test_formalization_yaml_meta_rejects_def_sorries_statement_only_and_bool_counts(self) -> None:
        bad_defs = """
        status:
          sorry_count: 0
          sorry_in_definitions: 1
          axioms: [propext, Classical.choice, Quot.sound]
        review:
          status: "author-verified"
          audit_url: "ftp://invalid.example/audit"
        """
        meta_defs = formalization.parse_formalization_yaml_meta(bad_defs)
        self.assertFalse(meta_defs["verified_by_yaml"])
        self.assertEqual(meta_defs["audit_url"], "")

        stmt_only = """
        repository:
          role: "benchmark"
        status:
          sorry_count: true
          axioms: [propext, Classical.choice, Quot.sound]
        review:
          status: "author-verified"
        """
        meta_stmt = formalization.parse_formalization_yaml_meta(stmt_only)
        self.assertIsNone(meta_stmt["sorry_count"])
        self.assertFalse(meta_stmt["verified_by_yaml"])
        self.assertEqual(formalization.parse_formalization_yaml_meta(""), {})
        self.assertEqual(formalization.parse_formalization_yaml_refs("bad: [yaml"), [])

    def test_extract_readme_formalizes(self) -> None:
        readme = (
            "# My Proof\n"
            "Machine-checked Lean 4 formalization of hexagon:2612.03328v1 and arXiv:2610.06783.\n"
            "Also mentions Mathlib (arXiv:1910.09336).\n\n"
            "## Building\n"
            "Ignore https://arxiv.org/abs/2501.00001 below build section.\n"
        )
        refs = formalization.extract_readme_formalizes(
            readme,
            is_lean_repo=True,
            evidence_url="https://github.com/org/repo/blob/main/README.md",
        )
        self.assertEqual([r["target_id"] for r in refs], ["arxiv/2610.06783", "hexagon/2612.03328"])
        self.assertTrue(all(r["relation"] == "formalizes" for r in refs))
        self.assertEqual(formalization.extract_readme_formalizes("Just a library README.", is_lean_repo=True), [])


class TestSoftwareParsers(unittest.TestCase):
    def test_notice_git_manifests_pyproject_and_reproduction(self) -> None:
        notice = """
        Ported from https://github.com/LionSR/QICLean and https://github.com/LionSR/QICLean
        and https://github.com/leanprover-community/mathlib4 and (https://github.com/org/SelfRepo).
        """
        n_refs = software.parse_notice_attributions(
            notice,
            "THIRD_PARTY.md",
            self_repo="org/SelfRepo",
            evidence_url="https://github.com/org/SelfRepo/blob/main/THIRD_PARTY.md",
        )
        self.assertEqual([r["target_id"] for r in n_refs], ["github/LionSR__QICLean"])
        self.assertEqual(n_refs[0]["relation"], "adapts")
        self.assertEqual(n_refs[0]["parsed"]["file"], "THIRD_PARTY.md")

        py_toml = """
        [project]
        name = "my_sim"
        dependencies = [
          "numpy>=2.0",
          "my-sim",
          "abc>=1.0",
          "gaussianx>=0.2",
          "extra_lib @ git+https://github.com/org/ExtraLib.git@main"
        ]
        [project.optional-dependencies]
        dev = ["pytest", "devonlylib", "devgit @ git+https://github.com/org/DevGit.git"]
        physics = ["fermix>=0.1"]

        [tool.poetry.dependencies]
        python = "^3.11"
        quimb = "^1.8"
        poetlib = { git = "https://github.com/org/PoetLib.git" }

        [tool.uv.sources]
        uvlib = { git = "https://github.com/org/UvLib" }
        """
        py_refs = software.parse_pyproject_deps(py_toml, "github/alice__my_sim", self_repo="alice/my_sim")
        self.assertEqual(
            [(r["parsed"]["package_name"], r["target_id"]) for r in py_refs],
            [
                ("gaussianx", None),
                ("extra_lib", "github/org__ExtraLib"),
                ("devgit", "github/org__DevGit"),
                ("fermix", None),
                ("quimb", None),
                ("poetlib", "github/org__PoetLib"),
                ("uvlib", "github/org__UvLib"),
            ],
        )
        self.assertEqual(software.parse_pyproject_deps("bad = [", "github/a__b"), [])

        gitmods = """
        [submodule "sub"]
            url = https://github.com/LionSR/TNLean.git
        [submodule "self"]
            url = https://github.com/alice/my_sim.git
        [submodule "dup"]
            url = https://github.com/LionSR/TNLean
        """
        g_refs = software.parse_git_manifest_urls(".gitmodules", gitmods, "github/alice__my_sim", self_repo="alice/my_sim")
        self.assertEqual([r["target_id"] for r in g_refs], ["github/LionSR__TNLean"])
        self.assertEqual(g_refs[0]["parsed"]["manifest"], ".gitmodules")

        repro = """
        benchmarks:
          - paper: arXiv:1804.07241
            figures: "Fig. 3"
            status: unknown-status
            errata: "Factor of 2 in Eq. (4)"
            hardware: "4x CPU"
            runtime: "3m"
            verified: true
            metrics:
              rel_err: 0.01
          - paper: github/alice__my_sim
            outcome: reproduced
        """
        r_refs, reports = software.parse_reproduction_manifest(
            repro,
            "github/alice__my_sim",
            manifest_url="https://github.com/alice/my_sim/blob/main/reproduction.yaml",
        )
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["outcome"], "partial")
        self.assertEqual(reports[0]["artifact_url"], "https://github.com/alice/my_sim/blob/main/reproduction.yaml")
        self.assertEqual(reports[0]["discrepancy"], "Factor of 2 in Eq. (4)")
        self.assertTrue(reports[0]["verified"])
        self.assertEqual(r_refs[0]["relation"], "reproduces")
        self.assertEqual(software.parse_reproduction_manifest("bad: [", "github/a__b"), ([], []))


class TestRepoParsersFacade(unittest.TestCase):
    def test_facade_reexports_all_canonical_symbols(self) -> None:
        self.assertIs(RP._safe_yaml_load, yaml_util.safe_yaml_load)
        self.assertIs(RP.safe_yaml_load, yaml_util.safe_yaml_load)
        self.assertIs(RP.safe_yaml_dict, yaml_util.safe_yaml_dict)
        self.assertIs(RP.parse_lakefile_toml, lake.parse_lakefile_toml)
        self.assertIs(RP.parse_lakefile_lean, lake.parse_lakefile_lean)
        self.assertIs(RP.parse_lakefile_refs, lake.parse_lakefile_refs)
        self.assertIs(RP.parse_lake_manifest_entries, lake.parse_lake_manifest_entries)
        self.assertIs(RP.parse_lake_manifest, lake.parse_lake_manifest)
        self.assertIs(RP.parse_lake_manifest_refs, lake.parse_lake_manifest_refs)
        self.assertIs(RP.parse_citation_cff_metadata, citation_cff.parse_citation_cff_metadata)
        self.assertIs(RP.parse_citation_cff_companion_and_refs, citation_cff.parse_citation_cff_companion_and_refs)
        self.assertIs(RP.parse_citation_cff_refs, citation_cff.parse_citation_cff_refs)
        self.assertIs(RP._INLINE_HEXAGON_RE, formalization._INLINE_HEXAGON_RE)
        self.assertIs(RP.STANDARD_LEAN_AXIOMS, formalization.STANDARD_LEAN_AXIOMS)
        self.assertIs(RP.STATEMENT_ONLY_ROLES, formalization.STATEMENT_ONLY_ROLES)
        self.assertIs(RP.SKIP_FORMALIZE_TARGETS, formalization.SKIP_FORMALIZE_TARGETS)
        self.assertIs(RP.HUMAN_REVIEW_STATUSES, formalization.HUMAN_REVIEW_STATUSES)
        self.assertIs(RP.parse_formalization_yaml_meta, formalization.parse_formalization_yaml_meta)
        self.assertIs(RP.parse_formalization_yaml_refs, formalization.parse_formalization_yaml_refs)
        self.assertIs(RP.extract_readme_formalizes, formalization.extract_readme_formalizes)
        self.assertIs(RP.parse_notice_attributions, software.parse_notice_attributions)
        self.assertIs(RP.parse_pyproject_deps, software.parse_pyproject_deps)
        self.assertIs(RP.parse_git_manifest_urls, software.parse_git_manifest_urls)
        self.assertIs(RP.parse_reproduction_manifest, software.parse_reproduction_manifest)


if __name__ == "__main__":
    unittest.main()
