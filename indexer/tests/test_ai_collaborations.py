#!/usr/bin/env python3
"""Offline parser fixtures and local Postgres checks for repository AI collaboration evidence."""

from __future__ import annotations

import atexit
import subprocess
import sys
import unittest
from pathlib import Path

from psycopg.types.json import Jsonb

INDEXER = Path(__file__).resolve().parent.parent
ROOT = INDEXER.parent
sys.path.insert(0, str(INDEXER))
import ai_collaborations as AC  # noqa: E402
import store  # noqa: E402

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
        for _ in range(2):
            self.assertEqual(AC.persist_events(REPO, record_ids, events, ["pr_body", "branch"], {"prs": 1, "commits": 0}), 2)
            self.assertEqual(connection.execute("SELECT count(*) FROM open_index.record_ai_collaborators").fetchone()[0], 2)
        marked = connection.execute(
            "SELECT record_id, agent_label, role, evidence_level FROM open_index.record_ai_collaborators ORDER BY record_id"
        ).fetchall()
        self.assertEqual(marked, [
            (record_id, "Gemini 4 Neon", "prepared", "exact_model") for record_id in sorted(record_ids)
        ])
        self.assertEqual(connection.execute("SELECT prs_scanned FROM open_index.ai_repository_scans WHERE repository = %s", [REPO]).fetchone()[0], 1)
        connection.execute(
            "INSERT INTO open_index.ai_repository_scans (repository, last_scanned_at) VALUES ('example/old', '2026-01-01T00:00:00Z')"
        )
        candidates = AC.candidate_repositories({REPO: record_ids, "example/old": ["app/old"], "example/new": ["app/new"]}, 2)
        self.assertEqual(candidates, ["example/new", "example/old"])


if __name__ == "__main__":
    unittest.main()
