"""Citation-driven response discovery strategies: citation graph, 0-discussion anomaly audit, INSPIRE, Semantic Scholar/OpenAlex, Zenodo."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from collections import Counter
from typing import Any, Callable, Iterable

import delphi.citations as CG
import delphi.db.store as store
import delphi.index as I
import delphi.sources as S
import delphi.sources.base as SB

from .base import (
    CITATION_CITED_SOURCES,
    CITATION_CITING_SOURCES,
    CITATION_RELATIONS,
    FLAGSHIP_SOURCES,
    MENTIONS,
    RESPONSE_RE,
    Candidate,
    DiscoveryStrategy,
    SearchContext,
    candidate,
    surname,
)

S2_BATCH = (
    "https://api.semanticscholar.org/graph/v1/paper/batch"
    "?fields=title,abstract,authors,publicationDate,externalIds,references.externalIds,references.authors"
)
S2_IDS = 100  # papers per batch request, to keep replies with their references small
OPENALEX = "https://api.openalex.org/works"
OPENALEX_ARXIV = "S4306400194"  # arXiv's OpenAlex source id
OPENALEX_IDS = 50
INSPIRE = "https://inspirehep.net/api/literature"
INSPIRE_FIELDS = (
    "arxiv_eprints,titles,authors.full_name,abstracts.value,preprint_date,"
    "references.reference.arxiv_eprint,references.reference.authors.full_name"
)
INSPIRE_DOMAINS = ("hep-", "gr-qc", "nucl-", "quant-ph", "math-ph")  # arXiv categories INSPIRE lists
INSPIRE_IDS = 50
ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)


def physics(e: dict[str, Any]) -> bool:
    return (e.get("domain") or "").startswith(INSPIRE_DOMAINS)


def citing(papers: Iterable[dict[str, Any] | None]) -> list[Candidate]:
    """Papers (in Semantic Scholar's shape) whose abstract names a cited arXiv paper by id or independent surname."""
    out = []
    for p in filter(None, papers):
        abstract, own = p.get("abstract") or "", {surname(a.get("name")) for a in p.get("authors") or []}
        ids = []
        for r in p.get("references") or []:
            arxiv = (r.get("externalIds") or {}).get("ArXiv")
            names = {surname(a.get("name")) for a in r.get("authors") or []} - {""}
            if arxiv and not names & own and (arxiv in abstract or any(re.search(rf"\b{re.escape(n)}\b", abstract) for n in names)):
                ids.append(f"arxiv/{arxiv}")
        if ids and (key := (p.get("externalIds") or {}).get("ArXiv")):
            out.append(
                candidate(
                    f"https://arxiv.org/abs/{key}",
                    p.get("title") or "",
                    [a.get("name") or "" for a in p.get("authors") or []],
                    p.get("publicationDate") or "",
                    SB.trim(abstract),
                    "arXiv",
                    records=ids,
                    how="cites",
                )
            )
    return out


def inspire_paper(m: dict[str, Any]) -> dict[str, Any]:
    """Adapts an INSPIRE metadata record into Semantic Scholar's paper shape."""
    names = lambda authors: [{"name": a.get("full_name")} for a in authors or []]  # noqa: E731
    return {
        "externalIds": {"ArXiv": m["arxiv_eprints"][0]["value"]},
        "title": m["titles"][0]["title"],
        "authors": names(m.get("authors")),
        "abstract": (m.get("abstracts") or [{}])[0].get("value", ""),
        "publicationDate": m.get("preprint_date", ""),
        "references": [
            {"externalIds": {"ArXiv": r["reference"].get("arxiv_eprint")}, "authors": names(r["reference"].get("authors"))}
            for r in m.get("references") or []
        ],
    }


def openalex_abstract(inv: dict[str, list[int]] | None) -> str:
    """Reconstructs an abstract string from OpenAlex's inverted index."""
    if not inv:
        return ""
    words_by_pos = sorted((pos, word) for word, positions in inv.items() for pos in positions)
    return " ".join(word for _, word in words_by_pos)


def openalex_arxiv_id(w: dict[str, Any]) -> str:
    """Extracts an arXiv id from an OpenAlex work's DOI or locations."""
    if m := ARXIV_DOI.search(w.get("doi") or ""):
        return m[1]
    for loc in w.get("locations") or []:
        if m := ARXIV_URL.search(loc.get("landing_page_url") or loc.get("pdf_url") or ""):
            return m[1]
    return ""


def openalex_authors(w: dict[str, Any]) -> list[dict[str, str]]:
    return [{"name": (a.get("author") or {}).get("display_name") or ""} for a in w.get("authorships") or []]


def openalex_papers(keys: list[str]) -> list[dict[str, Any]]:
    """OpenAlex fallback when Semantic Scholar rate-limits keyless requests; returns Semantic Scholar's paper shape."""
    works: list[dict[str, Any]] = []
    for i in range(0, len(keys), OPENALEX_IDS):
        dois = "|".join(f"https://doi.org/10.48550/arXiv.{k}" for k in keys[i:i + OPENALEX_IDS])
        q = urllib.parse.urlencode({
            "filter": f"doi:{dois}",
            "select": "id,doi,title,publication_date,authorships,abstract_inverted_index,referenced_works,locations",
            "per-page": OPENALEX_IDS,
        })
        works.extend(SB.get_json(f"{OPENALEX}?{q}", cache=False).get("results") or [])
    ref_ids = sorted({r.rsplit("/", 1)[-1] for w in works if w.get("abstract_inverted_index") for r in w.get("referenced_works") or []})
    resolved: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ref_ids), OPENALEX_IDS):
        ids = "|".join(ref_ids[i:i + OPENALEX_IDS])
        q = urllib.parse.urlencode({
            "filter": f"ids.openalex:{ids},locations.source.id:{OPENALEX_ARXIV}",
            "select": "id,doi,locations,authorships",
            "per-page": OPENALEX_IDS,
        })
        for rw in SB.get_json(f"{OPENALEX}?{q}", cache=False).get("results") or []:
            if arxiv := openalex_arxiv_id(rw):
                resolved[rw["id"]] = {"externalIds": {"ArXiv": arxiv}, "authors": openalex_authors(rw)}
    out = []
    for w in works:
        if not (arxiv := openalex_arxiv_id(w)):
            continue
        out.append({
            "externalIds": {"ArXiv": arxiv},
            "title": w.get("title") or "",
            "authors": openalex_authors(w),
            "abstract": openalex_abstract(w.get("abstract_inverted_index")),
            "publicationDate": w.get("publication_date") or "",
            "references": [resolved[r] for r in w.get("referenced_works") or [] if r in resolved],
        })
    return out


