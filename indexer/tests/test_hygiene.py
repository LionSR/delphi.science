"""Unit tests for graph-wide citation & author hygiene (indexer/hygiene.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

INDEXER = Path(__file__).resolve().parents[1]
if str(INDEXER) not in sys.path:
    sys.path.insert(0, str(INDEXER))

import hygiene as H
from delphi.hygiene import author_aliases as HAA
from delphi.hygiene import authors as HAU
from delphi.hygiene import citations as HCIT
from delphi.hygiene import records as HREC
import delphi.hygiene.author_aliases as author_aliases  # noqa: E402
import delphi.db.citations as citation_db  # noqa: E402


class HygieneTests(unittest.TestCase):
    def test_normalize_citation_row_fixes_openalex_url(self) -> None:
        row = citation_db._normalize_citation_row({
            "citing_key": "https://openalex.org/W7245704047",
            "cited_id": "github/alpha-squared-labs__Lean-Goldbach",
        })
        self.assertEqual(row["citing_key"], "openalex/W7245704047")
        self.assertEqual(row["citing_source"], "openalex")

    def test_build_author_aliases_high_precision_and_negative_guardrails(self) -> None:
        authors = [
            # 1. Middle-initial expansion + multi-initial Brazilian name (3-way cluster)
            {"id": 1, "key": "ruy-jose-guerra-barretto-de-queiroz", "name": "Ruy José Guerra Barretto de Queiroz", "kind": "person", "cites": 92, "coauthors": {10}},
            {"id": 2, "key": "ruy-j-g-b-de-queiroz", "name": "Ruy J.G.B. de Queiroz", "kind": "person", "cites": 21, "coauthors": {10}},
            {"id": 3, "key": "ruy-de-queiroz", "name": "Ruy de Queiroz", "kind": "person", "cites": 0, "coauthors": {10}},
            # 2. Leading initial + double initial (3-way cluster: J. Ignacio Cirac)
            {"id": 4, "key": "j-ignacio-cirac", "name": "J. Ignacio Cirac", "kind": "person", "cites": 48, "coauthors": {20}},
            {"id": 5, "key": "ignacio-cirac", "name": "Ignacio Cirac", "kind": "person", "cites": 1, "coauthors": set()},
            {"id": 6, "key": "j-i-cirac", "name": "J. I. Cirac", "kind": "person", "cites": 6, "coauthors": {20}},
            # 3. GitHub owner middle-initial match (Scott Hughes <-> Scott D. Hughes)
            {"id": 7, "key": "scott-d-hughes", "name": "Scott D. Hughes", "kind": "person", "cites": 10},
            {"id": 8, "key": "scott-hughes", "name": "Scott Hughes", "kind": "person", "cites": 3, "gh_owners": {"scottdhughes"}},
            # 4. Moderately rare surname + shared distinctive title tokens (Dean Menezes)
            {"id": 9, "key": "dean-menezes", "name": "Dean Menezes", "kind": "person", "cites": 1, "title_tokens": {"erdos", "dimensional", "hypercube"}},
            {"id": 10, "key": "dean-matthew-menezes", "name": "Dean Matthew Menezes", "kind": "person", "cites": 1, "title_tokens": {"erdos", "dimensional", "noncircular"}},
            # 5. East Asian order reversals (distinctive given name + common surname)
            {"id": 11, "key": "kaiyi-zhang", "name": "Kaiyi Zhang", "kind": "person", "cites": 21},
            {"id": 12, "key": "zhang-kaiyi", "name": "Zhang Kaiyi", "kind": "person", "cites": 6},
            {"id": 13, "key": "yicen-ma", "name": "Yicen Ma", "kind": "person", "cites": 1},
            {"id": 14, "key": "ma-yicen", "name": "Ma Yicen", "kind": "person", "cites": 6},
            # 6. Software-agent token-set match
            {"id": 15, "key": "openai-codex", "name": "OpenAI Codex", "kind": "software-agent", "cites": 22},
            {"id": 16, "key": "codex-openai", "name": "Codex (OpenAI)", "kind": "software-agent", "cites": 3},
            # 7. Concatenated given name with shared coauthor
            {"id": 17, "key": "vishnu-priya-singh", "name": "Vishnu Priya Singh", "kind": "person", "cites": 2, "coauthors": {99}},
            {"id": 18, "key": "vishnupriya-singh", "name": "Vishnupriya Singh", "kind": "person", "cites": 1, "coauthors": {99}},
            # 8. NEGATIVE: Hyphenated Chinese given names MUST NOT merge with bare syllable or each other
            {"id": 21, "key": "hong-chen", "name": "Hong Chen", "kind": "person", "cites": 1},
            {"id": 22, "key": "hong-bin-chen", "name": "Hong-Bin Chen", "kind": "person", "cites": 17},
            {"id": 23, "key": "hong-ge-chen", "name": "Hong-Ge Chen", "kind": "person", "cites": 2},
            {"id": 24, "key": "zhi-wei-sun", "name": "Zhi-Wei Sun", "kind": "person", "cites": 10},
            {"id": 25, "key": "zhi-hong-sun", "name": "Zhi-Hong Sun", "kind": "person", "cites": 5},
            # 9. NEGATIVE: Conflicting middle initials MUST block bare name merge
            {"id": 26, "key": "david-evans", "name": "David Evans", "kind": "person", "cites": 2},
            {"id": 27, "key": "david-m-evans", "name": "David M. Evans", "kind": "person", "cites": 2},
            {"id": 28, "key": "david-e-evans", "name": "David E. Evans", "kind": "person", "cites": 2},
            # 10. NEGATIVE: Common surname homonyms without corroboration (Samuel Harris vs Samuel J. Harris)
            {"id": 29, "key": "samuel-harris", "name": "Samuel Harris", "kind": "person", "cites": 2, "title_tokens": {"ramsey", "triangle"}},
            {"id": 30, "key": "samuel-j-harris", "name": "Samuel J. Harris", "kind": "person", "cites": 1, "title_tokens": {"entanglement", "embezzlement"}},
            # 11. NEGATIVE: Two-common-surname reversal (Chen Lin vs Lin Chen) without shared work/coauthor
            {"id": 31, "key": "chen-lin", "name": "Chen Lin", "kind": "person", "cites": 1},
            {"id": 32, "key": "lin-chen", "name": "Lin Chen", "kind": "person", "cites": 5},
            # 12. NEGATIVE: Common surname concatenated given name without corroboration (Zhi-Wei Wang vs Zhiwei Wang)
            {"id": 33, "key": "zhi-wei-wang", "name": "Zhi-Wei Wang", "kind": "person", "cites": 1},
            {"id": 34, "key": "zhiwei-wang", "name": "Zhiwei Wang", "kind": "person", "cites": 10},
            # 13. NEGATIVE: Incompatible full middle names (Lucas Alves de Almeida vs Lucas Almeida Almeida)
            {"id": 35, "key": "lucas-alves-de-almeida", "name": "Lucas Alves de Almeida", "kind": "person", "cites": 2},
            {"id": 36, "key": "lucas-almeida-almeida", "name": "Lucas Almeida Almeida", "kind": "person", "cites": 2},
        ]
        surname_freq = {
            "queiroz": 14, "cirac": 4, "hughes": 19, "menezes": 16,
            "zhang": 1761, "kaiyi": 0, "ma": 420, "yicen": 0,
            "singh": 200, "chen": 1347, "sun": 487, "evans": 40,
            "harris": 29, "lin": 650, "wang": 2045, "almeida": 34,
        }
        all_fl_middles = {
            ("david", "evans"): {"m", "e"},
            ("samuel", "harris"): {"j"},
            ("scott", "hughes"): {"d"},
            ("ignacio", "cirac"): {"j"},
            ("j", "cirac"): {"i"},
            ("dean", "menezes"): {"m"},
        }
        edges = author_aliases.build_author_aliases(
            authors,
            surname_freq=surname_freq,
            all_first_last_middles=all_fl_middles,
        )
        mapping = {e.alias_id: e.canonical_id for e in edges}

        # Positive expectations
        self.assertEqual(mapping.get(2), 1)   # Ruy J.G.B. de Queiroz -> Ruy José Guerra Barretto de Queiroz
        self.assertEqual(mapping.get(3), 1)   # Ruy de Queiroz -> Ruy José Guerra Barretto de Queiroz
        self.assertEqual(mapping.get(5), 4)   # Ignacio Cirac -> J. Ignacio Cirac
        self.assertEqual(mapping.get(6), 4)   # J. I. Cirac -> J. Ignacio Cirac
        self.assertEqual(mapping.get(8), 7)   # Scott Hughes -> Scott D. Hughes
        self.assertIn(9, mapping | {10: 9})
        self.assertTrue(mapping.get(9) == 10 or mapping.get(10) == 9)
        self.assertEqual(mapping.get(12), 11) # Zhang Kaiyi -> Kaiyi Zhang (Western order)
        self.assertEqual(mapping.get(14), 13) # Ma Yicen -> Yicen Ma (Western order even though Ma Yicen had more cites!)
        self.assertEqual(mapping.get(16), 15) # Codex (OpenAI) -> OpenAI Codex
        self.assertEqual(mapping.get(18), 17) # Vishnupriya Singh -> Vishnu Priya Singh

        # Negative expectations: NONE of IDs 21..36 should be aliased!
        for neg_id in range(21, 37):
            self.assertNotIn(neg_id, mapping, f"Author #{neg_id} must NOT be aliased")
            self.assertNotIn(neg_id, mapping.values(), f"Author #{neg_id} must NOT be a merge target")

    def test_decomposed_author_alias_helpers(self) -> None:
        # _middles_compatible
        self.assertEqual(HAA._middles_compatible(["j", "g", "b", "de"], ["jose", "guerra", "barretto"]), (True, True))
        self.assertEqual(HAA._middles_compatible(["p", "g"], ["pedro"]), (True, True))
        self.assertEqual(HAA._middles_compatible(["alves", "de"], ["almeida"]), (False, False))
        self.assertEqual(HAA._middles_compatible(["carlos", "maria"], ["carlos"]), (False, False))

        # _classify_first_last_pair: positive rules and guardrails
        by_id, *_ = HAA._index_author_profiles([
            {"id": 1, "name": "Alice B. Rarename", "kind": "person", "works": {"w1"}},
            {"id": 2, "name": "Alice Rarename", "kind": "person", "works": {"w1"}},
            {"id": 3, "name": "Alice Barbara Rarename", "kind": "person"},
            {"id": 4, "name": "Alice Rarename", "kind": "person"},
        ])
        self.assertEqual(
            HAA._classify_first_last_pair(by_id[1], by_id[2], first="alice", sf=50, distinct_middles={"b", "c"})[0],
            "middle_variant",
        )
        self.assertEqual(
            HAA._classify_first_last_pair(by_id[1], by_id[3], first="alice", sf=40, distinct_middles={"b"})[0],
            "middle_expansion",
        )
        self.assertIsNone(
            HAA._classify_first_last_pair(by_id[1], by_id[4], first="alice", sf=40, distinct_middles={"b", "c"})
        )

        # ORCID linking merges persons even across different names and ignores software-agents
        orcid_edges = HAA.build_author_aliases(
            [
                {"id": 100, "name": "Jane Doe", "kind": "person", "cites": 5},
                {"id": 101, "name": "Jane Smith", "kind": "person", "cites": 2},
                {"id": 102, "name": "Claude Bot", "kind": "software-agent", "cites": 10},
            ],
            surname_freq={"doe": 500, "smith": 500},
            all_first_last_middles={},
            orcid_to_authors={"0000-0001-2345-6789": [100, 101, 102]},
        )
        self.assertEqual([(e.alias_id, e.canonical_id, e.rule) for e in orcid_edges], [(101, 100, "orcid")])

    def test_decomposed_citation_helpers(self) -> None:
        # _follow_merged_into chains and cycle safety
        self.assertEqual(HCIT._follow_merged_into("a", {"a": "b", "b": "c"}), "c")
        self.assertEqual(HCIT._follow_merged_into("a", {"a": "b", "b": "a"}), "b")

        # _index_live_titles + _match_external_title_work
        live_meta = {
            "arxiv/2607.12345": ("arxiv", "A Very Long and Distinctive Formalization Theorem", "Alice Example", ""),
            "github/aliceexample__short": ("github", "Short Title", "Alice Example", "https://github.com/aliceexample/short"),
            "arxiv/2607.99999": ("arxiv", "Target Cited Paper With Its Own Long Title", "Bob Other", ""),
        }
        by_nt = HCIT._index_live_titles(live_meta)
        self.assertEqual(len(by_nt), 2)  # short title excluded
        self.assertEqual(
            HCIT._match_external_title_work(
                "A Very Long and Distinctive Formalization Theorem",
                "Alice Example",
                "arxiv/2607.99999",
                by_nt,
                {},
            ),
            "arxiv/2607.12345",
        )
        # Self-work match must be rejected
        self.assertIsNone(
            HCIT._match_external_title_work(
                "A Very Long and Distinctive Formalization Theorem",
                "Alice Example",
                "github/aliceexample__companion",
                by_nt,
                {"github/aliceexample__companion": "arxiv/2607.12345", "arxiv/2607.12345": "arxiv/2607.12345"},
            )
        )

    def test_decomposed_author_input_transforms_and_cli_validation(self) -> None:
        surname_freq, all_fl_middles = HAU._compute_global_name_stats([
            "J. Ignacio Cirac",
            "Ruy J. de Queiroz",
            "SingleToken",
        ])
        self.assertEqual(surname_freq, {"cirac": 1, "queiroz": 1})
        self.assertEqual(all_fl_middles[("j", "cirac")], {"i"})
        self.assertEqual(all_fl_middles[("ignacio", "cirac")], {"j"})
        self.assertEqual(all_fl_middles[("ruy", "queiroz")], {"j"})

        works, gh_owners, titles, rec_ids = HAU._collect_author_record_context([
            (1, "w1", "github/ScottDHughes__FormalProof", "Title One", ""),
            (1, "w2", "arxiv/2601.00001", "Title Two", "https://github.com/LabOrg/Companion.git"),
        ])
        self.assertEqual(works[1], {"w1", "w2"})
        self.assertEqual(gh_owners[1], {"scottdhughes", "laborg"})
        self.assertEqual(titles[1], ["Title One", "Title Two"])
        self.assertEqual(rec_ids, {"github/ScottDHughes__FormalProof", "arxiv/2601.00001"})

        # _build_coauthor_map includes normal papers and skips giant consortium papers
        coauthors = HAU._build_coauthor_map(
            [("r1", 1), ("r1", 2), ("r1", 3)] + [("consortium", i) for i in range(1, 50)],
            active_ids={1},
            max_authors_per_record=40,
        )
        self.assertEqual(coauthors[1], {2, 3})

        with self.assertRaises(SystemExit):
            H.main(["--dry-run", "--phase", "bogus"])

    def test_record_hygiene_cleans_payload_and_backfills_problem_subject(self) -> None:
        dirty = {
            "id": "physics-commons/PC-090523",
            "title": "**Winding number forces universal synchronisation**",
            "summary": "## Summary **Primary question.** Prove $`x^2 > 0`$.",
            "domain": "Quantum information",
            "problem": {"statement": "**Primary question.**\n\n```math\nF_{jk}=\\tfrac12\n```", "disputed": True},
        }
        cleaned = HREC._clean_record_payload("physics-commons", "", "Quantum information", dirty)
        self.assertIsNotNone(cleaned)
        new_rec, new_title, new_subject, new_div, new_disputed = cleaned  # type: ignore[misc]
        self.assertEqual(new_title, "Winding number forces universal synchronisation")
        self.assertEqual(new_rec["summary"], "Summary Primary question. Prove $x^2 > 0$.")
        self.assertEqual(new_rec["problem"]["statement"], "Primary question.\n\n$$F_{jk}=\\tfrac12$$")
        self.assertEqual(new_subject, "quant-ph")
        self.assertEqual(new_div, "physics")
        self.assertTrue(new_disputed)
        self.assertIsNone(HREC._clean_record_payload("physics-commons", new_subject, "Quantum information", new_rec, disputed_col=True))


if __name__ == "__main__":
    unittest.main()
