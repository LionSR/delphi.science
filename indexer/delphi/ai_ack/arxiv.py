"""arXiv candidate discovery (INSPIRE-HEP, arXiv comments, local abstracts/cohorts) and paper inspection."""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import io
import json
import re
import tarfile
import time
import urllib.parse
from typing import Any, Iterable

import delphi.core as CC
import delphi.db.store as store
import delphi.sources.base as SB

from .cache import INSPIRE_LIT, ai_cache, arxiv_cit_cache, cache_root, effective_disclosure, today as today_iso
from .catalog import NEGATION_SENTENCE_RE, ids_to_providers_and_labels
from .extract import extract_disclosure_from_sections, extract_pdf_ack, html_to_sections, tex_to_sections
from .registries import ML_DOMAINS

PARSER_VERSION = 6


def _ack_spellings(template: str, terms: Iterable[str]) -> list[str]:
    """Expands a query template across both UK ('acknowledgements') and US ('acknowledgments') spellings."""
    return [template.format(ack=ack, term=t) for t in terms for ack in ("acknowledgements", "acknowledgments")]


INSPIRE_ACK_QUERIES: tuple[str, ...] = tuple([
    'ft "use of ai"',
    'ft "use of generative ai"',
    'ft "declaration of generative ai"',
    'ft "ai disclosure"',
    'ft "ai statement"',
    'ft "ai usage"',
    'ft "ai assistance"',
    'ft "ai-assisted"',
    'ft "ai-based tools"',
    'ft "generative ai" and ft "writing process"',
    *_ack_spellings(
        'ft "{ack}" and ft "{term}"',
        ("generative ai", "large language", "ai tools", "llm", "artificial intelligence", "openai", "anthropic", "deepmind"),
    ),
    'ft "claude opus"',
    'ft "claude fable"',
    'ft "claude mythos"',
    'ft "claude sonnet"',
    'ft "claude code"',
    'ft "claude 3.5" or ft "claude 3.7" or ft "claude 4" or ft "claude 4.5" or ft "claude 4.6"',
    'ft "gpt-ada"',
    'ft "gpt-6"',
    'ft "gpt-5.5" or ft "gpt-5.6"',
    'ft "gpt-5.1" or ft "gpt-5.2" or ft "gpt-5.3" or ft "gpt-5.4"',
    'ft "gpt-5"',
    'ft "gpt-4o" or ft "gpt-4.1" or ft "gpt-4.5"',
    'ft "o3" and ft "openai"',
    'ft "o1" and ft "openai"',
    'ft "o3-pro" or ft "o3-mini" or ft "o4-mini" or ft "o1-pro"',
    'ft "gemini 4"',
    'ft "gemini 3" or ft "gemini 3.1" or ft "gemini 3.5"',
    'ft "gemini 2.5" or ft "gemini 2.0" or ft "gemini pro" or ft "gemini deep think"',
    'ft "antigravity" and ft "gemini"',
    'ft "aristotle" and ft "lean"',
    'ft "alphaproof" or ft "alphaevolve" or ft "axiomprover" or ft "texra"',
    'ft "deepseek-r1" or ft "deepseek-v3"',
    'ft "grok 3" or ft "grok-3" or ft "grok 4"',
    'ft "qwen 2.5" or ft "qwen 3" or ft "qwen2.5" or ft "qwen3"',
    *_ack_spellings(
        'ft "{ack}" and ft "{term}"',
        ("claude", "chatgpt", "gemini", "codex", "gpt-5", "gpt-4", "deepseek", "grok", "qwen", "kimi", "glm", "minimax", "copilot", "cursor", "perplexity"),
    ),
    'ft "claude" and ft "writing"',
    'ft "chatgpt" and ft "writing"',
    'ft "gemini" and ft "writing"',
    'ft "gpt-5" and ft "writing"',
    'ft "gpt-4" and ft "writing"',
    'ft "claude" and ft "editing"',
    'ft "chatgpt" and ft "editing"',
    'ft "gemini" and ft "editing"',
    'ft "claude" and ft "proof"',
    'ft "gemini" and ft "proof"',
    'ft "chatgpt" and ft "proof"',
    'ft "claude" and ft "lean"',
    'ft "gemini" and ft "lean"',
    'ft "gpt-5" and ft "proof"',
    'ft "cursor" and ft "code"',
])

