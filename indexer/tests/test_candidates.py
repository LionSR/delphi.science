"""Tests for candidates.py, offline: no source is fetched."""

import contextlib
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from delphi.core.constants import DATA
from delphi.responses.hubs import load_hubs
import delphi.responses as RS
import delphi.sources.base as SB


def rec(source, key, title, **kw):
    return {"source": source, "key": key, "title": title, **kw}


ENTRIES = [
    rec("openai-math", "A-counterexample-to-Sidorenkos-conjecture", "A counterexample to Sidorenko's conjecture", family="161"),
    rec("openai-math", "A-counterexample-to-Sidorenkos-conjecture-v2", "A counterexample to Sidorenko's conjecture (revised)", family="161"),
    rec("openai-math", "Siegel-zeros", "Exceptional characters and Siegel zeros of Dirichlet L-functions"),
    rec("hexagon", "HEX-1", "Ryser's covering conjecture for intersecting tripartite hypergraphs"),
]
CRAIG = rec("arxiv", "2610.09093", "A gauge-invariant measure for lattice chiral fermions")
WEEK = dt.date(2026, 11, 1), dt.date(2026, 11, 6)


class SlowStrategies(unittest.TestCase):
    def test_a_slow_or_failing_strategy_is_named_in_the_log_and_the_others_run(self):
        class Named(RS.DiscoveryStrategy):
            def __init__(self, name, found):
                self.name, self.found = name, found

            def find(self, ctx):
                if self.found is None:
                    raise SB.SourceError("down")
                return self.found

        log = io.StringIO()
        with patch.object(RS.base.time, "monotonic", side_effect=[0, 1, 1, 30, 30, 90]), contextlib.redirect_stderr(log):
            result = RS.StrategyRegistry([Named("quick", []), Named("slow", []), Named("broken", None)]).run(RS.SearchContext(*WEEK))
        self.assertEqual(log.getvalue(), "slow: 29 s\nbroken: 60 s\n")
        self.assertEqual((result.counts, len(result.errors)), ({"quick": 0, "slow": 0}, 1))


class Matching(unittest.TestCase):
    def setUp(self):
        self.m = RS.Matcher(ENTRIES)

    def test_response_matches_its_record_once_per_family(self):
        got = self.m.match("A short human proof of OpenAI's counterexample to Sidorenko's conjecture. We give a readable account.", ["openai-math"])
        self.assertEqual([e["family"] for _, e in got], ["161"])

    def test_unrelated_abstract_matches_nothing(self):
        self.assertEqual(self.m.match("Large language models as tutors in undergraduate calculus: a survey from OpenAI users", ["openai-math"]), [])


    def test_report_lists_new_commands_named_records_first_and_survives_a_source_down(self):
        siegel = "We check the argument on exceptional characters and Siegel zeros of Dirichlet L-functions."
        woit = "https://www.math.columbia.edu/~woit/wordpress/?p=15979"
        cands = [RS.candidate("https://arxiv.org/abs/2610.00001", "Siegel zeros after OpenAI", ["A. Person"], "2026-10-20", siegel, "arXiv",
                             full=f"Siegel zeros after OpenAI {siegel}"),
                 RS.candidate("https://arxiv.org/abs/2610.00002", "Siegel zeros again", ["B. Person"], "2026-10-21", siegel, "arXiv",
                             full=f"OpenAI {siegel}"),
                 RS.candidate(woit, "New Morning", ["Peter Woit"], "2026-11-04", "On top of this, there's a new paper.", "Not Even Wrong",
                             records=["arxiv/2610.09093"], author="Peter Woit")]
        with tempfile.TemporaryDirectory() as d:
            earlier = Path(d, "2026-11-03.md")
            earlier.write_text("  `python3 index.py discuss openai-math/Siegel-zeros https://arxiv.org/abs/2610.00002`\n")
            Path(d, "2026-11-04.md").write_text("  `python3 indexer/index.py discuss hexagon/HEX-1 https://example.org/prev`\n")
            Path(d, "2026-11-06.md").write_text("  `python3 indexer/index.py discuss arxiv/2610.09093 'https://example.org/today'`\n")
            seen = RS.reported(Path(d), *WEEK)
        self.assertEqual(seen, {("openai-math/Siegel-zeros", "arxiv/2610.00002"), ("hexagon/HEX-1", "https://example.org/prev")})
        text = RS.report(cands, self.m, {"arxiv/2610.09093": CRAIG}, seen, *WEEK, ["MathOverflow (down)"])
        self.assertIn("python3 indexer/index.py discuss openai-math/Siegel-zeros https://arxiv.org/abs/2610.00001", text)
        self.assertNotIn("2610.00002", text)
        self.assertLess(text.index("- links `arxiv/2610.09093`"), text.index("- title "))
        self.assertIn(f"discuss arxiv/2610.09093 '{woit}' --author 'Peter Woit'", text)
        self.assertIn("Not searched: MathOverflow", text)


