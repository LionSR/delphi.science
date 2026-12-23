from __future__ import annotations

import unittest

from delphi.batch.curate import (
    apply_ai_models,
    apply_ai_uses,
    apply_problem_prizes,
    apply_problem_statuses,
    apply_stances,
    apply_subjects,
    apply_summaries,
    apply_tags,
    clean_tags,
    problem_patch_for_target,
    validate_problem_statuses,
    validate_subjects,
)
import batch_curate


class BatchCurateTests(unittest.TestCase):
    def test_clean_tags_normalizes_dedupes_and_caps(self) -> None:
        self.assertEqual(
            clean_tags([" Number Theory ", "number-theory", "Lean_4!!", "quantum entanglement", "extra-tag", "sixth"]),
            ["number-theory", "lean-4", "quantum-entanglement", "extra-tag"],
        )
        self.assertEqual(clean_tags(["", "   ", "---"]), [])

    def test_validate_subjects_derives_divisions_and_rejects_unknown(self) -> None:
        valid, invalid = validate_subjects({
            "github/a__b": "cs.CR",
            "github/c__d": "quant-ph",
            "github/e__f": "math.NT",
            "github/bad__code": "not.a.code",
        })
        self.assertEqual(
            valid,
            [
                {"id": "github/a__b", "subject": "cs.CR", "division": "cs"},
                {"id": "github/c__d", "subject": "quant-ph", "division": "physics"},
                {"id": "github/e__f", "subject": "math.NT", "division": "math"},
            ],
        )
        self.assertEqual(invalid, [("github/bad__code", "not.a.code")])

    def test_validate_problem_statuses_filters_non_open_targets(self) -> None:
        valid, skipped = validate_problem_statuses({
            "p/1": {"status": "partial", "reason": "Special cases proved."},
            "p/2": {"status": "open", "reason": "Still open."},
            "p/3": "solved",
            "p/4": "claimed-solved",
            "p/5": "bogus",
        })
        self.assertEqual(
            valid,
            [
                {"id": "p/1", "status": "partial"},
                {"id": "p/3", "status": "solved"},
                {"id": "p/4", "status": "claimed-solved"},
            ],
        )
        self.assertEqual(skipped, [("p/5", "bogus")])

    def test_dry_run_appliers_never_touch_db(self) -> None:
        class FailConn:
            def cursor(self) -> object:
                raise AssertionError("dry_run must not open a cursor")

        conn = FailConn()
        self.assertEqual(apply_subjects(conn, {"a/1": "math.CO", "a/2": "invalid"}, dry_run=True), {"valid": 1, "invalid": 1, "records": 0, "entries": 0})
        self.assertEqual(apply_problem_statuses(conn, {"p/1": "partial", "p/2": "open"}, dry_run=True), {"valid": 1, "skipped": 0, "records": 0, "entries": 0})
        self.assertEqual(apply_problem_prizes(conn, {"p/1": "$500", "p/2": "  "}, dry_run=True), {"valid": 1, "records": 0, "entries": 0})
        self.assertEqual(apply_tags(conn, {"a/1": ["Lean 4", "graph theory"]}, dry_run=True), {"valid": 1, "records": 0, "entries": 0})
        self.assertEqual(apply_summaries(conn, {"a/1": "Short", "a/2": "A concise factual summary describing the problem."}, dry_run=True), {"valid": 1, "records": 0, "entries": 0})
        self.assertEqual(apply_ai_models(conn, {"a/1": ["claude-opus-5.5", "not-a-real-model"], "a/2": ["bogus"]}, dry_run=True), {"valid": 1, "entries": 0, "records": 0, "model_rows": 0})
        self.assertEqual(apply_ai_uses(conn, {"a/1": ["reasoning", "bogus"], "a/2": []}, dry_run=True), {"valid": 2, "nonempty": 1, "records": 0, "entries": 0})

    def test_problem_patch_uses_claimed_solved_boolean(self) -> None:
        self.assertEqual(problem_patch_for_target("claimed-solved"), {"claimed_solved": True})
        self.assertEqual(problem_patch_for_target("partial"), {"status": "partial"})
        self.assertEqual(problem_patch_for_target("solved"), {"status": "solved"})

    def test_sql_appliers_increment_version_preserve_category_and_clear_stale_reception(self) -> None:
        executed: list[str] = []

        class RecordingCursor:
            rowcount = 1

            def __enter__(self) -> "RecordingCursor":
                return self

            def __exit__(self, *_a: object) -> None:
                return None

            def execute(self, sql: str, _params: object = None) -> None:
                executed.append(sql)

            def fetchall(self) -> list[tuple[object, ...]]:
                if "FROM open_index.records" in executed[-1]:
                    return [("r/1", {"discussion": [{"url": "https://example.org/a"}]})]
                return [("r/1", {"discussion": [{"url": "https://example.org/a"}]})]

        class RecordingConn:
            def cursor(self) -> RecordingCursor:
                return RecordingCursor()

        conn = RecordingConn()
        apply_subjects(conn, {"github/a__b": "cs.CR"}, dry_run=False)
        apply_tags(conn, {"github/a__b": ["lean4"]}, dry_run=False)
        apply_problem_statuses(conn, {"p/1": "claimed-solved"}, dry_run=False)
        apply_stances(conn, [{"rec_id": "r/1", "url": "https://example.org/a", "stance": "questions"}], dry_run=False)

        entry_updates = [s for s in executed if "UPDATE open_index.entries" in s]
        self.assertEqual(len(entry_updates), 4)
        for sql in entry_updates:
            self.assertIn("version = e.version + 1", sql)

        self.assertTrue(any("'category'" in s and "'subject'" in s for s in entry_updates))
        self.assertTrue(any("'category'" in s and "'tags'" in s for s in entry_updates))
        self.assertTrue(any("'claimed_solved'" in s for s in executed))
        self.assertTrue(any("- 'reception'" in s for s in executed))

    def test_auto_reception_publishes_without_reviewed_by_and_invalidates_on_stale_basis(self) -> None:
        from delphi.index import discuss

        disc = [{"url": "https://example.org/a", "stance": "confirms"}]
        entry = {
            "discussion": disc,
            "reception": {
                "text": "Independent Lean checks passed.",
                "written": "2026-12-23",
                "links": ["https://example.org/a"],
                "drafted_by": "helium",
                "auto": True,
                "basis": discuss.basis(disc),
            },
        }
        self.assertEqual(discuss.reception_state(entry), "published")
        pub = discuss.published_reception(entry)
        self.assertEqual(
            pub,
            {
                "text": "Independent Lean checks passed.",
                "written": "2026-12-23",
                "links": ["https://example.org/a"],
                "drafted_by": "helium",
            },
        )
        # Adding a new discussion link invalidates the auto summary until regenerated.
        entry["discussion"] = [*disc, {"url": "https://example.org/b", "stance": "questions"}]
        self.assertEqual(discuss.reception_state(entry), "stale")
        self.assertIsNone(discuss.published_reception(entry))

    def test_apply_reception_drafts_preserves_existing_in_draft_mode_and_checks_basis(self) -> None:
        from delphi.batch.curate import apply_reception_drafts
        from delphi.index import discuss

        disc = [{"url": "https://example.org/a", "stance": "confirms"}]
        executed: list[str] = []

        class Cur:
            rowcount = 0

            def __enter__(self) -> "Cur":
                return self

            def __exit__(self, *_a: object) -> None:
                return None

            def execute(self, sql: str, _params: object = None) -> None:
                executed.append(sql)

            def fetchall(self) -> list[tuple[object, ...]]:
                return [("r/1", {"discussion": disc})]

        class Conn:
            def cursor(self) -> Cur:
                return Cur()

        # Draft mode must guard with NOT (e.entry ? 'reception') so auto-published summaries are preserved.
        res_draft = apply_reception_drafts(
            Conn(), {"r/1": {"text": "Draft text.", "links": ["https://example.org/a"]}}, auto=False, dry_run=True
        )
        self.assertEqual(res_draft["eligible"], 1)
        self.assertIn("NOT (e.entry ? 'reception')", executed[-1])
        self.assertNotIn("reviewed_by", executed[-1])

        # Stale exported basis must be skipped rather than stamped with the new discussion basis.
        res_stale = apply_reception_drafts(
            Conn(),
            {"r/1": {"text": "Old summary.", "links": ["https://example.org/a"], "basis": "000000000000"}},
            auto=True,
            dry_run=True,
        )
        self.assertEqual((res_stale["eligible"], res_stale["stale_skipped"]), (0, 1))

        # Matching basis is accepted.
        res_ok = apply_reception_drafts(
            Conn(),
            {"r/1": {"text": "Fresh summary.", "links": ["https://example.org/a"], "basis": discuss.basis(disc)}},
            auto=True,
            dry_run=True,
        )
        self.assertEqual((res_ok["eligible"], res_ok["stale_skipped"]), (1, 0))

    def test_cli_parser_exposes_audit_export_and_apply(self) -> None:
        parser = batch_curate.build_parser()
        a1 = parser.parse_args(["audit"])
        self.assertEqual(a1.cmd, "audit")
        a2 = parser.parse_args(["export", "ai-models", "-o", "out.json"])
        self.assertEqual((a2.cmd, a2.kind), ("export", "ai-models"))
        a3 = parser.parse_args(["apply", "subjects", "in.json", "--apply"])
        self.assertEqual((a3.cmd, a3.kind, a3.apply), ("apply", "subjects", True))


if __name__ == "__main__":
    unittest.main()
