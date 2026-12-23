"""Tests for x_candidates.py, offline: the X API is stubbed."""

import io
import os
import unittest
import urllib.request
from contextlib import redirect_stdout
from unittest.mock import patch

import x_candidates as X
import delphi.responses.x_queries as XQ
import delphi.responses.x_run as XR
import datetime
import json
import time
import delphi.responses.x_strategies as XS
import delphi.sources.base as SB

ENTRIES = [
    {"source": "openai-math", "key": "The-Unique-Games-Theorem", "title": "The Unique Games Theorem",
     "url": "https://github.com/openai/math/tree/main/preprints/The-Unique-Games-Theorem-September-23-2026"},
    {"source": "lean", "key": "anthropics__formal-math__eth", "title": "A 2^o(n) Time Algorithm for 3-SAT",
     "url": "https://github.com/anthropics/formal-math/tree/main/eth"},
    {"source": "lean", "key": "anthropics__formal-math__3sum-apsp", "title": "3SUM and APSP",
     "url": "https://github.com/anthropics/formal-math/tree/main/3sum-apsp",
     "discussion": [{"kind": "x", "url": "https://x.com/old/status/7"}]},
    {"source": "hexagon", "key": "2610.00577", "title": "A 2^o(n) Time Algorithm for 3-SAT", "url": "https://hexagonmath.org/abs/2610.00577v1"},
]


def reply(*tweets):
    users = [{"id": "u1", "name": "Ada Prof", "username": "ada", "description": "Professor of mathematics, Some University",
              "public_metrics": {"followers_count": 900}},
             {"id": "u2", "name": "Hype", "username": "hype", "description": "AI news daily", "public_metrics": {"followers_count": 90000}}]
    return {"data": list(tweets), "includes": {"users": users}}


def tweet(i, author="u1", urls=(), retweet=False):
    t = {"id": str(i), "author_id": author, "text": f"post {i}", "created_at": "2026-11-02T10:00:00.000Z",
         "entities": {"urls": [{"expanded_url": u} for u in urls]}}
    if retweet:
        t["referenced_tweets"] = [{"type": "retweeted", "id": "1"}]
    return t


class Matching(unittest.TestCase):
    def setUp(self):
        self.r = XS.Records(ENTRIES)

    def test_a_link_names_its_record_by_folder_mirror_or_url(self):
        self.assertEqual(self.r.linked("https://github.com/openai/math/blob/main/preprints/The-Unique-Games-Theorem-September-23-2026/paper.pdf"),
                         "openai-math/The-Unique-Games-Theorem")
        self.assertEqual(self.r.linked("https://mathcommunity.github.io/oai-math-revised/papers/The-Unique-Games-Theorem-September-23-2026/"),
                         "openai-math/The-Unique-Games-Theorem")
        self.assertEqual(self.r.linked("https://github.com/anthropics/formal-math/blob/main/eth/paper.pdf"), "lean/anthropics__formal-math__eth")
        self.assertEqual(self.r.linked("https://hexagonmath.org/abs/2610.00577v2"), "hexagon/2610.00577")
        self.assertIsNone(self.r.linked("https://github.com/anthropics/formal-math/tree/main/ethics"))
        self.assertIsNone(self.r.linked("https://example.com/news"))

    def test_posts_take_the_query_s_records_and_their_links_and_skip_retweets(self):
        got = XS.x_api_posts(reply(tweet(1, urls=["https://github.com/anthropics/formal-math/tree/main/eth"]), tweet(2, retweet=True), tweet(3, "u2")),
                      ["openai-math/The-Unique-Games-Theorem"], self.r)
        self.assertEqual([p["id"] for p in got], ["1", "3"])
        self.assertEqual(got[0]["records"], ["openai-math/The-Unique-Games-Theorem", "lean/anthropics__formal-math__eth"])
        self.assertTrue(got[0]["researcher"])
        self.assertFalse(got[1]["researcher"])
        self.assertEqual(got[0]["url"], "https://x.com/ada/status/1")


