#!/usr/bin/env python3
"""Unit tests for indexer/repo_citations.py and CITATION.cff enrichment in indexer/delphi/sources."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import delphi.manifests as RP
import delphi.citations.maintenance as maintenance
import delphi.citations.repo_discover as repo_discover
import delphi.citations.repo_extract as repo_extract
import delphi.citations.resolver as resolver_mod
import delphi.citations.zenodo_citers as zenodo_citers
import delphi.core as CC
import delphi.db.store as store
import delphi.index.consolidate as consolidate
import delphi.sources as S


class TestRepoCitations(unittest.TestCase):
    def test_parse_lake_manifest_filters_infra_and_tracks_direct_vs_transitive(self) -> None:
        manifest = json.dumps({
            "version": "1.1.0",
            "packages": [
                {"type": "git", "url": "https://github.com/leanprover-community/mathlib4.git", "name": "mathlib", "rev": "abc123", "inherited": False},
                {"type": "git", "url": "https://github.com/leanprover-community/batteries", "name": "batteries", "rev": "def456", "inherited": True},
                {"type": "git", "url": "https://github.com/LionSR/QICLean.git", "name": "QICLean", "rev": "111222333444", "inherited": False},
                {"type": "git", "url": "https://github.com/LionSR/MIPStarRE", "name": "MIPStarRE", "rev": "555666777888", "inherited": True},
                {"type": "git", "url": "https://github.com/LionSR/TNLean", "name": "TNLean", "rev": "999", "inherited": False},
            ],
        })
        refs = RP.parse_lake_manifest_refs(manifest, self_repo="LionSR/TNLean")
        self.assertEqual([r["target_id"] for r in refs], ["github/LionSR__QICLean", "github/LionSR__MIPStarRE"])
        self.assertEqual([r["extractor"] for r in refs], ["lake_manifest", "lake_manifest_transitive"])
        self.assertTrue(all(r["relation"] == "uses" for r in refs))

    def test_parse_lakefile_toml_and_lean(self) -> None:
        toml = """
name = "NPTEnt"

[[require]]
name = "mathlib"
git = "https://github.com/leanprover-community/mathlib4.git"

[[require]]
name = "QICLean"
git = "https://github.com/LionSR/QICLean"
rev = "main"
"""
        refs_toml = RP.parse_lakefile_refs(toml, self_repo="LionSR/NPTEnt")
        self.assertEqual([r["target_id"] for r in refs_toml], ["github/LionSR__QICLean"])
        self.assertEqual(refs_toml[0]["extractor"], "lakefile")

        lean = """
import Lake
open Lake DSL
require mathlib from git "https://github.com/leanprover-community/mathlib4"
require CertifiedGaps from git "https://github.com/LionSR/CertifiedGaps" @ "main"
"""
        refs_lean = RP.parse_lakefile_refs(lean, self_repo="wstrinz/su2-plaquette-ladder")
        self.assertEqual([r["target_id"] for r in refs_lean], ["github/LionSR__CertifiedGaps"])

    def test_parse_notice_attributions(self) -> None:
        notice = """
