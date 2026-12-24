"""The radar end to end, with the sources and the model's answers written here."""

from __future__ import annotations

import datetime as dt
import gzip
from typing import Any
from unittest.mock import patch

import delphi.db.store as store
import delphi.index.deepseek as deepseek
import delphi.radar as radar
import delphi.responses.feeds as feeds
import delphi.sources.base as SB
from tests.test_deepseek_review import Modelled, quiet

TODAY = dt.date.today()
FEED = """<rss><channel>{}</channel></rss>"""
ITEM = "<item><title>{}</title><link>{}</link><pubDate>{}</pubDate><description>{}</description></item>"


def feed(*items: tuple[str, str, str]) -> bytes:
    day = TODAY.strftime("%a, %d %b %Y 08:00:00 GMT")
    return FEED.format("".join(ITEM.format(t, u, day, x) for t, u, x in items)).encode()


class Radar(Modelled):
    CONFIG = {"feeds": [{"name": "OpenAI", "url": "https://lab.org/rss", "official": True}, {"name": "Broken", "url": "https://broken.org/rss"}],
              "news": ["maths"], "hacker_news": [], "x": ["maths"], "x_posts": 20, "x_reactions": 10}

    def setUp(self) -> None:
        super().setUp()
        pages = {
            "https://lab.org/rss": feed(("A workshop on proofs", "https://lab.org/workshop", "We are hosting a workshop for mathematicians."),
                                        ("A new office", "https://lab.org/office", "We open an office.")),
            "https://news.google.com": feed(("Lab invites mathematicians - The Times", "https://times.org/1", ""),
                                            ("Famous conjecture falls - Rumour Daily", "https://rumour.org/2", "")),
        }

        def fetch(url: str) -> bytes:
            for start, page in pages.items():
                if url.startswith(start):
                    return page
            raise SB.SourceError("HTTP 500")

        self.x_reads: list[int] = []

        def x_search(query: str, start: dt.datetime, most: int, token: str) -> dict[str, Any]:
            self.x_reads.append(most)
            return {"data": [{"id": "7", "author_id": "1", "created_at": f"{TODAY}T01:00:00Z", "text": "Our conjecture is refuted"}],
                    "includes": {"users": [{"id": "1", "username": "ann", "description": "Professor"}]}}

        for p in (patch.object(radar, "CONFIG", self.CONFIG), patch.object(radar, "fetch_feed", fetch), patch.object(radar, "x_api_search", x_search),
                  patch.object(SB, "get_json", self.get_json)):
            p.start()
            self.addCleanup(p.stop)
        self.answers["radar_news"] = lambda i: {"importance": 0 if "office" in i["title"] else 3, "event": i["title"], "quote": i["title"]}
        self.answers["radar_digest"] = lambda i: {"keep": [
            {"reports": [r["i"] for r in i["reports"] if r["where"] in ("OpenAI", "The Times")], "headline": "OpenAI hosts a workshop.", "search": "OpenAI workshop"},
            {"reports": [r["i"] for r in i["reports"] if r["where"] == "Rumour Daily"], "headline": "A conjecture is claimed to fall.", "search": "conjecture falls"}]}
        self.answers["radar_reactions"] = lambda i: {"keep": [{"i": p["i"], "quote": p["text"]} for p in i["posts"] if "gap" in p["text"]]}
        self.bluesky: list[tuple[str, str]] = []

    def get_json(self, url: str, **_: Any) -> dict[str, Any]:
        """Bluesky finds self.bluesky, (id, text), for the event of the conjecture; Hacker News finds nothing."""
        if "searchPosts" in url:
            return {"posts": [{"uri": f"at://did:1/app.bsky.feed.post/{key}", "author": {"did": "did:1", "handle": "eve.org"},
                               "record": {"text": said, "createdAt": f"{TODAY}T05:00:00Z"}} for key, said in self.bluesky if "conjecture" in url]}
        return {"profiles": [{"did": "did:1", "description": "Number theorist"}]} if "getProfiles" in url else {"hits": []}

    def look(self, x_token: str = "") -> radar.Radar:
        with quiet():
            return radar.run(2, x_token=x_token)

    def test_news_is_grouped_by_event_and_one_outlet_alone_is_not_confirmed(self) -> None:
        found = self.look()
        self.assertEqual([(n["headline"], n["confirmed"], len(n["sources"])) for n in found.news],
                         [("OpenAI hosts a workshop.", True, 2), ("A conjecture is claimed to fall.", False, 1)])
        self.assertEqual(len(found.errors), 1)
        self.assertIn("Broken", found.errors[0])
        text = radar.report(found)
        self.assertIn("A conjecture is claimed to fall.** (one source only, not confirmed)", text)
        asked = len(self.asked)
        self.assertEqual((self.look().news, len(self.asked)), ([], asked))  # nothing is asked about twice

    def test_a_page_that_the_index_has_is_no_news(self) -> None:
        self.add("web/p", discussion=[{"kind": "web", "url": "https://lab.org/workshop", "title": "W", "added": "2026-12-01"}])
        self.look()
        self.assertEqual(self.asked.count("radar_news"), 3)

    def test_x_is_read_only_with_a_token_within_its_limit_and_its_text_is_not_reported(self) -> None:
        self.look()
        self.assertEqual(self.x_reads, [])
        store.conn().execute("TRUNCATE open_index.tasks")
        self.answers["radar_digest"] = lambda i: {"keep": [{"reports": [r["i"] for r in i["reports"] if r["where"].startswith("X, @ann")], "headline": "Ann reports.", "search": "Ann"}]}
        found = self.look("token")
        self.assertEqual(self.x_reads, [20, 10])  # the news, then the reactions to its first event
        text = radar.report(found)
        self.assertIn("https://x.com/ann/status/7", text)
        self.assertNotIn("refuted", text)

    def test_reactions_are_quoted_and_followed_after_the_day_of_the_news(self) -> None:
        self.bluesky = [("1", "There is a gap in section 3."), ("2", "Wow!")]
        found = self.look()
        self.assertEqual([[r["quote"] for r in n["reactions"]] for n in found.news], [[], ["There is a gap in section 3."]])
        self.assertIn("  - Reaction: Bluesky, @eve.org, " + f"{TODAY}: “There is a gap in section 3.” <https://bsky.app/profile/eve.org/post/1>", radar.report(found))
        self.bluesky.append(("3", "The gap is closed."))
        found = self.look()
        self.assertEqual([(e["headline"], [r["quote"] for r in e["reactions"]]) for e in found.earlier], [("A conjecture is claimed to fall.", ["The gap is closed."])])
        self.assertIn("## New reactions to earlier news", radar.report(found))
        asked = len(self.asked)
        self.assertEqual((self.look().earlier, len(self.asked)), ([], asked))
        store.conn().execute("UPDATE open_index.tasks SET created_at = now() - interval '8 days' WHERE kind = 'llm:radar-event'")
        self.bluesky.append(("4", "Another gap."))
        self.assertEqual(self.look().earlier, [])

    def test_a_reaction_with_an_invented_quote_is_not_reported(self) -> None:
        self.bluesky = [("1", "There is a gap in section 3.")]
        self.answers["radar_reactions"] = lambda i: {"keep": [{"i": 0, "quote": "The proof is wrong."}]}
        self.assertEqual([n["reactions"] for n in self.look().news], [[], []])

    def test_an_event_can_be_followed_by_hand(self) -> None:
        self.bluesky = [("1", "There is a gap in section 3.")]
        with quiet():
            found = radar.run(2, follow="conjecture of Doe")
        self.assertEqual([e["headline"] for e in found.earlier], ["conjecture of Doe"])

    def papers(self) -> None:
        self.add("physics-commons/PC-1", title="The crumpling law of confined elastic sheets", domain="cond-mat.soft",
                 problem={"statement": "Prove a lower bound for a crumpled confined elastic sheet.", "status": "open"})
        self.add("physics-commons/PC-2", title="Unrelated", domain="hep-th", problem={"statement": "Classify the vacua.", "status": "open"})
        self.add("arxiv/2612.00001", title="Lower bounds for confined elastic sheets", authors=["Ada Quill"], domain="math.AP",
                 published=TODAY.isoformat(), summary="A crumpled sheet in a small ball needs energy.")
        self.add("arxiv/2612.00002", title="Another paper", authors=["Bo Wu"], domain="math.NT", published=TODAY.isoformat(), summary="On primes.")
        self.answers["radar_pairs"] = lambda i: {"relation": "progress", "paper_quote": "Lower bounds for confined", "problem_quote": "Prove a lower bound", "why": "Same sheet."}
        self.answers["radar_doubt"] = lambda i: {"holds": True, "objection": "The bound is weaker."}

    def test_a_paper_meets_an_open_problem_of_another_field(self) -> None:
        self.papers()
        [pair] = self.look().pairs
        self.assertEqual((pair["paper"]["id"], pair["problem"]["id"], pair["relation"]), ("arxiv/2612.00001", "physics-commons/PC-1", "progress"))
        self.assertEqual((self.asked.count("radar_pairs"), self.asked.count("radar_doubt")), (1, 1))

    def test_a_pair_is_dropped_when_refuted_misquoted_or_linked_already(self) -> None:
        self.papers()
        self.answers["radar_doubt"] = lambda i: {"holds": False, "objection": "Another sheet."}
        self.assertEqual(self.look().pairs, [])
        store.conn().execute("TRUNCATE open_index.tasks")
        self.answers["radar_pairs"] = lambda i: {"relation": "settles", "paper_quote": "We settle the crumpling law", "problem_quote": "Prove a lower bound", "why": "It says so."}
        self.assertEqual(self.look().pairs, [])
        store.conn().execute("TRUNCATE open_index.tasks")
        store.conn().execute("INSERT INTO open_index.citations (citing_key, citing_id, cited_id, extractor) VALUES ('arxiv/2612.00001', 'arxiv/2612.00001', 'physics-commons/PC-1', 't')")
        self.asked.clear()
        self.look()
        self.assertNotIn("radar_pairs", self.asked)

    def test_an_empty_balance_is_not_hidden(self) -> None:
        with patch.object(deepseek, "chat", side_effect=deepseek.Refused("HTTP 402")), self.assertRaises(deepseek.Refused):
            self.look()

    def test_a_feed_sent_compressed_is_read(self) -> None:
        with patch.object(SB, "get", return_value=gzip.compress(b"<rss/>")):
            self.assertEqual(feeds.fetch_feed("https://e.org"), b"<rss/>")