class Finding(unittest.TestCase):
    def test_feed_posts_name_the_records_they_link(self):
        rss = b"""<rss xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
            <item><title>New Morning</title><link>https://example.org/?p=1</link><dc:creator>woit</dc:creator>
            <pubDate>Wed, 04 Nov 2026 15:31:00 +0000</pubDate><content:encoded><![CDATA[A <a href="https://arxiv.org/abs/2611.05051v1">new paper</a>,
            after arXiv:2610.09093 and <a href="https://example.org/about">this</a>.]]></content:encoded></item></channel></rss>"""
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><author><name>Asaf Karagila</name></author><entry><title>Choice</title>
            <link rel="alternate" href="https://karagila.org/2026/choice/"/><published>2026-11-02T08:00:00Z</published>
            <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">See <a href="https://arxiv.org/html/2610.09093v1#S2">section 2</a>.</div></content></entry></feed>"""
        (post,), (entry,) = RS.posts(rss), RS.posts(atom)
        self.assertEqual([post["author"], post["date"], RS.named(post["body"])], ["woit", "2026-11-04", ["arxiv/2611.05051", "arxiv/2610.09093", *RS.linked_ids(["https://example.org/about"])]])
        self.assertEqual([entry["link"], entry["author"], entry["date"], RS.named(entry["body"])],
                         ["https://karagila.org/2026/choice/", "Asaf Karagila", "2026-11-02", ["arxiv/2610.09093"]])

    def test_web_links_resolve_custom_and_legacy_web_records_by_url(self):
        self.assertEqual(RS.linked_ids(["https://alpo.ge/remark.pdf#page=1"]), ["https://alpo.ge/remark.pdf"])
        cand = RS.candidate("https://blog.example.org/note", "On the proof", ["A. Author"], "2026-11-21", "Details.", "Blog",
                           records=RS.linked_ids(["https://alpo.ge/remark.pdf"]))
        web_rec = rec("web", "alpoge-riemann-hypothesis", "Proof of the Riemann Hypothesis", url="https://alpo.ge/remark.pdf")
        text = RS.report([cand], self.m if hasattr(self, "m") else RS.Matcher([]), {"https://alpo.ge/remark.pdf": web_rec}, set(), *WEEK, [])
        self.assertIn("discuss web/alpoge-riemann-hypothesis https://blog.example.org/note", text)

    def test_a_citing_paper_counts_when_its_abstract_names_the_cited_work_but_not_its_own(self):
        ref = lambda arxiv, *names: {"reference": {"arxiv_eprint": arxiv, "authors": [{"full_name": n} for n in names]}}  # noqa: E731
        witten = {"arxiv_eprints": [{"value": "2611.05051"}], "titles": [{"title": "A Note On Lattice Definition"}], "authors": [{"full_name": "Witten, Edward"}],
                  "abstracts": [{"value": "Recently, an algorithm has been described by Craig. Witten and Yonekura found the eta-invariant earlier."}],
                  "references": [ref("2610.09093", "Craig, N."), ref("1909.08775", "Witten, E.", "Yonekura, K."), ref("2610.29019", "Hsu, S.D.H.")]}
        (got,) = RS.citing([RS.inspire_paper(witten), None])
        self.assertEqual([got["url"], got["records"], got["how"]], ["https://arxiv.org/abs/2611.05051", ["arxiv/2610.09093"], "cites"])

    def test_zenodo_response_requires_independent_author_and_abstract_mention(self):
        target = rec("zenodo", "200", "Earlier construction", authors=["Gaifi, Aleksandr"],
                     url="https://zenodo.org/records/200", doi="10.5281/zenodo.200")
        papers = [
            rec("zenodo", "300", "Independent follow-up", authors=["Dana Reporter"],
                summary="We extend Gaifi's construction.", url="https://zenodo.org/records/300", published="2026-11-03"),
            rec("zenodo", "301", "Own revised version", authors=["Gaifi, Aleksandr"],
                summary="We extend Gaifi's construction.", url="https://zenodo.org/records/301", published="2026-11-03"),
            rec("zenodo", "302", "Unrelated citation", authors=["Dana Reporter"],
                summary="A separate result with no mention of the cited work.", url="https://zenodo.org/records/302", published="2026-11-03"),
        ]
        ref = {"target_id": "doi/10.5281__zenodo.200", "target_url": "https://doi.org/10.5281/zenodo.200"}

        def fake_live(where, params):
            if where.startswith("source = 'zenodo'"):
                return papers
            self.assertEqual(where, "id = ANY(%s)")
            self.assertEqual(params, [["zenodo/200"]])
            return [target]

        got = RS.ZenodoCitationStrategy(extract_fn=lambda _: [ref]).find(RS.SearchContext(*WEEK, live_fn=fake_live))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["url"], "https://zenodo.org/records/300")
        self.assertEqual(got[0]["records"], ["zenodo/200"])
        self.assertEqual(got[0]["where"], "Zenodo")

    def test_labs_include_hexagon_and_palomar_without_polluting_arxiv_query(self):
        self.assertIn("Hexagon", RS.LABS)
        self.assertIn("Palomar", RS.LABS)
        self.assertNotIn("Hexagon", RS.ARXIV_LABS)
        self.assertNotIn("Palomar", RS.ARXIV_LABS)
        c = RS.candidate("https://example.org/p", "Note", ["A"], "2026-12-15", "text", "Blog", full="A new Hexagon and Palomar result.")
        self.assertEqual(c["labs"], ["hexagon", "palomar"])

    def test_fetch_feed_retries_403_with_browser_headers(self):
        calls = []

        def fake_get(url, **kw):
            calls.append(kw.get("headers"))
            if len(calls) == 1:
                raise SB.SourceError(f"HTTP 403 from {url}")
            return b"<rss/>"

        with patch.object(SB, "get", fake_get):
            self.assertEqual(RS.fetch_feed("https://haggstrom.substack.com/feed"), b"<rss/>")
        self.assertEqual(calls, [None, RS.FEED_HEADERS])

    def test_semantic_scholar_falls_back_to_openalex_on_429(self):
        RS.new_papers.cache_clear()
        paper = {"source": "arxiv", "key": "2612.21913", "domain": "math.NT"}
        oa_work = {
            "id": "https://openalex.org/W1",
            "doi": "https://doi.org/10.48550/arxiv.2612.21913",
            "title": "Follow-up",
            "publication_date": "2026-12-14",
            "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
            "abstract_inverted_index": {"We": [0], "extend": [1], "Craig": [2]},
            "referenced_works": ["https://openalex.org/W2"],
        }
        oa_ref = {
            "id": "https://openalex.org/W2",
            "doi": "https://doi.org/10.48550/arxiv.2610.09093",
            "authorships": [{"author": {"display_name": "Nathaniel Craig"}}],
        }

        def fake_get_json(url, **kw):
            if "semanticscholar.org" in url:
                raise SB.SourceError("HTTP 429 from s2")
            if "doi%3A" in url or "doi:" in url:
                return {"results": [oa_work]}
            return {"results": [oa_ref]}

        with patch.object(SB, "get_json", fake_get_json):
            got = RS.SemanticScholarStrategy().find(
                RS.SearchContext(dt.date(2026, 12, 11), dt.date(2026, 12, 14), new_papers_fn=lambda *_: (paper,)))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["records"], ["arxiv/2610.09093"])
        self.assertEqual(got[0]["url"], "https://arxiv.org/abs/2612.21913")

    def test_sutherland_candidates_parses_index_and_rollover_dates(self):
        self.assertEqual(RS.parse_line_dates("(Dec 19)", dt.date(2027, 1, 2)), [dt.date(2026, 12, 19)])
        index_html = (
            '&emsp; Verification of Lean proofs of the <a href="abc/">ABC conjecture</a> (Dec 12, 2026, updated Dec 15).<br>\n'
            '&emsp; Verification of a Lean proof of <a href="flt/">Fermat\'s Last Theorem</a> (Sep 14, 2026).<br>\n'
        )
        abc_html = "<html><head><title>The abc conjecture: verification status</title></head><body><h1>The abc conjecture</h1><p>Updated 2026-12-15. Source: openai/math family 383.</p></body></html>"

        def fake_get_text(url, **kw):
            return index_html if url == RS.SUTHERLAND else abc_html

        with patch.object(SB, "get_text", fake_get_text):
            hub: RS.Hub = {"name": "Andrew Sutherland (MIT)", "kind": "html-index", "url": RS.SUTHERLAND,
                           "author": "Andrew Sutherland", "line_filter": "Verification of"}
            got = RS.build_hub_strategy(hub)(dt.date(2026, 12, 12), dt.date(2026, 12, 16))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["url"], "https://math.mit.edu/~drew/abc/")
        self.assertEqual(got[0]["author"], "Andrew Sutherland")
        self.assertIn("openai-math", got[0]["labs"])

    def test_teaser_only_blog_feed_fetches_article_body(self):
        rss = b"""<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><item>
            <title>Big AI proofs</title><link>https://example.org/post</link><dc:creator>Ada</dc:creator>
            <pubDate>Thu, 17 Dec 2026 15:22:12 +0000</pubDate><description>Short teaser.</description></item></channel></rss>"""
        article = b'<html><body><p>OpenAI announced a proof at <a href="https://arxiv.org/abs/2612.21913">arXiv</a>.</p></body></html>'

        def fake_fetch(url):
            return rss if url.endswith("/feed/") else article

        blog: RS.Blog = {"name": "Quanta", "feed": "https://example.org/feed/", "authors": {}}
        (got,) = RS.BlogFeedStrategy(blog, fetch_fn=fake_fetch)(dt.date(2026, 12, 15), dt.date(2026, 12, 18))
        self.assertEqual(got["records"], ["arxiv/2612.21913"])
        self.assertIn("openai-math", got["labs"])

    def test_cs_cr_not_excluded_and_web_records_matchable(self):
        self.assertNotIn("cs.CR", RS.VENDOR_CATEGORIES)
        self.assertNotIn("web", RS.SKIP_SOURCES)
        self.assertIn("arxiv", RS.SKIP_SOURCES)
        self.assertIn("iacr", RS.SKIP_SOURCES)
        self.assertIn("iacr/", RS.PAPERS)
        self.assertEqual(RS.named('<a href="https://eprint.iacr.org/2026/001">ePrint</a>'), ["iacr/2026__001"])

    def test_iacr_candidates_parses_recent_preprints(self):
        listing = '<a href="/2026/3212">2026/3212</a><strong>Quasi-Polynomial Quantum Algorithms</strong>'
        page = (
            '<html><head><meta name="citation_author" content="Madjid G. Tehrani"></head>'
            '<body><h1>Quasi-Polynomial Quantum Algorithms for Lattices</h1>'
            '<p>2026-12-09</p><h2>Abstract</h2>'
            '<p>Anthropic published a quasi-polynomial quantum algorithm; see '
            '<a href="https://hexagonmath.org/2612.02490v1">Zhang</a>.</p></body></html>'
        )
        with patch.object(SB, "get_text", side_effect=lambda u, **kw: listing if "search" in u else page):
            got = RS.IacrEprintStrategy()(dt.date(2026, 12, 8), dt.date(2026, 12, 10))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["url"], "https://eprint.iacr.org/2026/3212")
        self.assertEqual(got[0]["authors"], ["Madjid G. Tehrani"])
        self.assertIn("hexagon/2612.02490", got[0]["records"])

    def test_github_formalization_candidates_filters_lab_orgs(self):
        search_resp = {
            "items": [
                {"full_name": "openai/math", "pushed_at": "2026-12-19T00:00:00Z", "html_url": "https://github.com/openai/math", "owner": {"login": "openai"}},
                {"full_name": "fortnow/AI-Papers", "pushed_at": "2026-12-20T01:00:00Z", "default_branch": "main",
                 "description": "Expository rewrites of openai/math", "html_url": "https://github.com/fortnow/AI-Papers", "owner": {"login": "fortnow"}},
            ]
        }
        readme = "Expository rewrite of https://github.com/openai/math/tree/main/preprints/The-Unique-Games-Theorem-September-23-2026"
        with patch.object(SB, "get_json", return_value=search_resp), patch.object(SB, "get_text", return_value=readme):
            got = RS.GitHubFormalizationStrategy()(dt.date(2026, 12, 18), dt.date(2026, 12, 20))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["url"], "https://github.com/fortnow/AI-Papers")
        self.assertIn("openai-math/The-Unique-Games-Theorem", got[0]["records"])

    def test_citation_graph_signal_and_per_target_cap(self):
        rows = [
            # arXiv paper citing non-arXiv OpenAI record and naming lab in abstract -> accepted
            ("arxiv/2612.25448", "openai-math/Exotic-4", "https://arxiv.org/abs/2612.25448",
             "An 83-vertex triangulation of the OpenAI Lean Exotic 4-sphere", "Vance Faber; Michael Murphy", "2026-12-15",
             "We triangulate the exotic 4-sphere of OpenAI.", "arxiv", "cites", "openai-math", "OpenAI", 8),
            # Hexagon paper citing by independent author surname -> accepted
            ("hexagon/2612.02827", "cogentic/cohen_lenstra__average_5_torsion", "https://hexagonmath.org/abs/2612.02827v1",
             "Binary quintic forms and 5-torsion", "Manjul Bhargava; Fatemehzahra Janbazi", "2026-12-16",
             "We give a new proof of Pagano's theorem.", "hexagon", "cites", "cogentic", "Carlo Pagano", 0),
            # Passing background citation with no signal -> rejected
            ("arxiv/2612.99999", "arxiv/2610.00001", "https://arxiv.org/abs/2612.99999",
             "Unrelated survey", "Ada Lovelace", "2026-12-16",
             "General remarks without mentioning the cited work.", "arxiv", "cites", "arxiv", "John Doe", 1),
            # Palomar formalization directly formalizing a record -> accepted (relation == formalizes)
            ("palomar/PALOMAR-2026-12-18-000122", "openai-math/Some-Theorem", "https://github.com/LucaBlanchi/lean-formalizations",
             "Quantum Query Complexity Bounds", "Luca Blanchi", "2026-12-18",
             "A Lean 4 proof.", "palomar", "formalizes", "openai-math", "OpenAI", 3),
            # Plain Lake dependency import ('uses') with no signal -> rejected
            ("palomar/PALOMAR-2026-12-20-000026", "github/TauCetiProject__TauCeti", "https://github.com/u/p",
             "Cyclic double sums", "Bob", "2026-12-20",
             "A proof in Lean.", "palomar", "uses", "github", "TauCetiProject", 150),
        ]
        got = RS.candidates_from_citation_rows(rows, max_per_target=2)
        self.assertEqual([g["url"] for g in got], [
            "https://arxiv.org/abs/2612.25448",
            "https://hexagonmath.org/abs/2612.02827v1",
            "https://github.com/LucaBlanchi/lean-formalizations",
        ])
        self.assertEqual([g["where"] for g in got], ["arXiv", "Hexagon", "Palomar"])

    def test_commentary_hub_html_index_with_repo_and_github_repo(self):
        # 1. html-index hub backed by GitHub Pages repo under docs/ (Sylvia Serfaty pattern)
        serfaty_hub: RS.Hub = {
            "name": "Sylvia Serfaty Commentary Hub",
            "kind": "html-index",
            "url": "https://serfatysylvia.github.io/AI-proofs-commentary/",
            "repo": "serfatysylvia/AI-proofs-commentary",
            "href_pattern": r"\.html$",
            "exclude_hrefs": ["index.html"],
        }
        idx_html = '<a href="index.html">Home</a> <a href="fu-fano-contact.html">Baohua Fu</a>'
        sub_html = (
            "<html><head><title>Baohua Fu · Fano contact manifolds · AI-generated proofs commentary</title></head>"
            '<body><p>Commentary on <a href="https://arxiv.org/abs/2611.01423">2611.01423</a> and OpenAI.</p></body></html>'
        )
        with patch.object(SB, "get_text", side_effect=lambda u, **kw: idx_html if u.endswith("/") else sub_html):
            got = RS.build_hub_strategy(serfaty_hub, recent_files_fn=lambda *_: {"docs/fu-fano-contact.html": "2026-12-17"})(
                dt.date(2026, 12, 15), dt.date(2026, 12, 18))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["author"], "Baohua Fu")
        self.assertEqual(got[0]["date"], "2026-12-17")
        self.assertIn("arxiv/2611.01423", got[0]["records"])

        # 2. github-repo commentary hub (Lance Fortnow pattern)
        repo_hub: RS.Hub = {
            "name": "Lance Fortnow (AI-Papers)",
            "kind": "github-repo",
            "repo": "fortnow/AI-Papers",
            "author": "Lance Fortnow",
            "path_pattern": r"(?:\.md|\.tex)$",
        }
        tex = "Expository rewrite of https://github.com/openai/math/tree/main/preprints/The-Unique-Games-Theorem-September-23-2026"
        with patch.object(SB, "get_json", return_value={"default_branch": "main"}), \
             patch.object(SB, "get_text", return_value=tex):
            got2 = RS.build_hub_strategy(repo_hub, recent_files_fn=lambda *_: {"unique-games-expository.tex": "2026-12-16"})(
                dt.date(2026, 12, 15), dt.date(2026, 12, 18))
        self.assertEqual(len(got2), 1)
        self.assertEqual(got2[0]["author"], "Lance Fortnow")
        self.assertIn("openai-math/The-Unique-Games-Theorem", got2[0]["records"])

    def test_fediverse_candidates_parses_mathstodon_rss(self):
        rss = b"""<rss><channel><item>
            <link>https://mathstodon.xyz/@tao/1178200001</link>
            <pubDate>Thu, 17 Dec 2026 12:00:00 +0000</pubDate>
            <description><![CDATA[<p>Interesting follow-up to OpenAI's proof at <a href="https://arxiv.org/abs/2612.21477">arXiv:2612.21477</a>.</p>]]></description>
        </item><item>
            <link>https://mathstodon.xyz/@tao/1178200002</link>
            <pubDate>Thu, 17 Dec 2026 13:00:00 +0000</pubDate>
            <description><![CDATA[<p>Good morning everyone!</p>]]></description>
        </item></channel></rss>"""
        acct: RS.FediverseAccount = {"name": "Terence Tao", "feed": "https://mathstodon.xyz/@tao.rss", "author": "Terence Tao"}
        got = RS.FediverseFeedStrategy(acct, fetch_fn=lambda _: rss)(dt.date(2026, 12, 15), dt.date(2026, 12, 18))
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["where"], got[0]["author"]), ("Mathstodon", "Terence Tao"))
        self.assertEqual(got[0]["records"], ["arxiv/2612.21477"])

    def test_companion_map_propagates_direct_matches_in_report(self):
        paper = rec("openai-math", "VP-and-VNP", "VP != VNP")
        lean = rec("lean", "anthropics__formal-math__vp-vnp", "VP != VNP in Lean",
                   formalizes=[{"identifier": "https://github.com/openai/math/tree/main/preprints/VP-and-VNP-November-23-2026"}])
        comp = RS.CompanionPropagator.build([paper, lean])
        self.assertEqual(comp.edges.get("openai-math/VP-and-VNP"), ["lean/anthropics__formal-math__vp-vnp"])
        cand = RS.candidate("https://example.org/review", "Review of VP != VNP", ["Ada"], "2026-12-17", "Nice review.", "Blog",
                           records=["openai-math/VP-and-VNP"])
        text = RS.report([cand], RS.Matcher([]), {"openai-math/VP-and-VNP": paper}, set(), *WEEK, [],
                        companions=comp, records_by_id={"openai-math/VP-and-VNP": paper, "lean/anthropics__formal-math__vp-vnp": lean})
        self.assertIn("discuss openai-math/VP-and-VNP https://example.org/review", text)
        self.assertIn("companion of openai-math/VP-and-VNP `lean/anthropics__formal-math__vp-vnp`", text)

    def test_ecosystem_registries_include_deepmind_stackexchange_hubs_and_fediverse(self):
        self.assertIn("DeepMind", RS.LABS)
        self.assertIn("Gemini", RS.ARXIV_LABS)
        self.assertIn("crypto.stackexchange.com", RS.SE_SITES)
        self.assertIn("quantumcomputing.stackexchange.com", RS.SE_SITES)
        hubs, fediverse = load_hubs(DATA / "hubs.json")
        self.assertTrue(any(h["kind"] == "html-index" for h in hubs))
        self.assertTrue(any(h["kind"] == "github-repo" for h in hubs))
        self.assertGreaterEqual(len(fediverse), 5)

if __name__ == "__main__":
    unittest.main()
