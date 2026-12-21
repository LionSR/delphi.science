"""Offline unit tests for indexer/external_citations.py and indexer/delphi/citations/external/* (no network or database)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import citations as C  # noqa: E402
import external_citations as EXT  # noqa: E402
from delphi.citations.external import arxiv_promote, backfill, openalex, proposals  # noqa: E402


SAMPLE_ARXIV_ATOM_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
  <opensearch:totalResults>2</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2612.12345v2</id>
    <updated>2026-12-18T12:00:00Z</updated>
    <published>2026-12-15T09:00:00Z</published>
    <title>Spectral Gaps and Formal Proofs</title>
    <summary>A verified analysis of spectral gaps in lattice systems.</summary>
    <author><name>Alice Smith</name></author>
    <author><name>Bob Jones</name></author>
    <arxiv:doi>10.1000/spec.2026</arxiv:doi>
    <arxiv:journal_ref>Comm. Math. Phys. 2026</arxiv:journal_ref>
    <arxiv:primary_category term="math-ph"/>
    <category term="math-ph"/>
    <category term="quant-ph"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/hep-th/9901001v1</id>
    <updated>1999-01-05T00:00:00Z</updated>
    <published>1999-01-02T00:00:00Z</published>
    <title>Classic Dualities</title>
    <summary>Old-style identifier paper.</summary>
    <author><name>Jane Doe</name></author>
    <arxiv:primary_category term="hep-th"/>
    <category term="hep-th"/>
  </entry>
</feed>
"""