def cited_record_id(ref: dict[str, Any]) -> str:
    """Canonical indexed id for an extracted reference, including a DOI that names a Zenodo record."""
    tid, url = ref.get("target_id") or "", ref.get("target_url") or ""
    if url:
        try:
            src, key = S.detect(url)
        except ValueError:
            pass
        else:
            if src.name != "web":
                return f"{src.name}/{key}"
    return tid


def citation_signal(
    title: str,
    summary: str,
    citing_authors: str,
    relation: str,
    cited_id: str,
    cited_source: str,
    cited_authors: str,
    cited_cites: int,
) -> bool:
    """True when an independent citing paper/repo shows direct response signal (not a passing bibliography entry or Lake import)."""
    if relation in ("formalizes", "extends", "reproduces"):
        return True
    text = f"{title or ''} {summary or ''}"
    cited_surnames = {surname(a) for a in re.split(r"[;,]", cited_authors or "")} - {""}
    own_surnames = {surname(a) for a in re.split(r"[;,]", citing_authors or "")} - {""}
    indep_surnames = {n for n in (cited_surnames - own_surnames) if len(n) >= 4}
    if indep_surnames and any(re.search(rf"\b{re.escape(n)}\b", text) for n in indep_surnames):
        return True
    cited_key = cited_id.split("/", 1)[1] if "/" in cited_id else cited_id
    if cited_source in ("arxiv", "hexagon", "palomar") and cited_key in text:
        return True
    if cited_source in ("github", "lean") and "__" in cited_key:
        repo_slug = cited_key.split("__", 1)[1]
        if len(repo_slug) >= 6 and repo_slug.lower() in text.lower():
            return True
    high_impact = cited_source != "arxiv" or cited_cites >= 5
    if high_impact and (MENTIONS.search(text) or RESPONSE_RE.search(title or "")):
        return True
    return False


