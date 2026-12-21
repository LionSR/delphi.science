"""Offline unit tests for indexer/arxiv_citations.py and indexer/delphi/arxiv/* (no network or database)."""

import datetime as dt
import gzip
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import arxiv_citations as A  # noqa: E402
from delphi.arxiv import discover, resolve, source_parse  # noqa: E402
import citations as C  # noqa: E402


def _rec_row(rid, source, url, title, authors="", family="", published=None, doi="", repo="", abstract=""):
    return (rid, source, url, title, authors, family, published, doi, repo, abstract)


def _sample_resolver():
    return C.Resolver([
        _rec_row(
            "openai-math/The-abc-conjecture", "openai-math",
            "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-December-11-2026",
            "The abc conjecture", "OpenAI", "383", dt.date(2026, 12, 11),
        ),
        _rec_row(
            "openai-math/Euclidean-geometry-in-the-asymptotic-spectrum-of-tensors", "openai-math",
            "https://github.com/openai/math/tree/main/preprints/Euclidean-geometry-in-the-asymptotic-spectrum-of-tensors-November-24-2026",
            "Euclidean geometry in the asymptotic spectrum of tensors", "OpenAI", "370", dt.date(2026, 11, 24),
        ),
        _rec_row(
            "hexagon/2612.01650", "hexagon",
            "https://hexagonmath.org/abs/2612.01650v1",
            "Exponential lower bounds on approximate stabilizer rank from planar tensor stability",
            "F. Labib", "", dt.date(2026, 12, 13),
        ),
        _rec_row(
            "hexagon/2611.01218", "hexagon",
            "https://hexagonmath.org/abs/2611.01218v1",
            "On a complete written proof of the Generalized Riemann Hypothesis for Dirichlet L-Functions",
            "Baiying Liu", "", dt.date(2026, 11, 28),
        ),
        _rec_row(
            "web/alpoge-riemann-hypothesis", "web",
            "https://alpo.ge/remark.pdf",
            "Proof of the Riemann Hypothesis and Dirichlet GRH (Lean formalization)",
            "Levent Alpöge", "", dt.date(2026, 11, 20),
        ),
        _rec_row(
            "arxiv/1706.03762", "arxiv",
            "https://arxiv.org/abs/1706.03762",
            "Attention Is All You Need", "Ashish Vaswani", "", dt.date(2017, 6, 12),
        ),
    ])