class TestProposalVerification(unittest.TestCase):
    def test_github_fork_and_template_verification(self) -> None:
        cited = {
            "id": "github/LionSR__TNLean",
            "source": "github",
            "url": "https://github.com/LionSR/TNLean",
            "repo": "https://github.com/LionSR/TNLean",
        }
        diverged_meta = {
            "fork": True,
            "created_at": "2026-12-01T00:00:00Z",
            "pushed_at": "2026-12-15T12:00:00Z",
            "parent": {"full_name": "LionSR/TNLean", "pushed_at": "2026-12-10T00:00:00Z"},
        }
        v_div = EXT.verify_proposal_evidence({}, {"id": "github/alice__TNLean"}, cited, github_meta=diverged_meta)
        self.assertTrue(v_div["verified"] and v_div["deterministic"] and v_div["eligible"])
        self.assertEqual(v_div["method"], "github_fork")

        mirror_meta = {
            "fork": True,
            "created_at": "2026-12-15T00:00:00Z",
            "pushed_at": "2026-12-10T00:00:00Z",
            "parent": {"full_name": "LionSR/TNLean", "pushed_at": "2026-12-10T00:00:00Z"},
        }
        v_mir = EXT.verify_proposal_evidence({}, {"id": "github/bob__TNLean"}, cited, github_meta=mirror_meta)
        self.assertTrue(v_mir["verified"] and v_mir["deterministic"])
        self.assertFalse(v_mir["eligible"])

        template_meta = {
            "fork": False,
            "template_repository": {"full_name": "LionSR/TNLean"},
        }
        v_tpl = EXT.verify_proposal_evidence({}, {"id": "github/carol__Derived"}, cited, github_meta=template_meta)
        self.assertTrue(v_tpl["verified"] and v_tpl["deterministic"] and v_tpl["eligible"])
        self.assertEqual(v_tpl["method"], "github_fork")

    def test_text_evidence_identifier_and_lean_dep_matching(self) -> None:
        cited_doi = {
            "id": "zenodo/25306487",
            "source": "zenodo",
            "url": "https://zenodo.org/records/25306487",
            "doi": "10.5281/zenodo.25306487",
        }
        v_doi = EXT.verify_proposal_evidence(
            {}, {"id": "arxiv/2612.00001"}, cited_doi,
            evidence_text="We build on dataset DOI: 10.5281/ZENODO.25306487 in Section 3.",
        )
        self.assertEqual((v_doi["verified"], v_doi["method"]), (True, "evidence_doi"))

        cited_hex = {
            "id": "hexagon/2612.01650",
            "source": "hexagon",
            "url": "https://hexagonmath.org/abs/2612.01650",
        }
        v_suffix = EXT.verify_proposal_evidence(
            {}, {"id": "arxiv/2612.21913"}, cited_hex,
            evidence_text="See Hexagon preprint 2612.01650 for details.",
        )
        self.assertEqual((v_suffix["verified"], v_suffix["method"]), (True, "evidence_arxiv_or_id"))

        # Lakefile scope dependency does not contain literal "github.com/LionSR/TNLean" URL,
        # so it specifically exercises the `lean_deps` parser fallback.
        cited_repo = {
            "id": "github/LionSR__TNLean",
            "source": "github",
            "url": "https://github.com/LionSR/TNLean",
            "repo": "https://github.com/LionSR/TNLean",
        }
        lake_toml = '[[require]]\nname = "TNLean"\nscope = "LionSR"\n'
        v_lake = EXT.verify_proposal_evidence({}, {"id": "github/alice__proof"}, cited_repo, evidence_text=lake_toml)
        self.assertEqual((v_lake["verified"], v_lake["method"]), (True, "lean_deps"))

        # Unrelated text falls back to human review.
        v_none = EXT.verify_proposal_evidence({}, {"id": "github/alice__proof"}, cited_repo, evidence_text="No match here.")
        self.assertEqual((v_none["verified"], v_none["deterministic"], v_none["method"]), (False, False, "needs_human_review"))

    def test_cmd_verify_proposals_promotes_verified_and_holds_unverified(self) -> None:
        class _Res:
            def __init__(self, rows: list[Any]) -> None:
                self._rows = rows

            def fetchall(self) -> list[Any]:
                return self._rows

        class _Cur:
            def __init__(self) -> None:
                self.executed: list[tuple[str, list[Any]]] = []

            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def execute(self, sql: str, params: list[Any]) -> None:
                self.executed.append((sql, list(params)))

        class _Conn:
            def __init__(self) -> None:
                self.cur = _Cur()
                self.direct_updates: list[tuple[str, list[Any]]] = []

            def execute(self, sql: str, params: Any = None) -> _Res:
                if "FROM open_index.citation_proposals" in sql:
                    return _Res([
                        (1, "github/alice__proof", "github/LionSR__TNLean", "uses",
                         "https://github.com/alice/proof/blob/main/lakefile.toml", "Uses TNLean"),
                        (2, "github/alice__proof", "hexagon/2612.01650", "cites", "", "Maybe cites"),
                    ])
                self.direct_updates.append((sql, list(params or [])))
                return _Res([])

            def cursor(self) -> _Cur:
                return self.cur

        resolver = C.Resolver([
            ("github/alice__proof", "github", "https://github.com/alice/proof", "Alice Proof",
             "Alice Chen", "", dt.date(2026, 12, 20), "", "https://github.com/alice/proof", "", "alice"),
            ("github/LionSR__TNLean", "github", "https://github.com/LionSR/TNLean", "TNLean",
             "Sirui Lu", "", dt.date(2026, 11, 1), "", "https://github.com/LionSR/TNLean", "", "lionsr"),
            ("hexagon/2612.01650", "hexagon", "https://hexagonmath.org/abs/2612.01650", "Stabilizer rank",
             "F. Labib", "", dt.date(2026, 12, 13), "", "", "", ""),
        ])
        conn = _Conn()
        upserted: list[dict[str, Any]] = []
        fetched_urls: list[str] = []

        def _fake_cached_text(url: str, bucket: str, **kw: Any) -> str | None:
            fetched_urls.append(url)
            if url == "https://raw.githubusercontent.com/alice/proof/main/lakefile.toml":
                return '[[require]]\nname = "TNLean"\nscope = "LionSR"\n'
            return None

        with mock.patch.object(EXT.store, "conn", return_value=conn), \
             mock.patch.object(C, "github_token", return_value=""), \
             mock.patch.object(C, "load_resolver", return_value=resolver), \
             mock.patch.object(C, "cached_text", side_effect=_fake_cached_text), \
             mock.patch.object(C, "cached_json", return_value=None), \
             mock.patch.object(EXT.CC, "upsert_citations", side_effect=lambda rows, **kw: (upserted.extend(rows), len(rows))[1]):
            rc = EXT.cmd_verify_proposals(argparse.Namespace(limit=10, dry_run=False))

        self.assertEqual(rc, 0)
        self.assertIn("https://raw.githubusercontent.com/alice/proof/main/lakefile.toml", fetched_urls)
        self.assertEqual(len(upserted), 1)
        self.assertEqual(upserted[0]["citing_id"], "github/alice__proof")
        self.assertEqual(upserted[0]["cited_id"], "github/LionSR__TNLean")
        self.assertEqual(upserted[0]["extractor"], "proposal+agent")
        self.assertFalse(upserted[0]["same_group"])
        # Proposal #1 marked verified in cursor; proposal #2 held with verification payload via conn.execute.
        self.assertEqual(len(conn.cur.executed), 1)
        self.assertIn("status = 'verified'", conn.cur.executed[0][0])
        self.assertEqual(len(conn.direct_updates), 1)
        self.assertEqual(conn.direct_updates[0][1][1], 2)


