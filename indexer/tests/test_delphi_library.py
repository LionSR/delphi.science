"""Unit tests for the `delphi` Python library layout, DB-free `delphi.core` imports, and `citation_common` facade."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

INDEXER = Path(__file__).resolve().parents[1]
if str(INDEXER) not in sys.path:
    sys.path.insert(0, str(INDEXER))

import citation_common as CC  # noqa: E402
import delphi  # noqa: E402
import delphi.core as core  # noqa: E402
import delphi.core.constants as core_constants  # noqa: E402
import delphi.core.http as core_http  # noqa: E402


class TestDelphiLibrary(unittest.TestCase):
    def test_pyproject_declares_delphi_package_with_zero_core_deps(self) -> None:
        pyproject = tomllib.loads((INDEXER / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(pyproject["project"]["name"], "delphi-index")
        self.assertEqual(pyproject["project"]["dependencies"], [])
        self.assertIn("db", pyproject["project"]["optional-dependencies"])
        self.assertIn("delphi*", pyproject["tool"]["setuptools"]["packages"]["find"]["include"])

    def test_paths_match_indexer_and_repo_root(self) -> None:
        self.assertEqual(core.HERE, INDEXER)
        self.assertEqual(core.ROOT, INDEXER.parent)
        self.assertEqual(CC.HERE, INDEXER)
        self.assertEqual(CC.ROOT, INDEXER.parent)

    def test_delphi_core_imports_without_psycopg_store_or_sources(self) -> None:
        # Verify `delphi.core` is genuinely standalone (pure stdlib, no DB/site runtime required).
        probe = (
            "import sys\n"
            "for blocked in ('psycopg', 'store', 'sources', 'yaml', 'pypdf'):\n"
            "    sys.modules[blocked] = None\n"
            "import delphi\n"
            "from delphi.core import canonical_target, division_of, is_code, normalize_doi, normalize_orcid, parse_bibtex, openalex_citing_key, schema, subject_of, taxonomy, UnionFind\n"
            "assert canonical_target(raw_text='See arXiv:2611.11049 and https://github.com/LionSR/TNLean')[0] == 'github/LionSR__TNLean'\n"
            "assert canonical_target(url='https://arxiv.org/abs/2611.11049v2')[0] == 'arxiv/2611.11049'\n"
            "assert division_of('quant-ph') == 'physics' and is_code('math.NT') and subject_of('number theory') == 'math.NT'\n"
            "assert schema.problems({'x': 1}, {'type': 'object', 'properties': {'x': {'type': 'integer'}}}, 't') == []\n"
            "assert normalize_doi('https://doi.org/10.48550/arXiv.2611.11049') == '10.48550/arxiv.2611.11049'\n"
            "assert normalize_orcid('0000-0002-1825-0097') == 'https://orcid.org/0000-0002-1825-0097'\n"
            "assert len(parse_bibtex('@article{k, title={Test}}')) == 1\n"
            "assert openalex_citing_key({'doi': 'https://doi.org/10.48550/arxiv.2611.11049'})[0] == 'arxiv/2611.11049'\n"
            "uf = UnionFind(['b', 'a']); uf.union('a', 'b'); assert uf.find('b') == 'a'\n"
            "print(delphi.__version__)\n"
        )
        res = subprocess.run(
            [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(INDEXER)!r})\n{probe}"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout.strip(), delphi.__version__)

    def test_empty_blocklist_venue_pattern_never_matches(self) -> None:
        pat = core_constants._compile_venue_pattern([])
        self.assertIsNone(pat.search("Normal research paper title"))
        self.assertIsNone(pat.search(""))

    def test_citation_common_facade_forwards_gh_token_and_cached_bytes(self) -> None:
        orig_tok = CC.GH_TOKEN
        try:
            CC.GH_TOKEN = "ghp_facade_test"
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core_http.urllib.request, "urlopen") as m_open:
                class _Resp:
                    def __enter__(self) -> "_Resp":
                        return self

                    def __exit__(self, *_a: object) -> None:
                        return None

                    def read(self) -> bytes:
                        return json.dumps({"ok": True}).encode()

                m_open.return_value = _Resp()
                data = CC.cached_json("https://api.github.com/repos/LionSR/TNLean", "test", cache_root=Path(tmp))
                self.assertEqual(data, {"ok": True})
                req = m_open.call_args.args[0]
                self.assertEqual(req.get_header("Authorization"), "Bearer ghp_facade_test")
        finally:
            CC.GH_TOKEN = orig_tok

        with mock.patch.object(CC, "cached_bytes", return_value=b'{"patched": 1}') as m_cb:
            self.assertEqual(CC.cached_json("https://example.org/data.json", "test"), {"patched": 1})
            m_cb.assert_called_once()

    def test_delphi_citations_subpackage_exports_core_pipeline_symbols(self) -> None:
        import citations as C
        import delphi.citations as DC
        import repo_citations as RC

        self.assertIs(DC.Resolver, C.Resolver)
        self.assertIs(DC.EXTRACTORS, C.EXTRACTORS)
        self.assertIs(DC.extract_repo_references, RC.extract_repo_references)
        self.assertIs(DC.discover_github_dependents, RC.discover_github_dependents)
        self.assertIs(DC.is_notice_path, RC.is_notice_path)

    def test_delphi_index_subpackage_exports_core_pipeline_symbols(self) -> None:
        import delphi.index as DI
        import index as I

        self.assertEqual(DI.HERE, INDEXER)
        self.assertEqual(DI.ROOT, INDEXER.parent)
        self.assertIs(DI.GenerationBudget, I.GenerationBudget)
        self.assertIs(DI.to_item, I.to_item)
        self.assertIs(DI.one_per_problem, I.one_per_problem)
        self.assertIs(DI.consolidate_repos, I.consolidate_repos)
        self.assertIs(DI.consolidate_papers, I.consolidate_papers)

    def test_delphi_domain_subpackages_export_expected_symbols(self) -> None:
        import ai_acknowledgements as AA
        import delphi.ai_ack as DA
        import delphi.prove2me as DP
        import delphi.responses as DR
        import delphi.sources.general as DSG
        import prove2me as P
        import sources as S

        self.assertIs(DA.extract_for_non_arxiv_record, AA.extract_for_non_arxiv_record)
        self.assertIs(DA.normalize_declared_models, AA.normalize_declared_models)
        self.assertIs(DP.parse_mission_detail, P.parse_mission_detail)
        self.assertIs(DSG.ArXiv, S.ArXiv)
        self.assertTrue(callable(DR.default_registry))
        reg = DR.default_registry()
        self.assertGreater(len(reg.strategies), 5)

    def test_store_schema_and_taxonomy_alias_canonical_delphi_modules(self) -> None:
        import citation_common
        import delphi.citations.software as delphi_software
        import delphi.common as delphi_common
        import delphi.core.schema as delphi_schema
        import delphi.core.taxonomy as delphi_taxonomy
        import delphi.db.store as delphi_store
        import delphi.formal.corpora as delphi_corpora
        import delphi.formal.curated as delphi_curated
        import delphi.manifests as delphi_manifests
        import delphi.missions as delphi_missions
        import delphi.sources as delphi_sources
        import formal_corpora
        import formal_curated
        import missions
        import repo_parsers
        import schema
        import software_citations
        import sources
        import store
        import taxonomy

        self.assertIs(schema, delphi_schema)
        self.assertIs(taxonomy, delphi_taxonomy)
        self.assertIs(store, delphi_store)
        self.assertIs(sources, delphi_sources)
        self.assertIs(citation_common, delphi_common)
        self.assertIs(repo_parsers, delphi_manifests)
        self.assertIs(missions, delphi_missions)
        self.assertIs(software_citations, delphi_software)
        self.assertIs(formal_curated, delphi_curated)
        self.assertIs(formal_corpora, delphi_corpora)
        self.assertEqual(delphi_curated.CURATED_MANIFEST, INDEXER / "curated_formalizations.json")
        self.assertEqual(delphi_sources.HERE, INDEXER)
        self.assertEqual(delphi_sources.ROOT, INDEXER.parent)
        self.assertEqual(delphi_sources.CACHE, INDEXER.parent / ".cache")

    def test_delphi_sources_imports_standalone_without_legacy_sources_or_db(self) -> None:
        probe = (
            "import sys\n"
            "for blocked in ('sources', 'store', 'psycopg', 'yaml', 'pypdf'):\n"
            "    sys.modules[blocked] = None\n"
            "import delphi.sources as S\n"
            "assert len(S.SOURCES) >= 20\n"
            "assert S.detect('https://arxiv.org/abs/2611.11049')[0].name == 'arxiv'\n"
            "assert S.detect('https://hexagonmath.org/abs/2612.01650')[0].name == 'hexagon'\n"
            "import delphi.manifests as DM, delphi.missions as DMI\n"
            "assert DM.parse_lakefile_toml('[[require]]\\nname = \"foo\"\\ngit = \"https://github.com/a/b\"\\n')[0]['name'] == 'foo'\n"
            "assert callable(DMI.parse_mission_manifest)\n"
            "import delphi.datasets.extract as DDE\n"
            "assert DDE.canonical_repository('https://doi.org/10.5281/zenodo.22691914') == ('https://zenodo.org/records/22691914', 'zenodo')\n"
        )
        res = subprocess.run(
            [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(INDEXER)!r})\n{probe}"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_delphi_hygiene_and_works_subpackages_export_expected_symbols(self) -> None:
        import delphi.hygiene as DH
        import delphi.works as DW
        import hygiene as H
        import works as W

        self.assertIs(DH.build_author_aliases, H.build_author_aliases)
        self.assertIs(DH.sync_citation_hygiene, H.sync_citation_hygiene)
        self.assertIs(DW.build_work_groups, W.build_work_groups)
        self.assertIs(DW.person_author_match, W.person_author_match)

    def test_delphi_arxiv_external_manifests_and_missions_subpackages(self) -> None:
        import arxiv_citations as AC
        import delphi.citations.arxiv.discover as DCAD
        import delphi.citations.external.openalex as DCEO
        import delphi.manifests as DM
        import delphi.missions as DMI
        import external_citations as EC
        import missions as M
        import repo_parsers as RP

        self.assertIs(DCAD.cmd_discover, AC.cmd_discover)
        self.assertIs(DCEO.cmd_sync_openalex, EC.cmd_sync_openalex)
        self.assertIs(DM.parse_citation_cff_metadata, RP.parse_citation_cff_metadata)
        self.assertIs(DM.parse_formalization_yaml_meta, RP.parse_formalization_yaml_meta)
        self.assertIs(DMI.discover_repo_mission, M.discover_repo_mission)
        self.assertIs(DMI.parse_mission_manifest, M.parse_mission_manifest)

        import crossref_authors as CA
        import data_links as DL
        import delphi.datasets as DD
        import delphi.formal as DF
        import delphi.hygiene as DH

        self.assertIs(DH.parse_crossref_work, CA.parse_crossref_work)
        self.assertIs(DH.sync_crossref, CA.sync_crossref)
        self.assertIs(DD.extract_repositories, DL.extract_repositories)
        self.assertIs(DD.canonical_repository, DL.canonical_repository)
        self.assertIs(DF.expand_curated_manifest, DF.curated.expand_curated_manifest)
        self.assertIs(DF.build_formal_paper_report, DF.corpora.build_formal_paper_report)

    def test_citation_entry_modules_import_in_any_order_without_cycles(self) -> None:
        for mod_name in ("external_citations", "arxiv_citations", "citations", "repo_citations"):
            res = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    f"import sys; sys.path.insert(0, {str(INDEXER)!r}); import {mod_name}; import delphi.citations as DC; assert DC.Resolver",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"failed importing {mod_name} first: {res.stderr}")

    def test_delphi_package_has_no_legacy_top_level_imports(self) -> None:
        top_mods = {p.stem for p in INDEXER.glob("*.py")}
        bad: list[str] = []
        for path in sorted((INDEXER / "delphi").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split(".")[0] in top_mods:
                            bad.append(f"{path.relative_to(INDEXER)}:{node.lineno} import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    if node.module.split(".")[0] in top_mods:
                        bad.append(f"{path.relative_to(INDEXER)}:{node.lineno} from {node.module}")
        self.assertEqual(bad, [])

    def test_delphi_package_imports_all_submodules_from_isolated_wheel_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg_root = Path(tmp) / "site-packages"
            shutil.copytree(INDEXER / "delphi", pkg_root / "delphi")
            probe = (
                f"import importlib, pkgutil, sys\n"
                f"sys.path.insert(0, {str(pkg_root)!r})\n"
                "import delphi\n"
                "loaded = []\n"
                "for modinfo in pkgutil.walk_packages(delphi.__path__, prefix='delphi.'):\n"
                "    importlib.import_module(modinfo.name)\n"
                "    loaded.append(modinfo.name)\n"
                "assert len(loaded) >= 80, len(loaded)\n"
                "print(len(loaded))\n"
            )
            res = subprocess.run([sys.executable, "-c", probe], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"isolated wheel import failed:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