def candidates_from_citation_rows(rows: Iterable[tuple[Any, ...]], *, max_per_target: int = 0) -> list[Candidate]:
    """Converts (citing, cited) DB citation rows into deduplicated Candidate items."""
    grouped: dict[str, tuple[tuple[Any, ...], list[str]]] = {}
    per_target: Counter[str] = Counter()
    for row in rows:
        citing_id, cited_id, url, title, authors, published, summary, source, relation, cited_source, cited_authors, cited_cites = row
        if max_per_target and per_target[cited_id] >= max_per_target:
            continue
        if not citation_signal(
            title or "", summary or "", authors or "", relation or "",
            cited_id, cited_source or "", cited_authors or "", int(cited_cites or 0),
        ):
            continue
        per_target[cited_id] += 1
        grouped.setdefault(citing_id, (row, []))[1].append(cited_id)
    where_map = {"arxiv": "arXiv", "hexagon": "Hexagon", "palomar": "Palomar", "github": "GitHub"}
    out: list[Candidate] = []
    for citing_id, (row, cited_ids) in grouped.items():
        _, _, url, title, authors, published, summary, source, *_ = row
        author_list = [a.strip() for a in re.split(r";", authors or "") if a.strip()]
        fallback_url = f"https://hexagonmath.org/{citing_id.split('/', 1)[1]}v1" if source == "hexagon" else ""
        out.append(
            candidate(
                url or fallback_url,
                SB.clean(title),
                author_list,
                (published or "")[:10],
                SB.trim(summary or ""),
                where_map.get(source, source),
                records=dict.fromkeys(cited_ids),
                how="cites",
                full=f"{title or ''} {summary or ''}",
            )
        )
    return out


class InspireCitationStrategy(DiscoveryStrategy):
    """New physics papers that cite an indexed arXiv record and name it in their abstract (via INSPIRE)."""

    name = "INSPIRE citations"
    category = "citations"

    def find(self, ctx: SearchContext) -> list[Candidate]:
        keys = [e["key"] for e in ctx.papers() if physics(e)]
        out: list[Candidate] = []
        for i in range(0, len(keys), INSPIRE_IDS):
            q = urllib.parse.urlencode({"q": " or ".join(f"arxiv:{k}" for k in keys[i:i + INSPIRE_IDS]), "size": INSPIRE_IDS, "fields": INSPIRE_FIELDS})
            hits = SB.get_json(f"{INSPIRE}?{q}", cache=False)["hits"]["hits"]
            out += citing(inspire_paper(h["metadata"]) for h in hits if h["metadata"].get("arxiv_eprints"))
        return out


class SemanticScholarStrategy(DiscoveryStrategy):
    """New non-physics papers citing an arXiv record and naming it in their abstract (S2 with OpenAlex fallback on 429)."""

    name = "Semantic Scholar citations"
    category = "citations"

    def find(self, ctx: SearchContext) -> list[Candidate]:
        keys = [e["key"] for e in ctx.papers() if not physics(e)]
        api_key = os.environ.get("S2_API_KEY", "").strip()
        out: list[Candidate] = []
        for i in range(0, len(keys), S2_IDS):
            body = json.dumps({"ids": [f"ARXIV:{k}" for k in keys[i:i + S2_IDS]]}).encode()
            try:
                out += citing(SB.get_json(S2_BATCH, data=body, cache=False, headers={"x-api-key": api_key} if api_key else None))
            except SB.SourceError as err:
                if "HTTP 429" in str(err):
                    out += citing(openalex_papers(keys[i:]))
                    break
                raise SB.SourceError(f"{err}{'' if api_key else '; set S2_API_KEY'}") from None
        return out


class ZenodoCitationStrategy(DiscoveryStrategy):
    """Zenodo records whose abstracts name an independently authored indexed work in their bibliography."""

    name = "Zenodo citations"
    category = "citations"

    def __init__(self, *, extract_fn: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None):
        self._extract_fn = extract_fn

    def find(self, ctx: SearchContext) -> list[Candidate]:
        extract = self._extract_fn or CG.extract_zenodo
        papers = ctx.live_fn("source = 'zenodo' AND entry->>'published' BETWEEN %s AND %s", [ctx.start.isoformat(), ctx.end.isoformat()])
        refs_by_id = {
            I.rid(e): extract({"id": I.rid(e), "source": e["source"], "url": e.get("url"), "record": e})
            for e in papers
        }
        ids = sorted({rid for refs in refs_by_id.values() for ref in refs if (rid := cited_record_id(ref))})
        linked = {I.rid(e): e for e in ctx.live_fn("id = ANY(%s)", [ids])} if ids else {}
        out: list[Candidate] = []
        for e in papers:
            citing_id = I.rid(e)
            own = {surname(a) for a in e.get("authors") or []} - {""}
            abstract = SB.clean(e.get("summary"))
            records = []
            for ref in refs_by_id[citing_id]:
                rid = cited_record_id(ref)
                target = linked.get(rid)
                if not target or rid == citing_id:
                    continue
                names = {surname(a) for a in target.get("authors") or []} - {""}
                if names & own:
                    continue
                identifiers = [target.get("url") or "", target.get("doi") or ""]
                if target["source"] in ("arxiv", "zenodo"):
                    identifiers.append(target["key"])
                named_in_abstract = any(x and x.lower() in abstract.lower() for x in identifiers)
                named_in_abstract = named_in_abstract or any(re.search(rf"\b{re.escape(n)}\b", abstract, re.I) for n in names)
                if named_in_abstract:
                    records.append(rid)
            if records:
                out.append(
                    candidate(
                        e.get("url") or f"https://zenodo.org/records/{e['key']}",
                        e.get("title") or "",
                        e.get("authors") or [],
                        e.get("published") or "",
                        SB.trim(abstract),
                        "Zenodo",
                        records=dict.fromkeys(records),
                        how="cites",
                        full=f"{e.get('title', '')} {abstract}",
                    )
                )
        return out


