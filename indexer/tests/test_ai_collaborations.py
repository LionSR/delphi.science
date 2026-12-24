#!/usr/bin/env python3
"""Offline parser fixtures and local Postgres checks for repository AI collaboration evidence."""

from __future__ import annotations

import atexit
import io
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from psycopg.types.json import Jsonb

INDEXER = Path(__file__).resolve().parent.parent
ROOT = INDEXER.parent
sys.path.insert(0, str(INDEXER))
import ai_collaborations  # noqa: E402
import delphi.ai_ack.collaborations as AC  # noqa: E402
import delphi.db.store as store  # noqa: E402

_server: subprocess.Popen[str] | None = None
REPO = "lionsr/certifiedgaps"


def pr(number: int, body: str, branch: str, title: str = "Add a certificate") -> dict:
    return {
        "number": number,
        "title": title,
        "body": body,
        "html_url": f"https://github.com/LionSR/CertifiedGaps/pull/{number}",
        "created_at": "2026-12-15T13:15:48Z",
        "merged_at": "2026-12-17T01:34:21Z",
        "head": {"ref": branch},
        "user": {"login": "lm1909"},
    }


def database() -> None:
    global _server
    if _server is None:
        _server = subprocess.Popen(
            ["node", "--experimental-strip-types", "scripts/db.ts"], cwd=ROOT / "site",
            stdout=subprocess.PIPE, text=True,
        )
        atexit.register(_server.terminate)
        url = _server.stdout.readline().strip() if _server.stdout else ""
        if not url.startswith("postgresql://"):
            raise RuntimeError("site/scripts/db.ts did not start")
        store.use(url)