This repository incorporates ported modules from:
- QICLean (https://github.com/LionSR/QICLean), Apache-2.0
- TNLean (https://github.com/LionSR/TNLean), Apache-2.0
- Mathlib (https://github.com/leanprover-community/mathlib4), Apache-2.0
- Self (https://github.com/AxiomMath/AreaLaw2D)
"""
        refs = RP.parse_notice_attributions(notice, "NOTICE", self_repo="AxiomMath/AreaLaw2D")
        self.assertEqual([r["target_id"] for r in refs], ["github/LionSR__QICLean", "github/LionSR__TNLean"])
        self.assertTrue(all(r["relation"] == "adapts" and r["extractor"] == "notice_file" for r in refs))

    def test_parse_citation_cff_and_github_source_enrichment(self) -> None:
        cff = """
cff-version: 1.2.0
title: "TNLean: Tensor-Network Theory and Many-Body Area Laws in Lean 4"
authors:
  - family-names: Lu
    given-names: Sirui
  - family-names: Tjoa
    given-names: Erickson
license: Apache-2.0
doi: "10.5281/zenodo.25309650"
keywords:
  - Lean 4
  - tensor networks
preferred-citation:
  type: article
  title: "Multi-agent Autoformalization of Tensor Network Theory"
  identifiers:
    - type: other
      value: "arXiv:2607.07857"
  url: "https://arxiv.org/abs/2607.07857"
"""
        comp, refs = RP.parse_citation_cff_companion_and_refs(cff, self_repo="LionSR/TNLean")
        self.assertEqual(comp["doi"], "10.5281/zenodo.25309650")
        self.assertEqual(comp["paper_arxiv"], "2607.07857")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["target_id"], "arxiv/2607.07857")

        parsed = S._parse_citation_cff(cff)
        self.assertEqual(parsed["title"], "TNLean: Tensor-Network Theory and Many-Body Area Laws in Lean 4")
        self.assertEqual(parsed["authors"], ["Sirui Lu", "Erickson Tjoa"])
        self.assertEqual(parsed["doi"], "10.5281/zenodo.25309650")
        self.assertEqual(parsed["license"], "Apache-2.0")

        fake_api = {
            "full_name": "LionSR/TNLean",
            "name": "TNLean",
            "html_url": "https://github.com/LionSR/TNLean",
            "default_branch": "main",
            "owner": {"login": "LionSR"},
            "description": "Tensor networks in Lean 4",
            "topics": ["lean4"],
            "language": "Lean",
            "created_at": "2026-01-15T00:00:00Z",
            "pushed_at": "2026-12-20T00:00:00Z",
            "stargazers_count": 52,
            "license": {"spdx_id": "Apache-2.0"},
        }
        with mock.patch.object(S, "get_json", return_value=[{"name": "lakefile.toml"}, {"name": "CITATION.cff"}, {"name": "AGENTS.md"}]), \
             mock.patch.object(S, "get_text", return_value=cff):
            entry = S.GitHub().from_api(fake_api)
        self.assertEqual(entry["title"], "TNLean: Tensor-Network Theory and Many-Body Area Laws in Lean 4")
        self.assertEqual(entry["authors"], ["Sirui Lu", "Erickson Tjoa"])
        self.assertTrue(entry["formalized"])
        self.assertTrue(entry["agent_ready"])
        self.assertTrue(entry["citation_cff"])
        self.assertEqual(entry["doi"], "10.5281/zenodo.25309650")

    def test_distinctive_names_and_catalog_filters(self) -> None:
        for good in ("TNLean", "QICLean", "MIPStarRE", "CertifiedGaps", "RigorousNN", "AreaLaw2D", "lean-qec-sslp"):
            self.assertTrue(CC.is_distinctive_repo_name(good), good)
        for generic in ("math", "lean", "tengoku", "intmul", "research", "yui", "solved-conjectures", "formal-papers"):
            self.assertFalse(CC.is_distinctive_repo_name(generic), generic)
        for cat in ("dududuguo/Awesome-lean4", "leanprover/reservoir-index", "ricfulop/mit-cba-gigalean", "SorryDB/sorrydb-data"):
            self.assertTrue(CC.is_catalog_repo(cat), cat)
        self.assertFalse(CC.is_catalog_repo("AxiomMath/AreaLaw2D", "NOTICE"))
        # Strict NOTICE filename guard must reject prose files containing "noticed".
        for good_notice in ("NOTICE", "NOTICE.md", "THIRD_PARTY.md", "THIRD_PARTY_NOTICES.md", "LICENSES/leanpool-NOTICE.txt"):
            self.assertTrue(repo_extract.is_notice_path(good_notice), good_notice)
        for bad_notice in ("Underrated repos noticed by Superstars.md", "README.md", "notes/unnoticed.txt"):
            self.assertFalse(repo_extract.is_notice_path(bad_notice), bad_notice)

    def test_non_research_github_repo_filter(self) -> None:
        # Developer tooling, package managers, sandboxes, Lean infra, DB drivers, AoC, and static sites are excluded.
        blocked_cases = [
            ("astral-sh/uv", "An extremely fast Python package and project manager, written in Rust.", ["python", "packaging"]),
            ("casey/just", "Just a command runner", ["cli", "command-runner"]),
            ("containers/bubblewrap", "Low-level unprivileged sandboxing tool used by Flatpak", ["sandbox"]),
            ("Zouuup/landrun", "Run any Linux process in a secure, unprivileged sandbox using Landlock.", ["cli", "landlock", "sandbox"]),
            ("ulfjack/ryu", "Converts floating point numbers to decimal strings", ["lean4", "math"]),
            ("leanprover/lake", "Lean 4 build system and package manager", ["lean4"]),
            ("leanprover-community/aesop", "White-box automation for Lean 4", ["lean4"]),
            ("avigad/LeanSudoku", "Playing Sudoku in the Lean 4 proof assistant", ["lean4"]),
            ("dwrensha/Chess.lean", "Chess in Lean 4", ["lean4"]),
            ("arthurpaulino/LeanMySQL", "A MySQL API for Lean 4", ["lean4"]),
            ("jcreinhold/lean-fmt", "Code formatter and linter for Lean 4", ["lean4"]),
            ("anurudhp/aoc2022", "Advent of Code 2022 solutions: Lean4", ["lean4"]),
            ("LucaBlanchi/lucablanchi.it", "Static Astro site. Use Node.js 22.12.0 or newer.", []),
            ("lluiseriksson/additive-bases-laplace-fourier", "Machine-verified bounds in Lean 4", ["lean4", "math"]),
            ("ipitchford/airy-edge-replica-moments", "Evidence package for Airy edge replica moments", ["mathematics"]),
        ]
        for repo, desc, topics in blocked_cases:
            self.assertTrue(
                CC.is_non_research_github_repo(repo, description=desc, topics=topics),
                f"Expected {repo} to be excluded as non-research",
            )
        # Research libraries, solvers, theorem provers, formalizations, and scientific code remain allowed.
        allowed_cases = [
            ("Z3Prover/z3", "The Z3 Theorem Prover", ["smt"], False),
            ("cvc5/cvc5", "cvc5 is an open-source automatic theorem prover for SMT problems", ["smt"], False),
            ("sagemath/sage", "Main repository of SageMath", ["mathematics"], False),
            ("LionSR/gaussianx", "Gaussian and non-Gaussian variational many-body physics in JAX", ["physics", "jax"], True),
            ("PierreSenellart/provenance-lean", "Database provenance in Lean 4: the semiring framework, relational algebra", ["lean4"], False),
            ("AfonsoBitoque/LeanServer", "Verified HTTPS server in Lean 4 — 914 machine-checked proofs", ["lean4"], False),
            ("alok/TetraGray", "General-relativistic raytracer in Lean 4 with geometric algebra for black hole visualization", ["lean4"], False),
            ("jasondavies/queen-domination", "Queen domination on square chessboards. A proof of Weakley's conjecture", [], False),
        ]
        for repo, desc, topics, has_cff in allowed_cases:
            self.assertFalse(
                CC.is_non_research_github_repo(repo, description=desc, topics=topics, has_citation_cff=has_cff),
                f"Expected {repo} to be kept as research",
            )

    def test_suspicious_zenodo_filter(self) -> None:
        # Rejects Russian/Cyrillic uploads, ALL-CAPS bulk conference dumps, future dates, and crackpot titles.
        rejected = [
            dict(title="ОСОБЛИВОСТІ ВІЗУАЛЬНИХ СИСТЕМ ОСВІТНІХ ВЕБПЛАТФОРМ", authors=["Карібова, Ніяр"]),
            dict(title="English Title", authors=["Иванов, Иван"]),
            dict(title="PSIXOMOTOR RIVOJLANTIRIŞ JARAYONIDA TARBIYAÇINING PEDAGOGIK FAOLIYATI", authors=["Author"]),
            dict(title="Prime Harmonics and the Riemann Hypothesis", authors=["Ursachi, Andrei"]),
            dict(title="Exact Spectral Bounds", authors=["Eriksson, Lluis"]),
            dict(title="Douglas-Rachford Exact Thresholds", authors=["Aphonic Drift"]),
            dict(title="Some Deposit", authors=["Someone"], summary="Published on airr.science and archived here."),
            dict(title="Another Deposit", authors=["Someone"], summary="Replay package from evidencepress.org/releases/x"),
            dict(title="P = NP", authors=["Someone"]),
            dict(title="Post Einstein's General Relativity-Quantum Mechanics Unification 100 Conjectures Across All Fields", authors=["Someone"]),
            dict(title="Future-dated upload", authors=["Someone"], published="2026-12-30", today="2026-12-20"),
            dict(title="Normal English title", authors=["Someone"], language="ru"),
        ]
        for kw in rejected:
            self.assertTrue(CC.is_suspicious_zenodo_record(**kw), f"Expected rejected: {kw}")
        # Keeps legitimate English/Latin-script Zenodo formalization & research records.
        kept = [
            dict(title="A Pure-Kernel Lean 4 Proof of R_5(6, 6) >= 87", authors=["Researcher"], published="2026-12-06", today="2026-12-20"),
            dict(title="The Most Magic Ququint States: Proof of the Maximal Mana and Its Exact Stability", authors=["Mittermeier, Rainer Andreas"], published="2026-12-20", today="2026-12-20"),
            dict(title="The Alpöge–Claude Lean 4 Proof of the Riemann Hypothesis: A Review of Preprints on It", authors=["Reviewer"], published="2026-12-12", today="2026-12-20"),
        ]
        for kw in kept:
            self.assertFalse(CC.is_suspicious_zenodo_record(**kw), f"Expected kept: {kw}")

    def test_same_group_handles_short_surnames_and_github_owners(self) -> None:
        res = resolver_mod.Resolver([
            ("github/LionSR__QICLean", "github", "https://github.com/LionSR/QICLean", "QICLean", "Sirui Lu", "", "2026-08-01", "", "https://github.com/LionSR/QICLean"),
            ("github/LionSR__NPTEnt", "github", "https://github.com/LionSR/NPTEnt", "NPTEnt", "Sirui Lu", "", "2026-11-28", "", "https://github.com/LionSR/NPTEnt"),
            ("arxiv/2611.11049", "arxiv", "https://arxiv.org/abs/2611.11049", "Bridging Gaps", "Sirui Lu", "", "2026-11-08", "", ""),
            ("github/AxiomMath__AreaLaw2D", "github", "https://github.com/AxiomMath/AreaLaw2D", "AreaLaw2D", "Ruiz Chen", "", "2026-12-01", "", "https://github.com/AxiomMath/AreaLaw2D"),
            ("github/leanprover-community__physlib", "github", "https://github.com/leanprover-community/physlib", "PhysLib", "Joseph Tooby-Smith", "", "2025-01-01", "", "https://github.com/leanprover-community/physlib"),
            ("github/leanprover-community__riemann-hypothesis", "github", "https://github.com/leanprover-community/riemann-hypothesis", "RH", "Alex Kontorovich", "", "2026-11-20", "", "https://github.com/leanprover-community/riemann-hypothesis"),
        ])
        self.assertTrue(res.same_group("github/LionSR__NPTEnt", "github/LionSR__QICLean"))
        self.assertTrue(res.same_group("arxiv/2611.11049", "github/LionSR__QICLean"))
        self.assertFalse(res.same_group("github/AxiomMath__AreaLaw2D", "github/LionSR__QICLean"))
        # Community org repos by different authors must NOT be collapsed as same_group.
        self.assertFalse(res.same_group("github/leanprover-community__physlib", "github/leanprover-community__riemann-hypothesis"))

    def test_reverse_discovery_verifies_lake_notice_and_filters_self_archives_and_spam(self) -> None:
        res = resolver_mod.Resolver([
            ("github/LionSR__QICLean", "github", "https://github.com/LionSR/QICLean",
             "QICLean: Quantum Information and Channels in Lean 4", "Sirui Lu; Erickson Tjoa", "", "2026-08-01", "", "https://github.com/LionSR/QICLean"),
        ])
        repo_map = repo_discover._build_repo_to_record(res)

        def fake_gh_search(query: str, **_kw: object) -> list[dict[str, object]]:
            if "filename:lake-manifest.json" in query:
                return [
                    {"repository": {"full_name": "Kuprel/physics-lean", "fork": False}, "path": "lean/math/area-law/lake-manifest.json"},
                    {"repository": {"full_name": "someone/forked-qiclean", "fork": True}, "path": "lake-manifest.json"},
                    {"repository": {"full_name": "LionSR/NPTEnt", "fork": False}, "path": "lake-manifest.json"},
                ]
            if "filename:NOTICE" in query:
                return [
                    {"repository": {"full_name": "AxiomMath/AreaLaw2D", "fork": False}, "path": "NOTICE"},
                    {"repository": {"full_name": "dududuguo/Awesome-lean4", "fork": False}, "path": "NOTICE"},
                ]
            return []

        def fake_cached_json(url: str, bucket: str, **_kw: object) -> object:
            if bucket == "github-meta":
                return {"default_branch": "main", "fork": False, "description": "Formal area law", "pushed_at": "2026-12-18T00:00:00Z"}
            if bucket == "github-users":
                login = url.rsplit("/", 1)[-1]
                return {"name": "Sirui Lu" if login == "LionSR" else login}
            if bucket == "openalex-work":
                return {"id": "https://openalex.org/W7167921757", "cited_by_count": 1}
            if bucket == "openalex-cites":
                return {"results": [
                    {"title": "Choir: Distributed Autoformalization", "ids": {"doi": "https://doi.org/10.48550/arxiv.2609.31903"}, "authorships": [{"author": {"display_name": "Bob Researcher"}}], "publication_date": "2026-09-25"},
                ]}
            if bucket == "openalex":
                return {"results": [
                    {"title": "QICLean: Quantum Information and Channels in Lean 4", "ids": {"doi": "https://doi.org/10.5281/zenodo.25309645"}, "authorships": [{"author": {"display_name": "Sirui Lu"}}], "publication_date": "2026-12-17"},
                    {"title": "Definitive Proof of the Physics Theory of Everything", "ids": {"doi": "https://doi.org/10.5281/zenodo.99999999"}, "authorships": [{"author": {"display_name": "Crank"}}], "publication_date": "2026-12-01", "abstract_inverted_index": {"QICLean": [0]}},
                    {"title": "Pre-dating false positive mentioning QICLean", "ids": {"doi": "https://doi.org/10.5281/zenodo.11111111"}, "authorships": [{"author": {"display_name": "Early Author"}}], "publication_date": "2026-01-01", "abstract_inverted_index": {"QICLean": [0]}},
                    {"title": "Loose BM25 hit without exact token", "ids": {"doi": "https://doi.org/10.5281/zenodo.22222222"}, "authorships": [{"author": {"display_name": "Unrelated Author"}}], "publication_date": "2026-12-01", "abstract_inverted_index": {"quantum": [0], "channels": [1]}},
                    {"title": "Sharp Spectral Bounds via QICLean", "ids": {"doi": "https://doi.org/10.48550/arxiv.2612.88888"}, "authorships": [{"author": {"display_name": "Alice Smith"}}], "publication_date": "2026-12-15"},
                ]}
            if bucket == "zenodo-search":
                return {"hits": {"hits": [
                    {"id": 23579771, "metadata": {"title": "Entanglement cost of antisymmetric state", "description": "Uses QICLean library", "creators": [{"name": "Matthew Liston"}], "publication_date": "2026-10-22"}},
                    {"id": 23579772, "metadata": {"title": "Entanglement cost of antisymmetric state", "description": "Uses QICLean library (v2)", "creators": [{"name": "Matthew Liston"}], "publication_date": "2026-10-23"}},
                ]}}
            return {}

        def fake_cached_text(url: str, _bucket: str, **_kw: object) -> str:
            if "lake-manifest.json" in url:
                return json.dumps({"packages": [{"type": "git", "url": "https://github.com/LionSR/QICLean", "name": "QICLean", "inherited": False}]})
            if url.endswith("/NOTICE"):
                return "Ported from https://github.com/LionSR/QICLean under Apache-2.0."
            return ""

        def fake_cached_bytes(url: str, bucket: str, **_kw: object) -> bytes | None:
            if bucket == "zenodo-search":
                return json.dumps({"hits": {"hits": [
                    {"id": 23579771, "metadata": {"title": "Entanglement cost of antisymmetric state", "description": "Uses QICLean library", "creators": [{"name": "Matthew Liston"}], "publication_date": "2026-10-22"}},
                    {"id": 23579772, "metadata": {"title": "Entanglement cost of antisymmetric state", "description": "Uses QICLean library (v2)", "creators": [{"name": "Matthew Liston"}], "publication_date": "2026-10-23"}},
                ]}}).encode()
            return None

        with mock.patch.object(repo_discover, "gh_code_search", side_effect=fake_gh_search), \
             mock.patch.object(CC, "cached_json", side_effect=fake_cached_json), \
             mock.patch.object(CC, "cached_bytes", side_effect=fake_cached_bytes), \
             mock.patch.object(CC, "cached_text", side_effect=fake_cached_text):
            gh_edges = repo_discover.discover_github_dependents("github/LionSR__QICLean", "LionSR/QICLean", res, repo_map, include_code_refs=False)
            oa_edges = repo_discover.discover_openalex_and_zenodo(
                "github/LionSR__QICLean", "LionSR/QICLean", res,
                companion={"paper_arxiv": "2607.07857"},
                repo_created="2026-08-01",
            )

        by_key = {e["citing_key"]: e for e in gh_edges}
        self.assertEqual(set(by_key), {"github/Kuprel__physics-lean", "github/LionSR__NPTEnt", "github/AxiomMath__AreaLaw2D"})
        self.assertFalse(by_key["github/Kuprel__physics-lean"]["same_group"])
        self.assertEqual(by_key["github/Kuprel__physics-lean"]["relation"], "uses")

        # Generic repo names ("analysis") must require the full "owner/repo" slug in title/abstract.
        with mock.patch.object(CC, "cached_json", side_effect=lambda url, *a, **k: {
            "results": [
                {"title": "Modern functional analysis notes", "ids": {"doi": "https://doi.org/10.48550/arxiv.2612.77777"}, "authorships": [{"author": {"display_name": "Jane Doe"}}], "publication_date": "2026-12-10", "abstract_inverted_index": {"analysis": [0]}},
                {"title": "Formalizing teorth/analysis in Lean", "ids": {"doi": "https://doi.org/10.48550/arxiv.2612.77778"}, "authorships": [{"author": {"display_name": "John Doe"}}], "publication_date": "2026-12-11", "abstract_inverted_index": {"teorth/analysis": [0]}},
            ]
        }):
            gen_edges = repo_discover.discover_openalex_and_zenodo(
                "github/teorth__analysis", "teorth/analysis", res,
                repo_created="2026-01-01", use_openalex=True, use_zenodo=False,
            )
        self.assertEqual([e["citing_key"] for e in gen_edges], ["arxiv/2612.77778"])
        self.assertTrue(by_key["github/LionSR__NPTEnt"]["same_group"])
        self.assertEqual(by_key["github/AxiomMath__AreaLaw2D"]["relation"], "adapts")

        oa_by_key = {e["citing_key"]: e for e in oa_edges}
        # Self-archive, crank hit, pre-repo-creation hit, and loose BM25 hit must all be filtered out.
        self.assertEqual(set(oa_by_key), {"arxiv/2609.31903", "arxiv/2612.88888", "zenodo/23579771"})
        self.assertEqual(oa_by_key["arxiv/2609.31903"]["extractor"], "openalex_cites")
        self.assertEqual(oa_by_key["arxiv/2609.31903"]["cited_id"], "github/LionSR__QICLean")
        self.assertFalse(oa_by_key["arxiv/2612.88888"]["same_group"])
        self.assertFalse(oa_by_key["zenodo/23579771"]["same_group"])

        # When the companion arXiv paper IS indexed separately, OpenAlex citations of the paper route
        # onto the paper record rather than duplicating onto every repo whose CITATION.cff points to it.
        res_with_paper = resolver_mod.Resolver([
            ("github/LionSR__QICLean", "github", "https://github.com/LionSR/QICLean",
             "QICLean: Quantum Information and Channels in Lean 4", "Sirui Lu; Erickson Tjoa", "", "2026-08-01", "", "https://github.com/LionSR/QICLean"),
            ("arxiv/2607.07857", "arxiv", "https://arxiv.org/abs/2607.07857",
             "Multi-agent Autoformalization of Tensor Network Theory", "Sirui Lu; Erickson Tjoa", "", "2026-07-05", "", ""),
        ])
        with mock.patch.object(CC, "cached_json", side_effect=fake_cached_json), \
             mock.patch.object(CC, "cached_bytes", side_effect=fake_cached_bytes):
            routed_edges = repo_discover.discover_openalex_and_zenodo(
                "github/LionSR__QICLean", "LionSR/QICLean", res_with_paper,
                companion={"paper_arxiv": "2607.07857"},
                repo_created="2026-08-01",
            )
        routed_by_key = {e["citing_key"]: e for e in routed_edges}
        self.assertEqual(routed_by_key["arxiv/2609.31903"]["cited_id"], "arxiv/2607.07857")
        self.assertEqual(routed_by_key["arxiv/2609.31903"]["context"], "Cites arXiv:2607.07857 (OpenAlex)")
        self.assertEqual(routed_by_key["arxiv/2612.88888"]["cited_id"], "github/LionSR__QICLean")
        self.assertEqual(routed_by_key["zenodo/23579771"]["cited_id"], "github/LionSR__QICLean")

    def test_reservoir_harvester_filters_infra_devtools_and_case_duplicates(self) -> None:
        import io
        import tarfile

        buf = io.BytesIO()
        pkgs = {
            "reservoir-index-master/leanprover-community/mathlib/metadata.json": {
                "name": "mathlib", "stars": 4888, "description": "Mathlib", "keywords": ["math"],
                "sources": [{"host": "github", "fullName": "leanprover-community/mathlib4", "repoUrl": "https://github.com/leanprover-community/mathlib4"}],
            },
            "reservoir-index-master/imperialcollegelondon/flt/metadata.json": {
                "name": "FLT", "stars": 1074, "description": "Fermat's Last Theorem in Lean 4", "keywords": ["math"],
                "license": "Apache-2.0", "createdAt": "2024-03-01T00:00:00Z", "updatedAt": "2026-12-20T00:00:00Z",
                "sources": [{"host": "github", "fullName": "ImperialCollegeLondon/FLT", "repoUrl": "https://github.com/ImperialCollegeLondon/FLT"}],
            },
            "reservoir-index-master/leanprover-community/physlib/metadata.json": {
                "name": "Physlib", "stars": 989, "description": "Physics in Lean", "keywords": ["physics"],
                "sources": [{"host": "github", "fullName": "leanprover-community/Physlib", "repoUrl": "https://github.com/leanprover-community/Physlib"}],
            },
            "reservoir-index-master/someone/webtool/metadata.json": {
                "name": "webtool", "stars": 50, "description": "HTTP server", "keywords": ["web", "http"],
                "sources": [{"host": "github", "fullName": "someone/webtool", "repoUrl": "https://github.com/someone/webtool"}],
            },
            "reservoir-index-master/acmepjz/iwasawalib/metadata.json": {
                "name": "Iwasawalib", "stars": 13, "description": "Iwasawa theory in Lean 4", "keywords": ["math"],
                "sources": [{"host": "github", "fullName": "acmepjz/lean-iwasawa", "repoUrl": "https://github.com/acmepjz/lean-iwasawa"}],
            },
        }
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for name, obj in pkgs.items():
                data = json.dumps(obj).encode()
                ti = tarfile.TarInfo(name=name)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

        gh = S.GitHub()
        gh.stored = {"github/leanprover-community__physlib"}  # lowercase stored copy must dedup Physlib
        with mock.patch.object(S, "get", return_value=buf.getvalue()):
            got = list(gh.harvest("reservoir:min_stars=3", 50))
        self.assertEqual([e["key"] for e in got], ["ImperialCollegeLondon__FLT", "acmepjz__lean-iwasawa"])
        self.assertEqual(got[0]["title"], "FLT")
        self.assertTrue(got[0]["formalized"])
        self.assertEqual(got[1]["title"], "Iwasawalib")

    def test_extract_repo_references_skips_huge_bib_dumps_gates_mirror_forks_and_reads_benchmarks(self) -> None:
        huge_bib = "\n".join(
            f"@article{{k{i}, title={{Paper {i}}}, eprint={{2401.{i:05d}}}, archivePrefix={{arXiv}}}}"
            for i in range(505)
        )
        small_bib = "@article{shi, title={Non-Gaussian states}, eprint={1804.07241}, archivePrefix={arXiv}}"

        def fake_json(url: str, bucket: str, **_kw: object) -> object:
            if bucket == "github-meta":
                return {
                    "default_branch": "main",
                    "fork": True,
                    "created_at": "2026-12-20T10:00:00Z",
                    "pushed_at": "2026-12-19T10:00:00Z",
                    "parent": {"full_name": "LionSR/gaussianx", "pushed_at": "2026-12-19T10:00:00Z"},
                }
            if bucket == "github-dir" and url.endswith("/contents"):
                return [
                    {"type": "file", "path": "pyproject.toml"},
                    {"type": "dir", "path": "blueprint", "sha": "bp-sha"},
                    {"type": "dir", "path": "benchmarks", "sha": "bench-sha"},
                ]
            if bucket == "github-dir" and url.endswith("/contents/blueprint"):
                return [
                    {"type": "file", "path": "blueprint/library.bib"},
                    {"type": "file", "path": "blueprint/refs.bib"},
                ]
            if bucket == "github-subtree" and "bench-sha" in url:
                return {"tree": [{"type": "blob", "path": "electron_phonon/shi_2018_ngs/README.md"}]}
            return []

        def fake_text(url: str, _bucket: str, **_kw: object) -> str:
            if url.endswith("pyproject.toml"):
                return '[project]\nname = "mirror"\ndependencies = ["numpy", "fermix>=0.1"]\n'
            if url.endswith("library.bib"):
                return huge_bib
            if url.endswith("refs.bib"):
                return small_bib
            if url.endswith("shi_2018_ngs/README.md"):
                return "Reproduces arXiv:1804.07241 and https://arxiv.org/abs/2301.00001."
            return ""

        rec = {"id": "github/bob__mirror", "source": "github", "url": "https://github.com/bob/mirror", "record": {"repo": "https://github.com/bob/mirror"}}
        with mock.patch.object(CC, "cached_json", side_effect=fake_json), \
             mock.patch.object(CC, "cached_text", side_effect=fake_text):
            refs = repo_extract.extract_repo_references(rec)

        # All references inherit eligible=False because bob/mirror is an unmodified mirror fork.
        self.assertTrue(refs and all(r.get("eligible") is False for r in refs))
        # Huge 505-entry library.bib is skipped; small refs.bib, fermix dep, fork parent, and nested benchmark README are kept.
        targets = {(r["target_id"], r["relation"], r["extractor"]) for r in refs}
        self.assertIn(("github/LionSR__gaussianx", "adapts", "github_fork"), targets)
        self.assertIn(("arxiv/1804.07241", "cites", "bibtex"), targets)
        self.assertIn(("arxiv/1804.07241", "reproduces", "benchmark_readme"), targets)
        self.assertIn(("arxiv/2301.00001", "reproduces", "benchmark_readme"), targets)
        self.assertNotIn(("arxiv/2401.00000", "cites", "bibtex"), targets)
        pkgs = {r["parsed"].get("package_name") for r in refs if r["extractor"] == "manifest_dep"}
        self.assertEqual(pkgs, {"fermix"})

    def test_lean_subproject_preserves_root_metadata_fallback(self) -> None:
        def fake_json(url: str, bucket: str, **_kw: object) -> object:
            if bucket == "github-meta":
                return {"default_branch": "main", "fork": False}
            if bucket == "github-dir" and url.endswith("/contents/lattices"):
                return [{"type": "file", "path": "lattices/formalization.yaml"}]
            if bucket == "github-dir" and url.endswith("/contents"):
                return [
                    {"type": "file", "path": "CITATION.cff"},
                    {"type": "file", "path": "lakefile.toml"},
                ]
            return []

        def fake_text(url: str, _bucket: str, **_kw: object) -> str:
            if url.endswith("lattices/formalization.yaml"):
                return 'sources:\n  - title: "Lattice Paper"\n    id: "arXiv:2501.12345"\n'
            if url.endswith("/CITATION.cff"):
                return 'cff-version: 1.2.0\ntitle: Mono\nreferences:\n  - type: article\n    title: Prior Work\n    year: 2024\n    doi: 10.1000/rootref\n'
            if url.endswith("/lakefile.toml"):
                return '[[require]]\nname = "TNLean"\ngit = "https://github.com/LionSR/TNLean"\n'
            return ""

        rec = {
            "id": "lean/org__mono__lattices",
            "source": "lean",
            "url": "https://github.com/org/mono/tree/main/lattices",
            "record": {"repo": "https://github.com/org/mono"},
        }
        with mock.patch.object(CC, "cached_json", side_effect=fake_json), \
             mock.patch.object(CC, "cached_text", side_effect=fake_text):
            refs = repo_extract.extract_repo_references(rec)

        targets = {(r["target_id"], r["relation"]) for r in refs}
        self.assertIn(("arxiv/2501.12345", "formalizes"), targets)
        self.assertIn(("github/LionSR__TNLean", "uses"), targets)
        self.assertIn(("doi/10.1000__rootref", "cites"), targets)

    def test_sync_reproductions_preserves_mirror_fork_ineligibility(self) -> None:
        import argparse
        import delphi.missions as M
        import delphi.citations.software as SW

        rid = "github/bob__mirror"
        target = "arxiv/1706.03762"
        mirror = {
            "default_branch": "main",
            "fork": True,
            "created_at": "2026-12-20T10:00:00Z",
            "pushed_at": "2026-12-19T10:00:00Z",
            "parent": {"full_name": "LionSR/gaussianx", "pushed_at": "2026-12-19T10:00:00Z"},
        }

        class _Result:
            def fetchall(self) -> list[tuple[object, ...]]:
                return [(rid, "github", "https://github.com/bob/mirror", {"repo": "https://github.com/bob/mirror"})]

        class _Conn:
            def execute(self, *_args: object) -> _Result:
                return _Result()

        class _Resolver:
            by_id = {rid: {"source": "github"}, target: {"source": "arxiv"}}

            def resolve_one(self, _ref: object) -> tuple[str, str, float]:
                return target, "", 1.0

            def same_group(self, _a: str, _b: str) -> bool:
                return False

        refs = [{"relation": "reproduces", "extractor": "benchmark_yaml", "evidence_url": "https://example.org/evidence", "parsed": {}}]
        captured: list[dict[str, object]] = []

        def fake_json(url: str, _bucket: str, **_kw: object) -> object:
            return [] if url.endswith("/contents") else mirror

        with mock.patch.object(SW.store, "conn", return_value=_Conn()), \
             mock.patch.object(CC, "cached_json", side_effect=fake_json), \
             mock.patch.object(resolver_mod, "load_resolver", return_value=_Resolver()), \
             mock.patch.object(M, "discover_repo_reproductions", return_value=([], refs, {})), \
             mock.patch.object(M, "discover_repo_mission", return_value=("", {})), \
             mock.patch.object(SW.citation_db, "upsert_citations", side_effect=lambda rows, **_kw: (captured.extend(rows), len(rows))[1]):
            rc = SW.cmd_sync_reproductions(argparse.Namespace(sources="github", ids=rid, limit=1, index_targets=False, dry_run=False))

        self.assertEqual(rc, 0)
        self.assertEqual(len(captured), 1)
        self.assertFalse(captured[0]["eligible"])

    def test_star_sync_notes_a_mission_that_a_listed_repository_added(self) -> None:
        listed = [("github/a__new", "github", "https://github.com/a/new", "", 1, 1), ("github/a__known", "github", "https://github.com/a/known", "", 1, 1)]
        conn = mock.MagicMock()
        conn.execute.side_effect = lambda sql, *_a: mock.Mock(fetchall=lambda: [("github/a__new",)] if "reproduction_manifest" in sql else listed)
        asked: list[str] = []

        def graphql(query: str, _token: str) -> dict:
            asked.append(query)
            return {"data": {"r0": {"stargazerCount": 1, "m0": {"__typename": "Blob"}, "m1": None}, "r1": {"stargazerCount": 1}}}

        with mock.patch.object(maintenance.CC, "github_token", return_value="t"), \
             mock.patch.object(maintenance.store, "conn", return_value=conn), \
             mock.patch.object(maintenance.store, "has_column", return_value=True), \
             mock.patch.object(maintenance, "_gh_graphql", side_effect=graphql), \
             mock.patch.object(maintenance.store, "patch_record_json") as patch:
            self.assertEqual(maintenance.cmd_sync_stars(mock.Mock(dry_run=False)), 0)
        self.assertEqual(asked[0].count("HEAD:mission.yaml"), 1)  # not asked again for the one that is known
        self.assertEqual([c.args[1:] for c in patch.call_args_list], [("github/a__new", {"reproduction_manifest": "mission.yaml"})])


class TestZenodoCiters(unittest.TestCase):
    def test_class_is_formalization_and_gap_papers_in_harvest_subjects(self) -> None:
        yes = {"domain": "quant-ph", "published": "2026-11-08", "title": "Bridging Gaps with Tensor Networks: the Haldane Gap"}
        self.assertTrue(zenodo_citers.in_zenodo_citer_class(yes))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "domain": "math.AP", "title": "Navier-Stokes and the mass gap"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({"domain": "math-ph", "published": "2026-05-01", "title": "Formalization of QFT"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "title": "SU(2) Yang--Mills lattice gauge theory"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "title": "Autonomous formalisation of finite-dimensional quantum mechanics"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "title": "Spectral-Gap Bounds for Purity Loss"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "title": "Formally Verifying Quantum Phase Estimation Circuits"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "title": "Formal Verification of Quantum Ancilla Safety"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "title": "A formally verified proof of critical connectivity"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "domain": "math.HO", "title": "An environment for proof assistants"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "domain": "cs.CC", "title": "Formalization of circuit lower bounds in Lean"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "domain": "cs.CR", "title": "Formally verified lattice cryptography"}))
        self.assertTrue(zenodo_citers.in_zenodo_citer_class({**yes, "domain": "cs.DC", "title": "Formal verification of Byzantine consensus"}))
        self.assertFalse(zenodo_citers.in_zenodo_citer_class({**yes, "domain": "cs.AI", "title": "Choir autoformalization"}))
        self.assertFalse(zenodo_citers.in_zenodo_citer_class({**yes, "title": "A note on operator algebras"}))
        self.assertFalse(zenodo_citers.in_zenodo_citer_class({**yes, "published": "2024-01-01"}))
        self.assertFalse(zenodo_citers.in_zenodo_citer_class({"domain": "quant-ph", "published": "2026-05-01", "title": "A formalism for open systems"}))
        self.assertFalse(zenodo_citers.in_zenodo_citer_class({**yes, "title": "Lowest eigenvalues and formally self-adjoint operators"}))

    def test_openalex_ids_skip_uncited_arxiv_works(self) -> None:
        def fake(url: str) -> dict[str, object]:
            self.assertIn("10.48550/arxiv.2611.11049", url)
            return {"results": [
                {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.48550/arxiv.2611.11049", "cited_by_count": 6},
                {"id": "https://openalex.org/W2", "doi": "https://doi.org/10.48550/arxiv.2601.00001", "cited_by_count": 0},
            ]}

        got = zenodo_citers.openalex_ids_for_arxiv(["2611.11049", "2601.00001"], fake)
        self.assertEqual(got, {"2611.11049": "W1"})

    def test_zenodo_cite_pages_continue_while_the_count_is_short(self) -> None:
        def fake(url: str) -> dict[str, object]:
            if "cursor=*" in url:
                return {"meta": {"count": 2, "next_cursor": "MORE"}, "results": [{"id": "https://openalex.org/W1"}]}
            self.assertIn("cursor=MORE", url)
            return {"meta": {"count": 2}, "results": [{"id": "https://openalex.org/W2"}]}

        works = zenodo_citers.collect_zenodo_citing_works(["W9"], fake, page_size=100)
        self.assertEqual([CC.oa_short(w["id"]) for w in works], ["W1", "W2"])

    def test_zenodo_citer_rows_keep_zenodo_edges_and_same_group(self) -> None:
        targets = {
            "W1": {"id": "arxiv/2611.11049", "authors": "Sirui Lu"},
            "W2": {"id": "arxiv/2612.00046", "authors": "Dybalski, Wojciech; Tanimoto, Yoh"},
        }
        works = [
            {
                "id": "https://openalex.org/Z1",
                "title": "A Lean 4 Formalization of the Haldane Gap",
                "publication_date": "2026-11-28",
                "ids": {"doi": "https://doi.org/10.5281/zenodo.24618541"},
                "authorships": [{"author": {"display_name": "Dale Richards-Smith"}}],
                "referenced_works": ["https://openalex.org/W1"],
            },
            {
                "id": "https://openalex.org/Z2",
                "title": "Notes on the mass gap",
                "publication_date": "2026-12-01",
                "ids": {"doi": "https://doi.org/10.5281/zenodo.25301908"},
                "authorships": [{"author": {"display_name": "Ken Umeno"}}, {"author": {"display_name": "Wojciech Dybalski"}}],
                "referenced_works": ["https://openalex.org/W1", "https://openalex.org/W2"],
            },
            {
                "id": "https://openalex.org/A1",
                "title": "An arXiv follow-up",
                "ids": {"doi": "https://doi.org/10.48550/arxiv.2611.39275"},
                "authorships": [{"author": {"display_name": "Dale Richards-Smith"}}],
                "referenced_works": ["https://openalex.org/W1"],
            },
            {
                "id": "https://openalex.org/S1",
                "title": "Theory of Everything proof of the mass gap",
                "ids": {"doi": "https://doi.org/10.5281/zenodo.20122809"},
                "authorships": [{"author": {"display_name": "Someone"}}],
                "referenced_works": ["https://openalex.org/W2"],
            },
        ]
        rows = {(r["citing_key"], r["cited_id"]): r for r in zenodo_citers.zenodo_citer_rows(works, targets, indexed={"zenodo/25301908"})}
        self.assertEqual(set(rows), {
            ("zenodo/24618541", "arxiv/2611.11049"),
            ("zenodo/25301908", "arxiv/2611.11049"),
            ("zenodo/25301908", "arxiv/2612.00046"),
        })
        haldane = rows[("zenodo/24618541", "arxiv/2611.11049")]
        self.assertFalse(haldane["same_group"])
        self.assertIsNone(haldane["citing_id"])
        self.assertEqual(haldane["extractor"], "openalex_cites")
        self.assertEqual(haldane["confidence"], 0.98)
        self.assertEqual(haldane["context"], "Cites arXiv:2611.11049 (OpenAlex)")
        self.assertEqual(haldane["citing_url"], "https://zenodo.org/records/24618541")
        gap = rows[("zenodo/25301908", "arxiv/2612.00046")]
        self.assertTrue(gap["same_group"])
        self.assertEqual(gap["citing_id"], "zenodo/25301908")

    def test_collect_zenodo_entries_skips_known_and_missing(self) -> None:
        def fetch(key: str) -> dict[str, object]:
            if key == "9":
                raise S.NotFound(key)
            # Zenodo's API can answer the cited id with a later version. The stored entry keeps the cited id.
            return {"key": "999", "source": "zenodo", "url": "https://zenodo.org/records/999", "title": "T", "authors": ["A"], "doi": "10.5281/zenodo.999"}

        new, missing = zenodo_citers.collect_zenodo_entries(
            ["zenodo/1", "zenodo/9", "zenodo/2"], known={"zenodo/1"}, fetch=fetch, today="2026-12-20",
        )
        self.assertEqual([i for i, _ in new], ["zenodo/2"])
        self.assertEqual(new[0][1]["key"], "2")
        self.assertEqual(new[0][1]["added_by"], "harvest:zenodo-citers")
        self.assertEqual(new[0][1]["url"], "https://zenodo.org/records/2")
        self.assertEqual(new[0][1]["doi"], "10.5281/zenodo.2")
        self.assertEqual(missing, ["zenodo/9"])

    def test_fetch_zenodo_record_retries_source_errors_and_not_a_missing_deposit(self) -> None:
        calls = {"n": 0}

        def flaky(key: str) -> dict[str, str]:
            calls["n"] += 1
            if calls["n"] < 3:
                raise S.SourceError("HTTP 429")
            return {"key": key, "title": "ok"}

        with mock.patch.object(S.BY_NAME["zenodo"], "fetch", side_effect=flaky):
            got = zenodo_citers.fetch_zenodo_record("24618541", attempts=4, sleep=lambda _s: None)
        self.assertEqual(got["title"], "ok")
        self.assertEqual(calls["n"], 3)

        calls["n"] = 0

        def missing(key: str) -> dict[str, str]:
            calls["n"] += 1
            raise S.NotFound(key)

        with mock.patch.object(S.BY_NAME["zenodo"], "fetch", side_effect=missing):
            with self.assertRaises(S.NotFound):
                zenodo_citers.fetch_zenodo_record("25143240", attempts=4, sleep=lambda _s: None)
        self.assertEqual(calls["n"], 1)

    def test_consolidate_repos_merges_1to1_palomar_and_crosslinks_multitheorem(self) -> None:

        raw_items = [
            # 1-to-1 pair: should consolidate into github/teorth__pfr with verified, formalizes, better title/authors, and same_as.
            {
                "id": "github/teorth__pfr", "source": "github", "category": "library",
                "url": "https://github.com/teorth/pfr", "repo": "https://github.com/teorth/pfr",
                "title": "Pfr", "authors": ["teorth"], "stars": 247, "formalized": True,
            },
            {
                "id": "palomar/PALOMAR-2026-09-06-000006", "source": "palomar", "category": "research",
                "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-09-06-000006",
                "repo": "https://github.com/teorth/pfr",
                "title": "Marton's conjecture (the polynomial Freiman-Ruzsa conjecture)",
                "authors": ["Terence Tao", "Timothy Gowers"], "verified": True, "formalized": True,
                "formalizes": [{"identifier": "arXiv:2311.05762"}], "published": "2026-09-06",
            },
            # Multi-theorem repo: must keep host repo + both distinct Palomar entries, cross-linked via formalized_by.
            {
                "id": "github/sthubbar__goldbach-lean", "source": "github", "category": "library",
                "url": "https://github.com/sthubbar/goldbach-lean", "repo": "https://github.com/sthubbar/goldbach-lean",
                "title": "Goldbach Lean", "authors": ["sthubbar"], "stars": 3, "formalized": True,
            },
            {
                "id": "palomar/PALOMAR-2026-12-18-000038", "source": "palomar", "category": "research",
                "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-18-000038",
                "repo": "https://github.com/sthubbar/goldbach-lean",
                "title": "Akeno's mean square bound for prime exponential sums", "verified": True,
            },
            {
                "id": "palomar/PALOMAR-2026-12-16-000010", "source": "palomar", "category": "research",
                "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-16-000010",
                "repo": "https://github.com/sthubbar/goldbach-lean",
                "title": "Pomerance's explicit Polya-Vinogradov inequality", "verified": True,
            },
            # Exact descriptive-title Palomar duplicate revision: keep newest with same_as.
            {
                "id": "palomar/PALOMAR-2026-12-15-000070", "source": "palomar", "category": "research",
                "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-15-000070",
                "repo": "https://github.com/igor-kortchemski/percolation-looptrees",
                "title": "Percolation on random triangulations and stable looptrees",
                "summary": "A Lean 4 formalization of percolation on random triangulations.",
                "published": "2026-12-15", "verified": True,
            },
            {
                "id": "palomar/PALOMAR-2026-12-13-000004", "source": "palomar", "category": "research",
                "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-13-000004",
                "repo": "https://github.com/igor-kortchemski/percolation-looptrees",
                "title": "Percolation on random triangulations and stable looptrees",
                "summary": "A Lean 4 formalization of percolation on random triangulations.",
                "published": "2026-12-13", "verified": True,
            },
            # Monorepo host + subpath lean/* entry: keep both and cross-link via formalized_by.
            {
                "id": "github/anthropics__formal-math", "source": "github", "category": "library",
                "url": "https://github.com/anthropics/formal-math", "repo": "https://github.com/anthropics/formal-math",
                "title": "Formal Math", "stars": 2561,
            },
            {
                "id": "lean/anthropics__formal-math__lattices", "source": "lean", "category": "library",
                "url": "https://github.com/anthropics/formal-math/tree/main/lattices",
                "repo": "https://github.com/anthropics/formal-math",
                "title": "Four papers on lattices",
            },
        ]
        out = consolidate.consolidate_repos(raw_items)
        by_id = {it["id"]: it for it in out}
        self.assertNotIn("palomar/PALOMAR-2026-09-06-000006", by_id)
        pfr = by_id["github/teorth__pfr"]
        self.assertEqual(pfr["stars"], 247)
        self.assertTrue(pfr["verified"])
        self.assertEqual(pfr["title"], "Marton's conjecture (the polynomial Freiman-Ruzsa conjecture)")
        self.assertEqual(pfr["authors"], ["Terence Tao", "Timothy Gowers"])
        self.assertEqual(pfr["same_as"], ["palomar/PALOMAR-2026-09-06-000006"])
        self.assertEqual(pfr["formalizes"][0]["identifier"], "arXiv:2311.05762")
        # Multi-theorem repo keeps all 3 records and links Palomar theorems on host repo.
        self.assertIn("palomar/PALOMAR-2026-12-18-000038", by_id)
        self.assertIn("palomar/PALOMAR-2026-12-16-000010", by_id)
        host = by_id["github/sthubbar__goldbach-lean"]
        self.assertEqual(len(host["formalized_by"]), 2)
        # Palomar exact revision duplicate keeps newest with same_as.
        self.assertIn("palomar/PALOMAR-2026-12-15-000070", by_id)
        self.assertNotIn("palomar/PALOMAR-2026-12-13-000004", by_id)
        self.assertEqual(by_id["palomar/PALOMAR-2026-12-15-000070"]["same_as"], ["palomar/PALOMAR-2026-12-13-000004"])
        # Monorepo subpath lean/* cross-linked onto host github/* without collapsing.
        self.assertIn("lean/anthropics__formal-math__lattices", by_id)
        self.assertEqual(by_id["github/anthropics__formal-math"]["formalized_by"][0]["id"], "lean/anthropics__formal-math__lattices")

    def test_consolidate_papers_merges_cross_source_duplicates_and_resolver_follows_aliases(self) -> None:

        raw_items = [
            {
                "id": "app/APP-261217-0000", "source": "app", "category": "research",
                "url": "https://agenticpapers.app/papers/APP-261217-0000/",
                "repo": "https://github.com/LionSR/CertifiedGaps",
                "title": "Bridging Gaps with Tensor Networks: From the Haldane Gap and Beyond",
                "authors": ["Sirui Lu", "J. Ignacio Cirac"], "published": "2026-12-17", "agent_ready": True,
            },
            {
                "id": "arxiv/2611.11049", "source": "arxiv", "category": "research",
                "url": "https://arxiv.org/abs/2611.11049", "pdf": "https://arxiv.org/pdf/2611.11049",
                "title": "Bridging Gaps with Tensor Networks: From the Haldane Gap and Beyond",
                "authors": ["Lu, Sirui", "Cirac, J. Ignacio"], "subject": "quant-ph", "published": "2026-11-08",
            },
            # 3-way arxiv + hexagon + palomar merge -> canonical arxiv keeps origin=ai-generated, verified, same_as
            {
                "id": "arxiv/2612.06532", "source": "arxiv", "category": "research",
                "url": "https://arxiv.org/abs/2612.06532",
                "title": "The base-b irrationality exponent of pi is one",
                "authors": ["Alice Example"], "subject": "math.NT", "published": "2026-12-06",
            },
            {
                "id": "hexagon/2612.00356", "source": "hexagon", "category": "research",
                "url": "https://hexagonmath.org/abs/2612.00356",
                "title": "The base-b irrationality exponent of pi is one",
                "authors": ["Alice Example"], "origin": "ai-generated", "published": "2026-12-03",
            },
            {
                "id": "palomar/PALOMAR-2026-12-10-000001", "source": "palomar", "category": "research",
                "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-10-000001",
                "title": "The base-b irrationality exponent of pi is one",
                "authors": ["Alice Example"], "formalized": True, "verified": True, "published": "2026-12-10",
            },
            # Unrelated authors sharing the same title must NOT be merged.
            {
                "id": "hexagon/2612.99999", "source": "hexagon", "category": "research",
                "url": "https://hexagonmath.org/abs/2612.99999",
                "title": "The base-b irrationality exponent of pi is one",
                "authors": ["Bob CompletelyDifferent"], "published": "2026-12-12",
            },
        ]
        out = consolidate.consolidate_papers(raw_items)
        by_id = {it["id"]: it for it in out}
        self.assertIn("app/APP-261217-0000", by_id)
        self.assertNotIn("arxiv/2611.11049", by_id)
        app_rec = by_id["app/APP-261217-0000"]
        self.assertEqual(app_rec["same_as"], ["arxiv/2611.11049"])
        self.assertEqual(app_rec["subject"], "quant-ph")
        self.assertEqual(app_rec["pdf"], "https://arxiv.org/pdf/2611.11049")

        self.assertIn("arxiv/2612.06532", by_id)
        self.assertNotIn("hexagon/2612.00356", by_id)
        self.assertNotIn("palomar/PALOMAR-2026-12-10-000001", by_id)
        arx = by_id["arxiv/2612.06532"]
        self.assertEqual(arx["origin"], "ai-generated")
        self.assertTrue(arx["verified"])
        self.assertEqual(arx["same_as"], ["hexagon/2612.00356", "palomar/PALOMAR-2026-12-10-000001"])
        # Unrelated author stays separate.
        self.assertIn("hexagon/2612.99999", by_id)

        # Resolver maps merged arXiv ID straight to canonical APP record.
        res = resolver_mod.Resolver(
            [("app/APP-261217-0000", "app", app_rec["url"], app_rec["title"], "Sirui Lu", "", "2026-12-17", "", app_rec["repo"])],
            aliases={"arxiv/2611.11049": "app/APP-261217-0000"},
        )
        hit, method, conf = res.resolve_one({"citing_id": "hexagon/2611.01036", "target_id": "arxiv/2611.11049", "raw_text": "arXiv:2611.11049"})
        self.assertEqual((hit, method, conf), ("app/APP-261217-0000", "id", 1.0))

    def test_is_notice_path_strict_filter(self) -> None:
        for ok in ("NOTICE", "NOTICE.md", "NOTICE.txt", "THIRD_PARTY.md", "THIRD_PARTY_NOTICES.txt", "projects/lean/pdeatlas-b/NOTICE", "ATTRIBUTION.md"):
            self.assertTrue(repo_extract.is_notice_path(ok), ok)
        for bad in (
            "Underrated repos noticed by Superstars.md",
            "Blog_data/zulip/math_distillation_challenge/Third_party_packages_for_Stage_2.json",
            "docs/2611/1120/sources/c-ns-lean-notice.headers",
            "README.md",
        ):
            self.assertFalse(repo_extract.is_notice_path(bad), bad)

    def test_patch_entry_handles_legacy_extra_keys(self) -> None:
        from unittest import mock

        class FakeConn:
            def __init__(self) -> None:
                self.calls: list[tuple[str, list[object]]] = []

            def execute(self, sql: str, params: list[object]) -> None:
                self.calls.append((sql, params))

        fake_conn = FakeConn()
        legacy_entry = {
            "key": "PALOMAR-2026-12-20-000070",
            "source": "palomar",
            "url": "https://palomar-registry.org/entry.html?id=PALOMAR-2026-12-20-000070",
            "title": "Legacy entry",
            "legacy_extra_field": True,
        }
        valid_entry = {
            "key": "2612.07844",
            "source": "aixiv-online",
            "url": "https://aixiv.online/abs/2612.07844",
            "title": "Clean entry",
        }
        with mock.patch.object(store, "get") as m_get, mock.patch.object(store, "save") as m_save:
            m_get.return_value = (store.Ref("palomar/PALOMAR-2026-12-20-000070", 1), legacy_entry)
            maintenance._patch_entry(fake_conn, "palomar/PALOMAR-2026-12-20-000070", {"merged_into": "hexagon/2612.01174"})
            m_save.assert_not_called()
            self.assertEqual(len(fake_conn.calls), 1)
            self.assertIn("UPDATE open_index.entries", fake_conn.calls[0][0])

            m_get.return_value = (store.Ref("aixiv-online/2612.07844", 1), valid_entry)
            maintenance._patch_entry(fake_conn, "aixiv-online/2612.07844", {"merged_into": "hexagon/2612.01174"})
            m_save.assert_called_once()
            self.assertEqual(m_save.call_args.args[1]["merged_into"], "hexagon/2612.01174")
        # AI model/disclosure fields are first-class Record & Entry schema fields and must not be stripped during consolidation.
        self.assertTrue({"ai_model_ids", "ai_providers", "ai_acknowledgement", "ai_disclosure"}.isdisjoint(maintenance._DERIVED_RECORD_FIELDS))

    def test_upsert_record_accepts_connection_without_executemany(self) -> None:
        from unittest import mock

        class FakeCursor:
            def __init__(self) -> None:
                self.many: list[tuple[str, list[list[object]]]] = []

            def __enter__(self) -> "FakeCursor":
                return self

            def __exit__(self, *_a: object) -> None:
                return None

            def executemany(self, sql: str, rows: list[list[object]]) -> None:
                self.many.append((sql, rows))

        class FakeConnection:
            def __init__(self) -> None:
                self.cur = FakeCursor()

            def cursor(self) -> FakeCursor:
                return self.cur

        conn = FakeConnection()
        with mock.patch.object(store, "has_column", return_value=True):
            store.upsert_record(
                conn,
                {"id": "hexagon/2612.00487", "source": "hexagon", "url": "https://hexagonmath.org/abs/2612.00487", "title": "Test"},
                update=True,
            )
        self.assertEqual(len(conn.cur.many), 1)
        self.assertEqual(len(conn.cur.many[0][1]), 1)


if __name__ == "__main__":
    unittest.main()
