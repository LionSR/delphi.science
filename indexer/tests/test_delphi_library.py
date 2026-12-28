"""Unit tests for the `delphi` Python library layout and DB-free `delphi.core` imports."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock
import delphi
import delphi.core as core
import delphi.core.constants as core_constants
import delphi.core.http as core_http
from delphi.sources.arxiv_html import fetch_arxiv_html

INDEXER = Path(__file__).resolve().parents[1]


class TestDelphiLibrary(unittest.TestCase):
    def test_pyproject_declares_delphi_package_with_zero_core_deps(self) -> None:
        pyproject = tomllib.loads((INDEXER / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(pyproject["project"]["name"], "delphi-index")
        self.assertEqual(pyproject["project"]["dependencies"], [])
        self.assertIn("db", pyproject["project"]["optional-dependencies"])
        self.assertIn("delphi*", pyproject["tool"]["setuptools"]["packages"]["find"]["include"])

    def test_paths_match_indexer_and_repo_root(self) -> None:
        self.assertEqual(core.DATA, INDEXER / "delphi" / "data")
        self.assertEqual(core.ROOT, INDEXER.parent)

    def test_delphi_core_imports_without_psycopg_store_or_sources(self) -> None:
        # Verify `delphi.core` is genuinely standalone (pure stdlib, no DB/site runtime required).
        probe = (
            "import sys\n"
            "for blocked in ('psycopg', 'yaml', 'pypdf'):\n"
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

    def test_active_github_token_is_sent_and_cached_json_decodes_cached_bytes(self) -> None:
        orig_tok = core.active_github_token()
        try:
            core.set_github_token("ghp_test")
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core_http.urllib.request, "urlopen") as m_open:
                class _Resp:
                    def __enter__(self) -> "_Resp":
                        return self

                    def __exit__(self, *_a: object) -> None:
                        return None

                    def read(self) -> bytes:
                        return json.dumps({"ok": True}).encode()

                m_open.return_value = _Resp()
                data = core.cached_json("https://api.github.com/repos/LionSR/TNLean", "test", cache_root=Path(tmp))
                self.assertEqual(data, {"ok": True})
                req = m_open.call_args.args[0]
                self.assertEqual(req.get_header("Authorization"), "Bearer ghp_test")
        finally:
            core.set_github_token(orig_tok)

        with mock.patch.object(core_http, "cached_bytes", return_value=b'{"patched": 1}') as m_cb:
            self.assertEqual(core.cached_json("https://example.org/data.json", "test"), {"patched": 1})
            m_cb.assert_called_once()

    def test_offline_reads_the_cache_and_never_the_network(self) -> None:
        url = "https://arxiv.org/html/2611.11049"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core_http.urllib.request, "urlopen") as m_open:
            root = Path(tmp)
            path = core.cache_path(url, "html", root)
            self.assertIsNone(core.cached_bytes(url, "html", cache_root=root, offline=True))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(core.NOT_FOUND)
            self.assertIsNone(core.cached_bytes(url, "html", cache_root=root, offline=True))
            path.write_bytes(b'<article class="ltx_document">')
            self.assertEqual(fetch_arxiv_html("2611.11049", cache_root=root, offline=True), '<article class="ltx_document">')
            self.assertEqual(core.cached_text(url, "html", cache_root=root, offline=True, refresh=True), '<article class="ltx_document">')
            path.write_bytes(b"<html>No HTML for this paper</html>")
            self.assertIsNone(fetch_arxiv_html("2611.11049", cache_root=root, offline=True))
            m_open.assert_not_called()

    def test_arxiv_key_reads_a_record_id_and_a_version(self) -> None:
        for given in ("2611.11049", " arxiv/2611.11049v2/ ", "2611.11049V3"):
            self.assertEqual(core.arxiv_key(given), "2611.11049")
        self.assertEqual(core.arxiv_key("hep-th/9711200v3"), "hep-th/9711200")

    def test_default_response_registry_has_strategies(self) -> None:
        import delphi.responses as DR

        self.assertGreater(len(DR.default_registry().strategies), 5)

    def test_manifest_and_cache_paths(self) -> None:
        import delphi.formal.curated as curated
        import delphi.sources.base as SB

        self.assertEqual(curated.CURATED_MANIFEST, core.DATA / "curated_formalizations.json")
        self.assertEqual(SB.ROOT, INDEXER.parent)
        self.assertEqual(SB.CACHE, INDEXER.parent / ".cache")

    def test_delphi_sources_imports_standalone_without_db(self) -> None:
        probe = (
            "import sys\n"
            "for blocked in ('psycopg', 'yaml', 'pypdf'):\n"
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

    def test_citation_entry_modules_import_in_any_order_without_cycles(self) -> None:
        for mod_name in ("arxiv_citations", "citations", "repo_citations"):
            res = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    f"import sys; sys.path.insert(0, {str(INDEXER)!r}); import {mod_name}; from delphi.citations.resolver import Resolver",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"failed importing {mod_name} first: {res.stderr}")

    def test_delphi_package_has_no_top_level_script_imports(self) -> None:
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


    def test_entry_schema_allows_partial_review_metadata(self) -> None:
        from delphi.core import schema

        base = {
            "key": "early-progress-drug-development",
            "source": "anthropic-science",
            "url": "https://www.anthropic.com/research/early-progress-drug-development",
            "title": "Early progress in drug development",
        }
        for review in (
            {"tags": ["drug-discovery"]},
            {"subject": "q-bio.BM"},
            {"tags": ["drug-discovery"], "subject": "q-bio.BM"},
            {"category": "research", "subject": "q-bio.BM"},
        ):
            self.assertEqual(
                schema.problems({**base, "review": review}, {"$ref": "#/components/schemas/Entry"}, "entry"),
                [],
            )
        self.assertTrue(
            schema.problems(
                {**base, "review": {"category": "invalid"}},
                {"$ref": "#/components/schemas/Entry"},
                "entry",
            )
        )
        self.assertTrue(
            schema.problems(
                {**base, "review": {"unknown_field": "x"}},
                {"$ref": "#/components/schemas/Entry"},
                "entry",
            )
        )


if __name__ == "__main__":
    unittest.main()