class TestArxivAndAiTargetHelpers(unittest.TestCase):
    def test_citing_arxiv_id_from_key(self) -> None:
        self.assertEqual(EXT.citing_arxiv_id_from_key("arxiv/2612.12345"), "2612.12345")
        self.assertEqual(EXT.citing_arxiv_id_from_key("arxiv/2612.12345v3"), "2612.12345")
        self.assertEqual(EXT.citing_arxiv_id_from_key("arxiv/0704.0001v1"), "0704.0001")
        self.assertEqual(EXT.citing_arxiv_id_from_key("arxiv/hep-th/9901001v2"), "hep-th/9901001")
        self.assertEqual(EXT.citing_arxiv_id_from_key("arxiv/math.GT/0309136"), "math.GT/0309136")
        for bad in ("", "doi/10.1000__xyz", "arxiv/", "arxiv/not-valid", "arxiv/2612.123", "arxiv/2612.123456"):
            self.assertIsNone(EXT.citing_arxiv_id_from_key(bad), msg=f"expected None for {bad!r}")

    def test_promotable_ai_target(self) -> None:
        self.assertEqual(EXT.promotable_ai_target("hexagon/2612.01650"), ("hexagon", "2612.01650"))
        self.assertEqual(EXT.promotable_ai_target("palomar/PALOMAR-2026-12-20-000113"), ("palomar", "PALOMAR-2026-12-20-000113"))
        self.assertEqual(EXT.promotable_ai_target("openai-math/The-abc-conjecture"), ("openai-math", "The-abc-conjecture"))
        self.assertEqual(EXT.promotable_ai_target("zenodo/25306487"), ("zenodo", "25306487"))
        self.assertEqual(EXT.promotable_ai_target("github/LionSR__TNLean"), ("github", "LionSR__TNLean"))

        # Rejected sources, stdlib/monorepo/infra GitHub targets, and malformed IDs.
        for rejected in (
            "",
            "no-slash",
            "arxiv/2612.12345",
            "doi/10.1000__xyz",
            "web/alpoge-rh",
            "github/openai__math",
            "github/leanprover-community__mathlib4",
            "github/leanprover__elan",
            "github/codespaces__badge.svg",
            "github/user-attachments__assets",
        ):
            self.assertIsNone(EXT.promotable_ai_target(rejected), msg=f"expected None for {rejected!r}")

    def test_fetch_arxiv_metadata_batch_parses_xml_and_uses_disk_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "arxiv_entries.json"
            with mock.patch.object(EXT, "ARXIV_META_CACHE", cache_file), \
                 mock.patch.object(EXT.S, "get", return_value=SAMPLE_ARXIV_ATOM_XML) as mock_get:
                res = EXT.fetch_arxiv_metadata_batch([
                    "2612.12345v2",
                    "2612.12345",
                    "hep-th/9901001v1",
                    "not-an-arxiv-id",
                ])
                self.assertEqual(mock_get.call_count, 1)
                self.assertEqual(set(res), {"2612.12345", "hep-th/9901001"})
                entry = res["2612.12345"]
                self.assertEqual(entry["title"], "Spectral Gaps and Formal Proofs")
                self.assertEqual(entry["authors"], ["Alice Smith", "Bob Jones"])
                self.assertEqual(entry["domain"], "math-ph")
                self.assertEqual(entry["doi"], "10.1000/spec.2026")
                self.assertEqual(entry["published"], "2026-12-15")
                self.assertTrue(cache_file.exists())
                saved = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertIn("2612.12345", saved)

                # Second call serves directly from disk cache without hitting the network.
                res2 = EXT.fetch_arxiv_metadata_batch(["2612.12345v1", "hep-th/9901001"])
                self.assertEqual(mock_get.call_count, 1)
                self.assertEqual(res2["2612.12345"]["title"], "Spectral Gaps and Formal Proofs")

    def test_fetch_arxiv_metadata_batch_retries_on_source_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "arxiv_entries.json"
            calls = {"n": 0}

            def _flaky_get(url: str, cache: bool = True) -> bytes:
                calls["n"] += 1
                if calls["n"] == 1:
                    raise EXT.S.SourceError("transient 503")
                return SAMPLE_ARXIV_ATOM_XML

            with mock.patch.object(EXT, "ARXIV_META_CACHE", cache_file), \
                 mock.patch.object(EXT.S, "get", side_effect=_flaky_get), \
                 mock.patch("delphi.citations.external.arxiv_promote.time.sleep") as mock_sleep:
                res = EXT.fetch_arxiv_metadata_batch(["2612.12345"], retries=2, sleep_s=0.01)
            self.assertEqual(calls["n"], 2)
            mock_sleep.assert_called_once()
            self.assertIn("2612.12345", res)

    def test_fetch_arxiv_batch_forwards_facade_patch(self) -> None:
        with mock.patch.object(EXT, "fetch_arxiv_metadata_batch", return_value={"2612.12345": {"key": "2612.12345"}}) as m:
            out = EXT.fetch_arxiv_batch(["2612.12345"])
        m.assert_called_once_with(["2612.12345"])
        self.assertEqual(out, {"2612.12345": {"key": "2612.12345"}})