ARXIV_COMMENT_POSITIVE_QUERIES: tuple[str, ...] = (
    '(co:Claude OR co:ChatGPT OR co:Gemini OR co:Codex)',
    '(co:GPT-4 OR co:GPT-5 OR co:GPT-6 OR co:GPT-Ada OR co:DeepSeek OR co:Aristotle OR co:Copilot OR co:Antigravity OR co:TeXRA)',
    '(co:AI-assisted OR co:"generative AI" OR co:"AI assistance" OR co:"AI disclosure" OR co:"large language model")',
    '(co:Claude OR co:ChatGPT OR co:Gemini OR co:GPT OR co:AI OR co:LLM OR co:Codex OR co:Aristotle OR co:TeXRA) AND cat:math.*',
    '(co:Claude OR co:ChatGPT OR co:Gemini OR co:GPT OR co:AI OR co:LLM OR co:Codex OR co:Aristotle OR co:TeXRA) AND (cat:cs.CC OR cat:cs.DS OR cat:cs.DM OR cat:cs.GT OR cat:cs.LO OR cat:cs.CG OR cat:cs.FL OR cat:cs.PL OR cat:cs.SC OR cat:cs.CR OR cat:cs.DC)',
)

ARXIV_COMMENT_NO_AI_QUERIES: tuple[str, ...] = (
    '(co:"no generative AI" OR co:"no AI tools" OR co:"no AI" OR co:"without AI" OR co:"without the use of AI")',
)

INSPIRE_NO_AI_QUERIES: tuple[str, ...] = (
    'ft "no generative ai"',
    'ft "no ai tools"',
    'ft "without the use of ai"',
    'ft "without using ai"',
    'ft "did not use generative ai"',
    'ft "did not use any ai"',
    'ft "did not use ai"',
    'ft "not use large language models"',
    'ft "no large language models were used"',
    'ft "no llms were used"',
    'ft "ai was not used"',
    'ft "generative ai was not used"',
    'ft "use of ai" and ft "none"',
)

LOCAL_ARXIV_ABSTRACT_RE = (
    r"\y(?:ChatGPT|GPT-?(?:[456](?:\.\d+)?|Ada)|Codex|Claude(?:\s+(?:Opus|Sonnet|Fable|Mythos|Code|[\d.]+))?|"
    r"Gemini(?:\s+(?:[\d.]+|Pro|Neon|Carbon|Hydrogen|Argon|Deep\s*Think))?|DeepSeek|Grok|Kimi|Qwen|GLM-?[45]|MiniMax|"
    r"Muse\s+(?:Spark|Ember)|Aristotle|AxiomProver|AlphaProof|AlphaEvolve|Antigravity|AI-assisted|LLM-assisted|AI\s+assistance)\y"
)


def strip_ver(aid: str) -> str:
    return re.sub(r"v\d+$", "", aid.strip())


def date_windows(since: str, until: str = "", chunk_days: int = 62) -> list[tuple[str, str]]:
    """Splits [since, until) into bounded date windows so high-volume queries never truncate older months."""
    start = dt.date.fromisoformat(since)
    end = dt.date.fromisoformat(until) if until else (dt.date.today() + dt.timedelta(days=1))
    if end <= start:
        return [(start.isoformat(), (start + dt.timedelta(days=1)).isoformat())]
    windows: list[tuple[str, str]] = []
    cur = start
    while cur < end:
        nxt = min(end, cur + dt.timedelta(days=chunk_days))
        windows.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt
    return windows


def filter_candidates_by_date(
    candidates: Iterable[str],
    pub_by_aid: dict[str, str],
    *,
    since: str = "",
    until: str = "",
) -> list[str]:
    """Filters candidate arXiv IDs to [since, until) based on known published dates."""
    out: list[str] = []
    for aid in candidates:
        pub = pub_by_aid.get(aid, "")
        if pub:
            if since and pub < since:
                continue
            if until and pub >= until:
                continue
        out.append(aid)
    return out