class AiCollaborations(unittest.TestCase):
    def test_pr_body_separates_exact_model_tool_and_roles(self) -> None:
        body = """## Summary

A new certificate.

Work by Claude Code (claude-opus-5-5), run unattended for lm1909.

Re-checked on x86_64 Linux, merged into main 52ddcdc, by a Claude Code agent (Claude Opus 5.5): checks pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
"""
        events = AC.parse_pull_request(pr(136, body, "nightshift/claude-21/blbq-small-seed"), REPO)
        self.assertEqual([(e["agent_label"], e["role"], e["evidence_level"]) for e in events], [
            ("Claude Opus 5.5", "prepared", "exact_model"),
            ("Claude Opus 5.5", "reviewed", "exact_model"),
        ])
        self.assertTrue(all(e["model_id"] == "claude-opus-5.5" for e in events))
        self.assertTrue(all(e["tool_ids"] == ["claude-code"] for e in events))
        self.assertTrue(all(e["contributor"] == "lm1909" for e in events))

    def test_ai_disclosure_keeps_preparation_tool_with_model(self) -> None:
        for number in (141, 144):
            events = AC.parse_pull_request(pr(
                number,
                "*AI disclosure:* This contribution was prepared with Antigravity CLI, Gemini 4 Neon (High).",
                "nightshift/antigravity-05/frustrated-ladder",
            ), REPO)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["model_id"], "gemini-4-neon")
            self.assertEqual(events[0]["tool_ids"], ["antigravity"])
            self.assertEqual(events[0]["role"], "prepared")
            self.assertEqual(events[0]["evidence_level"], "exact_model")

    def test_codex_branch_is_tool_only_integration_evidence(self) -> None:
        events = AC.parse_pull_request(pr(
            186, "## Summary\n- Integrate #141 and #144 without rewriting contributor branches.",
            "codex/max-lutz-certificate-integration-dec17", "Integrate certified model submissions",
        ), REPO)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["agent_label"], "Codex")
        self.assertEqual(events[0]["model_id"], "")
        self.assertEqual(events[0]["tool_ids"], ["codex"])
        self.assertEqual(events[0]["role"], "integrated")
        self.assertEqual(events[0]["evidence_level"], "tool_only")
        self.assertNotIn("gpt", events[0]["raw_evidence"].lower())

    def test_benchmark_mentions_are_not_collaboration_evidence(self) -> None:
        events = AC.parse_pull_request(pr(
            200, "We benchmark Claude Opus 5.5 against Gemini 4 Neon and compare their accuracy.",
            "benchmark/model-comparison",
        ), REPO)
        self.assertEqual(events, [])

    def test_html_template_comments_are_not_disclosures(self) -> None:
        events = AC.parse_pull_request(pr(
            201, "<!-- AI disclosure: If generated with Claude Code, name the exact model here. -->\n\nFix a typo in the documentation.",
            "docs/typo-fix",
        ), REPO)
        self.assertEqual(events, [])

    def test_markdown_disclosure_heading_applies_to_its_paragraphs(self) -> None:
        events = AC.parse_pull_request(pr(
            202, "## AI disclosure\n\nClaude Code (Claude Opus 5.5).\n\n## Summary\n\nAdd a certificate.",
            "nightshift/claude-code/certificate",
        ), REPO)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["model_id"], "claude-opus-5.5")
        self.assertEqual(events[0]["tool_ids"], ["claude-code"])
        self.assertEqual(events[0]["evidence_level"], "exact_model")

    def test_attribution_clauses_have_independent_roles_and_tools(self) -> None:
        events = AC.parse_pull_request(pr(
            203, "AI disclosure: Prepared by Codex; reviewed by Claude Code (Claude Opus 5.5).",
            "nightshift/mixed/certificate",
        ), REPO)
        self.assertEqual([(e["agent_label"], e["role"], e["tool_ids"]) for e in events], [
            ("Codex", "prepared", ["codex"]),
            ("Claude Opus 5.5", "reviewed", ["claude-code"]),
        ])
        tool_only = AC.parse_pull_request(pr(
            204, "AI disclosure: Prepared by Codex; reviewed by Claude Code.", "nightshift/mixed/review",
        ), REPO)
        self.assertEqual([(e["agent_label"], e["role"]) for e in tool_only], [
            ("Codex", "prepared"), ("Claude Code", "reviewed"),
        ])

    def test_all_linked_dry_run_discovers_repositories_without_writes(self) -> None:
        empty_scan = ([], {"pulls": [], "commits": [], "history": False}, {"prs": 0, "commits": 0})
        with (
            mock.patch.object(AC, "linked_repositories", return_value={"example/proof": ["app/proof"]}) as discover,
            mock.patch.object(AC, "candidate_repositories", return_value=["example/proof"]),
            mock.patch.object(AC, "scan_repository", return_value=empty_scan),
            mock.patch.object(AC, "persist_events") as persist,
            mock.patch.object(AC.CC, "github_token", return_value=None),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(ai_collaborations.main(["--all-linked", "--dry-run"]), 0)
        discover.assert_called_once_with("")
        persist.assert_not_called()

    def test_failed_repository_does_not_stop_the_batch(self) -> None:
        empty_scan = ([], {"pulls": [], "commits": [], "history": False}, {"prs": 0, "commits": 0})
        with (
            mock.patch.object(AC, "linked_repositories", return_value={"example/bad": ["app/bad"], "example/good": ["app/good"]}),
            mock.patch.object(AC, "candidate_repositories", return_value=["example/bad", "example/good"]),
            mock.patch.object(AC, "scan_repository", side_effect=[RuntimeError("repository is private"), empty_scan]),
            mock.patch.object(AC, "record_scan_failure") as failure,
            mock.patch.object(AC, "persist_events", return_value=0) as persist,
            mock.patch.object(AC.CC, "github_token", return_value=None),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(ai_collaborations.main(["--all-linked", "--max-repos", "2"]), 1)
        failure.assert_called_once_with("example/bad", "repository is private")
        persist.assert_called_once()

    def test_commit_trailers_and_history_are_generic(self) -> None:
        commit = {
            "sha": "abc123",
            "html_url": "https://github.com/example/proof/commit/abc123",
            "author": {"login": "ada"},
            "commit": {
                "message": "Prove the lemma\n\nCo-authored-by: codex[bot] <12345+codex[bot]@users.noreply.github.com>",
                "author": {"name": "Ada", "date": "2026-12-18T10:00:00Z"},
            },
        }
        events = AC.parse_commit(commit, "example/proof")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["evidence_kind"], "commit_trailer")
        self.assertEqual(events[0]["agent_label"], "Codex")
        self.assertEqual(events[0]["model_id"], "")
        history = AC.parse_history(
            "# Protocol\n\n## History\n\n### Claude verification\n\n2026-12-17 — Reviewed by Claude Code (Claude Opus 5.5).\n\n## Other\n",
            "example/proof", "https://github.com/example/proof/blob/main/AGENTS.md",
        )
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["model_id"], "claude-opus-5.5")
        self.assertEqual(history[0]["role"], "reviewed")
        self.assertEqual(history[0]["disclosed_at"], "2026-12-17")

    def test_bot_trailer_preserves_explicit_model_name(self) -> None:
        commit = {
            "sha": "def456",
            "html_url": "https://github.com/example/proof/commit/def456",
            "author": {"login": "ada"},
            "commit": {
                "message": "Prove lemma\n\nCo-authored-by: Claude Opus 5.5 <123+claude[bot]@users.noreply.github.com>",
                "author": {"name": "Ada", "date": "2026-12-20T10:00:00Z"},
            },
        }
        events = AC.parse_commit(commit, "example/proof")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["model_id"], "claude-opus-5.5")
        self.assertEqual(events[0]["tool_ids"], ["claude-code"])
        self.assertEqual(events[0]["evidence_level"], "exact_model")

    def test_history_requires_explicit_attribution(self) -> None:
        doc = (
            "# Protocol\n\n## History\n\n### 2026-12-20\n\n"
            "Added benchmarks comparing Claude Opus 5.5 against Gemini 4 Neon.\n"
        )
        events = AC.parse_history(doc, "example/proof", "https://github.com/example/proof/blob/main/AGENTS.md")
        self.assertEqual(events, [])

    def test_all_records_linking_a_repo_are_marked_idempotently(self) -> None:
        database()
        connection = store.conn()
        record_ids = ["app/APP-261217-0000", "github/LionSR__CertifiedGaps"]
        for record_id in record_ids:
            source, key = record_id.split("/", 1)
            connection.execute(
                """INSERT INTO open_index.records (id, source, url, title, record, content_hash)
                   VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
                [record_id, source, "https://github.com/LionSR/CertifiedGaps", "Certified gaps",
                 Jsonb({"id": record_id, "source": source, "title": "Certified gaps", "repo": "https://github.com/LionSR/CertifiedGaps"}), key],
            )
        self.assertEqual(AC.linked_repositories(REPO), {REPO: sorted(record_ids)})
        events = AC.parse_pull_request(pr(
            141, "AI disclosure: Prepared with Antigravity CLI, Gemini 4 Neon (High).", "nightshift/antigravity-05/test",
        ), REPO)
        refreshed = {"pulls": ["141"], "commits": [], "history": False}
        for _ in range(2):
            self.assertEqual(AC.persist_events(REPO, record_ids, events, refreshed, {"prs": 1, "commits": 0}), 2)
            self.assertEqual(connection.execute("SELECT count(*) FROM open_index.record_ai_collaborators").fetchone()[0], 2)
        marked = connection.execute(
            "SELECT record_id, agent_label, role, evidence_level FROM open_index.record_ai_collaborators ORDER BY record_id"
        ).fetchall()
        self.assertEqual(marked, [
            (record_id, "Gemini 4 Neon", "prepared", "exact_model") for record_id in sorted(record_ids)
        ])
        self.assertEqual(connection.execute("SELECT prs_scanned FROM open_index.ai_repository_scans WHERE repository = %s", [REPO]).fetchone()[0], 1)

        old_events = AC.parse_pull_request(pr(
            100, "AI disclosure: Prepared by Codex.", "nightshift/older-certificate",
        ), REPO)
        AC.persist_events(REPO, record_ids, old_events, {"pulls": ["100"], "commits": [], "history": False}, {"prs": 1, "commits": 0})
        self.assertEqual(connection.execute("SELECT count(*) FROM open_index.record_ai_collaborators").fetchone()[0], 4)
        AC.persist_events(REPO, record_ids, events, refreshed, {"prs": 1, "commits": 0})
        self.assertEqual(connection.execute("SELECT count(*) FROM open_index.record_ai_collaborators").fetchone()[0], 4)
        AC.persist_events(REPO, record_ids, [], refreshed, {"prs": 1, "commits": 0})
        remaining = connection.execute("SELECT DISTINCT split_part(source_ref, ':', 1) FROM open_index.record_ai_collaborators").fetchall()
        self.assertEqual(remaining, [("100",)])

        connection.execute(
            """INSERT INTO open_index.ai_repository_scans (repository, last_attempt_at, last_scanned_at)
               VALUES ('example/old', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"""
        )
        candidates = AC.candidate_repositories({REPO: record_ids, "example/old": ["app/old"], "example/new": ["app/new"]}, 2)
        self.assertEqual(candidates, ["example/new", "example/old"])
        AC.record_scan_failure("example/broken", "repository is private")
        failed = connection.execute(
            "SELECT consecutive_failures, last_scanned_at FROM open_index.ai_repository_scans WHERE repository = 'example/broken'"
        ).fetchone()
        self.assertEqual(failed, (1, None))
        candidates = AC.candidate_repositories({
            REPO: record_ids, "example/old": ["app/old"], "example/new": ["app/new"], "example/broken": ["app/broken"],
        }, 3, datetime.now(timezone.utc))
        self.assertEqual(candidates, ["example/new", "example/old", REPO])


if __name__ == "__main__":
    unittest.main()
