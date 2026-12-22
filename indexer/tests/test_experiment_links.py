"""Unit tests for indexer/experiment_links.py and indexer/curated_experiments.json."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import delphi.experiments as EL  # noqa: E402


SAMPLE_HTML = """
<!doctype html>
<html><body>
<article class="ltx_document">
  <h1 class="ltx_title">Measuring the Loschmidt amplitude on a trapped-ion quantum processor</h1>
  <div class="ltx_abstract"><p>We measure the Loschmidt amplitude for the 16-site Fermi-Hubbard model (32 orbitals) on the Quantinuum H2-1 trapped-ion device.</p></div>
  <section class="ltx_section">
    <p class="ltx_p">Recently, many methods were discussed for thermal state preparation
      <cite class="ltx_cite">[<a href="#bib.bib1">1</a>, <a href="#bib.bib2">2</a>, <a href="#bib.bib3">3</a>]</cite>.
      In this work, we experimentally assess the feasibility on current quantum hardware of the quantum subroutine
      of the time-series algorithm of Ref. <cite class="ltx_cite">[<a href="#bib.bib19">19</a>]</cite> for the Fermi-Hubbard model.
    </p>
    <p class="ltx_p">We also compare against our own earlier preprint
      <cite class="ltx_cite">[<a href="#bib.bib99">99</a>]</cite> by following the scheme proposed in
      <cite class="ltx_cite">[<a href="#bib.bib99">99</a>]</cite>.
    </p>
  </section>
  <section class="ltx_bibliography">
    <ul>
      <li id="bib.bib1" class="ltx_bibitem">Author A, arXiv:1901.00001.</li>
      <li id="bib.bib2" class="ltx_bibitem">Author B, arXiv:1902.00002.</li>
      <li id="bib.bib3" class="ltx_bibitem">Author C, arXiv:1903.00003.</li>
      <li id="bib.bib19" class="ltx_bibitem">S. Lu, M. C. Banuls, and J. I. Cirac, Algorithms for quantum simulation at finite energies, PRX Quantum 2, 020321 (2021), <a href="https://arxiv.org/abs/2006.03032">arXiv:2006.03032</a>, <a href="https://doi.org/10.1103/PRXQuantum.2.020321">doi</a>.</li>
      <li id="bib.bib99" class="ltx_bibitem">Self reference, arXiv:2309.10552v1.</li>
    </ul>
  </section>
</article>
</body></html>
"""

THEORY_ONLY_HTML = """
<!doctype html>
<html><body>
<article class="ltx_document">
  <p class="ltx_p">We propose a theoretical scheme following the algorithm proposed in
    <cite class="ltx_cite">[<a href="#bib.bib1">1</a>]</cite> for future trapped-ion processors.
  </p>
  <section class="ltx_bibliography">
    <ul>
      <li id="bib.bib1" class="ltx_bibitem">Theory paper, arXiv:2006.03032.</li>
    </ul>
  </section>
