"""Unit tests for deterministic 'Note added' extraction, resolution, stance, and safe attachment."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import delphi.core as CC
from delphi.citations.note_added import (
    OPENALEX_NOTE_ADDED_QUERIES,
    _cache_html_dirs,
    append_note_discussion,
    arxiv_html_hash,
    build_discussion_entry,
    discover_openalex_candidates,
    extract_note_added_from_abstract,
    extract_note_added_from_html,
    infer_note_stance,
    resolve_note_references,
    scan,
)
from delphi.core import schema


SAMPLE_SECTION_HTML = """
<!doctype html>
<html>
<body>
<nav class="ltx_TOC">
  <ol class="ltx_toclist">
    <li class="ltx_tocentry"><a href="#Sx1" class="ltx_ref">Note added</a></li>
  </ol>
</nav>
<article class="ltx_document">
  <section id="S1" class="ltx_section">
    <h2 class="ltx_title ltx_title_section">1 Introduction</h2>
    <div class="ltx_para"><p class="ltx_p">Ordinary introductory text.</p></div>
  </section>
  <section id="Sx1" class="ltx_section">
    <h2 class="ltx_title ltx_title_section">Note added in proof</h2>
    <div id="Sx1.p1" class="ltx_para">
      <p id="Sx1.p1.1" class="ltx_p">
        While preparing this manuscript, we became aware of independent work
        <cite class="ltx_cite">[<a href="#bib.bib12" class="ltx_ref">12</a>]</cite>,
        and a related note at <a href="https://hexagonmath.org/abs/2612.01650" class="ltx_ref">hexagonmath.org/abs/2612.01650</a>
        as well as arXiv:2610.99999v2. Their main bound agrees with ours, independently proved by a different method.
      </p>
    </div>
  </section>
  <section id="bib" class="ltx_bibliography">
    <h2 class="ltx_title ltx_title_bibliography">References</h2>
    <ul class="ltx_biblist">
      <li id="bib.bib12" class="ltx_bibitem">
        <span class="ltx_tag">[12]</span>
        <span class="ltx_bibblock">A. Alice and B. Bob, A note added on spectral bounds,
          <a href="https://arxiv.org/abs/2611.11111">arXiv:2611.11111</a> (2026).</span>
      </li>
      <li id="bib.bib99" class="ltx_bibitem">
        <span class="ltx_tag">[99]</span>
        <span class="ltx_bibblock">C. Carol, Note added in proof: historical survey, 2020.</span>
      </li>
    </ul>
  </section>
</article>
</body>
</html>
"""

SAMPLE_LEAD_IN_HTML = """
<article class="ltx_document">
  <div id="p27" class="ltx_para">
    <p id="p27.1" class="ltx_p">
      <span id="p27.1.1" class="ltx_text ltx_font_bold ltx_font_italic">Note added.</span>—
      After completion of this work, two preprints appeared:
      <a href="#bib.bib5" class="ltx_ref">Smith [2026]</a> and
      <a href="https://eprint.iacr.org/2026/123" class="ltx_ref">ePrint 2026/123</a>,
      plus https://github.com/openai/math/tree/main/preprints/The-abc-conjecture and
      https://github.com/anthropics/crypto-notes/blob/main/note1.pdf.
    </p>
  </div>
  <div id="p28" class="ltx_para">
    <p id="p28.1" class="ltx_p">
      <span class="ltx_text ltx_font_italic">Note added after submission.—</span>
      Our construction extends the earlier result in <a href="#bib.bib6" class="ltx_ref">[6]</a>
      by removing the symmetry assumption for <math class="ltx_Math"><semantics><mi>N</mi><annotation encoding="application/x-tex">N</annotation></semantics></math> qubits.
    </p>
  </div>
  <section id="bib" class="ltx_bibliography">
    <ul class="ltx_biblist">
      <li id="bib.bib5" class="ltx_bibitem">J. Smith, Related theorem, arXiv:2612.00005 (2026).</li>
      <li id="bib.bib6" class="ltx_bibitem">D. Doe, Prior bound, doi:10.1103/PhysRevLett.130.000001 (2026).</li>
    </ul>
  </section>