class ParsingAndResolution(unittest.TestCase):
    def setUp(self):
        self.resolver = _sample_resolver()
        self.folders = A.build_openai_folder_map(self.resolver)

    def test_html_bibitems_resolve_raw_github_mirrors_hexagon_and_web(self):
        page = """
        <html><body>
          <section class="ltx_bibliography"><ul>
            <li class="ltx_bibitem">[1] OpenAI (2026) The abc conjecture.
              <a href="https://raw.githubusercontent.com/openai/math/main/preprints/The-abc-conjecture-December-11-2026/paper.pdf">PDF</a></li>
            <li class="ltx_bibitem">[2] OpenAI with community (2026) Euclidean geometry in the asymptotic spectrum of tensors.
              <a href="https://mathcommunity.github.io/oai-math-revised/papers/Euclidean-geometry-in-the-asymptotic-spectrum-of-tensors-November-24-2026/paper.pdf">Mirror</a></li>
            <li class="ltx_bibitem">[3] F. Labib (2026) Stabilizer rank.
              <a href="https://hexagonmath.org/2612.01650v1">Hexagon 2612.01650v1</a></li>
            <li class="ltx_bibitem">[4] L. Alpöge (2026) RH.
              <a href="https://alpo.ge/remark.pdf">Announcement</a></li>
            <li class="ltx_bibitem">[5] A. Vaswani (2017) Attention Is All You Need.
              <a href="https://arxiv.org/abs/1706.03762">arXiv:1706.03762</a></li>
          </ul></section>
        </body></html>
        """
        bibs, urls = A.parse_arxiv_html(page)
        rows = A.resolve_arxiv_ai_citations(
            "2612.21913",
            {"title": "ATG Exposition", "authors": "Pengbin Feng", "published": "2026-12-14"},
            bibs, urls, self.resolver, self.folders, extractor="arxiv_html",
        )
        cited = {r["cited_id"]: r for r in rows}
        self.assertEqual(set(cited), {
            "openai-math/The-abc-conjecture",
            "openai-math/Euclidean-geometry-in-the-asymptotic-spectrum-of-tensors",
            "hexagon/2612.01650",
            "web/alpoge-riemann-hypothesis",
        })
        self.assertNotIn("arxiv/1706.03762", cited)  # non-AI arXiv references are excluded
        self.assertTrue(all(r["citing_source"] == "arxiv" and not r["same_group"] for r in rows))

    def test_self_citation_marks_same_group_and_temporal_guard_rejects_old_papers(self):
        bibs = [{"raw_text": "[1] B. Liu (2026) Generalized Riemann Hypothesis. Hexagon 2611.01218v1.", "urls": ["https://hexagonmath.org/2611.01218v1"]}]
        rows = A.resolve_arxiv_ai_citations(
            "2612.21460",
            {"title": "Alternative ERH", "authors": "Baiying Liu", "published": "2026-12-14"},
            bibs, ["https://hexagonmath.org/2611.01218v1"], self.resolver, self.folders, extractor="arxiv_html",
        )
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["same_group"])

        # A 2025 paper citing a classical "abc conjecture" title must NOT match OpenAI's Dec 2026 preprint.
        old_bibs = [{"raw_text": "[1] OpenAI, The abc conjecture, 2026.", "urls": []}]
        old_rows = A.resolve_arxiv_ai_citations(
            "2501.00001",
            {"title": "Old Paper", "authors": "Someone", "published": "2025-01-10"},
            old_bibs, [], self.resolver, self.folders, extractor="arxiv_html",
        )
        self.assertEqual(old_rows, [])

    def test_source_tarball_fallback_parses_bib_and_bbl(self):
        buf = io.BytesIO()
        bib = (
            '@misc{oai_abc,\n'
            '  author = {OpenAI},\n'
            '  title = {The abc conjecture},\n'
            '  year = {2026},\n'
            '  url = {https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-December-11-2026}\n'
            '}\n'
        ).encode()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            ti = tarfile.TarInfo("refs.bib")
            ti.size = len(bib)
            tf.addfile(ti, io.BytesIO(bib))
        bibs, urls = A.parse_arxiv_source_archive(buf.getvalue())
        rows = A.resolve_arxiv_ai_citations(
            "2612.99999",
            {"title": "Tarball paper", "authors": "Jane Doe", "published": "2026-12-16"},
            bibs, urls, self.resolver, self.folders, extractor="arxiv_src",
        )
        self.assertEqual([r["cited_id"] for r in rows], ["openai-math/The-abc-conjecture"])
        self.assertEqual(A.parse_arxiv_source_archive(b"%PDF-1.7 binary"), ([], []))

    def test_openalex_arxiv_id_extracts_from_doi_or_location(self):
        self.assertEqual(A.openalex_arxiv_id({"doi": "https://doi.org/10.48550/arxiv.2612.21913"}), "2612.21913")
        self.assertEqual(A.openalex_arxiv_id({"locations": [{"landing_page_url": "https://arxiv.org/abs/2611.38525v2"}]}), "2611.38525")
        self.assertIsNone(A.openalex_arxiv_id({"doi": "https://doi.org/10.1038/s41586-026-00001"}))

    def test_malformed_ipv6_url_does_not_crash_resolution(self):
        bibs = [{"raw_text": "[1] OpenAI (2026) The abc conjecture.", "urls": ["https://example.com/[broken", "https://[bad"]}]
        rows = A.resolve_arxiv_ai_citations(
            "2612.88888",
            {"title": "Broken URL paper", "authors": "Someone", "published": "2026-12-16"},
            bibs, ["https://[bad", "https://hexagonmath.org/2612.01650v1"],
            self.resolver, self.folders, extractor="arxiv_html",
        )
        self.assertEqual([r["cited_id"] for r in rows], ["hexagon/2612.01650"])

    def test_gzipped_plain_tex_fallback_and_extract_one_arxiv_caching(self):
        tex = (
            b"\\begin{thebibliography}{9}\n"
            b"\\bibitem{labib} F. Labib (2026) Stabilizer rank, https://hexagonmath.org/abs/2612.01650v1.\n"
            b"\\end{thebibliography}\n"
        )
        gz_tex = gzip.compress(tex)
        bibs, urls = A.parse_arxiv_source_archive(gz_tex)
        self.assertEqual(len(bibs), 1)
        self.assertIn("https://hexagonmath.org/abs/2612.01650v1", [C.clean_url(u) for u in urls])

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            fetch_calls = []

            def _fake_fetch(url, bucket, **kw):
                fetch_calls.append((bucket, url))
                return gz_tex if bucket == "src" else None

            with mock.patch.object(A, "CACHE", cache_dir), \
                 mock.patch.object(A, "_arxiv_fetch", side_effect=_fake_fetch):
                aid, mode, rows = A.extract_one_arxiv(
                    "2612.77777",
                    {"title": "Gzip TeX paper", "authors": "Jane Doe", "published": "2026-12-16"},
                    self.resolver, self.folders,
                )
                self.assertEqual((aid, mode), ("2612.77777", "arxiv_src"))
                self.assertEqual([r["cited_id"] for r in rows], ["hexagon/2612.01650"])
                self.assertEqual(len(fetch_calls), 2)  # html miss + src hit

                # Second call serves from parsed cache with zero network fetches.
                aid2, mode2, rows2 = A.extract_one_arxiv(
                    "2612.77777",
                    {"title": "Gzip TeX paper", "authors": "Jane Doe", "published": "2026-12-16"},
                    self.resolver, self.folders,
                )
                self.assertEqual((aid2, mode2), ("2612.77777", "arxiv_src"))
                self.assertEqual([r["cited_id"] for r in rows2], ["hexagon/2612.01650"])
                self.assertEqual(len(fetch_calls), 2)

    def test_discover_openalex_and_inspire_merge_and_dedup(self):
        oa_pages = [
            {
                "results": [
                    {
                        "doi": "https://doi.org/10.48550/arxiv.2612.21913",
                        "title": "",
                        "publication_date": "2026-12-14",
                        "authorships": [{"author": {"display_name": "Pengbin Feng"}}],
                    },
                    {
                        "doi": "https://doi.org/10.48550/arxiv.2612.21913",
                        "title": "ATG Exposition",
                        "publication_date": "2026-12-14",
                        "authorships": [],
                    },
                ],
                "meta": {"next_cursor": None},
            },
        ]
        with mock.patch.object(A, "_api_json", side_effect=oa_pages):
            oa = A.discover_openalex_candidates(since="2026-12-01", queries=('"openai/math"',))
        self.assertIn("2612.21913", oa)
        self.assertEqual(oa["2612.21913"]["title"], "ATG Exposition")
        self.assertEqual(oa["2612.21913"]["authors"], "Pengbin Feng")
        self.assertEqual(oa["2612.21913"]["via"], ["openalex_ft"])

        inspire_resp = {
            "hits": {
                "hits": [{
                    "metadata": {
                        "arxiv_eprints": [{"value": "2612.21460v2"}],
                        "titles": [{"title": "Alternative ERH"}],
                        "authors": [{"full_name": "Baiying Liu"}],
                        "preprint_date": "2026-12-14",
                    }
                }]
            }
        }
        with mock.patch.object(A, "_api_json", return_value=inspire_resp):
            ins = A.discover_inspire_candidates(since="2026-12-01", queries=('"hexagonmath.org"',))
        self.assertIn("2612.21460", ins)
        self.assertEqual(ins["2612.21460"]["via"], ["inspire_ft"])

        deduped = discover._dedup_citation_rows([
            {"citing_key": "arxiv/1", "cited_id": "hexagon/1", "relation": "cites", "confidence": 0.8},
            {"citing_key": "arxiv/1", "cited_id": "hexagon/1", "relation": "cites", "confidence": 1.0},
        ])
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["confidence"], 1.0)

    def test_date_compatible_and_facade_reexports(self):
        # Within 14-day tolerance -> compatible; older than 14 days -> rejected.
        self.assertTrue(A._date_compatible("2026-12-01", dt.date(2026, 12, 11)))
        self.assertFalse(A._date_compatible("2026-11-20", dt.date(2026, 12, 11)))
        self.assertTrue(A._date_compatible("", dt.date(2026, 12, 11)))

        # Verify modular facade identity and CLI parser.
        self.assertIs(A.discover_openalex_candidates, discover.discover_openalex_candidates)
        self.assertIs(A.discover_inspire_candidates, discover.discover_inspire_candidates)
        self.assertIs(A.discover_local_arxiv_candidates, discover.discover_local_arxiv_candidates)
        self.assertIs(A.cmd_discover, discover.cmd_discover)
        self.assertIs(A._detect_direct_url, source_parse._detect_direct_url)
        self.assertIs(A.parse_arxiv_html, source_parse.parse_arxiv_html)
        self.assertIs(A.parse_arxiv_source_archive, source_parse.parse_arxiv_source_archive)
        self.assertIs(A.extract_one_arxiv, source_parse.extract_one_arxiv)
        self.assertIs(A.resolve_arxiv_ai_citations, resolve.resolve_arxiv_ai_citations)
        self.assertIs(A.cmd_stats, resolve.cmd_stats)

        parsed = A.parser().parse_args(["discover", "--arxiv", "2612.21913", "--dry-run"])
        self.assertEqual((parsed.cmd, parsed.arxiv, parsed.dry_run), ("discover", "2612.21913", True))
        self.assertEqual(A.parser().parse_args(["stats"]).cmd, "stats")

        # Verify openalex_authors routes CC through the facade so monkeypatches take effect.
        fake_cc = mock.Mock()
        fake_cc.openalex_authors.return_value = "Alice Smith"
        with mock.patch.object(A, "CC", fake_cc):
            self.assertEqual(A.openalex_authors({"authorships": []}), "Alice Smith")
        fake_cc.openalex_authors.assert_called_once_with({"authorships": []}, max_authors=12)


if __name__ == "__main__":
    unittest.main()