class DatabaseCitationStrategy(DiscoveryStrategy):
    """Shared base for strategies querying scholarly edges in open_index.citations (excluding Lake dependency imports)."""

    max_per_target: int = 0

    def query_rows(self, ctx: SearchContext) -> list[tuple[Any, ...]]:
        raise NotImplementedError

    def find(self, ctx: SearchContext) -> list[Candidate]:
        try:
            rows = self.query_rows(ctx)
        except (Exception, SystemExit):
            return []
        return candidates_from_citation_rows(rows, max_per_target=self.max_per_target)


class CitationGraphStrategy(DatabaseCitationStrategy):
    """Recent independent papers and Lean formalizations (arXiv, Hexagon, Palomar, GitHub) citing/formalizing indexed records."""

    name = "Citation graph"
    category = "citation_graph"

    def query_rows(self, ctx: SearchContext) -> list[tuple[Any, ...]]:
        return store.conn().execute(
            "SELECT c.citing_id, c.cited_id, r1.url, r1.title, r1.authors, r1.published::text, "
            "r1.record->>'summary', r1.source, c.relation, "
            "r2.source, r2.authors, r2.citations_count "
            "FROM open_index.citations c "
            "JOIN open_index.records r1 ON r1.id = c.citing_id "
            "JOIN open_index.records r2 ON r2.id = c.cited_id "
            "WHERE c.same_group = false AND c.relation = ANY(%s) "
            "AND r1.source = ANY(%s) AND r1.published BETWEEN %s AND %s "
            "AND r2.source = ANY(%s) "
            "ORDER BY r2.citations_count DESC, r1.published DESC",
            (
                list(CITATION_RELATIONS),
                list(CITATION_CITING_SOURCES),
                ctx.start.isoformat(),
                ctx.end.isoformat(),
                list(CITATION_CITED_SOURCES),
            ),
        ).fetchall()


class UndiscussedFlagshipStrategy(DatabaseCitationStrategy):
    """Anomaly-driven audit: independent responses for high-cited or flagship lab records sitting at discussed = 0."""

    name = "Undiscussed flagships"
    category = "audit"
    max_per_target = 3

    def __init__(self, *, target_limit: int = 30, max_per_target: int = 3):
        self.target_limit = target_limit
        self.max_per_target = max_per_target

    def query_rows(self, ctx: SearchContext) -> list[tuple[Any, ...]]:
        targets = [
            r[0] for r in store.conn().execute(
                "SELECT id FROM open_index.records "
                "WHERE discussed = 0 AND citations_count > 0 "
                "AND title NOT ILIKE '%%formal-conjectures%%' "
                "AND (source = ANY(%s) OR (citations_count >= 3 AND (source <> 'github' OR (published >= '2026-06-01' AND (COALESCE((record->>'formalized')::boolean, false) OR title ILIKE '%%formal%%'))))) "
                "ORDER BY citations_count DESC, published DESC NULLS LAST LIMIT %s",
                (list(FLAGSHIP_SOURCES), self.target_limit),
            ).fetchall()
        ]
        if not targets:
            return []
        return store.conn().execute(
            "SELECT c.citing_id, c.cited_id, r1.url, r1.title, r1.authors, r1.published::text, "
            "r1.record->>'summary', r1.source, c.relation, "
            "r2.source, r2.authors, r2.citations_count "
            "FROM open_index.citations c "
            "JOIN open_index.records r1 ON r1.id = c.citing_id "
            "JOIN open_index.records r2 ON r2.id = c.cited_id "
            "WHERE c.same_group = false AND c.relation = ANY(%s) AND c.cited_id = ANY(%s) "
            "AND r1.source = ANY(%s) AND (r1.published IS NULL OR r1.published <= %s) "
            "ORDER BY r2.citations_count DESC, r1.published DESC NULLS LAST",
            (list(CITATION_RELATIONS), targets, list(CITATION_CITING_SOURCES), ctx.end.isoformat()),
        ).fetchall()


