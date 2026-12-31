#!/usr/bin/env python3
"""Tests for the durable metadata task queue and arXiv worker."""

from __future__ import annotations

import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import patch


import delphi.tasks as tasks
from tests import test_index
from delphi.db.store import Ref
import delphi.db.store as store
import delphi.index.build as build_mod
import delphi.sources as S
import delphi.sources.base as SB


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


ARXIV_ERROR_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/api/errors#temporary_error</id>
    <title>Error</title>
    <summary>temporary backend failure</summary>
  </entry>
</feed>
"""

ARXIV_OK_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
  <opensearch:totalResults>1</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2601.00001v1</id>
    <title>A paper</title>
    <summary>Abstract text.</summary>
    <published>2026-01-01T00:00:00Z</published>
    <updated>2026-01-02T00:00:00Z</updated>
    <author><name>Ada Lovelace</name></author>
    <arxiv:primary_category term="math.NT"/>
    <category term="math.NT"/>
    <arxiv:doi>10.1000/recovered</arxiv:doi>
    <arxiv:journal_ref>Recovered J. 5 (2026)</arxiv:journal_ref>
  </entry>
</feed>
"""


class MetadataTasks(test_index.Stored):
    def setUp(self) -> None:
        super().setUp()
        store.conn().execute("TRUNCATE open_index.tasks")

    def add(self, rid: str = "arxiv/2601.00001", **fields) -> dict:
        source, key = rid.split("/", 1)
        entry = {"source": source, "key": key, "url": f"https://example.org/{key}", "title": "A paper", **fields}
        store.save(Ref(rid), entry)
        store.upsert_record(store.conn().cursor(), build_mod.to_item(entry))
        return entry

    def task(self, rid: str = "arxiv/2601.00001"):
        return store.conn().execute(
            "SELECT status, attempts, last_error FROM open_index.tasks WHERE kind = 'arxiv_metadata' AND subject = %s",
            [rid],
        ).fetchone()

    def test_insert_trigger_enqueues_only_incomplete_arxiv_entries(self) -> None:
        self.add()
        self.add("web/example")
        self.add("arxiv/2601.00002", doi="10.1000/a", journal_ref="Journal 1 (2026)")
        rows = store.conn().execute("SELECT subject, status FROM open_index.tasks ORDER BY subject").fetchall()
        self.assertEqual(rows, [("arxiv/2601.00001", "queued")])

    def test_worker_updates_entry_and_record_and_is_idempotent(self) -> None:
        self.add()
        fresh = {"2601.00001": {"doi": "10.1000/example", "journal_ref": "Journal 1, 2 (2026)"}}
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=fresh) as fetch:
            self.assertEqual(tasks.work(limit=10, worker="test"), 1)
            fetch.assert_called_once_with(["2601.00001"], batch=200, cache=False)
        _, entry = store.get("arxiv/2601.00001")
        record = store.conn().execute("SELECT record FROM open_index.records WHERE id = 'arxiv/2601.00001'").fetchone()[0]
        self.assertEqual((entry["doi"], entry["journal_ref"]), ("10.1000/example", "Journal 1, 2 (2026)"))
        self.assertEqual((record["doi"], record["journal_ref"]), ("10.1000/example", "Journal 1, 2 (2026)"))
        self.assertEqual(self.task(), ("done", 1, None))
        version = store.get("arxiv/2601.00001")[0].version
        store.conn().execute("UPDATE open_index.tasks SET status = 'queued', completed_at = null")
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=fresh):
            self.assertEqual(tasks.work(limit=10, worker="test"), 0)
        self.assertEqual(store.get("arxiv/2601.00001")[0].version, version)

    def test_time_limits_hold_in_the_transactions_and_never_stay_on_the_connection(self) -> None:
        # The production pooler hands the same connection to the site next.
        limits = "SELECT current_setting('statement_timeout'), current_setting('lock_timeout')"
        before = store.conn().execute(limits).fetchone()
        self.add()
        seen = []
        patch_record = store.patch_record_json

        def spy(cur, *args):
            seen.append(cur.execute(limits).fetchone())
            return patch_record(cur, *args)

        fresh = {"2601.00001": {"doi": "10.1000/example"}}
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=fresh), patch.object(store, "patch_record_json", spy):
            self.assertEqual(tasks.work(limit=10, worker="test"), 1)
        self.assertEqual(seen, [("1min", "10s")])
        self.assertEqual(store.conn().execute(limits).fetchone(), before)

    def test_fetch_failure_backs_off_then_succeeds(self) -> None:
        self.add()
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", side_effect=SB.SourceError("temporary")):
            tasks.work(limit=10, worker="test")
        status, attempts, error = self.task()
        self.assertEqual((status, attempts), ("queued", 1))
        self.assertIn("temporary", error)
        run_after = store.conn().execute("SELECT run_after > now() FROM open_index.tasks").fetchone()[0]
        self.assertTrue(run_after)
        store.conn().execute("UPDATE open_index.tasks SET run_after = now()")
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value={"2601.00001": {"doi": "10.1000/retry"}}):
            self.assertEqual(tasks.work(limit=10, worker="test"), 1)
        self.assertEqual(self.task(), ("done", 2, None))

    def test_last_attempt_marks_task_failed(self) -> None:
        self.add()
        store.conn().execute("UPDATE open_index.tasks SET attempts = %s", [tasks.MAX_ATTEMPTS - 1])
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", side_effect=SB.SourceError("permanent")):
            tasks.work(limit=10, worker="test")
        self.assertEqual(self.task()[0], "failed")
        self.assertEqual(tasks.claim(worker="other"), [])
        self.assertEqual(tasks.enqueue(retry_failed=True), 1)
        self.assertEqual(self.task()[0:2], ("queued", 0))

    def test_expired_lease_can_be_claimed_by_another_worker(self) -> None:
        self.add()
        store.conn().execute(
            "UPDATE open_index.tasks SET status = 'running', attempts = 1, locked_at = now() - interval '1 hour', locked_by = 'old'"
        )
        claimed = tasks.claim(worker="first", lease_seconds=1)
        self.assertEqual([(t.subject, t.attempts) for t in claimed], [("arxiv/2601.00001", 2)])
        self.assertEqual(tasks.claim(worker="second", lease_seconds=1), [])
        store.conn().execute("UPDATE open_index.tasks SET locked_at = now() - interval '1 hour'")
        self.assertEqual(tasks.claim(worker="second", lease_seconds=1)[0].attempts, 3)

    def test_stale_lease_worker_cannot_overwrite_completed_metadata(self) -> None:
        self.add()
        claimed_stale = tasks.claim(worker="stale")
        self.assertEqual([(t.subject, t.attempts) for t in claimed_stale], [("arxiv/2601.00001", 1)])
        store.conn().execute("UPDATE open_index.tasks SET locked_at = now() - interval '1 hour'")
        newer = {"2601.00001": {"doi": "10.1000/newer", "journal_ref": "New Journal 2 (2026)"}}
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=newer):
            self.assertEqual(tasks.work(limit=10, worker="replacement"), 1)
        ref_after_new, entry_after_new = store.get("arxiv/2601.00001")
        self.assertEqual(self.task(), ("done", 2, None))

        stale = {"2601.00001": {"doi": "10.1000/stale", "journal_ref": "Stale Journal 1 (2026)"}}
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=stale):
            self.assertEqual(tasks._process(claimed_stale, worker="stale"), 0)

        ref_final, entry_final = store.get("arxiv/2601.00001")
        record_final = store.conn().execute(
            "SELECT record FROM open_index.records WHERE id = 'arxiv/2601.00001'"
        ).fetchone()[0]
        self.assertEqual(ref_final.version, ref_after_new.version)
        self.assertEqual((entry_final["doi"], entry_final["journal_ref"]), ("10.1000/newer", "New Journal 2 (2026)"))
        self.assertEqual((record_final["doi"], record_final["journal_ref"]), ("10.1000/newer", "New Journal 2 (2026)"))
        self.assertEqual(entry_final, entry_after_new)
        self.assertEqual(self.task(), ("done", 2, None))

    def test_expired_and_reclaimed_leases_cannot_write_metadata(self) -> None:
        self.add()
        claimed_stale = tasks.claim(worker="stale")
        store.conn().execute("UPDATE open_index.tasks SET locked_at = now() - interval '1 hour'")

        # Lease expired before anyone else reclaimed it: writes are still fenced off.
        stale = {"2601.00001": {"doi": "10.1000/expired", "journal_ref": "Expired 1 (2026)"}}
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=stale):
            self.assertEqual(tasks._process(claimed_stale, worker="stale"), 0)
        _, entry = store.get("arxiv/2601.00001")
        record = store.conn().execute(
            "SELECT record FROM open_index.records WHERE id = 'arxiv/2601.00001'"
        ).fetchone()[0]
        self.assertNotIn("doi", entry)
        self.assertNotIn("doi", record)
        self.assertEqual(self.task(), ("running", 1, None))

        # Reclaimed by another worker while still running: stale worker cannot patch or finish it.
        claimed_active = tasks.claim(worker="active")
        self.assertEqual([(t.subject, t.attempts) for t in claimed_active], [("arxiv/2601.00001", 2)])
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=stale):
            self.assertEqual(tasks._process(claimed_stale, worker="stale"), 0)
        row = store.conn().execute(
            "SELECT status, attempts, locked_by FROM open_index.tasks WHERE subject = 'arxiv/2601.00001'"
        ).fetchone()
        self.assertEqual(row, ("running", 2, "active"))

        # Even if the same worker ID reclaims on a later attempt, the earlier Task cannot write.
        store.conn().execute("UPDATE open_index.tasks SET locked_at = now() - interval '1 hour'")
        claimed_same = tasks.claim(worker="stale")
        self.assertEqual(claimed_same[0].attempts, 3)
        with patch.object(S.BY_NAME["arxiv"], "fetch_many", return_value=stale):
            self.assertEqual(tasks._process(claimed_stale, worker="stale"), 0)
        _, entry = store.get("arxiv/2601.00001")
        self.assertNotIn("doi", entry)
        self.assertEqual(self.task(), ("running", 3, None))

    def test_transient_http_200_arxiv_error_feed_recovers_on_retry(self) -> None:
        self.add()
        responses = [_FakeResponse(ARXIV_ERROR_FEED), _FakeResponse(ARXIV_OK_FEED)]
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(SB, "CACHE", Path(tmp)), \
             patch.dict(SB.DELAY, {"export.arxiv.org": 0.0}), \
             patch.dict(SB._last_hit, {}, clear=True), \
             patch.object(urllib.request, "urlopen", side_effect=responses) as urlopen:
            self.assertEqual(tasks.work(limit=10, worker="test"), 0)
            status, attempts, error = self.task()
            self.assertEqual((status, attempts), ("queued", 1))
            self.assertIn("arXiv API error", error)
            self.assertEqual(urlopen.call_count, 1)

            store.conn().execute("UPDATE open_index.tasks SET run_after = now()")
            self.assertEqual(tasks.work(limit=10, worker="test"), 1)
            self.assertEqual(urlopen.call_count, 2)

        _, entry = store.get("arxiv/2601.00001")
        record = store.conn().execute(
            "SELECT record FROM open_index.records WHERE id = 'arxiv/2601.00001'"
        ).fetchone()[0]
        self.assertEqual((entry["doi"], entry["journal_ref"]), ("10.1000/recovered", "Recovered J. 5 (2026)"))
        self.assertEqual((record["doi"], record["journal_ref"]), ("10.1000/recovered", "Recovered J. 5 (2026)"))
        self.assertEqual(self.task(), ("done", 2, None))

    def test_arxiv_cached_fetch_many_invalidates_http_200_error_feed(self) -> None:
        responses = [_FakeResponse(ARXIV_ERROR_FEED), _FakeResponse(ARXIV_OK_FEED)]
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(SB, "CACHE", Path(tmp)), \
             patch.dict(SB.DELAY, {"export.arxiv.org": 0.0}), \
             patch.dict(SB._last_hit, {}, clear=True), \
             patch.object(urllib.request, "urlopen", side_effect=responses) as urlopen:
            with self.assertRaises(SB.SourceError):
                S.BY_NAME["arxiv"].fetch_many(["2601.00001"], cache=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertEqual(urlopen.call_count, 1)

            recovered = S.BY_NAME["arxiv"].fetch_many(["2601.00001"], cache=True)
            self.assertEqual(urlopen.call_count, 2)
            self.assertEqual(recovered["2601.00001"]["doi"], "10.1000/recovered")

            # Valid feed is cached on subsequent calls when cache=True.
            cached = S.BY_NAME["arxiv"].fetch_many(["2601.00001"], cache=True)
            self.assertEqual(urlopen.call_count, 2)
            self.assertEqual(cached["2601.00001"]["journal_ref"], "Recovered J. 5 (2026)")


if __name__ == "__main__":
    import unittest
    unittest.main()
