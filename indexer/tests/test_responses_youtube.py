"""Tests for YouTubeFeedStrategy, load_youtube, and infer_response_type."""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from delphi.responses.base import SearchContext
from delphi.responses.feeds import YouTubeFeedStrategy
from delphi.responses.hubs import load_youtube
from delphi.sources.discussion import infer_response_type

ATOM_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
      xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
  <title>Institute for Advanced Study</title>
  <entry>
    <title>What Does it Mean to be n-Dimensional? - Jacob Lurie</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=YcDPWzjuG7A"/>
    <author><name>Institute for Advanced Study</name></author>
    <published>2026-11-16T18:00:00+00:00</published>
    <media:group>
      <media:description>OpenAI gave a counterexample to Wall's D2 question: https://github.com/openai/math/tree/main/preprints/A-Counterexample-to-Walls-D2-Problem</media:description>
    </media:group>
  </entry>
  <entry>
    <title>Unrelated General Talk</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=00000000000"/>
    <author><name>Institute for Advanced Study</name></author>
    <published>2026-11-16T18:00:00+00:00</published>
    <media:group>
      <media:description>An ordinary seminar on classical topology with no AI lab mentions.</media:description>
    </media:group>
  </entry>
</feed>
"""


class TestYouTubeAndResponseTypes(unittest.TestCase):
    def test_youtube_feed_strategy_matches_ai_digestion_talks(self):
        strat = YouTubeFeedStrategy(
            {"name": "Institute for Advanced Study", "channel_id": "UC8aRaZ6_0weiS50pvCmo0pw"},
            fetch_fn=lambda _url: ATOM_SAMPLE,
        )
        ctx = SearchContext(start=dt.date(2026, 11, 1), end=dt.date(2026, 11, 30))
        cands = strat.find(ctx)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["url"], "https://www.youtube.com/watch?v=YcDPWzjuG7A")
        self.assertIn("openai-math/A-Counterexample-to-Walls-D2-Problem", cands[0]["records"])

    def test_load_youtube_from_hubs_json(self):
        channels = load_youtube(Path(__file__).resolve().parents[1] / "hubs.json")
        self.assertGreaterEqual(len(channels), 10)
        names = {c["name"] for c in channels}
        self.assertIn("Institute for Advanced Study", names)
        self.assertIn("Terence Tao", names)

    def test_infer_response_type(self):
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://www.youtube.com/watch?v=YcDPWzjuG7A"}), "talk")
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://online.kitp.ucsb.edu/online/physicsai-m26/lu/"}), "talk")
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://online.kitp.ucsb.edu/online/physicsai-m26/"}), "workshop")
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://scgp.stonybrook.edu/archives/49084"}), "workshop")
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://sophie.huiberts.me/blog/2026/hirsch/"}), "blog")
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://arxiv.org/abs/2612.32240"}), "paper")
        self.assertEqual(infer_response_type({"kind": "web", "url": "https://mathoverflow.net/questions/519718/x"}), "forum")
        self.assertEqual(infer_response_type({"kind": "x", "url": "https://x.com/a/status/1"}), "post")
        self.assertEqual(infer_response_type({"kind": "web", "type": "workshop", "url": "https://example.org/conf"}), "workshop")


if __name__ == "__main__":
    unittest.main()