def _select_queries(mode: str, pos: tuple[str, ...], neg: tuple[str, ...]) -> list[str]:
    queries: list[str] = []
    if mode in ("all", "positive"):
        queries.extend(pos)
    if mode in ("all", "no-ai"):
        queries.extend(neg)
    return queries


def discover_inspire_arxiv_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    until: str = "",
    max_pages: int = 8,
    refresh: bool = False,
    mode: str = "all",
) -> dict[str, set[str]]:
    queries = _select_queries(mode, INSPIRE_ACK_QUERIES, INSPIRE_NO_AI_QUERIES)
    found: dict[str, set[str]] = {}
    cap = max(1, max_pages) * 100

    def _query_window(qterm: str, w_start: str, w_end: str) -> None:
        date_clause = f"de >= {w_start} and de < {w_end}"
        first_params = urllib.parse.urlencode({
            "q": f"({qterm}) and {date_clause}",
            "size": 100,
            "page": 1,
            "fields": "arxiv_eprints",
        })
        first_data = CC.cached_json(
            f"{INSPIRE_LIT}?{first_params}",
            "inspire-ack",
            timeout=20,
            refresh=refresh,
            cache_root=ai_cache(),
            user_agent=SB.USER_AGENT,
        )
        total_hits = int(((first_data or {}).get("hits") or {}).get("total") or 0)
        d_start = dt.date.fromisoformat(w_start)
        d_end = dt.date.fromisoformat(w_end)
        if total_hits > cap and (d_end - d_start).days > 1:
            mid = (d_start + dt.timedelta(days=(d_end - d_start).days // 2)).isoformat()
            _query_window(qterm, w_start, mid)
            _query_window(qterm, mid, w_end)
            return

        for page in range(1, max_pages + 1):
            if page == 1:
                data = first_data
            else:
                params = urllib.parse.urlencode({
                    "q": f"({qterm}) and {date_clause}",
                    "size": 100,
                    "page": page,
                    "fields": "arxiv_eprints",
                })
                data = CC.cached_json(
                    f"{INSPIRE_LIT}?{params}",
                    "inspire-ack",
                    timeout=20,
                    refresh=refresh,
                    cache_root=ai_cache(),
                    user_agent=SB.USER_AGENT,
                )
            hits = ((data or {}).get("hits") or {}).get("hits") or []
            for h in hits:
                eprints = ((h.get("metadata") or {}).get("arxiv_eprints")) or []
                if eprints and eprints[0].get("value"):
                    aid = strip_ver(str(eprints[0]["value"]))
                    if aid in indexed_arxiv_ids:
                        found.setdefault(aid, set()).add("inspire_ft")
            if len(hits) < 100:
                break
            time.sleep(0.12)

    for w_start, w_end in date_windows(since, until, chunk_days=62):
        for qterm in queries:
            _query_window(qterm, w_start, w_end)
    return found


def discover_arxiv_comment_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    until: str = "",
    max_results: int = 200,
    max_pages: int = 4,
    refresh: bool = False,
    mode: str = "all",
    comments_out: dict[str, str] | None = None,
) -> dict[str, set[str]]:
    """Queries arXiv metadata Comments (co:) across all subjects (including pure math.*), with pagination & bisection."""
    queries = _select_queries(mode, ARXIV_COMMENT_POSITIVE_QUERIES, ARXIV_COMMENT_NO_AI_QUERIES)
    windows = date_windows(since, until, chunk_days=124) if since else [("", "")]
    found: dict[str, set[str]] = {}
    page_size = max(1, max_results)
    page_limit = max(1, max_pages)
    cap = page_size * page_limit

    def _fetch_page(qterm: str, date_filter: str, start: int) -> str | None:
        url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
            "search_query": f"{qterm}{date_filter}",
            "start": start,
            "max_results": page_size,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        })
        raw_xml = CC.cached_bytes(
            url,
            "arxiv-comments",
            timeout=25,
            retries=2,
            refresh=refresh,
            cache_root=ai_cache(),
            user_agent=SB.USER_AGENT,
            delay=2.0,
        )
        return raw_xml.decode("utf-8", "replace") if raw_xml else None

    def _consume_entries(xml: str) -> int:
        count = 0
        for entry_m in re.finditer(r"<entry>(.*?)</entry>", xml, re.S):
            count += 1
            entry_xml = entry_m.group(1)
            id_m = re.search(r"<id>https?://arxiv\.org/abs/([^<]+)</id>", entry_xml)
            if not id_m:
                continue
            aid = strip_ver(id_m.group(1))
            if aid not in indexed_arxiv_ids:
                continue
            found.setdefault(aid, set()).add("arxiv_comment")
            if comments_out is not None and aid not in comments_out:
                cmt_m = re.search(r"<arxiv:comment[^>]*>(.*?)</arxiv:comment>", entry_xml, re.S)
                if cmt_m:
                    cmt_txt = SB.clean(cmt_m.group(1))
                    if cmt_txt:
                        comments_out[aid] = cmt_txt
        return count

    def _query_window(qterm: str, w_start: str, w_end: str) -> None:
        date_filter = ""
        if w_start and w_end:
            s_tok = w_start.replace("-", "") + "0000"
            e_tok = (dt.date.fromisoformat(w_end) - dt.timedelta(days=1)).isoformat().replace("-", "") + "2359"
            date_filter = f" AND submittedDate:[{s_tok} TO {e_tok}]"

        first_xml = _fetch_page(qterm, date_filter, 0)
        if not first_xml:
            return
        tot_m = re.search(r"<opensearch:totalResults[^>]*>(\d+)</opensearch:totalResults>", first_xml, re.I)
        total_results = int(tot_m.group(1)) if tot_m else 0
        if w_start and w_end and total_results > cap:
            d_start = dt.date.fromisoformat(w_start)
            d_end = dt.date.fromisoformat(w_end)
            if (d_end - d_start).days > 1:
                mid = (d_start + dt.timedelta(days=(d_end - d_start).days // 2)).isoformat()
                _query_window(qterm, w_start, mid)
                _query_window(qterm, mid, w_end)
                return

        for page_idx in range(page_limit):
            xml = first_xml if page_idx == 0 else _fetch_page(qterm, date_filter, page_idx * page_size)
            if not xml:
                break
            n_entries = _consume_entries(xml)
            if n_entries == 0:
                break
            if total_results > 0:
                if (page_idx + 1) * page_size >= total_results:
                    break
            elif n_entries < page_size:
                break

    for w_start, w_end in windows:
        for qterm in queries:
            _query_window(qterm, w_start, w_end)
    return found


def discover_cohort_arxiv_candidates(
    cohort: str,
    *,
    since: str = "2026-01-01",
    until: str = "",
    division: str = "",
    skip_existing: bool = True,
) -> dict[str, set[str]]:
    """Selects high-signal arXiv cohorts (formalized, discussed, or repeat AI-declaring authors)."""
    c = store.conn()
    has_discl = store.has_column(c, "records", "ai_disclosure")
    params: list[Any] = [since]
    extra_clauses: list[str] = ["(published IS NULL OR published >= %s::date)"]
    if until:
        extra_clauses.append("(published IS NULL OR published < %s::date)")
        params.append(until)
    if division:
        extra_clauses.append("division = %s")
        params.append(division)
    if skip_existing and has_discl:
        extra_clauses.append("ai_disclosure = ''")
    where = " AND ".join(extra_clauses)

    if cohort == "formalized":
        rows = c.execute(
            f"SELECT id FROM open_index.records WHERE source = 'arxiv' AND NOT gone AND NOT withdrawn AND formalized AND {where}",
            params,
        ).fetchall()
        return {rid.split("/", 1)[1]: {"cohort_formalized"} for (rid,) in rows if "/" in rid}

    if cohort == "discussed":
        rows = c.execute(
            f"SELECT id FROM open_index.records WHERE source = 'arxiv' AND NOT gone AND NOT withdrawn AND discussed > 0 AND {where}",
            params,
        ).fetchall()
        return {rid.split("/", 1)[1]: {"cohort_discussed"} for (rid,) in rows if "/" in rid}

    if cohort == "ai-authors":
        generic = {"openai", "anthropic", "google", "google deepmind", "deepmind", "unknown", "anonymous"}
        decl_cond = "(ai_disclosure = 'declared' OR cardinality(ai_providers) > 0)" if has_discl else "cardinality(ai_providers) > 0"
        counts: dict[str, int] = {}
        for (authors,) in c.execute(
            f"SELECT record->'authors' FROM open_index.records WHERE NOT gone AND {decl_cond}"
        ).fetchall():
            if not isinstance(authors, list):
                continue
            for a in authors:
                na = str(a or "").strip().lower()
                if len(na) >= 6 and na not in generic:
                    counts[na] = counts.get(na, 0) + 1
        repeat_authors = {a for a, n in counts.items() if n >= 2}
        if not repeat_authors:
            return {}
        out: dict[str, set[str]] = {}
        for rid, authors in c.execute(
            f"SELECT id, record->'authors' FROM open_index.records WHERE source = 'arxiv' AND NOT gone AND NOT withdrawn AND {where}",
            params,
        ).fetchall():
            if "/" not in rid or not isinstance(authors, list):
                continue
            if any(str(a or "").strip().lower() in repeat_authors for a in authors):
                out[rid.split("/", 1)[1]] = {"cohort_ai_authors"}
        return out

    return {}


def discover_local_arxiv_candidates(since: str = "2026-01-01", until: str = "") -> dict[str, set[str]]:
    params: list[Any] = [since, LOCAL_ARXIV_ABSTRACT_RE, LOCAL_ARXIV_ABSTRACT_RE]
    until_sql = ""
    if until:
        until_sql = " AND (published IS NULL OR published < %s::date)"
        params.append(until)
    rows = store.conn().execute(
        f"""
        SELECT id
        FROM open_index.records
        WHERE source = 'arxiv'
          AND (published IS NULL OR published >= %s::date)
          AND (abstract ~* %s OR title ~* %s){until_sql}
        """,
        params,
    ).fetchall()
    return {rid.split("/", 1)[1]: {"local_abstract"} for (rid,) in rows if "/" in rid}


def fetch_arxiv_html(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[str | None, str]:
    url = f"https://arxiv.org/html/{arxiv_id}"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    for path in (ai_cache() / "html" / hkey, arxiv_cit_cache() / "html" / hkey):
        if (offline or not refresh) and path.exists():
            raw = path.read_bytes()
            if raw != b"__404__" and (b"ltx_" in raw[:8000] or b"<article" in raw[:8000] or b"<section" in raw[:8000]):
                return raw.decode("utf-8", "replace"), url
    if offline:
        return None, url
    raw = CC.cached_bytes(url, "html", timeout=25, retries=2, refresh=refresh, cache_root=ai_cache(), user_agent=SB.USER_AGENT)
    if raw and (b"ltx_" in raw[:8000] or b"<article" in raw[:8000] or b"<section" in raw[:8000]):
        return raw.decode("utf-8", "replace"), url
    return None, url


def fetch_arxiv_tex(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[str | None, str, bytes | None]:
    url = f"https://arxiv.org/e-print/{arxiv_id}"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    raw: bytes | None = None
    for path in (ai_cache() / "src" / hkey, arxiv_cit_cache() / "src" / hkey):
        if (offline or not refresh) and path.exists():
            cand = path.read_bytes()
            if cand != b"__404__":
                raw = cand
                break
    if raw is None and not offline:
        raw = CC.cached_bytes(url, "src", timeout=25, retries=2, refresh=refresh, cache_root=ai_cache(), user_agent=SB.USER_AGENT)
    if not raw:
        return None, url, None
    if raw.lstrip()[:5] == b"%PDF-":
        return None, url, raw

    tex_parts: list[str] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for m in tf.getmembers():
                if not m.isfile() or m.size > 3_000_000 or not m.name.lower().endswith(".tex"):
                    continue
                f = tf.extractfile(m)
                if f:
                    tex_parts.append(f.read().decode("utf-8", "replace"))
    except tarfile.TarError:
        try:
            body = gzip.decompress(raw).decode("utf-8", "replace")
            if "\\begin" in body or "\\section" in body:
                tex_parts.append(body)
        except OSError:
            if b"\\begin" in raw or b"\\section" in raw:
                tex_parts.append(raw.decode("utf-8", "replace"))

    return ("\n\n".join(tex_parts) if tex_parts else None), url, None


def fetch_arxiv_pdf(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[bytes | None, str]:
    url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    for path in (ai_cache() / "pdf" / hkey, cache_root() / "pdf" / hkey):
        if (offline or not refresh) and path.exists():
            raw = path.read_bytes()
            if raw != b"__404__" and raw.lstrip()[:5] == b"%PDF-":
                return raw, url
    if offline:
        return None, url
    raw = CC.cached_bytes(url, "pdf", timeout=30, retries=2, refresh=refresh, cache_root=ai_cache(), user_agent=SB.USER_AGENT)
    if raw and raw.lstrip()[:5] == b"%PDF-":
        return raw, url
    return None, url


def build_arxiv_result(hit: dict[str, Any], *, source_kind: str, url: str, today: str) -> dict[str, Any]:
    state = hit["ai_disclosure"]
    if state == "none_found":
        return {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []}
    return {
        "ai_disclosure": state,
        "ai_providers": hit["ai_providers"],
        "ai_model_ids": hit["ai_model_ids"],
        "ai_models": hit["ai_models"],
        "ai_acknowledgement": {
            "source": source_kind,
            "section": hit["section"],
            "quote": hit["quote"],
            "url": url,
            "extracted_at": today,
        },
    }


def extract_arxiv_comment_disclosure(comment: str, *, is_ml: bool) -> dict[str, Any] | None:
    """Checks an arXiv metadata Comment field for an explicit AI disclosure or explicit no-AI statement."""
    c = SB.clean(comment)
    if not c or len(c) < 6:
        return None
    sections = (
        [("AI Disclosure", c)]
        if re.search(
            r"\b(?:ai[- ]assisted|ai\s+assistance|developed\s+with\s+ai|written\s+(?:up\s+)?with|no\s+(?:generative[- ])?ai|without\s+(?:the\s+use\s+of\s+)?(?:generative[- ])?ai)\b",
            c,
            re.I,
        )
        else [("arXiv comment", c)]
    )
    hit = extract_disclosure_from_sections(sections, is_ml_paper=is_ml, allow_body_fallback=True)
    if hit and hit["ai_disclosure"] in ("declared", "explicit_none"):
        hit["section"] = "arXiv comment"
        return hit
    if re.search(r"\bai[- ]assisted\s+(?:proof|paper|manuscript|formalization|research|work)\b", c, re.I) and not NEGATION_SENTENCE_RE.search(c):
        return {
            "ai_disclosure": "declared",
            "ai_providers": ["other"],
            "ai_model_ids": [],
            "ai_models": [],
            "quote": c[:520],
            "section": "arXiv comment",
        }
    return None


# Official lab-announced model disclosures for arXiv preprints whose initial v1 text leaves the model unnamed
# or uses a newly launched model name. Checked before cached arXiv HTML/TeX parses.
CURATED_ARXIV_AI_DISCLOSURES: dict[str, dict[str, Any]] = {
    "2612.30255": {
        "model_ids": ["gpt-ada"],
        "source": "venue",
        "section": "OpenAI Voyager announcement",
        "quote": "OpenAI identified the frontier model used with G. Bruno De Luca, Eva Silverstein, and Gonzalo Torroba to develop this explicit de Sitter model in M theory as GPT-Ada.",
        "url": "https://openai.com/index/gpt-ada-physics/",
    },
    "2612.33953": {
        "model_ids": ["gpt-ada"],
        "source": "arxiv_html",
        "section": "Acknowledgements",
        "quote": "The results in this manuscript were obtained with the extensive assistance of GPT-Ada, the first model in the OpenAI Voyager program.",
        "url": "https://arxiv.org/html/2612.33953",
    },
    "2611.23374": {
        "model_ids": ["claude-opus-5.5", "claude-fable-5.1", "claude-code"],
        "source": "venue",
        "section": "Anthropic Science",
        "quote": "Ben Safdi and collaborators used Claude Code with Claude Opus 5.5 and Claude Fable 5.1 to build axionMultiPhysics and optimize the Cal Axion LC (CAL) dark matter detector.",
        "url": "https://www.anthropic.com/research/will-claude-discover-dark-matter",
    },
}


def curated_arxiv_result(arxiv_id: str, *, today: str = "") -> dict[str, Any] | None:
    spec = CURATED_ARXIV_AI_DISCLOSURES.get(strip_ver(arxiv_id))
    if not spec:
        return None
    provs, mids, labels = ids_to_providers_and_labels(spec["model_ids"])
    return {
        "ai_disclosure": "declared",
        "ai_providers": provs,
        "ai_model_ids": mids,
        "ai_models": labels,
        "ai_acknowledgement": {
            "source": spec["source"],
            "section": spec["section"],
            "quote": spec["quote"],
            "url": spec["url"],
            "extracted_at": today or today_iso(),
        },
    }


def inspect_arxiv_paper(
    arxiv_id: str,
    *,
    subject: str = "",
    comment: str = "",
    refresh: bool = False,
    offline: bool = False,
) -> dict[str, Any] | None:
    today = today_iso()
    if curated := curated_arxiv_result(arxiv_id, today=today):
        return curated
    parsed_dir = ai_cache() / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)
    cache_file = parsed_dir / f"{arxiv_id.replace('/', '_')}.json"
    is_ml = subject in ML_DOMAINS

    if not refresh and cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("v") == PARSER_VERSION:
                res = cached.get("result")
                if comment and (res is None or effective_disclosure(res) == "none_found"):
                    cmt_hit = extract_arxiv_comment_disclosure(comment, is_ml=is_ml)
                    if cmt_hit:
                        return build_arxiv_result(cmt_hit, source_kind="arxiv_comment", url=f"https://arxiv.org/abs/{arxiv_id}", today=today)
                return res
        except (OSError, ValueError):
            pass

    result: dict[str, Any] | None = None

    page_html, html_url = fetch_arxiv_html(arxiv_id, refresh=refresh, offline=offline)
    if page_html:
        hit = extract_disclosure_from_sections(html_to_sections(page_html), is_ml_paper=is_ml, allow_body_fallback=True)
        if hit:
            result = build_arxiv_result(hit, source_kind="arxiv_html", url=html_url, today=today)

    if result is None and not page_html:
        tex, _, pdf_from_eprint = fetch_arxiv_tex(arxiv_id, refresh=refresh, offline=offline)
        if tex:
            hit = extract_disclosure_from_sections(tex_to_sections(tex), is_ml_paper=is_ml, allow_body_fallback=True)
            if hit:
                result = build_arxiv_result(hit, source_kind="arxiv_tex", url=f"https://arxiv.org/abs/{arxiv_id}", today=today)
        elif pdf_from_eprint:
            pdf_hit = extract_pdf_ack(pdf_from_eprint, is_ml_paper=is_ml)
            if pdf_hit:
                result = build_arxiv_result(pdf_hit, source_kind="arxiv_pdf", url=f"https://arxiv.org/pdf/{arxiv_id}.pdf", today=today)
        else:
            pdf_bytes, pdf_url = fetch_arxiv_pdf(arxiv_id, refresh=refresh, offline=offline)
            if pdf_bytes:
                pdf_hit = extract_pdf_ack(pdf_bytes, is_ml_paper=is_ml)
                if pdf_hit:
                    result = build_arxiv_result(pdf_hit, source_kind="arxiv_pdf", url=pdf_url, today=today)

    if not offline or page_html or result is not None:
        try:
            cache_file.write_text(json.dumps({"v": PARSER_VERSION, "result": result}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    if comment and (result is None or effective_disclosure(result) == "none_found"):
        cmt_hit = extract_arxiv_comment_disclosure(comment, is_ml=is_ml)
        if cmt_hit:
            return build_arxiv_result(cmt_hit, source_kind="arxiv_comment", url=f"https://arxiv.org/abs/{arxiv_id}", today=today)
    return result