class TestBackfillAndPromotion(unittest.TestCase):
    def test_build_backfill_repro_row_variants(self) -> None:
        pal_verified = EXT._build_backfill_repro_row(
            target_id="arxiv/2401.00001",
            src_id="palomar/PAL-1",
            src_source="palomar",
            src_title="Kernel-checked proof",
            src_url="https://palomar-registry.org/entries/PAL-1",
            src_verified=True,
            rel="formalizes",
        )
        self.assertEqual(pal_verified["outcome"], "reproduced")
        self.assertTrue(pal_verified["verified"])
        self.assertEqual(pal_verified["metrics"]["status"], "checked")
        self.assertIsNone(pal_verified["library_id"])

        pal_unverified = EXT._build_backfill_repro_row(
            target_id="arxiv/2401.00001",
            src_id="palomar/PAL-2",
            src_source="palomar",
            src_title="Unchecked draft",
            src_url="https://palomar-registry.org/entries/PAL-2",
            src_verified=False,
            rel="formalizes",
        )
        self.assertEqual(pal_unverified["outcome"], "partial")
        self.assertFalse(pal_unverified["verified"])
        self.assertEqual(pal_unverified["metrics"]["status"], "linked")

        pal_adapts = EXT._build_backfill_repro_row(
            target_id="arxiv/2401.00001",
            src_id="palomar/PAL-3",
            src_source="palomar",
            src_title="Variant proof",
            src_url="https://palomar-registry.org/entries/PAL-3",
            src_verified=True,
            rel="adapts",
        )
        self.assertEqual(pal_adapts["outcome"], "partial")
        self.assertFalse(pal_adapts["verified"])
        self.assertEqual(pal_adapts["metrics"]["status"], "adapted")
        self.assertIn("adaptation", pal_adapts["coverage"].lower())

        gh_direct = EXT._build_backfill_repro_row(
            target_id="arxiv/2401.00001",
            src_id="github/LionSR__TNLean",
            src_source="github",
            src_title="TNLean",
            src_url="https://github.com/LionSR/TNLean",
            src_verified=True,
            rel="formalizes",
        )
        self.assertEqual(gh_direct["outcome"], "partial")
        self.assertFalse(gh_direct["verified"])
        self.assertEqual(gh_direct["library_id"], "github/LionSR__TNLean")
        self.assertEqual(gh_direct["metrics"]["platform"], "github")
        self.assertEqual(gh_direct["metrics"]["platform_label"], "LionSR/TNLean")
        self.assertEqual(gh_direct["metrics"]["status"], "linked")

        gh_adapts = EXT._build_backfill_repro_row(
            target_id="arxiv/2401.00001",
            src_id="github/LionSR__TNLean",
            src_source="github",
            src_title="TNLean",
            src_url="https://github.com/LionSR/TNLean",
            src_verified=False,
            rel="adapts",
        )
        self.assertEqual(gh_adapts["metrics"]["status"], "adapted")
        self.assertIn("adaptation", gh_adapts["coverage"])

    def test_promote_arxiv_targets_skips_existing_and_same_as(self) -> None:
        class _Res:
            def __init__(self, rows: list[Any]) -> None:
                self._rows = rows

            def fetchall(self) -> list[Any]:
                return self._rows

        class _Cur:
            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *args: object) -> None:
                return None

        class _Conn:
            def __init__(self) -> None:
                self.commits = 0

            def execute(self, sql: str, params: Any = None) -> _Res:
                if "same_as" in sql:
                    return _Res([("arxiv/2401.00002",)])
                return _Res([("arxiv/2401.00001",)])

            def cursor(self) -> _Cur:
                return _Cur()

            def commit(self) -> None:
                self.commits += 1

        prefetched = {
            "2401.00003": {
                "key": "2401.00003",
                "source": "arxiv",
                "url": "https://arxiv.org/abs/2401.00003",
                "title": "New arXiv Target",
                "authors": ["Alice Smith"],
                "summary": "Summary text.",
                "domain": "math.NT",
                "tags": ["math.NT"],
                "published": "2024-01-10",
            },
        }
        conn = _Conn()
        with mock.patch.object(EXT.store, "add_all") as m_add, \
             mock.patch.object(EXT.store, "upsert_records") as m_up, \
             mock.patch.object(EXT, "fetch_arxiv_metadata_batch", return_value={}) as m_fetch:
            dry_items = EXT.promote_arxiv_targets(
                conn,
                ["2401.00001", "2401.00002v2", "2401.00003v1"],
                added_by="harvest:test",
                dry_run=True,
                prefetched=prefetched,
            )
            self.assertEqual([it["id"] for it in dry_items], ["arxiv/2401.00003"])
            m_add.assert_not_called()
            m_up.assert_not_called()
            m_fetch.assert_not_called()
            self.assertEqual(conn.commits, 0)

            live_items = EXT.promote_arxiv_targets(
                conn,
                ["2401.00001", "2401.00002v2", "2401.00003v1"],
                added_by="harvest:test",
                dry_run=False,
                prefetched=prefetched,
            )
            self.assertEqual([it["id"] for it in live_items], ["arxiv/2401.00003"])
            m_add.assert_called_once()
            m_up.assert_called_once()
            self.assertEqual(conn.commits, 1)

    def test_cmd_sync_openalex_updates_records_and_ingests_citing_edges(self) -> None:
        class _Res:
            def __init__(self, rows: list[Any]) -> None:
                self._rows = rows

            def fetchall(self) -> list[Any]:
                return self._rows

        class _Cur:
            def __init__(self) -> None:
                self.many_updates: list[list[tuple[Any, str]]] = []

            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def executemany(self, sql: str, params: list[tuple[Any, str]]) -> None:
                self.many_updates.append(list(params))

        class _Conn:
            def __init__(self) -> None:
                self.cur = _Cur()

            def execute(self, sql: str, params: Any = None) -> _Res:
                return _Res([("arxiv/2401.00001", "arxiv", "")])

            def cursor(self) -> _Cur:
                return self.cur

        resolver = C.Resolver([
            ("arxiv/2401.00001", "arxiv", "https://arxiv.org/abs/2401.00001", "Base Paper",
             "Alice Smith", "", dt.date(2024, 1, 10), "", "", "", ""),
        ])
        work_resp = {
            "results": [{
                "id": "https://openalex.org/W100",
                "doi": "https://doi.org/10.48550/arXiv.2401.00001",
                "cited_by_count": 2,
                "ids": {"openalex": "https://openalex.org/W100"},
            }],
        }
        cites_resp = {
            "results": [{
                "id": "https://openalex.org/W200",
                "doi": "https://doi.org/10.48550/arXiv.2612.00099",
                "display_name": "Follow-up Study",
                "publication_date": "2026-12-10",
                "authorships": [{"author": {"display_name": "Jane Doe"}}],
            }],
        }
        conn = _Conn()
        captured_edges: list[dict[str, Any]] = []

        def _fake_cached_json(url: str, bucket: str, **kw: Any) -> Any:
            return work_resp if bucket == "openalex" else cites_resp

        with mock.patch.object(EXT.store, "conn", return_value=conn), \
             mock.patch.object(C, "load_resolver", return_value=resolver), \
             mock.patch.object(C, "cached_json", side_effect=_fake_cached_json), \
             mock.patch.object(EXT.CC, "upsert_citations", side_effect=lambda rows, **kw: (captured_edges.extend(rows), len(rows))[1]):
            rc = EXT.cmd_sync_openalex(argparse.Namespace(
                sources="arxiv", limit=10, ingest_citing=True, max_citing_per_work=10, dry_run=False,
            ))

        self.assertEqual(rc, 0)
        self.assertEqual(len(conn.cur.many_updates), 1)
        self.assertEqual(conn.cur.many_updates[0][0][1], "arxiv/2401.00001")
        self.assertEqual(conn.cur.many_updates[0][0][0].obj["count"], 2)
        self.assertEqual(len(captured_edges), 1)
        self.assertEqual(captured_edges[0]["citing_key"], "arxiv/2612.00099")
        self.assertEqual(captured_edges[0]["cited_id"], "arxiv/2401.00001")
        self.assertFalse(captured_edges[0]["same_group"])