class Run(unittest.TestCase):
    def test_report_has_commands_leaves_out_attached_posts_and_survives_a_failed_query(self):
        calls = []

        def search(query, start, n, token):
            calls.append(query)
            if len(calls) == 2:
                raise SB.SourceError("X API HTTP 429")
            return reply(tweet(5, urls=["https://github.com/anthropics/formal-math/tree/main/3sum-apsp"]), tweet(7))

        out = io.StringIO()
        with patch.dict(os.environ, {"X_BEARER_TOKEN": "t"}), patch.object(XR, "lab_entries", return_value=ENTRIES), patch.object(XR, "citation_counts", return_value={}), \
                patch.object(XR, "x_api_search", search), redirect_stdout(out):
            self.assertEqual(X.main(["--days", "3"]), 0)
        text = out.getvalue()
        self.assertEqual(len(calls), len(XQ.QUERIES))
        self.assertIn("python3 indexer/index.py discuss lean/anthropics__formal-math__3sum-apsp https://x.com/ada/status/5", text)
        self.assertNotIn("status/7`", text)  # already attached
        self.assertIn("Not searched: X API HTTP 429", text)

    def test_no_token_no_search(self):
        with patch.dict(os.environ, {"X_BEARER_TOKEN": "", "XAI_API_KEY": ""}), \
                patch.object(XR, "x_api_search", side_effect=AssertionError("searched")), \
                patch.object(XR, "xai_search", side_effect=AssertionError("xai searched")):
            self.assertEqual(X.main([]), 2)

    def test_dynamic_queries_prioritize_undiscussed_cited_and_recent_records(self):
        entries = [
            *ENTRIES,
            {"source": "openai-math", "key": "The-abc-conjecture", "title": "The abc conjecture",
             "published": "2026-12-11", "family": "383",
             "url": "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-December-11-2026"},
            {"source": "openai-math", "key": "The-abc-conjecture-v2", "title": "The abc conjecture (v2)",
             "published": "2026-12-12", "family": "383",
             "url": "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-v2"},
            {"source": "openai-math", "key": "Arithmetic-tensor-geometry", "title": "Arithmetic tensor geometry",
             "published": "2026-12-11", "family": "381",
             "url": "https://github.com/openai/math/tree/main/preprints/Arithmetic-tensor-geometry-December-11-2026"},
        ]
        qs = XQ.dynamic_queries(entries, citations={"openai-math/Arithmetic-tensor-geometry": 72, "openai-math/The-abc-conjecture": 47},
                               since=datetime.date(2026, 11, 20), limit=5)
        rids = [rids[0] for _, rids in qs]
        self.assertEqual(rids, ["openai-math/Arithmetic-tensor-geometry", "openai-math/The-abc-conjecture"])
        self.assertIn('"abc conjecture"', qs[1][0])

    def test_xai_backend_verifies_oembed_and_filters_known_and_bots(self):
        entries = [
            *ENTRIES,
            {"source": "openai-math", "key": "The-abc-conjecture", "title": "The abc conjecture",
             "published": "2026-12-11", "family": "383",
             "url": "https://github.com/openai/math/tree/main/preprints/The-abc-conjecture-December-11-2026"},
        ]
        reply = {
            "output": [{
                "type": "message",
                "content": [{
                    "type": "output_text",
                    "text": (
                        "https://x.com/ada/status/101 | Professor of Mathematics at MIT\n"
                        "https://x.com/grok/status/102 | AI bot\n"
                        "https://x.com/old/status/7 | Already attached\n"
                    ),
                    "annotations": [{"url": "https://x.com/i/status/103"}],
                }],
            }]
        }
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()

        def fake_verify(sid):
            if sid == "101":
                return {"id": "101", "url": "https://x.com/ada/status/101", "author": "Ada Prof", "handle": "ada",
                        "date": today, "text": "Verified OpenAI abc Lean proof", "links": []}
            if sid == "102":
                return {"id": "102", "url": "https://x.com/grok/status/102", "author": "Grok", "handle": "grok",
                        "date": today, "text": "bot reply", "links": []}
            return None  # 103 deleted/invalid

        out = io.StringIO()
        with patch.dict(os.environ, {"X_BEARER_TOKEN": "", "XAI_API_KEY": "xai-test"}), \
                patch.object(XR, "lab_entries", return_value=entries), \
                patch.object(XR, "xai_search", return_value=reply), \
                patch.object(XR, "verify_oembed", fake_verify), redirect_stdout(out):
            rc = X.main(["--record", "openai-math/The-abc-conjecture", "--days", "10"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("(xai backend)", text)
        self.assertIn("python3 indexer/index.py discuss openai-math/The-abc-conjecture https://x.com/ada/status/101", text)
        self.assertIn("bio suggests a researcher", text)
        self.assertNotIn("status/102", text)
        self.assertNotIn("status/103", text)
        self.assertNotIn("status/7`", text)

    def test_approved_handles_and_retweet_dedup_and_silent_429_retry(self):
        handles = XS.approved_handles([
            {"discussion": [{"url": "https://x.com/wtgowers/status/1"}, {"url": "https://x.com/grok/status/2"}, {"url": "https://x.com/WTGowers/status/3"}]},
            {"discussion": [{"url": "https://x.com/AlexKontorovich/status/4"}]},
        ])
        self.assertEqual(handles, ["AlexKontorovich", "wtgowers"])

        orig = {"id": "100", "text": "An extraordinary proof of the abc conjecture verified cleanly in Lean 4 https://t.co/aaa"}
        rt = {"id": "200", "text": "An extraordinary proof of the abc conjecture verified cleanly in Lean 4 https://t.co/bbb"}
        kept = XS.deduplicate_retweets([rt, orig])
        self.assertEqual([p["id"] for p in kept], ["100"])

        calls = []

        class _Resp:
            def __init__(self, body):
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps(self._body).encode()

        def fake_urlopen(req, timeout=90):
            calls.append(json.loads(req.data.decode()))
            if len(calls) == 1:
                return _Resp({"output": [{"type": "message", "content": [{"type": "output_text", "text": "Unable to fetch due to rate limit (error 429)."}]}]})
            return _Resp({"output": [{"type": "message", "content": [{"type": "output_text", "text": "https://x.com/wtgowers/status/999 | mathematician"}]}]})

        with patch.object(urllib.request, "urlopen", fake_urlopen), patch.object(time, "sleep"):
            got = XS.xai_search("prompt", datetime.date(2026, 12, 18), datetime.date(2026, 12, 20), "key", allowed_handles=["wtgowers"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["tools"][0]["allowed_x_handles"], ["wtgowers"])
        ids, _ = XS.extract_xai_status_ids(got)
        self.assertEqual(ids, ["999"])

    def test_bsd_family_386_query_covers_all_four_papers(self) -> None:
        bsd = [rids for q, rids in XQ.QUERIES if "Birch and Swinnerton-Dyer" in q]
        self.assertEqual(len(bsd), 1)
        self.assertEqual(
            set(bsd[0]),
            {
                "openai-math/On-the-Birch-and-Swinnerton-Dyer-Conjecture-for-elliptic-curves-over-Q",
                "openai-math/Finiteness-of-Tate-Shafarevich-groups-of-abelian-varieties-over-number-fields",
                "openai-math/The-Riemann-hypothesis-for-elliptic-curves-over-Q-and-their-symmetric-powers",
                "openai-math/The-Tate-conjecture-for-divisors-in-positive-characteristic",
            },
        )


if __name__ == "__main__":
    unittest.main()
