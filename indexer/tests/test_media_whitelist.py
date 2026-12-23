"""Unit tests for curated media/podcast/conference whitelist enforcement."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

INDEXER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INDEXER_DIR))

import delphi.index.discuss as discuss_mod
import delphi.sources as S
import index
from delphi.core.constants import DATA
from delphi.responses.hubs import load_youtube
from delphi.sources.media_whitelist import (
    DEFAULT_WHITELIST_PATH,
    check_media_link,
    extract_youtube_channel,
    load_media_whitelist,
)


class MediaWhitelistRegistryTests(unittest.TestCase):
    def test_whitelist_json_is_valid_and_synced_with_hubs(self) -> None:
        wl = load_media_whitelist(DEFAULT_WHITELIST_PATH)
        self.assertGreaterEqual(len(wl.youtube_channels), 45)
        self.assertGreaterEqual(len(wl.podcasts), 8)
        self.assertGreaterEqual(len(wl.conference_hosts), 30)

        hubs = json.loads((DATA / "hubs.json").read_text(encoding="utf-8"))
        for ch in hubs["youtube"]:
            cid = ch["channel_id"]
            self.assertIn(cid, wl.yt_by_id, f"hubs.json channel {ch['name']} ({cid}) missing from media_whitelist.json")

        pollable = load_youtube(DEFAULT_WHITELIST_PATH)
        self.assertGreaterEqual(len(pollable), 25)
        self.assertIn("UCShHFwKyhcDo3g7hr4f1R8A", {c["channel_id"] for c in pollable})
        self.assertIn("UCMLtBahI5DMrt0NPvDSoIRQ", {c["channel_id"] for c in pollable})

    def test_extract_youtube_channel_from_oembed_and_html(self) -> None:
        cid, handle = extract_youtube_channel(
            page='<html>"channelId":"UC8aRaZ6_0weiS50pvCmo0pw"</html>',
            oembed={"author_url": "https://www.youtube.com/@videosfromIAS"},
        )
        self.assertEqual(cid, "UC8aRaZ6_0weiS50pvCmo0pw")
        self.assertEqual(handle, "@videosfromias")

        cid2, handle2 = extract_youtube_channel(
            page="",
            oembed={"author_url": "https://www.youtube.com/channel/UCCGfqB7qtWIktmPyf5UMcbw"},
        )
        self.assertEqual(cid2, "UCCGfqB7qtWIktmPyf5UMcbw")
        self.assertEqual(handle2, "")


class MediaWhitelistVerdictTests(unittest.TestCase):
    def test_whitelisted_youtube_passes_by_id_or_handle(self) -> None:
        v1 = check_media_link(
            "https://www.youtube.com/watch?v=YcDPWzjuG7A",
            link={"author": "Institute for Advanced Study"},
            channel_id="UC8aRaZ6_0weiS50pvCmo0pw",
        )
        self.assertTrue(v1.allowed)
        self.assertTrue(v1.gated)
        self.assertEqual(v1.tier, "institute")

        v2 = check_media_link(
            "https://youtu.be/abc123",
            link={"author": "Terence Tao"},
            channel_handle="@TerenceTao27",
        )
        self.assertTrue(v2.allowed)
        self.assertEqual(v2.tier, "researcher")

    def test_unlisted_and_spoofed_youtube_rejected(self) -> None:
        v_slop = check_media_link(
            "https://www.youtube.com/watch?v=aiSlop123",
            link={"author": "AI Hype Daily"},
            channel_id="UC0000000000000000000000",
            channel_handle="@aihypedaily",
        )
        self.assertFalse(v_slop.allowed)
        self.assertTrue(v_slop.gated)
        self.assertIn("media_whitelist.json", v_slop.reason)

        # Spoofing a researcher's display name on an unlisted channel must fail.
        v_spoof = check_media_link(
            "https://www.youtube.com/watch?v=fake123",
            link={"author": "Terence Tao"},
            channel_handle="@fake_ai_hype_channel",
        )
        self.assertFalse(v_spoof.allowed)

        # Unverified YouTube URL without resolved ID/handle must fail in strict mode.
        v_unverified = check_media_link(
            "https://www.youtube.com/watch?v=noMeta123",
            link={"author": "Terence Tao"},
            strict_youtube_identity=True,
        )
        self.assertFalse(v_unverified.allowed)

    def test_podcasts_and_other_gated_platforms(self) -> None:
        v_bad_spotify = check_media_link(
            "https://open.spotify.com/episode/randomAiHype",
            link={"title": "AGI SOLVED EVERYTHING!!", "author": "Random Crypto Bro"},
        )
        self.assertFalse(v_bad_spotify.allowed)

        v_bad_tiktok = check_media_link("https://www.tiktok.com/@aihype/video/12345")
        self.assertFalse(v_bad_tiktok.allowed)

        v_good_podcast = check_media_link(
            "https://open.spotify.com/episode/12345",
            link={"title": "Episode 5: The Joy of Why on AI Proofs", "site": "The Joy of Why"},
        )
        self.assertTrue(v_good_podcast.allowed)
        self.assertEqual(v_good_podcast.category, "podcast")

        v_dedicated = check_media_link("https://www.dwarkesh.com/p/terence-tao")
        self.assertTrue(v_dedicated.allowed)
        self.assertEqual(v_dedicated.category, "podcast")

    def test_conference_and_talk_gating(self) -> None:
        v_kitp = check_media_link(
            "https://online.kitp.ucsb.edu/online/physicsai-m26/lu/",
            response_type="talk",
        )
        self.assertTrue(v_kitp.allowed)
        self.assertEqual(v_kitp.tier, "institute")

        v_edu = check_media_link(
            "https://math.stanford.edu/seminars/ai-proofs-2026",
            response_type="talk",
        )
        self.assertTrue(v_edu.allowed)
        self.assertEqual(v_edu.tier, "academic")

        v_unlisted_conf = check_media_link(
            "https://super-ai-summit.biz/talks/agi-math",
            response_type="talk",
        )
        self.assertFalse(v_unlisted_conf.allowed)
        self.assertEqual(v_unlisted_conf.category, "conference")

    def test_non_media_links_are_not_gated(self) -> None:
        for url in (
            "https://arxiv.org/abs/2612.00001",
            "https://mathoverflow.net/questions/519718/example",
            "https://x.com/tao/status/12345",
            "https://terrytao.wordpress.com/2026/12/01/post/",
        ):
            v = check_media_link(url)
            self.assertTrue(v.allowed)
            self.assertFalse(v.gated)


class DiscussWhitelistCLITests(unittest.TestCase):
    def setUp(self) -> None:
        self.entries: dict[str, dict] = {
            "web/k": {"source": "web", "key": "k", "title": "Claim", "url": "https://e.org/k", "added": "2026-12-01"},
        }
        self._p = patch.multiple(
            discuss_mod,
            read_entry=lambda rid: (rid, json.loads(json.dumps(self.entries[rid]))) if rid in self.entries else None,
            save=lambda rid, e: self.entries.__setitem__(rid, json.loads(json.dumps(e))),
            load=lambda where="true", params=(): [(k, json.loads(json.dumps(v))) for k, v in self.entries.items()],
        )
        self._p.start()

    def tearDown(self) -> None:
        self._p.stop()

    def _run_discuss(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), patch.object(index.CC, "github_token", return_value=None):
            rc = index.main(["discuss", *argv])
        return rc, out.getvalue(), err.getvalue()

    def test_unlisted_youtube_blocked_by_default_and_allowed_with_flag(self) -> None:
        bad_link = {"kind": "web", "url": "https://www.youtube.com/watch?v=slop123", "title": "AI Broke Math!!", "author": "AI Hype Bro", "site": "YouTube"}
        bad_meta = {"channel_id": "UC9999999999999999999999", "channel_handle": "@aihypebro"}
        with patch.object(S, "discussion_link_with_meta", return_value=(bad_link, bad_meta)):
            rc, _out, err = self._run_discuss("web/k", "https://www.youtube.com/watch?v=slop123")
        self.assertEqual(rc, 0)
        self.assertIn("unlisted YouTube channel", err)
        self.assertEqual(self.entries["web/k"].get("discussion") or [], [])

        # Explicit editor override allows a vetted one-off interview/talk.
        with patch.object(S, "discussion_link_with_meta", return_value=(bad_link, bad_meta)):
            rc2, out2, _err2 = self._run_discuss("web/k", "https://www.youtube.com/watch?v=slop123", "--allow-unlisted")
        self.assertEqual(rc2, 0)
        self.assertIn("AI Hype Bro", out2)
        self.assertEqual(len(self.entries["web/k"]["discussion"]), 1)

    def test_source_error_fallback_cannot_bypass_youtube_whitelist(self) -> None:
        with patch.object(S, "discussion_link_with_meta", side_effect=S.SourceError("429")):
            rc, _out, err = self._run_discuss(
                "web/k",
                "https://www.youtube.com/watch?v=blocked429",
                "--title", "Spoofed",
                "--author", "Terence Tao",
            )
        self.assertEqual(rc, 0)
        self.assertIn("unlisted YouTube channel", err)
        self.assertEqual(self.entries["web/k"].get("discussion") or [], [])

    def test_whitelisted_youtube_attaches_cleanly(self) -> None:
        good_link = {"kind": "web", "url": "https://www.youtube.com/watch?v=YcDPWzjuG7A", "title": "IAS Talk", "author": "Institute for Advanced Study", "site": "YouTube"}
        good_meta = {"channel_id": "UC8aRaZ6_0weiS50pvCmo0pw", "channel_handle": "@videosfromias"}
        with patch.object(S, "discussion_link_with_meta", return_value=(good_link, good_meta)):
            rc, out, err = self._run_discuss("web/k", "https://www.youtube.com/watch?v=YcDPWzjuG7A")
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertIn("IAS Talk", out)
        self.assertEqual(len(self.entries["web/k"]["discussion"]), 1)


if __name__ == "__main__":
    unittest.main()