</article>
"""


class TestNoteAddedExtraction(unittest.TestCase):
    def test_html_section_skips_toc_and_bibliography(self) -> None:
        notes = extract_note_added_from_html(SAMPLE_SECTION_HTML)
        self.assertEqual(len(notes), 1)
        note = notes[0]
        self.assertEqual(note["kind"], "section")
        self.assertEqual(note["heading"], "Note added in proof")
        self.assertEqual(note["bib_ids"], ["bib.bib12"])
        self.assertEqual(len(note["bib_items"]), 1)
        self.assertIn("2611.11111", note["bib_items"][0]["raw_text"])
        self.assertIn("https://hexagonmath.org/abs/2612.01650", note["inline_urls"])
        self.assertIn("hexagon/2612.01650", note["inline_ids"])
        self.assertIn("arxiv/2610.99999", note["inline_ids"])
        self.assertNotIn("historical survey", note["text"])

    def test_html_bold_and_italic_lead_ins_and_lab_urls(self) -> None:
        notes = extract_note_added_from_html(SAMPLE_LEAD_IN_HTML)
        self.assertEqual(len(notes), 2)

        first, second = notes
        self.assertEqual(first["kind"], "lead_in")
        self.assertEqual(first["bib_ids"], ["bib.bib5"])
        self.assertIn("iacr/2026__123", first["inline_ids"])
        self.assertTrue(any("github.com/openai/math/" in u for u in first["inline_urls"]))
        self.assertTrue(any("github.com/anthropics/crypto-notes/" in u for u in first["inline_urls"]))

        self.assertEqual(second["kind"], "lead_in")
        self.assertEqual(second["heading"], "Note added after submission")
        self.assertEqual(second["bib_ids"], ["bib.bib6"])
        self.assertIn("10.1103/PhysRevLett.130.000001", second["bib_items"][0]["raw_text"])
        # MathML annotation should appear cleanly once, not doubled.
        self.assertIn("for N qubits", second["text"])
        self.assertNotIn("N N", second["text"])

    def test_html_ignores_only_toc_or_bibliography_mentions(self) -> None:
        html = """
        <nav class="ltx_TOC"><a>Note added in proof</a></nav>
        <section class="ltx_bibliography">
          <li id="bib.1" class="ltx_bibitem">X. Author, Note added in proof, 2025.</li>
        </section>
        """
        self.assertEqual(extract_note_added_from_html(html), [])

    def test_abstract_extraction_handles_bracket_and_nested_refs(self) -> None:
        abstract = (
            "We prove a new spectral gap lower bound for frustrated spin chains. "
            "[Note added: While preparing this preprint, see also [1] and arXiv:2611.22222v1 "
            "and https://hexagonmath.org/abs/2612.01650 for concurrent independent proofs.]"
        )
        notes = extract_note_added_from_abstract(abstract)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["kind"], "abstract")
        self.assertIn("see also [1]", notes[0]["text"])
        self.assertIn("arxiv/2611.22222", notes[0]["inline_ids"])
        self.assertIn("hexagon/2612.01650", notes[0]["inline_ids"])

    def test_abstract_extraction_inline_lead_in(self) -> None:
        abstract = (
            "Main theorem proved for all k >= 3. "
            "Note added in proof: A related bound was independently obtained in arXiv:2612.12345."
        )
        notes = extract_note_added_from_abstract(abstract)
        self.assertEqual(len(notes), 1)
        self.assertIn("arxiv/2612.12345", notes[0]["inline_ids"])

    def test_prefilter_supports_all_heading_variants_and_late_inline_refs(self) -> None:
        for heading in (
            "Note on concurrent work",
            "Note on independent work",
            "Note on subsequent work",
            "Author\u2019s comments",
        ):
            filler = " Detailed comparison of techniques and parameter regimes." * 20
            html = (
                f"<section><h3>{heading}</h3>"
                f"<p>While preparing this manuscript, another preprint appeared.{filler} "
                f"See arXiv:2612.99999 for details.</p></section>"
            )
            notes = extract_note_added_from_html(html)
            self.assertEqual(len(notes), 1, heading)
            self.assertIn("arxiv/2612.99999", notes[0]["inline_ids"], heading)


class TestNoteAddedStanceAndResolution(unittest.TestCase):
    def test_infer_note_stance_conservative(self) -> None:
        self.assertEqual(
            infer_note_stance("Their result agrees with ours and was independently proved using another method."),
            "confirms",
        )
        self.assertEqual(
            infer_note_stance("We became aware of a subtle error in the proof of Lemma 3 in the first version."),
            "questions",
        )
        self.assertEqual(
            infer_note_stance("While preparing this manuscript, a related preprint appeared; there is no discrepancy with our bound."),
            "reacts",
        )
        self.assertEqual(
            infer_note_stance("Their theorem generalizes our main result to arbitrary dimensions and sharpens the constant."),
            "reacts",
        )
        self.assertEqual(
            infer_note_stance("Our theorem generalizes their main result to arbitrary dimensions and sharpens the constant."),
            "extends",
        )
        self.assertEqual(
            infer_note_stance("We extend their spectral-gap bound to all local Hamiltonians."),
            "extends",
        )
        self.assertEqual(
            infer_note_stance("While completing this manuscript, we became aware of related work [12] posted on arXiv."),
            "reacts",
        )
        self.assertEqual(
            infer_note_stance("Their analysis does not agree with our numerical bound."),
            "reacts",
        )

    def test_resolve_note_references_and_exclude_self_citation(self) -> None:
        lookup = {
            "by_id": {
                "arxiv/2611.11111": {"id": "arxiv/2611.11111", "title": "Spectral bounds"},
                "arxiv/2612.00001": {"id": "arxiv/2612.00001", "title": "Self paper"},
                "hexagon/2612.01650": {"id": "hexagon/2612.01650", "title": "Hexagon paper"},
                "iacr/2026__123": {"id": "iacr/2026__123", "title": "Crypto paper"},
                "openai-math/The-abc-conjecture": {"id": "openai-math/The-abc-conjecture", "title": "The abc conjecture"},
                "doi/10.1103__test": {"id": "doi/10.1103__test", "title": "DOI paper"},
            },
            "by_url": {
                "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture": "openai-math/The-abc-conjecture",
            },
            "by_doi": {
                "10.1103/test": "doi/10.1103__test",
            },
        }
        note = {
            "heading": "Note added",
            "text": "Our results agree with theirs and match their bound.",
            "bib_items": [
                {"id": "bib.1", "raw_text": "Alice, Spectral bounds, arXiv:2611.11111 (2026).", "urls": ["https://arxiv.org/abs/2611.11111"]},
                {"id": "bib.2", "raw_text": "Self cite, arXiv:2612.00001 (2026).", "urls": []},
                {"id": "bib.3", "raw_text": "DOI item, doi:10.1103/test (2026).", "urls": []},
            ],
            "inline_urls": [
                "https://hexagonmath.org/abs/2612.01650",
                "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture",
            ],
            "inline_ids": ["iacr/2026__123", "arxiv/2611.11111", "arxiv/2612.00001"],
        }
        resolved = resolve_note_references(note, lookup=lookup, citing_id="arxiv/2612.00001")
        cited_ids = [r["cited_id"] for r in resolved]
        self.assertEqual(
            cited_ids,
            [
                "arxiv/2611.11111",
                "doi/10.1103__test",
                "hexagon/2612.01650",
                "openai-math/The-abc-conjecture",
                "iacr/2026__123",
            ],
        )
        self.assertTrue(all(r["stance"] == "confirms" for r in resolved))
        self.assertTrue(all(r["relation"] == "cites" for r in resolved))

    def test_append_note_discussion_is_idempotent_and_schema_valid(self) -> None:
        base_entry = {
            "key": "2611.11111",
            "source": "arxiv",
            "url": "https://arxiv.org/abs/2611.11111",
            "title": "Target Paper",
            "discussion": [
                {
                    "kind": "web",
                    "type": "blog",
                    "url": "https://example.org/manual-post",
                    "author": "Manual Reviewer",
                    "title": "Manual note",
                    "date": "2026-11-20",
                    "added": "2026-11-21",
                    "stance": "confirms",
                }
            ],
        }
        link = build_discussion_entry(
            citing_url="https://arxiv.org/abs/2612.00002",
            citing_title="Follow-up Paper",
            citing_authors="Alice Smith; Bob Jones",
            citing_date="2026-12-01",
            note_text="Their main bound agrees with ours.",
            stance="confirms",
            added="2026-12-24",
        )
        updated, added = append_note_discussion(base_entry, link, validate_record_id="arxiv/2611.11111")
        self.assertTrue(added)
        self.assertEqual(len(updated["discussion"]), 2)
        self.assertEqual(schema.problems(updated, {"$ref": "#/components/schemas/Entry"}, "arxiv/2611.11111"), [])
        self.assertNotIn("record", updated["discussion"][1])
        self.assertEqual(updated["discussion"][1]["stance"], "confirms")
        self.assertEqual(updated["discussion"][0]["url"], "https://example.org/manual-post")

        # Re-attaching the same arXiv URL is a no-op.
        updated2, added2 = append_note_discussion(updated, link, validate_record_id="arxiv/2611.11111")
        self.assertFalse(added2)
        self.assertEqual(len(updated2["discussion"]), 2)

        # Disputing stance ("questions") and "priority" are withheld by default on automatic attachment.
        q_link = build_discussion_entry(
            citing_url="https://arxiv.org/abs/2612.00003",
            citing_title="Critical Note",
            citing_authors="Carol Lee",
            citing_date="2026-12-05",
            note_text="We find a gap in Lemma 2.",
            stance="questions",
            added="2026-12-24",
        )
        self.assertNotIn("stance", q_link)

        p_link = build_discussion_entry(
            citing_url="https://arxiv.org/abs/2612.00004",
            citing_title="Priority Note",
            citing_authors="Dave Prior",
            citing_date="2026-12-06",
            note_text="Our 2024 preprint proved this theorem earlier.",
            stance="priority",
            added="2026-12-24",
        )
        self.assertNotIn("stance", p_link)

    def test_arxiv_html_hash_and_cache_dirs(self) -> None:
        aid = "2611.11049"
        expected = hashlib.sha256(f"https://arxiv.org/html/{aid}".encode("utf-8")).hexdigest()[:24]
        self.assertEqual(arxiv_html_hash(aid), expected)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "citations" / "ai-ack" / "html").mkdir(parents=True)
            (root / "citations" / "arxiv-ai" / "html").mkdir(parents=True)
            ai_dir, cit_dir = _cache_html_dirs(root)
            self.assertEqual(ai_dir, root / "citations" / "ai-ack" / "html")
            self.assertEqual(cit_dir, root / "citations" / "arxiv-ai" / "html")


class TestOpenAlexDiscovery(unittest.TestCase):
    def test_page_pagination_extraction_dedup_and_filters(self) -> None:
        expected_queries = (
            '"note added"',
            '"note added in proof"',
            '"note on concurrent work"',
            '"note on related work"',
            '"note on independent work"',
            '"note on subsequent work"',
        )
        self.assertEqual(OPENALEX_NOTE_ADDED_QUERIES, expected_queries)

        page1_results = [
            {
                "id": "https://openalex.org/W1",
                "primary_location": {"landing_page_url": "https://arxiv.org/abs/2610.00010v2"},
            },
            {
                "id": "https://openalex.org/W2",
                "locations": [{"pdf_url": "https://arxiv.org/pdf/2610.00005v3.pdf"}],
            },
            {
                "id": "https://openalex.org/W3",
                "ids": {"doi": "https://doi.org/10.48550/arXiv.2610.00020v1"},
            },
            # Duplicate of 2610.00010 via DOI and a non-arXiv work to ignore.
            {
                "id": "https://openalex.org/W4",
                "ids": {"doi": "https://doi.org/10.48550/arxiv.2610.00010"},
            },
            {
                "id": "https://openalex.org/W5",
                "ids": {"doi": "https://doi.org/10.1000/non-arxiv"},
                "primary_location": {"landing_page_url": "https://example.org/paper"},
            },
        ]
        # Pad page 1 to 200 entries so pagination requests page 2.
        page1_results.extend(
            {"id": f"https://openalex.org/Wpad{i}", "primary_location": {"landing_page_url": f"https://arxiv.org/abs/2610.{1000 + i:05d}"}}
            for i in range(195)
        )
        page2_results = [
            {
                "id": "https://openalex.org/W6",
                "primary_location": {"pdf_url": "https://arxiv.org/pdf/2609.1234"},
            },
            {
                "id": "https://openalex.org/W7",
                "ids": {"doi": "https://doi.org/10.48550/arXiv.2610.00005"},
            },
        ]

        seen_urls: list[str] = []

        def fake_cached_json(url: str, bucket: str, **_kwargs: object) -> dict[str, object]:
            self.assertEqual(bucket, "openalex-note-added")
            seen_urls.append(url)
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            if qs.get("page") == ["1"] and '"note added"' in qs.get("filter", [""])[0]:
                return {"meta": {"count": 202}, "results": page1_results}
            if qs.get("page") == ["2"] and '"note added"' in qs.get("filter", [""])[0]:
                return {"meta": {"count": 202}, "results": page2_results}
            return {"meta": {"count": 0}, "results": []}

        env = {k: v for k, v in os.environ.items() if k not in ("OPENALEX_API_KEY", "OPENALEX_MAILTO")}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(CC, "cached_json", side_effect=fake_cached_json),
            mock.patch("delphi.citations.note_added.time.sleep"),
        ):
            ids = discover_openalex_candidates(since="2026-02-01", until="2026-03-01")

        self.assertEqual(len(seen_urls), 7)  # 2 pages for '"note added"', 1 empty page each for remaining 5
        first_qs = urllib.parse.parse_qs(urllib.parse.urlsplit(seen_urls[0]).query)
        self.assertEqual(first_qs["mailto"], ["admin@delphi.science"])
        self.assertEqual(first_qs["per-page"], ["200"])
        self.assertEqual(first_qs["page"], ["1"])
        self.assertNotIn("cursor", first_qs)
        self.assertNotIn("api_key", first_qs)
        flt = first_qs["filter"][0]
        self.assertIn('fulltext.search:"note added"', flt)
        self.assertIn("primary_location.source.id:S4306400194", flt)
        self.assertIn("from_publication_date:2026-02-01", flt)
        self.assertIn("to_publication_date:2026-03-01", flt)

        # Deduplicated and sorted, with 4- and 5-digit arXiv IDs stripped of vN.
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(len(ids), 199)
        self.assertEqual(ids[0], "2609.1234")
        self.assertIn("2610.00005", ids)
        self.assertIn("2610.00010", ids)
        self.assertIn("2610.00020", ids)

    def test_cursor_mode_with_api_key_and_fallback_on_error(self) -> None:
        # Case 1: API key set and cursor succeeds across two pages.
        seen_ok: list[str] = []
        p1 = [
            {"id": f"https://openalex.org/Wc{i}", "primary_location": {"landing_page_url": f"https://arxiv.org/abs/2610.{2000 + i:05d}"}}
            for i in range(200)
        ]

        def fake_cursor_ok(url: str, *_a: object, **_kw: object) -> dict[str, object]:
            seen_ok.append(url)
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            if qs.get("cursor") == ["*"]:
                return {"meta": {"next_cursor": "NEXT_TOK"}, "results": p1}
            if qs.get("cursor") == ["NEXT_TOK"]:
                return {
                    "meta": {"next_cursor": None},
                    "results": [{"id": "https://openalex.org/Wlast", "ids": {"doi": "https://doi.org/10.48550/arXiv.2611.00001v2"}}],
                }
            return {"meta": {}, "results": []}

        with (
            mock.patch.dict(os.environ, {"OPENALEX_API_KEY": "secret-key", "OPENALEX_MAILTO": "ops@example.org"}, clear=False),
            mock.patch.object(CC, "cached_json", side_effect=fake_cursor_ok),
            mock.patch("delphi.citations.note_added.time.sleep"),
        ):
            ids = discover_openalex_candidates(queries=('"note added"',), since="2026-01-01")

        self.assertEqual(len(seen_ok), 2)
        qs0 = urllib.parse.parse_qs(urllib.parse.urlsplit(seen_ok[0]).query)
        self.assertEqual(qs0["api_key"], ["secret-key"])
        self.assertEqual(qs0["mailto"], ["ops@example.org"])
        self.assertEqual(qs0["cursor"], ["*"])
        self.assertNotIn("to_publication_date", qs0["filter"][0])
        self.assertEqual(len(ids), 201)
        self.assertIn("2611.00001", ids)

        # Case 2: Initial cursor=* returns None (e.g. HTTP 401/403) -> falls back to page=1 for current and subsequent queries.
        seen_fb: list[str] = []

        def fake_cursor_401(url: str, *_a: object, **_kw: object) -> dict[str, object] | None:
            seen_fb.append(url)
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            if "cursor" in qs:
                return None
            if '"note added"' in qs["filter"][0]:
                return {"meta": {"count": 1}, "results": [{"ids": {"doi": "https://doi.org/10.48550/arXiv.2610.77777v1"}}]}
            return {"meta": {"count": 0}, "results": []}

        with (
            mock.patch.dict(os.environ, {"OPENALEX_API_KEY": "bad-key"}, clear=False),
            mock.patch.object(CC, "cached_json", side_effect=fake_cursor_401),
        ):
            fb_ids = discover_openalex_candidates(queries=('"note added"', '"note added in proof"'))

        self.assertEqual(fb_ids, ["2610.77777"])
        # Only one failed cursor attempt, then page=1 for query 1 and query 2.
        cursor_calls = [u for u in seen_fb if "cursor=" in u]
        page_calls = [u for u in seen_fb if "page=1" in u]
        self.assertEqual(len(cursor_calls), 1)
        self.assertEqual(len(page_calls), 2)

    def test_empty_error_and_limit_handling(self) -> None:
        with mock.patch.object(CC, "cached_json", return_value=None) as m_json:
            self.assertEqual(discover_openalex_candidates(queries=('"note added"',)), [])
            self.assertEqual(m_json.call_count, 1)

        with mock.patch.object(CC, "cached_json") as m_json:
            self.assertEqual(discover_openalex_candidates(limit=0), [])
            m_json.assert_not_called()

        def fake_results(url: str, *_a: object, **_kw: object) -> dict[str, object]:
            return {
                "meta": {"count": 3},
                "results": [
                    {"primary_location": {"landing_page_url": "https://arxiv.org/abs/2610.00003"}},
                    {"primary_location": {"landing_page_url": "https://arxiv.org/abs/2610.00001"}},
                    {"primary_location": {"landing_page_url": "https://arxiv.org/abs/2610.00002"}},
                ],
            }

        env = {k: v for k, v in os.environ.items() if k != "OPENALEX_API_KEY"}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(CC, "cached_json", side_effect=fake_results) as m_json,
        ):
            limited = discover_openalex_candidates(queries=('"note added"', '"note added in proof"'), limit=2)
            self.assertEqual(limited, ["2610.00001", "2610.00002"])
            self.assertEqual(m_json.call_count, 1)

    def test_scan_openalex_and_combined_with_inspire(self) -> None:
        fake_resolver = mock.MagicMock()
        fake_resolver.by_id = {
            "arxiv/2611.11111": {"id": "arxiv/2611.11111", "title": "Target Paper"},
        }
        fake_resolver.resolve_all.side_effect = lambda ref: (
            [("arxiv/2611.11111", "id", 1.0)] if "2611.11111" in (ref.get("raw_text") or "") else []
        )

        arxiv_meta = {
            "2610.00001": {
                "id": "arxiv/2610.00001",
                "url": "https://arxiv.org/abs/2610.00001",
                "title": "Math Note Paper",
                "authors": "Alice Smith",
                "division": "math",
                "subject": "math.NT",
                "published": "2026-03-10",
            },
            "2610.00002": {
                "id": "arxiv/2610.00002",
                "url": "https://arxiv.org/abs/2610.00002",
                "title": "CS Note Paper",
                "authors": "Bob Jones",
                "division": "cs",
                "subject": "cs.CC",
                "published": "2026-03-12",
            },
        }

        with (
            mock.patch("delphi.citations.resolver.load_resolver", return_value=fake_resolver),
            mock.patch("delphi.citations.note_added._load_arxiv_candidates", return_value=arxiv_meta) as m_load,
            mock.patch("delphi.citations.note_added.discover_openalex_candidates", return_value=["2610.00001", "2610.99999"]) as m_oa,
            mock.patch("delphi.citations.note_added.discover_inspire_note_added_candidates", return_value={"2610.00001": {"inspire_ft"}, "2610.00002": {"inspire_ft"}}) as m_ins,
            mock.patch("delphi.ai_ack.arxiv.fetch_arxiv_html", return_value=(SAMPLE_SECTION_HTML, "https://arxiv.org/html/2610.00001")) as m_fetch,
            mock.patch("delphi.citations.note_added._apply_db_writes", return_value=(1, 1, 1, 0)) as m_apply,
        ):
            # Dry-run with --openalex only
            rc = scan(openalex=True, since="2026-02-01", until="2026-04-01", dry_run=True, workers=1, samples=0)
            self.assertEqual(rc, 0)
            m_oa.assert_called_once()
            self.assertEqual(m_oa.call_args.kwargs["since"], "2026-02-01")
            self.assertEqual(m_oa.call_args.kwargs["until"], "2026-04-01")
            m_ins.assert_not_called()
            # 2610.99999 is not in arxiv_meta, so only 2610.00001 is fetched.
            m_fetch.assert_called_once_with("2610.00001", offline=False)
            m_apply.assert_not_called()

            # Combined --openalex + --inspire + --division + --limit + --apply + --attach-responses
            m_oa.reset_mock()
            m_ins.reset_mock()
            m_fetch.reset_mock()
            m_load.reset_mock()
            rc2 = scan(
                openalex=True,
                inspire=True,
                division="math",
                since="2026-02-01",
                until="2026-04-01",
                limit=1,
                apply=True,
                attach_responses=True,
                workers=1,
                samples=0,
            )
            self.assertEqual(rc2, 0)
            m_load.assert_called_once_with(since="2026-02-01", until="2026-04-01", division="math", explicit_ids=None)
            m_oa.assert_called_once()
            m_ins.assert_called_once()
            # limit=1 trims combined sorted candidates [2610.00001, 2610.00002] to [2610.00001].
            m_fetch.assert_called_once_with("2610.00001", offline=False)
            m_apply.assert_called_once()
            self.assertTrue(m_apply.call_args.kwargs["attach_responses"])

    def test_cli_parser_accepts_openalex_flag(self) -> None:
        import note_added as note_added_cli

        args = note_added_cli.parser().parse_args(
            ["scan", "--openalex", "--inspire", "--since", "2026-02-01", "--until", "2026-04-01", "--limit", "5", "--apply", "--attach-responses"]
        )
        self.assertTrue(args.openalex)
        self.assertTrue(args.inspire)
        self.assertEqual(args.since, "2026-02-01")
        self.assertEqual(args.until, "2026-04-01")
        self.assertEqual(args.limit, 5)
        self.assertTrue(args.apply)
        self.assertTrue(args.attach_responses)


if __name__ == "__main__":
    unittest.main()
