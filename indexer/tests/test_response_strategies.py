"""Unit tests for the modular response_strategies package and StrategyRegistry orchestration."""

from __future__ import annotations

import datetime as dt
import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

import psycopg

import candidates as C
import delphi.db.store as store
import delphi.responses as RS


class _OkStrategy(RS.DiscoveryStrategy):
    def __init__(self, name: str, category: str, items: list[RS.Candidate]):
        self.name = name
        self.category = category
        self._items = items

    def find(self, ctx: RS.SearchContext) -> list[RS.Candidate]:
        return list(self._items)


class _BrokenStrategy(RS.DiscoveryStrategy):
    name = "Broken Source"
    category = "social"

    def find(self, ctx: RS.SearchContext) -> list[RS.Candidate]:
        raise RuntimeError("upstream timeout")


class StrategyArchitecture(unittest.TestCase):
    def test_registry_filtering_and_error_isolation(self) -> None:
        c1 = RS.candidate("https://example.org/a", "Note A", ["Ada"], "2026-12-19", "text", "Hub", records=["openai-math/X"])
        c2 = RS.candidate("https://example.org/b", "Note B", ["Bob"], "2026-12-19", "text", "Blog", records=["hexagon/Y"])
        reg = RS.StrategyRegistry([
            _OkStrategy("Hub One", "hub", [c1]),
            _OkStrategy("Blog One", "blog", [c2]),
            _BrokenStrategy(),
        ])
        ctx = RS.SearchContext(dt.date(2026, 12, 18), dt.date(2026, 12, 20))

        self.assertEqual([s.name for s in reg.select(only=["hub"])], ["Hub One"])
        self.assertEqual([s.name for s in reg.select(only=["Blog One"])], ["Blog One"])
        self.assertEqual([s.name for s in reg.select(exclude=["social"])], ["Hub One", "Blog One"])

        res = reg.run(ctx)
        self.assertEqual(len(res.candidates), 2)
        self.assertEqual(res.counts, {"Hub One": 1, "Blog One": 1})
        self.assertEqual(len(res.errors), 1)
        self.assertIn("Broken Source", res.errors[0])

    def test_a_lost_database_is_reported_as_not_searched_instead_of_finding_nothing(self) -> None:
        database = [RS.CitationGraphStrategy(), RS.UnlinkedProblemStrategy()]
        with mock.patch.object(store, "conn", side_effect=psycopg.OperationalError("connection lost")):
            res = RS.StrategyRegistry(database).run(RS.SearchContext(dt.date(2026, 12, 18), dt.date(2026, 12, 20)))
        self.assertEqual((res.candidates, len(res.errors)), ([], 2))
        self.assertIn("Citation graph (OperationalError: connection lost)", res.errors)

    def test_default_registry_and_cli_list_strategies(self) -> None:
        reg = RS.default_registry()
        categories = {s.category for s in reg.strategies}
        self.assertTrue({"preprint", "citations", "citation_graph", "audit", "archive", "code", "qa", "blog", "hub", "fediverse", "social"} <= categories)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(C.main(["--list-strategies"]), 0)
        listed = out.getvalue()
        self.assertIn("citation_graph", listed)
        self.assertIn("Sylvia Serfaty Commentary Hub", listed)
        self.assertIn("Mathstodon (Terence Tao)", listed)

    def test_build_hub_strategy_dispatch(self) -> None:
        self.assertIsInstance(RS.build_hub_strategy({"name": "H1", "kind": "html-index", "url": "https://example.org/"}), RS.HtmlIndexHubStrategy)
        self.assertIsInstance(RS.build_hub_strategy({"name": "H2", "kind": "github-repo", "repo": "a/b"}), RS.GitHubRepoHubStrategy)
        with self.assertRaises(ValueError):
            RS.build_hub_strategy({"name": "Bad", "kind": "unknown"})  # type: ignore[typeddict-item]

    def test_companion_propagator_blocks_high_degree_umbrella_fanout(self) -> None:
        prop = RS.CompanionPropagator({
            "anthropic-science/bh": ["hexagon/2611.00174", "hexagon/2611.00175"],
            "github/umbrella__repo": [f"palomar/P-{i}" for i in range(10)],
        })
        self.assertEqual(prop.edges.get("anthropic-science/bh"), ["hexagon/2611.00174", "hexagon/2611.00175"])
        self.assertNotIn("github/umbrella__repo", prop.edges)

    def test_x_strategies_merge_and_sweep_handles(self) -> None:
        entries = [
            {"source": "openai-math", "key": "The-abc-conjecture", "title": "The abc conjecture",
             "url": "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-December-11-2026",
             "discussion": [{"url": "https://x.com/wtgowers/status/1"}]},
        ]
        records = RS.Records(entries)
        ctx = RS.XSearchContext(
            start=dt.datetime(2026, 12, 18, tzinfo=dt.timezone.utc),
            end=dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc),
            records=records,
            known={"1"},
            entries=entries,
        )
        res = RS.XRunResult()
        reply = {
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "https://x.com/wtgowers/status/42 | Mathematician"}]}]
        }
        verify = lambda sid: {  # noqa: E731
            "id": sid,
            "url": f"https://x.com/wtgowers/status/{sid}",
            "author": "Timothy Gowers",
            "handle": "wtgowers",
            "date": "2026-12-19",
            "text": "Reading the abc conjecture proof.",
            "links": ["https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-December-11-2026"],
        }
        called_handles: list[list[str]] = []

        def fake_xai(prompt, start, end, key, model, *, allowed_handles=None):
            called_handles.append(allowed_handles or [])
            return reply

        RS.XaiHandleSweepStrategy("key", delay=0, xai_search_fn=fake_xai, verify_fn=verify).run(ctx, res)
        self.assertEqual(called_handles, [["wtgowers"]])
        self.assertIn("42", res.posts_by_id)
        self.assertEqual(res.posts_by_id["42"]["records"], ["openai-math/The-abc-conjecture"])

    def test_hexagon_recent_strategy_catches_same_day_family_extensions(self) -> None:
        page = {
            "works": [
                {
                    "id": "hexagon:2612.04858v1",
                    "published_date": "2026-12-20",
                    "title": "Congruent Numbers in the Classes 5, 6 and 7 Modulo 8",
                    "authors": [{"name": "Mingze Gao"}],
                    "abstract": "We prove congruent numbers using the rank lower bound in OpenAI's Family 386 preprint.",
                },
                {
                    "id": "hexagon:2612.04859v1",
                    "published_date": "2026-12-20",
                    "title": "Unrelated lattice note",
                    "authors": [{"name": "Someone"}],
                    "abstract": "Classical results with no mention of labs.",
                },
            ],
            "page": {"has_more": False, "next_cursor": None},
        }
        st = RS.HexagonRecentStrategy(max_pages=1, fetch_page_fn=lambda url: page)
        cands = st.find(RS.SearchContext(dt.date(2026, 12, 19), dt.date(2026, 12, 21)))
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["url"], "https://hexagonmath.org/abs/2612.04858v1")
        self.assertEqual(cands[0]["authors"], ["Mingze Gao"])

    def test_unlinked_problem_strategy_flags_open_catalog_matches(self) -> None:
        problems = [
            ("unsolvedmath/MPP-005", "Birch and Swinnerton-Dyer Conjecture", "unsolvedmath"),
            ("formal-conjectures/Wikipedia__Schanuel", "Schanuel's Conjecture", "formal-conjectures"),
            ("unsolvedmath/SHORT", "P vs NP", "unsolvedmath"),
        ]
        papers = [
            (
                "openai-math/On-the-Birch-and-Swinnerton-Dyer-Conjecture-for-elliptic-curves-over-Q",
                "https://github.com/openai/math/tree/main/preprints/On-the-Birch-and-Swinnerton-Dyer-Conjecture-for-elliptic-curves-over-Q-December-19-2026",
                "On the Birch and Swinnerton-Dyer Conjecture for elliptic curves over Q",
                "OpenAI",
                "2026-12-19",
                "We prove the rank equality in the Birch and Swinnerton-Dyer Conjecture.",
            ),
            (
                "openai-math/Schanuels-conjecture",
                "https://github.com/openai/math/tree/main/preprints/Schanuels-conjecture-December-11-2026",
                "Schanuel's conjecture",
                "OpenAI",
                "2026-12-11",
                "We prove Schanuel's conjecture.",
            ),
        ]
        st = RS.UnlinkedProblemStrategy()
        self.enterContext(mock.patch.object(st, "_query_pairs", return_value=(problems, papers)))
        cands = st.find(RS.SearchContext(dt.date(2026, 12, 11), dt.date(2026, 12, 21)))
        matched = {(c["records"][0], c["how"]) for c in cands}
        self.assertEqual(
            matched,
            {
                ("unsolvedmath/MPP-005", "solves?"),
                ("formal-conjectures/Wikipedia__Schanuel", "solves?"),
            },
        )


if __name__ == "__main__":
    unittest.main()
