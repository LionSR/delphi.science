"""Unit tests for the modular response_strategies package and StrategyRegistry orchestration."""

from __future__ import annotations

import datetime as dt
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import candidates as C  # noqa: E402
import response_strategies as RS  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