class TestFacadeCompatibility(unittest.TestCase):
    def test_facade_reexports_and_cli_parser(self) -> None:
        self.assertIs(EXT.cmd_sync_openalex, openalex.cmd_sync_openalex)
        self.assertIs(EXT.verify_proposal_evidence, proposals.verify_proposal_evidence)
        self.assertIs(EXT.cmd_verify_proposals, proposals.cmd_verify_proposals)
        self.assertIs(EXT.citing_arxiv_id_from_key, arxiv_promote.citing_arxiv_id_from_key)
        self.assertIs(EXT.promotable_ai_target, arxiv_promote.promotable_ai_target)
        self.assertIs(EXT.fetch_arxiv_metadata_batch, arxiv_promote.fetch_arxiv_metadata_batch)
        self.assertIs(EXT.fetch_arxiv_batch, arxiv_promote.fetch_arxiv_batch)
        self.assertIs(EXT.promote_arxiv_targets, arxiv_promote.promote_arxiv_targets)
        self.assertIs(EXT.promote_missing_arxiv_targets, arxiv_promote.promote_missing_arxiv_targets)
        self.assertIs(EXT._upsert_promoted_entry, arxiv_promote._upsert_promoted_entry)
        self.assertIs(EXT._build_backfill_repro_row, backfill._build_backfill_repro_row)
        self.assertIs(EXT.cmd_backfill_formalized_arxiv, backfill.cmd_backfill_formalized_arxiv)
        self.assertIs(EXT.cmd_index_citing_arxiv, backfill.cmd_index_citing_arxiv)
        self.assertIs(EXT.cmd_index_cited_ai, backfill.cmd_index_cited_ai)
        self.assertIs(EXT.cmd_index_cited_arxiv, backfill.cmd_index_cited_arxiv)

        # Compatibility wrapper honors monkeypatch on facade.
        with mock.patch.object(EXT, "promote_arxiv_targets", return_value=[{"id": "arxiv/2612.00001"}]) as m:
            n = EXT.promote_missing_arxiv_targets(
                ["arxiv/2612.00001", "arxiv/2612.00002", "hexagon/2612.01650"],
                {"arxiv/2612.00002"},
                added_by="harvest:test",
                conn=object(),
                dry_run=True,
            )
        self.assertEqual(n, 1)
        m.assert_called_once()
        self.assertEqual(m.call_args.args[1], ["2612.00001"])

        # CLI parser handles all six subcommands.
        p = EXT.parser()
        for argv, expected_cmd in (
            (["sync-openalex", "--dry-run"], "sync-openalex"),
            (["verify-proposals", "--limit", "5"], "verify-proposals"),
            (["backfill-formalized-arxiv", "--limit", "10"], "backfill-formalized-arxiv"),
            (["index-citing-arxiv", "--limit", "5"], "index-citing-arxiv"),
            (["index-cited-ai", "--min-citations", "2"], "index-cited-ai"),
            (["index-cited-arxiv", "--min-citations", "3"], "index-cited-arxiv"),
        ):
            self.assertEqual(p.parse_args(argv).cmd, expected_cmd)

    def test_cmd_sync_openalex_skips_max_citing_when_not_ingesting(self) -> None:
        conn = mock.Mock()
        conn.execute.return_value.fetchall.return_value = [("arxiv/2612.12345", "arxiv", "")]
        args = argparse.Namespace(sources="arxiv", limit=10, ingest_citing=False, dry_run=True)
        with mock.patch.object(EXT.store, "conn", return_value=conn), \
             mock.patch.object(C, "load_resolver", return_value=C.Resolver([])), \
             mock.patch.object(C, "cached_json", return_value={"results": []}):
            rc = EXT.cmd_sync_openalex(args)
        self.assertEqual(rc, 0)

    def test_fetch_arxiv_metadata_batch_honors_facade_cache_patches(self) -> None:
        saved: list[dict[str, Any]] = []
        with mock.patch.object(EXT, "_load_arxiv_meta_cache", return_value={}) as m_load, \
             mock.patch.object(EXT, "_save_arxiv_meta_cache", side_effect=lambda d: saved.append(dict(d))), \
             mock.patch.object(EXT.S, "get", return_value=SAMPLE_ARXIV_ATOM_XML):
            out = EXT.fetch_arxiv_metadata_batch(["2612.12345"])
        m_load.assert_called_once()
        self.assertEqual(len(saved), 1)
        self.assertIn("2612.12345", saved[0])
        self.assertIn("2612.12345", out)


if __name__ == "__main__":
    unittest.main()