</article>
</body></html>
"""


class ExperimentLinksTests(unittest.TestCase):
    def test_curated_manifest_expands_cleanly(self) -> None:
        rows = EL.load_curated_reports()
        self.assertGreaterEqual(len(rows), 120)
        targets = {r["target_id"] for r in rows}
        self.assertIn("arxiv/2006.03032", targets)
        self.assertIn("doi/10.1103__physrevlett.74.4091", targets)
        self.assertIn("doi/10.1103__physrevlett.70.1895", targets)
        hemery = [r for r in rows if r["target_id"] == "arxiv/2006.03032" and r["source_record_id"] == "arxiv/2309.10552"]
        self.assertEqual(len(hemery), 1)
        m = hemery[0]["metrics"]
        self.assertEqual(m["kind"], "experimental")
        self.assertEqual(m["sync"], EL.CURATED_SYNC_TAG)
        self.assertEqual(m["platform"], "trapped-ion")
        self.assertEqual(m["device"], "Quantinuum H2-1")
        self.assertEqual(m["scale"], {"count": 32, "unit": "qubits"})
        self.assertEqual(m["scope"], "subroutine")
        self.assertTrue(hemery[0]["verified"])
        for row in rows:
            self.assertEqual(row["metrics"]["kind"], "experimental")
            self.assertIn(row["metrics"]["platform"], EL.EXPERIMENTAL_PLATFORMS)
            self.assertTrue(row["artifact_url"].startswith("https://"))
            self.assertTrue(row["coverage"])

    def test_manifest_rejects_invalid_platform_or_scope(self) -> None:
        with self.assertRaises(ValueError):
            EL.expand_curated_manifest({
                "experiments": {"arxiv/2309.10552": {"platform": "bogus-platform"}},
                "links": [],
            })
        with self.assertRaises(ValueError):
            EL.expand_curated_manifest({
                "experiments": {"arxiv/2309.10552": {"platform": "trapped-ion"}},
                "links": [{"experiment": "arxiv/2309.10552", "target_id": "arxiv/2006.03032", "scope": "invalid", "coverage": "x"}],
            })

    def test_detect_hardware_returns_typed_spec(self) -> None:
        hw = EL.detect_hardware("Implemented on Quantinuum H2-1 with 32 qubits in a trapped-ion device.")
        self.assertIsNotNone(hw)
        assert hw is not None
        self.assertEqual(hw.platform, "trapped-ion")
        self.assertEqual(hw.platform_label, "Trapped-ion")
        self.assertEqual(hw.device, "Quantinuum H2-1")
        self.assertEqual(hw.scale, EL.ScaleSpec(count=32, unit="qubits"))
        self.assertIn("Quantinuum H2-1", hw.summary)

        hw2 = EL.detect_hardware("Using 219-atom Rydberg atom arrays on a kagome lattice.")
        assert hw2 is not None
        self.assertEqual(hw2.platform, "neutral-atom")
        self.assertEqual(hw2.scale, EL.ScaleSpec(count=219, unit="atoms"))

        self.assertIsNone(EL.detect_hardware("Purely algebraic cohomology of Shimura varieties."))

    def test_parse_bibitems_returns_typed_entries(self) -> None:
        bibs = EL.parse_bibitems(SAMPLE_HTML)
        self.assertIn("bib.bib19", bibs)
        self.assertEqual(bibs["bib.bib19"].target_id, "arxiv/2006.03032")
        self.assertEqual(bibs["bib.bib19"].doi, "10.1103/prxquantum.2.020321")
        self.assertEqual(bibs["bib.bib99"].target_id, "arxiv/2309.10552")

    def test_extract_implementations_precision_and_guards(self) -> None:
        hits = EL.extract_implementations(SAMPLE_HTML, source_arxiv_id="2309.10552")
        self.assertEqual([h.target_id for h in hits], ["arxiv/2006.03032"])
        self.assertEqual(hits[0].hardware.platform, "trapped-ion")
        self.assertEqual(hits[0].hardware.device, "Quantinuum H2-1")
        self.assertIn("time-series algorithm", hits[0].quote)

        # Pure theory paper without experimental assertion must not match.
        self.assertEqual(EL.extract_implementations(THEORY_ONLY_HTML, source_arxiv_id="2601.00001"), [])

        # Review / comparison / proposal titles must not match even if body mentions hardware.
        self.assertEqual(
            EL.extract_implementations(
                SAMPLE_HTML,
                source_arxiv_id="2610.33156",
                title="Direct tests of conformal symmetry with Rydberg atoms: assessment and proposals",
            ),
            [],
        )
        self.assertEqual(
            EL.extract_implementations(
                SAMPLE_HTML,
                source_arxiv_id="2611.40958",
                title="Comparison of long-distance entanglement generation protocols with trapped ions",
            ),
            [],
        )
        self.assertEqual(
            EL.extract_implementations(
                SAMPLE_HTML,
                source_arxiv_id="2307.09651",
                title='A comment on "Factoring integers with sublinear resources on a superconducting quantum processor"',
            ),
            [],
        )

    def test_doi_manifest_defaults_artifact_url(self) -> None:
        rows = EL.expand_curated_manifest({
            "experiments": {"doi/10.1038__nature01494": {"platform": "trapped-ion", "hardware": "40Ca+ ion trap"}},
            "links": [{
                "experiment": "doi/10.1038__nature01494",
                "target_id": "doi/10.1103__physrevlett.74.4091",
                "coverage": "Realizes the Cirac–Zoller CNOT gate.",
            }],
        })
        self.assertEqual(rows[0]["artifact_url"], "https://doi.org/10.1038/nature01494")
        self.assertEqual(rows[0]["source_record_id"], "doi/10.1038__nature01494")

    def test_build_auto_report(self) -> None:
        hw = EL.HardwareSpec(
            platform="trapped-ion",
            platform_label="Trapped-ion",
            device="Quantinuum H2-1",
            scale=EL.ScaleSpec(count=32, unit="qubits"),
            summary="Quantinuum H2-1 · 32 qubits · trapped-ion",
        )
        hit = EL.ImplementationMatch(
            target_id="arxiv/2006.03032",
            target_doi="",
            target_title="",
            bib_raw="",
            hardware=hw,
            quote="We experimentally implement the Loschmidt subroutine of Ref. [Ref.].",
            section="Sec. II",
            score=10,
            mentions=5,
            strong_hits=1,
        )
        rep = EL.build_auto_report(
            source_id="arxiv/2309.10552",
            source_url="https://arxiv.org/abs/2309.10552",
            source_authors="Kévin Hémery; Khaldoon Ghanem",
            source_published="2023-09-19",
            target_id="arxiv/2006.03032",
            hit=hit,
        )
        self.assertEqual(rep["target_id"], "arxiv/2006.03032")
        self.assertEqual(rep["source_record_id"], "arxiv/2309.10552")
        self.assertEqual(rep["outcome"], "partial")
        self.assertFalse(rep["verified"])
        self.assertEqual(rep["metrics"]["kind"], "experimental")
        self.assertEqual(rep["metrics"]["device"], "Quantinuum H2-1")
        self.assertEqual(rep["metrics"]["scale"], {"count": 32, "unit": "qubits"})
        self.assertEqual(rep["metrics"]["sync"], EL.AUTO_SYNC_TAG)
        self.assertEqual(rep["metrics"]["status"], "linked")
        self.assertIn("Hémery et al.", rep["metrics"]["experiment_label"])


if __name__ == "__main__":
    unittest.main()
