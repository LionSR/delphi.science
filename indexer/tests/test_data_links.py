#!/usr/bin/env python3
"""Offline tests for author-linked data and code repository extraction."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import delphi.datasets as D  # noqa: E402


class CanonicalRepositoryTest(unittest.TestCase):
    def test_zenodo_doi_and_record_urls_share_an_identity(self) -> None:
        for url in (
            "https://doi.org/10.5281/zenodo.22691914",
            "https://zenodo.org/record/22691914",
            "https://zenodo.org/records/22691914?download=1",
        ):
            with self.subTest(url=url):
                self.assertEqual(D.canonical_repository(url), ("https://zenodo.org/records/22691914", "zenodo"))
        self.assertEqual(D.candidate_record_id("https://zenodo.org/records/22691914"), "zenodo/22691914")

    def test_code_repository_is_reduced_to_its_root(self) -> None:
        self.assertEqual(
            D.canonical_repository("https://github.com/Research-Group/paper-code/tree/main/figures"),
            ("https://github.com/Research-Group/paper-code", "github"),
        )
        self.assertEqual(D.candidate_record_id("https://github.com/Research-Group/paper-code"), "github/Research-Group__paper-code")

    def test_huggingface_dataset_and_external_repositories(self) -> None:
        self.assertEqual(
            D.canonical_repository("https://huggingface.co/datasets/group/results/tree/main"),
            ("https://huggingface.co/datasets/group/results", "huggingface"),
        )
        self.assertEqual(
            D.canonical_repository("https://edmond.mpg.de/dataset.xhtml?persistentId=doi:10.123/example"),
            ("https://edmond.mpg.de/dataset.xhtml?persistentId=doi:10.123/example", "edmond"),
        )

    def test_arxiv_feedback_is_not_a_research_repository(self) -> None:
        self.assertIsNone(D.canonical_repository("https://github.com/arXiv/html_feedback/issues/1"))
        self.assertIsNone(D.canonical_repository("https://github.com/brucemiller/LaTeXML/issues/1"))


class RepositoryClassificationTest(unittest.TestCase):
    PAPER = {"subject": "quant-ph", "tags": ["quant-ph", "cond-mat.str-el"]}

    def test_software_inherits_paper_subject_and_library_category(self) -> None:
        entry = {"source": "zenodo", "domain": "software", "tags": []}
        enriched = D.enrich_repository_entry(entry, [self.PAPER], extracted_at="2026-12-21")
        self.assertEqual(D.repository_category(enriched), "library")
        self.assertEqual(enriched["review"]["category"], "library")
        self.assertEqual(enriched["review"]["subject"], "quant-ph")
        self.assertEqual(enriched["tags"], ["quant-ph", "cond-mat.str-el"])

    def test_dataset_has_its_own_category(self) -> None:
        entry = {"source": "zenodo", "domain": "dataset", "tags": []}
        enriched = D.enrich_repository_entry(entry, [self.PAPER], extracted_at="2026-12-21")
        self.assertEqual(D.repository_category(enriched), "dataset")
        self.assertEqual(enriched["review"]["category"], "dataset")
        self.assertEqual(enriched["review"]["subject"], "quant-ph")

    def test_existing_subject_and_tags_are_preserved(self) -> None:
        entry = {"source": "zenodo", "domain": "dataset", "tags": ["existing"],
                 "review": {"category": "research", "subject": "math.NT"}}
        enriched = D.enrich_repository_entry(entry, [self.PAPER], extracted_at="2026-12-21")
        self.assertEqual(enriched, entry)


class ExtractRepositoriesTest(unittest.TestCase):
    def test_availability_citation_resolves_zenodo_in_bibliography(self) -> None:
        page = """
        <article><section><h6>Acknowledgments</h6>
          <p>Supported by a grant. Data availability– Numerical codes are available on Zenodo
             <a href="#bib.bib73">[73]</a>.</p></section>
          <section><h2>References</h2><ol>
            <li id="bib.bib72"><p>An ordinary paper <a href="https://doi.org/10.1000/example">DOI</a>.</p></li>
            <li id="bib.bib73"><p>Anyon condensation code <a href="https://doi.org/10.5281/zenodo.22691914">Zenodo</a>.</p></li>
          </ol></section>
          <footer><a href="https://github.com/arXiv/html_feedback/issues">Feedback</a></footer>
        </article>"""
        repos = D.extract_repositories(page, extracted_at="2026-12-21")
        self.assertEqual(len(repos), 1)
        self.assertEqual(repos[0]["url"], "https://zenodo.org/records/22691914")
        self.assertEqual(repos[0]["kind"], "data-and-code")
        self.assertEqual(repos[0]["section"], "Acknowledgments")
        self.assertIn("Numerical codes", repos[0]["evidence"])
        self.assertEqual(repos[0]["extracted_at"], "2026-12-21")

    def test_dedicated_availability_section_accepts_direct_and_cited_links(self) -> None:
        page = """
        <h2>Data and code availability</h2>
        <p>Data are at <a href="https://edmond.mpg.de/dataset.xhtml?persistentId=doi:10.123/data">Edmond</a>;
           plotting scripts are at <a href="https://github.com/group/paper/tree/main/plots">GitHub</a>.</p>
        <h2>Acknowledgements</h2><p>We thank a colleague.</p>"""
        repos = D.extract_repositories(page)
        self.assertEqual([r["platform"] for r in repos], ["edmond", "github"])
        self.assertEqual([r["kind"] for r in repos], ["data-and-code", "data-and-code"])

    def test_reference_repository_outside_availability_is_ignored(self) -> None:
        page = """
        <p>We use the package from <a href="https://github.com/group/library">GitHub</a>.</p>
        <p>Data availability: All data supporting the findings are contained in this manuscript.</p>
        <p>Code is available upon reasonable request, with no public repository.</p>"""
        self.assertEqual(D.extract_repositories(page), [])

    def test_availability_with_repository_word_but_no_available_data_word(self) -> None:
        page = """<h2>Code availability</h2>
        <p>The simulation software is deposited at <a href="https://zenodo.org/records/12345">Zenodo</a>.</p>"""
        repos = D.extract_repositories(page)
        self.assertEqual(repos[0]["kind"], "code")
        self.assertEqual(repos[0]["url"], "https://zenodo.org/records/12345")

    def test_availability_footnote_resolves_repository(self) -> None:
        page = """
        <p>Data and code availability. Data analysis and simulation codes are available on Zenodo
           <a href="#footnote2">2</a>.</p>
        <div id="footnote2"><p>All data and simulation codes are available at
           <a href="https://doi.org/10.5281/zenodo.7034368">10.5281/zenodo.7034368</a>.</p></div>"""
        repos = D.extract_repositories(page)
        self.assertEqual([r["url"] for r in repos], ["https://zenodo.org/records/7034368"])

    def test_duplicate_links_are_merged(self) -> None:
        page = """<h2>Data availability</h2>
        <p>Data are available at <a href="https://doi.org/10.5281/zenodo.12345">Zenodo</a>
           and <a href="https://zenodo.org/records/12345">this record</a>.</p>"""
        self.assertEqual(len(D.extract_repositories(page)), 1)

    def test_merge_preserves_existing_metadata_and_updates_new_extraction(self) -> None:
        old = [{"url": "https://zenodo.org/records/1", "platform": "zenodo", "title": "Old", "custom": True}]
        new = [{"url": "https://zenodo.org/records/1", "platform": "zenodo", "kind": "data", "title": "New"}]
        self.assertEqual(D.merge_repository_links(old, new), [{
            "url": "https://zenodo.org/records/1", "platform": "zenodo", "title": "New", "custom": True, "kind": "data",
        }])


if __name__ == "__main__":
    unittest.main()