PROBLEM_CATALOG_SOURCES = ("formal-conjectures", "unsolvedmath", "open-problem-garden")
PROBLEM_GENERIC_WORDS = frozenset({
    "a", "an", "and", "conjecture", "conjectures", "for", "hypothesis", "in", "its", "of", "on", "open",
    "over", "problem", "problems", "proof", "proves", "theorem", "the", "to", "with", "wikipedia",
})


def problem_core_tokens(title: str) -> tuple[str, ...]:
    """Extracts distinctive lowercase tokens from an open-problem or conjecture title."""
    cleaned = re.sub(r"['’]s\b", "", SB.clean(title).lower())
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    return tuple(t for t in cleaned.split() if len(t) >= 3 and t not in PROBLEM_GENERIC_WORDS)


class UnlinkedProblemStrategy(DiscoveryStrategy):
    """Audit strategy: flags open/partial catalog problems matching indexed flagship breakthroughs with no solves link.

    Prevents newly claimed resolutions (e.g. Millennium BSD, ERH, Schanuel, Beal, Erdős–Mollin–Walsh) from
    remaining unlinked and marked `open` in open-problem registries (`formal-conjectures`, `unsolvedmath`,
    `open-problem-garden`).
    """

    name = "Unlinked open problems"
    category = "audit"

    def __init__(
        self,
        *,
        load_pairs_fn: Callable[[SearchContext], tuple[list[tuple[str, str, str]], list[tuple[str, str, str, str, str, str]]]] | None = None,
        max_candidates: int = 40,
    ):
        self._load_pairs = load_pairs_fn
        self.max_candidates = max_candidates

    def _query_pairs(self, ctx: SearchContext) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str, str, str, str]]]:
        conn = store.conn()
        problems = conn.execute(
            "SELECT id, title, source FROM open_index.records "
            "WHERE source = ANY(%s) AND record ? 'problem' "
            "AND COALESCE(record->'problem'->>'status', 'open') IN ('open', 'partial') "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM jsonb_array_elements(COALESCE(record->'discussion', '[]'::jsonb)) d "
            "  WHERE d->>'stance' = 'solves'"
            ")",
            (list(PROBLEM_CATALOG_SOURCES),),
        ).fetchall()
        papers = conn.execute(
            "SELECT id, url, title, authors, published::text, record->>'summary' FROM open_index.records "
            "WHERE source = ANY(%s) AND NOT COALESCE(withdrawn, false) "
            "AND (published >= %s OR citations_count >= 10 OR discussed >= 5) "
            "ORDER BY published DESC NULLS LAST, citations_count DESC LIMIT 300",
            (list(FLAGSHIP_SOURCES), ctx.start.isoformat()),
        ).fetchall()
        return problems, papers

    def find(self, ctx: SearchContext) -> list[Candidate]:
        try:
            problems, papers = self._load_pairs(ctx) if self._load_pairs else self._query_pairs(ctx)
        except (Exception, SystemExit):
            return []

        indexed_papers: list[tuple[tuple[str, str, str, str, str, str], set[str], str]] = []
        for row in papers:
            _, _, title, _, _, _ = row
            toks = set(problem_core_tokens(title or ""))
            if toks:
                indexed_papers.append((row, toks, SB.clean(title or "").lower()))

        out: list[Candidate] = []
        for pid, ptitle, psource in problems:
            core = problem_core_tokens(ptitle or "")
            if not core:
                continue
            # Require either >= 2 distinctive tokens or a single distinctive proper-name token (>= 6 chars)
            # coupled with "conjecture"/"hypothesis"/"problem" in both titles to avoid broad collisions.
            if len(core) == 1 and len(core[0]) < 6:
                continue
            core_set = set(core)
            is_named_conj = bool(re.search(r"\b(?:conjecture|hypothesis)\b", ptitle or "", re.I))
            for (rid, url, rtitle, rauthors, rpub, rsummary), paper_toks, paper_low in indexed_papers:
                if not core_set <= paper_toks:
                    continue
                if len(core_set) == 1 and not (is_named_conj and re.search(r"\b(?:conjecture|hypothesis)\b", paper_low)):
                    continue
                authors = [a.strip() for a in str(rauthors or "").split(",") if a.strip()] or ["OpenAI"]
                out.append(
                    candidate(
                        url,
                        rtitle or rid,
                        authors,
                        (rpub or "")[:10],
                        SB.trim(rsummary or ""),
                        f"Problem registry audit ({psource})",
                        records=[pid],
                        how="solves?",
                        full=f"{ptitle} {rtitle} {rsummary or ''}",
                    )
                )
                if len(out) >= self.max_candidates:
                    return out
        return out
