#!/usr/bin/env python3
"""Crawls AI acknowledgements and versioned model declarations across ALL Delphi.science registries.

Powered by the canonical `llm-zoo` model catalog synced into `site/lib/records/ai-models.json`.
Extracts:
  - `ai_providers`: canonical lab slugs (openai, anthropic, google, deepseek, xai, moonshot, alibaba, glm, minimax, meta, harmonic, mistral, axiom, other)
  - `ai_model_ids`: canonical versioned model & harness IDs (e.g. gpt-6.3-astra, claude-opus-5.5, gemini-4-neon, codex, claude-code)
  - `ai_models`: clean human display names (e.g. GPT-6.3 Astra, Claude Opus 5.5, Gemini 4 Neon, Codex)
  - `ai_acknowledgement`: verbatim quote, section heading, provenance source, and URL
And synchronizes both `open_index.records.ai_model_ids` (expanded with parent family slugs for GIN search)
and the normalized `open_index.record_ai_models` analytics table.

Usage:
    python3 indexer/ai_acknowledgements.py crawl-non-arxiv [--dry-run] [--limit N]
    python3 indexer/ai_acknowledgements.py crawl-arxiv [--since 2026-01-01] [--days N] [--workers 8] [--skip-existing]
    python3 indexer/ai_acknowledgements.py resync-cached [--dry-run]
    python3 indexer/ai_acknowledgements.py stats
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.parse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable

from psycopg.types.json import Jsonb

import citation_common as CC
import sources as S
import store

ROOT = Path(__file__).resolve().parent.parent
TAXONOMY_PATH = ROOT / "site" / "lib" / "records" / "ai-models.json"
TAXONOMY = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
PROVIDERS: list[dict[str, Any]] = TAXONOMY["providers"]
FAMILIES: list[dict[str, Any]] = TAXONOMY.get("families") or []
MODELS: list[dict[str, Any]] = TAXONOMY.get("models") or []

PROVIDER_ORDER: dict[str, int] = {p["id"]: idx for idx, p in enumerate(PROVIDERS)}
VALID_PROVIDERS: frozenset[str] = frozenset(PROVIDER_ORDER)
MODEL_BY_ID: dict[str, dict[str, Any]] = {m["id"]: m for m in MODELS}

_CACHE_OVERRIDE: Path | None = Path(os.environ["ORI_CACHE_DIR"]) if os.environ.get("ORI_CACHE_DIR") else None
INSPIRE_LIT = "https://inspirehep.net/api/literature"

DISCLOSURE_RANK: dict[str, int] = {"": 0, "none_found": 1, "explicit_none": 2, "declared": 3}


def _cache_root() -> Path:
    return _CACHE_OVERRIDE if _CACHE_OVERRIDE is not None else CC.CACHE


def _ai_cache() -> Path:
    return _cache_root() / "ai-ack"


def _arxiv_cit_cache() -> Path:
    return _cache_root() / "arxiv-ai"


def _set_cache_root(path: Path) -> None:
    global _CACHE_OVERRIDE
    _CACHE_OVERRIDE = path


def _effective_disclosure(rec: dict[str, Any]) -> str:
    raw = str(rec.get("ai_disclosure") or "").strip()
    if raw == "declared" or rec.get("ai_providers"):
        return "declared"
    if raw in ("explicit_none", "none_found"):
        return raw
    return ""

# ---- Non-AI software / CAS / proof assistants / languages excluded from AI model tagging ----

NON_AI_TOOL_RE = re.compile(
    r"^(?:python(?:\s*3(?:\.\d+)?)?|cpython|sympy|numpy|scipy|pandas|matplotlib|"
    r"sagemath|sage|mathematica|magma|maple|matlab|pari/?gp|gap|macaulay2|singular|normaliz|"
    r"flint|arb|python-flint|mpmath|gmp|gmpy2|cadical|kissat|pysat|drat-trim|lrat-check|"
    r"z3(?:\s+smt\s+solver)?|nauty|bliss|highs|gfan|walnut|oscar\.jl|rust|c\+\+|c|g\+\+|gcc|"
    r"clang|apple\s+clang|zig|julia|node\.js|lean(?:\s*4)?|mathlib4?|lake|nanoda(?:_bin)?|"
    r"con-ron|lean4export|comparator|palomar\s+comparator|hol\s+light|isabelle|agda|coq|rocq|"
    r"mace4|prover9|pdflatex|xelatex|lualatex|latexmk|tex\s+live|microsoft\s+word|ec2|"
    r"google\s+cloud\s+vm|networkx|decimal|pandsysroots|pandroots|sl2reps|symtex|sage-flatsurf|"
    r"cake_lpr|primesum|programming\s+language|exact\s+rational.*|computational.*|"
    r"smt\s+and\s+horn.*|outward-rounded.*|pro|q)$",
    re.I,
)

# ---- Build alias matchers directly from llm-zoo catalog (site/lib/records/ai-models.json) ----

# Short/ambiguous aliases that require explicit AI context in free text (or are only safe in structured declarations)
DECLARED_ONLY_ALIASES = frozenset({
    "openai", "anthropic", "google", "google ai studio", "harmonic", "lyra", "openai lyra",
    "meta", "meta ai", "poe", "aleph", "bolzano", "cursor", "copilot", "perplexity",
    "minimax", "glm",
    "astra", "sol", "terra", "luna", "neon", "carbon", "hydrogen", "argon",
    "opus", "sonnet", "haiku", "fable", "mythos",
    "o1", "o3", "o4", "pro", "flash", "max", "mini", "nano",
})

GENERIC_LAB_STUBS = frozenset({
    "openai-internal", "claude", "gemini", "deepseek", "grok", "kimi", "qwen", "glm", "minimax", "mistral",
})

AI_CTX_REQUIRED_ALIASES = frozenset({
    "claude", "gemini", "codex", "grok", "kimi", "qwen", "qwq", "mistral", "doubao",
    "cogentic", "antigravity", "llama 3", "llama 4", "llama-3", "llama-4",
    "6 astra", "6.2 astra", "6.3 astra", "6 sol", "6.1 sol", "6.2 sol", "6 luna", "6.1 terra",
    "5.6 sol", "5.6 terra", "5.6 luna",
    "astra 6", "astra 6.2", "astra 6.3", "astra-6", "astra-6.2", "astra-6.3",
    "sol 5.6", "sol 6", "sol 6.1", "sol 6.2", "sol-5.6", "sol-6", "sol-6.1", "sol-6.2",
    "terra 5.6", "terra 6.1", "luna 5.6", "luna 6",
    "opus 4", "opus 4.5", "opus 4.6", "opus 4.7", "opus 4.8", "opus 5", "opus 5.5",
    "fable 5", "fable 5.1", "fable 5.2", "mythos 5", "mythos 5.1", "mythos 5.2",
    "sonnet 3.5", "sonnet 3.7", "sonnet 4", "sonnet 4.5", "sonnet 4.6", "sonnet 5", "sonnet 5.5",
    "haiku 3.5", "haiku 4.5", "haiku 5.5",
    "muse spark", "muse ember", "muse wonder",
})

HARMONIC_CTX_ALIASES = frozenset({"aristotle"})


def _alias_to_pattern(alias: str) -> str:
    """Converts a human/API alias string into a clean word-boundary regex branch allowing flexible [- ] separators."""
    tokens = [t for t in re.split(r"[\s-]+", alias.strip()) if t]
    if not tokens:
        return ""
    parts: list[str] = []
    for tok in tokens:
        if re.fullmatch(r"\d+\.\d+", tok):
            a, b = tok.split(".")
            parts.append(rf"{re.escape(a)}[.-]{re.escape(b)}")
        else:
            parts.append(re.escape(tok))
    body = r"[- ]+".join(parts)
    if re.search(r"\d$", alias):
        return rf"(?<![A-Za-z0-9]){body}(?![0-9.])"
    return rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"


def _compile_alternation(patterns: list[str]) -> re.Pattern[str] | None:
    clean = [p for p in dict.fromkeys(patterns) if p]
    if not clean:
        return None
    return re.compile("(?:" + "|".join(clean) + ")", re.I)


def _norm_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[–—_]+", "-", s.strip().lower()))


def _norm_loose(s: str) -> str:
    nk = _norm_key(s)
    nk = re.sub(r"(\d)-(\d)", r"\1.\2", nk)
    nk = re.sub(r"[-/]+", " ", nk)
    return re.sub(r"\s+", " ", nk).strip()


# Precompute:
#  1. Exact normalized lookup dict (O(1) for structured tool names & matched regex tokens)
#  2. Combined per-tier alternation regexes (3-8 C-engine regexes total instead of ~900 Python loops -> >100x faster!)
EXACT_MODEL_LOOKUP: dict[str, str] = {}
DECLARED_TIER_RES: list[tuple[int, re.Pattern[str]]] = []  # (tier, combined_regex)
FREE_SPECIAL_SPECIFIC: list[tuple[re.Pattern[str], str, str]] = []
FREE_SPECIAL_GENERIC: list[tuple[re.Pattern[str], str, str]] = []
FREE_TIER_RES: list[tuple[int, str, re.Pattern[str]]] = []  # (tier, context_req, combined_regex)
BARE_CLAUDE_RE = re.compile(
    r"(?<![A-Za-z-])\bClaude\b(?!(?:-[A-Za-z]|\s+(?!(?:Opus|Sonnet|Haiku|Fable|Mythos|Code|Science|AI|Anthropic|Assistant|Agent|Pro|Max|Instant|API|App|Chat|Desktop|Models?|Enterprise|Team|Research|Tools?|Web|For|Is|Was|Has|Can|Did|Helped|Assisted)\b)[A-Z][a-z]{2,}))"
)
BARE_GEMINI_RE = re.compile(
    r"\bGemini\b(?!\s+(?:Observatory|North|South|Telescope|Spectrograph|Planet|Multi-Object|constellation|mission|spacecraft|program)|-[NS]\b)",
    re.I,
)


def _init_catalog_matchers() -> None:
    def _spec_tier(mid: str) -> int:
        m = MODEL_BY_ID[mid]
        if mid in GENERIC_LAB_STUBS:
            return 2
        if m["kind"] == "model" and m.get("version"):
            return 0
        return 1

    # Register EXACT_MODEL_LOOKUP in specificity-first order so concrete versions always win alias ties
    ordered = sorted(
        MODELS,
        key=lambda m: (_spec_tier(m["id"]), -len(m["id"]), m["id"]),
    )

    seen_decl: set[tuple[str, str]] = set()
    seen_free: set[tuple[str, str]] = set()
    decl_entries: list[tuple[int, int, str, str]] = []
    free_entries: list[tuple[int, int, str, str, str]] = []

    for m in ordered:
        mid = m["id"]
        tier = _spec_tier(mid)
        cand_aliases = list(dict.fromkeys([
            mid,
            m["label"],
            *(m.get("aliases") or []),
            *([m["ref"]] if m.get("ref") else []),
        ]))
        for raw_a in cand_aliases:
            nk = _norm_key(raw_a)
            nl = _norm_loose(raw_a)
            if nk and nk not in EXACT_MODEL_LOOKUP:
                EXACT_MODEL_LOOKUP[nk] = mid
            if nl and nl not in EXACT_MODEL_LOOKUP:
                EXACT_MODEL_LOOKUP[nl] = mid

            if len(nk) < 3 and nk not in ("o1", "o3", "o4"):
                continue
            if nk in ("pro", "max", "mini", "nano", "flash", "ai", "model", "models"):
                continue

            if (nk, mid) not in seen_decl:
                seen_decl.add((nk, mid))
                decl_entries.append((tier, -len(nk), nk, mid))

            if nk in DECLARED_ONLY_ALIASES or nk in ("claude", "gemini"):
                continue
            if "/" in nk and not nk.startswith(("openai/", "anthropic/", "google/", "deepseek/", "xai/", "glm/", "meta/", "minimax/", "moonshot/", "dashscope/")):
                continue
            if nk in HARMONIC_CTX_ALIASES:
                req = "harmonic"
            elif nk in AI_CTX_REQUIRED_ALIASES or re.fullmatch(r"(?:opus|sonnet|haiku|fable|mythos|astra|sol|terra|luna)\s+\d+(?:\.\d+)?", nl):
                req = "ai"
            else:
                req = "always"
            if (nk, mid) not in seen_free:
                seen_free.add((nk, mid))
                free_entries.append((tier, -len(nk), nk, mid, req))

    FREE_SPECIAL_SPECIFIC.extend([
        (re.compile(r"\bOpenAI(?:'s|’s)?\s+o3\b(?![.-](?:pro|mini|deep))", re.I), "o3", "always"),
        (re.compile(r"\bOpenAI(?:'s|’s)?\s+o1\b(?![.-](?:pro|mini))", re.I), "o1", "always"),
        (re.compile(r"\bOpenAI(?:'s|’s)?\s+Codex\b|\bCodex\s+CLI\b", re.I), "codex", "always"),
        (re.compile(r"\bGoogle(?:'s|’s)?\s+Antigravity\b|\bAntigravity\s+(?:CLI|IDE|agent)\b", re.I), "antigravity", "always"),
        (re.compile(r"\bHarmonic(?:'s|’s)?\s+Aristotle\b|\bAristotle\s+by\s+Harmonic\b", re.I), "aristotle", "always"),
        (re.compile(r"\bCursor\s+(?:IDE|AI|editor|agent)\b", re.I), "cursor", "always"),
        (re.compile(r"\bPerplexity\s+AI\b", re.I), "perplexity", "always"),
        (re.compile(r"\bAnthropic(?:'s|’s)?\s+Claude\b|\bClaude\s+Anthropic\b", re.I), "claude", "always"),
        (re.compile(r"\b(?:Microsoft\s+)?Copilot\b(?=\s*(?:\([^)]{0,60}\)\s*)?(?:(?:has\s+been\s+|was\s+)?used\b|for\s+(?:editing|coding|programming|writing|code|proofreading|debugging)|assisted|helped|agent|editor|inline|online|chat|pro\b))", re.I), "github-copilot", "always"),
        # Guard bare MiniMax / GLM against mathematical "minimax theorem" and "generalized linear model (GLM)"
        (re.compile(r"\bMiniMax(?:\s+(?:AI|models?|agent|LLM)|\.io)\b"), "minimax", "always"),
        (re.compile(r"\b(?:Zhipu(?:\s+AI)?|Z\.ai)\s+GLM\b", re.I), "glm", "always"),
    ])
    FREE_SPECIAL_GENERIC.extend([
        (re.compile(r"\bOpenAI(?:'s|’s)?\s+(?:language\s+models?|models?|LLMs?|AI\s+(?:models?|assistants?|systems?)|reasoning\s+models?)\b", re.I), "openai-internal", "always"),
        (re.compile(r"\bAnthropic(?:'s|’s)?\s+(?:Claude|language\s+models?|models?|LLMs?|AI\s+(?:models?|assistants?))\b", re.I), "claude", "always"),
        (re.compile(r"\bGoogle(?:'s|’s)?\s+(?:Gemini|DeepMind(?:'s)?\s+(?:Gemini|AlphaProof|AlphaEvolve|AI))\b", re.I), "gemini", "always"),
    ])

    decl_entries.sort()
    free_entries.sort()

    for tier in (0, 1, 2):
        pats = [_alias_to_pattern(alias) for t, _, alias, _ in decl_entries if t == tier]
        if rx := _compile_alternation(pats):
            DECLARED_TIER_RES.append((tier, rx))

    for tier in (0, 1, 2):
        for req in ("always", "ai", "harmonic"):
            pats = [_alias_to_pattern(alias) for t, _, alias, _, r in free_entries if t == tier and r == req]
            if rx := _compile_alternation(pats):
                FREE_TIER_RES.append((tier, req, rx))


_init_catalog_matchers()

# Fast single-pass prefilter: skips running ~900 per-model regexes on text that mentions zero AI/model stems (~30x speedup)
FAST_NO_AI_PREFILTER_RE = re.compile(
    r"\b(?:ai|a\.i\.|llms?|large\s+language\s+models?|language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b",
    re.I,
)
FAST_MODEL_PREFILTER_RE = re.compile(
    r"(?:gpt|chatgpt|claude|sonnet|haiku|fable|mythos|gemini|antigravity|cogentic|"
    r"alphaproof|alphaevolve|deepseek|moonshot|qwen|qwq|zhipu|minimax|llama|"
    r"mistral|mixtral|codestral|aristotle|harmonic|axiomprover|cursor|copilot|perplexity|"
    r"bolzano|aleph|texra|openai|anthropic|deepmind|doubao|le\s+chat|"
    r"\b(?:codex|opus|grok|kimi|glm|muse|axiom|astra|sol|terra|luna|neon|carbon|hydrogen|argon|poe|"
    r"o[134](?:[- ]?(?:pro|mini|preview|deep))?)\b)",
    re.I,
)

# ---- Context & Negative Guards for Free-Text AI Acknowledgements ----

AI_CONTEXT_RE = re.compile(
    r"\b(?:ai|a\.i\.|artificial\s+intelligence|llms?|large\s+language\s+models?|language\s+models?|"
    r"generative[- ]ai|ai[- ]assisted|ai[- ]generated|ai[- ]based\s+tools?|chatbot|coding\s+agent|ai\s+assistant|writing\s+assistant|"
    r"openai|anthropic|deepmind|chatgpt|gpt[- ]?[456]|codex|claude\s*[\(\s]+(?:opus|sonnet|haiku|fable|mythos|code|anthropic|\d)|"
    r"gemini\s+[234]|deepseek|grok|kimi|qwen|glm|minimax|lean\s*4?|formaliz\w*|proofread\w*|draft\w*|manuscript|typeset\w*|"
    r"code\s+generation|codebase|code\s+debugging|language\s+(?:editing|polishing|refinement)|copy-?editing|"
    r"shorten(?:ing)?\s+the\s+proof|assist(?:ed|ing|ance)?\s+(?:in|with)\s+(?:the\s+)?(?:proof|writing|editing|coding|drafting|formatting)|"
    r"acknowledge(?:s|d|ing)?\s+(?:the\s+)?use\s+of\s+(?:claude|gemini|codex|grok|kimi|qwen|mistral|copilot))\b",
    re.I,
)
HARMONIC_CONTEXT_RE = re.compile(
    r"\b(?:harmonic|lean\s*4?|mathlib|formaliz\w*|autoformaliz\w*|theorem\s+prov\w*|proof\s+assistant|ai\s+prover)\b",
    re.I,
)
HUMAN_CLAUDE_RE = re.compile(
    r"\b(?:jean|marie|pierre|anne|paul|marc|luc|henri|louis|ren[eé]|fran[cç]ois)[- ]claude\b|"
    r"\bclaude\s+(?:shannon|berge|chevalley|bernard|cohen[- ]tannoudji|itzykson|lebrun|sabbah|"
    r"zuily|bardos|viterbo|warnick|duhr|gignoux|elwood|monet|debussy|l[eé]vi[- ]strauss|bouchiat|"
    r"aslangul|meunier|fabre|roche|le\s+brun)\b",
    re.I,
)
ASTRONOMY_GEMINI_RE = re.compile(
    r"\b(?:gemini\s+(?:observatory|north|south|telescope|spectrograph|planet|multi-object|program|mission)|"
    r"gemini-[ns]\b|gmos-[ns]\b|gnirs\b|flamingos-2\b)",
    re.I,
)
CODEX_MANUSCRIPT_RE = re.compile(
    r"\bcodex\s+(?:leicester|vaticanus|sinaiticus|alexandrinus|alimentarius|bezae|ephraemi|arundel|atlanticus)\b",
    re.I,
)
NEGATION_SENTENCE_RE = re.compile(
    r"\b(?:"
    r"no\s+(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|language\s+models?|chatgpt|claude|gemini|gpt|artificial\s+intelligence)[^.;]{0,110}\b(?:was|were)\s+(?:used|utilized|employed|involved|consulted)|"
    r"(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence)(?:\s+(?:tools?|models?|systems?|technologies?|assistance))?\s+(?:was|were)\s+not\s+(?:used|utilized|employed|involved)|"
    r"(?:we|i|the\s+authors?)\s+(?:did\s+not|have\s+not|never|do\s+not)\s+(?:use|utilize|employ|rely\s+on|consult)[^.;]{0,110}\b(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"without\s+(?:the\s+)?(?:use|assistance|help|aid|involvement)\s+of[^.;]{0,90}\b(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"without\s+using\s+(?:any\s+)?(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"not\s+(?:generated|written|drafted|assisted|authored|produced|prepared)\s+(?:in\s+(?:whole|part)\s+or\s+in\s+part\s+)?(?:by|with|using)[^.;]{0,80}\b(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"neither\s+(?:generative[- ])?(?:ai|llms?|large\s+language\s+models?)\s+nor\b[^.;]{0,80}\b(?:was|were)\s+(?:used|utilized|employed)"
    r")\b",
    re.I,
)
AI_SECTION_NONE_RE = re.compile(
    r"^\s*(?:none\.?|n/?a\.?|not\s+applicable\.?|no\s+(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|ai\s+tools?|ai\s+assistance)\s*(?:used|utilized|employed|involved)?\.?)\s*$",
    re.I,
)
SCOPED_EXCEPTION_RE = re.compile(
    r"\b(?:except(?:\s+(?:for|that|to))?|other\s+than|apart\s+from|aside\s+from|only\s+(?:used\s+)?(?:for|to)|"
    r"however[,\s]+(?:we|i|the\s+authors?)\s+(?:used|utilized|employed|use)|"
    r"although\s+(?:we|i|the\s+authors?)\s+(?:used|utilized|employed|use))\b",
    re.I,
)
MANUSCRIPT_PREP_RE = re.compile(
    r"\b(?:this\s+(?:paper|manuscript|work|article|note|study|preprint|thesis|research|proof|document)|"
    r"(?:preparing|writing|drafting|producing|authoring|editing|proofreading|typesetting)\s+(?:this|the)\s+(?:paper|manuscript|work|article|note|text)|"
    r"in\s+the\s+preparation\s+of\s+this|for\s+this\s+(?:paper|manuscript|work|article)|"
    r"the\s+authors?\s+(?:declare|confirm|state|certify)\s+that)\b",
    re.I,
)
NARROW_TASK_ONLY_RE = re.compile(
    r"\b(?:to|for|in)\s+(?:construct(?:ing)?|build(?:ing)?|collect(?:ing)?|generat(?:e|ing)|creat(?:e|ing)|"
    r"label(?:l?ing)?|annotat(?:e|ing)|clean(?:ing)?|reformat(?:ting)?|synthesiz(?:e|ing)|draw(?:ing)?|"
    r"plot(?:ting)?|mak(?:e|ing)|render(?:ing)?|train(?:ing)?|compil(?:e|ing)|curat(?:e|ing)|translat(?:e|ing))\s+"
    r"(?:the\s+|our\s+|any\s+|synthetic\s+)?(?:datasets?|data|figures?|plots?|images?|diagrams?|tables?|"
    r"benchmarks?|illustrations?|schematics?|simulations?|references?|bibliography|appendi(?:x|ces))\b",
    re.I,
)
WHOLE_WORK_NEGATION_SCOPE_RE = re.compile(
    r"\b(?:at\s+any\s+(?:stage|point)|in\s+(?:preparing|writing|drafting|authoring|the\s+writing|the\s+research|"
    r"the\s+conception|the\s+preparation)\s+of\s+(?:this|the)|"
    r"write\s+the\s+(?:manuscript|paper|article|note|text)|writing\s+(?:of\s+)?this\s+(?:paper|manuscript|note|article|work)|"
    r"in\s+this\s+(?:work|paper|manuscript|article|note)|for\s+this\s+(?:paper|manuscript|work|article|note)|"
    r"of\s+this\s+(?:paper|manuscript|work|article|note)|"
    r"developing\s+the\s+mathematical\s+ideas|any\s+discussion,?\s+calculation|"
    r"without\s+(?:the\s+)?(?:use|assistance|help|aid)\s+of\s+(?:any\s+)?(?:generative\s+)?(?:ai|artificial\s+intelligence|llms?)|"
    r"ai\s+was\s+not\s+used\.?)\b",
    re.I,
)
GENERIC_AI_TERM_RE = re.compile(
    r"\b(?:generative[- ]ai(?:\s+tools?)?|ai[- ]based\s+tools?|ai\s+(?:tools?|models?|assistants?|systems?|assistance|help|technologies?)|"
    r"artificial\s+intelligence(?:\s+(?:tools?|models?|assistants?|systems?|assistance|technologies?))?|"
    r"llms?|large\s+language\s+models?|ai[- ]assisted|llm[- ]assisted|ai|a\.i\.)\b",
    re.I,
)
GENERIC_AI_USAGE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?(?:\(s\))?)\s+(?:used|use|utilized|utilize|employed|employ|leveraged|consulted|relied\s+on|asked|guided|directed|prompted)\b|"
    r"acknowledg(?:e|es|ed|ing)\s+(?:the\s+)?(?:exploratory\s+)?use\s+of\b|"
    r"(?:assisted|helped|aided|prepared|drafted|written|edited|proofread|polished|translated|typeset|coded|implemented|checked|verified|formalized)\s+(?:in\s+part\s+)?(?:by|with|using|via)\b|"
    r"(?:was|were|has\s+been|have\s+been)\s+(?:used|utilized|employed)\s+(?:(?:solely|only|exclusively|primarily|extensively|widely|partially|occasionally)\s+)?(?:to|for|in|during|throughout)\b|"
    r"(?:interactions?\s+(?:between\s+[^.;]{0,50}\s+and|with)\s+(?:a\s+|an\s+|the\s+)?(?:large\s+language\s+models?|llms?|ai))\b|"
    r"with\s+the\s+(?:help|assistance|aid)\s+of\b|"
    r"(?:ai|llm)\s+assistance\s+(?:was|has\s+been)\s+used\b|"
    r"(?:all\s+)?(?:ai|llm)[- ]assisted\s+(?:code|text|content|writing|editing|language|proofs?|analyses|drafts?)\b|"
    r"(?:(?:solely|only|exclusively)\s+)?for\s+(?:proofreading|copy-?editing|language\s+(?:editing|polishing|refinement)|polishing|drafting|coding|formaliz\w*|checking\s+proofs|literature\s+search|brainstorming|exposition|translation\s+assistance|formatting\s+assistance|structuring\s+the\s+manuscript))\b",
    re.I,
)
BODY_GENERIC_SELF_DISCLOSURE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?(?:\(s\))?)\s+(?:used|utilized|employed|acknowledge(?:s|d)?\s+(?:the\s+)?use\s+of)\s+(?:a\s+|an\s+)?(?:generative[- ]ai(?:\s+tools?)?|ai[- ]based\s+tools?|ai\s+tools?|large\s+language\s+models?(?:\s*\(llms?\))?|llms?)\b[^.;]{0,90}\b(?:for|to|during|throughout)\s+(?:language\s+(?:editing|polishing|refinement|checking|improvement|correction|clarity)|writing|editing|polishing|refinement|proofreading|copy-?editing|formatting|drafting|typesetting|translation\s+assistance|manuscript\s+preparation)|"
    r"(?:generative[- ]ai(?:\s+tools?)?|ai[- ]based\s+tools?|ai\s+tools?|large\s+language\s+models?(?:\s*\(llms?\))?|llms?)\s+(?:was|were|has\s+been|have\s+been)\s+(?:used|utilized|employed)\s+(?:(?:solely|only|exclusively|primarily)\s+)?(?:during\s+manuscript\s+preparation|throughout\s+this\s+(?:work|paper|manuscript)|(?:to\s+assist\s+with|for)\s+(?:language\s+(?:editing|polishing|refinement|checking|improvement|correction|clarity)|writing|editing|polishing|refinement|proofreading|copy-?editing|formatting|drafting|typesetting|translation\s+assistance)))\b",
    re.I,
)
BENCHMARK_SENTENCE_RE = re.compile(
    r"\b(?:we\s+(?:evaluate|benchmark|test|compare|probe|prompt|fine-?tune|train|distill|audit|red-?team|assess|remove)\b|"
    r"(?:outperforms?|underperforms?|surpasses?|compared\s+(?:with|to|against)|baseline(?:s)?\s+(?:include|such\s+as|in\s+)|"
    r"evaluation\s+on|benchmark\s+results?|accuracy\s+of|score(?:s|d)?\s+on|api\s+calls?\s+to\s+evaluate|"
    r"temperature\s+set\s+to|with\s+identical\s+instructions|similarity\s+scores?|"
    r"et\s+al\.?\s*(?:\[\s*\d+\s*\]|\(\s*20\d{2}\s*\))\s+(?:used|employed|deployed|showed|found|demonstrated|introduced|conjectured)))\b",
    re.I,
)
SKIP_TIER3_HEADING_RE = re.compile(
    r"^(?:[\dA-Z.]+\s+)?(?:related\s+work|prior\s+work|background|experiments?|experimental\s+\w+|"
    r"evaluation|benchmarks?|baselines?|discussion\s+of\s+other|llms?\s+in\s+|llm\s+and\s+prompting|"
    r"llm-based\s+|examples?)\b",
    re.I,
)
USAGE_PHRASE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?(?:\(s\))?)\s+(?:(?:would\s+like\s+to|wish(?:es)?\s+to|gratefully)\s+)?(?:used|utilized|employed|leveraged|consulted|relied\s+on|worked\s+with|collaborated\s+with|deployed|thank|thanks|acknowledge(?:s|d)?|are\s+grateful\s+to)\b|"
    r"acknowledg(?:e|es|ed|ing)\s+(?:the\s+)?(?:exploratory\s+)?use\s+of\b|"
    r"(?:has\s+been|have\s+been|was|were)\s+(?:used|utilized|employed)\s+(?:(?:solely|only|exclusively|primarily)\s+)?(?:to|for|in|during|throughout)\b|"
    r"(?:assisted|helped|aided|supported|prepared|drafted|written|authored|generated|produced|created|built|developed|constructed|synthesized|proved|proven|solved|verified|checked|formalized|edited|proofread|polished|translated|typeset|coded|implemented|discovered|found|curated|directed|conducted|performed|carried\s+out|powered)\s+(?:in\s+part\s+)?(?:by|with|using|via|through|upon)\b|"
    r"(?:papers?|proofs?|disproofs?|results?|manuscripts?|work|formalizations?|solutions?|responses?|excerpts?)\s+(?:by|from|attributed\s+to)\b|"
    r"attributed\s+to\b|"
    r"(?:assistance|help|aid|support|contribution|input|suggestions?|feedback|collaboration)\s+(?:from|of|by)\b|"
    r"(?:use|usage|utilization|employment|role)\s+of\s+(?:generative[- ])?(?:ai|llms?|large\s+language\s+models?|chatgpt|gpt|claude|gemini|codex|deepseek|grok|kimi|qwen|glm|minimax|copilot)|"
    r"ai[- ]assisted|ai[- ]generated|with\s+the\s+(?:help|assistance|aid)\s+of|in\s+preparing\s+this\s+(?:paper|manuscript|work|article|note|proof)|"
    r"for\s+(?:proofreading|copy-?editing|language\s+(?:editing|polishing|refinement)|polishing|drafting|coding|code\s+generation|formaliz\w*|checking\s+proofs|literature\s+search|brainstorming|exposition|editing\s+this\s+paper))\b",
    re.I,
)
FUNDING_ONLY_RE = re.compile(
    r"\b(?:funded\s+by|financial\s+support|grant\s+(?:no\.?|number|#)?|fellowship|scholarship|research\s+award|gift\s+from|"
    r"supported\s+in\s+part\s+by\s+(?:a\s+)?(?:google|openai|anthropic|meta)\s+(?:grant|fellowship|award|gift|faculty))\b",
    re.I,
)

AI_HEADING_RE = re.compile(
    r"^(?:(?:appendix\s+)?[IVX\dA-Z.]+[:.\s]+)?(?:(?:acknowledg(?:e)?ments?|author\s+contributions?)\s*(?:[:—–-]|and)\s*)?(?:on\s+the\s+)?(?:"
    r"(?:declaration\s+(?:of|on)\s+(?:the\s+)?(?:use\s+of\s+)?|statement\s+(?:of|on)\s+(?:the\s+)?(?:use\s+of\s+)?|disclosure\s+(?:of|on)\s+(?:the\s+)?(?:use\s+of\s+)?|note\s+on\s+(?:the\s+)?(?:use\s+of\s+)?|use\s+of\s+|role\s+of\s+)?"
    r"(?:generative[- ])?(?:ai|a\.i\.|artificial\s+intelligence|llms?|large\s+language\s+models?|ai[- ]assisted)(?:\s*\((?:ai|llms?|generative[- ]ai)\))?"
    r"(?:[- ](?:and\s+(?:llm|ai[- ]assisted)\s+)?(?:usage|use|assistance|disclosure|statement|declaration|disclaimer|methodology|preparation|tools?|models?|technologies?|contributions?|compliant\s+acknowledg(?:e)?ments?|acknowledg(?:e)?ments?|attribution|policy|provenance|note)){0,3}"
    r"(?:\s+(?:in|for)\s+(?:this\s+(?:work|paper|manuscript)|the\s+(?:writing|manuscript(?:\s+preparation)?|research)\s+process|scientific\s+writing))?|"
    r"(?:ai|tool)\s+and\s+(?:tool|software|computational(?:\s+resource)?)\s+disclosure"
    r")[:.\s—–-]*$",
    re.I,
)
ACK_HEADING_RE = re.compile(
    r"^(?:[\dA-Z.]+\s+)?(?:"
    r"acknowledg(?:e)?ments?(?:\s+and\s+(?:funding|disclosures?|ai[- ]?\w+|contributions?|declarations?))?|"
    r"author\s+contributions?(?:\s+statement)?|"
    r"statement\s+of\s+contributions?|"
    r"contributions?\s+and\s+(?:review\s+status|acknowledg(?:e)?ments?)|"
    r"colophon|provenance|declarations?|disclosures?|statements?\s+and\s+declarations?|"
    r"notes?\s+on\s+preparation|tools?\s+and\s+(?:methods|provenance)"
    r")[:.\s—–-]*$",
    re.I,
)
BIB_HEADING_RE = re.compile(
    r"^(?:[\dA-Z.]+\s+)?(?:references|bibliography|works\s+cited)(?:\s+and\s+notes)?[:.\s]*$",
    re.I,
)


def sort_providers(providers: Iterable[str]) -> list[str]:
    unique = {p for p in providers if p in VALID_PROVIDERS}
    if len(unique) > 1:
        unique.discard("other")
    return sorted(unique, key=lambda p: PROVIDER_ORDER.get(p, 99))


def _prune_subsumed_model_ids(model_ids: Iterable[str]) -> list[str]:
    """Drops generic/prefix model IDs when a more specific version of the same family is present.
    Always preserves distinct harnesses (codex, claude-code, antigravity, chatgpt, cogentic)."""
    valid = [mid for mid in dict.fromkeys(model_ids) if mid in MODEL_BY_ID]
    by_provider: dict[str, list[dict[str, Any]]] = {}
    by_family: dict[str, list[dict[str, Any]]] = {}
    for mid in valid:
        m = MODEL_BY_ID[mid]
        by_provider.setdefault(m["provider"], []).append(m)
        if m.get("family"):
            by_family.setdefault(m["family"], []).append(m)

    out: list[str] = []
    for mid in valid:
        m = MODEL_BY_ID[mid]
        if m["kind"] == "harness":
            out.append(mid)
            continue
        prov = m["provider"]
        fam = m.get("family") or ""
        ver = m.get("version") or ""
        # Drop bare generic lab stubs (openai-internal, claude, gemini, deepseek, grok, kimi, qwen, glm, minimax, mistral)
        # if ANY other model OR harness (e.g. codex, chatgpt, claude-code, antigravity) for the same provider is present.
        if not ver and (mid in GENERIC_LAB_STUBS or mid == prov):
            if any(o["id"] != mid for o in by_provider.get(prov, [])):
                continue
        # Drop unversioned tier (claude-opus, claude-fable, claude-sonnet, claude-haiku, claude-mythos)
        # if a versioned model in the same family is present (e.g. claude-opus-5.5 subsumes claude-opus).
        if not ver and fam:
            if any(o["id"] != mid and o.get("version") for o in by_family.get(fam, [])):
                continue
        # Drop major-only version (gemini-4, gpt-6-astra, claude-fable-5, claude-opus-5, deepseek-v4, grok-4, kimi-k3)
        # if a specific minor/codename variant in the same family is present AND its id/label is a strict prefix
        if ver and fam:
            ml = m["label"].lower()
            if any(
                o["id"] != mid and o["kind"] == "model" and (
                    o["label"].lower().startswith(ml + " ")
                    or o["label"].lower().startswith(ml + ".")
                    or (mid == "gpt-6-astra" and o["id"] in ("gpt-6.2-astra", "gpt-6.3-astra"))
                )
                for o in by_family.get(fam, [])
            ):
                continue
        out.append(mid)

    # Sort deterministically: provider order -> models before harnesses -> newest version first
    out.sort(key=lambda mid: (
        PROVIDER_ORDER.get(MODEL_BY_ID[mid]["provider"], 99),
        0 if MODEL_BY_ID[mid]["kind"] == "model" else 1,
        0 if MODEL_BY_ID[mid].get("version") else 1,
        mid,
    ))
    return out


def expand_index_model_ids(model_ids: Iterable[str]) -> list[str]:
    """Expands canonical model IDs with their parent family slugs for GIN-indexed Postgres queries."""
    out: set[str] = set()
    for mid in model_ids:
        m = MODEL_BY_ID.get(mid)
        if not m:
            continue
        out.add(mid)
        if fam := m.get("family"):
            out.add(fam)
    return sorted(out)


def ids_to_providers_and_labels(model_ids: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Returns (ai_providers, ai_model_ids, ai_models_labels) from canonical model IDs."""
    pruned = _prune_subsumed_model_ids(model_ids)
    providers = sort_providers(MODEL_BY_ID[mid]["provider"] for mid in pruned)
    labels = [MODEL_BY_ID[mid]["label"] for mid in pruned]
    return providers, pruned, labels


def normalize_declared_models(raw_items: Iterable[str]) -> tuple[list[str], list[str], list[str]]:
    """Normalizes structured tool/model lists (e.g. Hexagon tools[]) into (ai_providers, ai_model_ids, ai_models)."""
    found_ids: list[str] = []
    extra_providers: list[str] = []
    for raw in raw_items:
        s = S.clean(str(raw or ""))
        if not s or NON_AI_TOOL_RE.match(s):
            continue
        # Strip parenthetical notes cleanly for exact lookup first, while also scanning full string for embedded harnesses like "(Codex)"
        nk = _norm_key(s)
        nl = _norm_loose(s)
        matched_here: list[str] = []
        if mid := EXACT_MODEL_LOOKUP.get(nk) or EXACT_MODEL_LOOKUP.get(nl):
            matched_here.append(mid)
            # Fast path: single clean model string without parens, separators, or extra clauses
            if not re.search(r"[(),/+;]|\band\b|\bwith\b|\bvia\b", s, re.I):
                found_ids.extend(matched_here)
                continue
        if not FAST_MODEL_PREFILTER_RE.search(s):
            continue
        # Also scan full string with combined tier regexes (3 C-engine passes instead of ~900 Python loops!)
        masked = s
        for tier, rx in DECLARED_TIER_RES:
            hits_in_tier = False
            for m in rx.finditer(masked):
                g = m.group(0)
                mid = EXACT_MODEL_LOOKUP.get(_norm_key(g)) or EXACT_MODEL_LOOKUP.get(_norm_loose(g))
                if mid:
                    matched_here.append(mid)
                    hits_in_tier = True
            # Mask matched spans ONLY for Tier 0 concrete versions so "GPT-6.3 Astra" doesn't also trigger "GPT-6 Astra"
            if tier == 0 and hits_in_tier:
                masked = rx.sub(" ", masked)
        if matched_here:
            found_ids.extend(matched_here)
        elif re.search(r"\b(?:ai\s+(?:models?|assistants?)|language\s+models?|frontier\s+llms?)\b", s, re.I):
            extra_providers.append("other")

    provs, mids, labels = ids_to_providers_and_labels(found_ids)
    provs = sort_providers([*provs, *extra_providers])
    return provs, mids, labels


def _match_free_text_models(text: str, *, force_ai_ctx: bool = False) -> tuple[list[str], list[str], list[str]]:
    """Extracts (ai_providers, ai_model_ids, ai_models) from an already-validated acknowledgement/disclosure excerpt."""
    if not text or not FAST_MODEL_PREFILTER_RE.search(text) or NEGATION_SENTENCE_RE.search(text):
        return [], [], []
    masked = HUMAN_CLAUDE_RE.sub(" ", text)
    masked = ASTRONOMY_GEMINI_RE.sub(" ", masked)
    masked = CODEX_MANUSCRIPT_RE.sub(" ", masked)

    has_ai_ctx = force_ai_ctx or bool(AI_CONTEXT_RE.search(masked))
    has_harmonic_ctx = bool(HARMONIC_CONTEXT_RE.search(masked))

    found_ids: list[str] = []
    work = masked
    for pat, mid, req in FREE_SPECIAL_SPECIFIC:
        if pat.search(work):
            found_ids.append(mid)
            if MODEL_BY_ID[mid]["kind"] == "model" and MODEL_BY_ID[mid].get("version"):
                work = pat.sub(" ", work)

    for tier, req, rx in FREE_TIER_RES:
        if req == "ai" and not has_ai_ctx:
            continue
        if req == "harmonic" and not has_harmonic_ctx:
            continue
        hits_in_tier = False
        for m in rx.finditer(work):
            g = m.group(0)
            mid = EXACT_MODEL_LOOKUP.get(_norm_key(g)) or EXACT_MODEL_LOOKUP.get(_norm_loose(g))
            if mid:
                found_ids.append(mid)
                hits_in_tier = True
        if tier == 0 and hits_in_tier:
            work = rx.sub(" ", work)

    if has_ai_ctx:
        if BARE_CLAUDE_RE.search(work):
            found_ids.append("claude")
        if BARE_GEMINI_RE.search(work):
            found_ids.append("gemini")

    for pat, mid, _ in FREE_SPECIAL_GENERIC:
        if pat.search(work):
            found_ids.append(mid)

    return ids_to_providers_and_labels(found_ids)


def _split_sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", clean)
    return [p.strip() for p in parts if p.strip()]


def _best_quote_by_predicate(paragraph: str, pred, max_chars: int = 520) -> str:
    sents = _split_sentences(paragraph)
    if not sents:
        return paragraph[:max_chars].strip()
    hit_indices = [i for i, sent in enumerate(sents) if pred(sent)]
    if not hit_indices:
        return paragraph[:max_chars].strip()
    lo = hit_indices[0]
    hi = min(len(sents) - 1, hit_indices[-1])
    excerpt = " ".join(sents[lo : hi + 1])
    if len(excerpt) > max_chars:
        excerpt = sents[lo]
        if lo + 1 <= hi and len(excerpt) + 1 + len(sents[lo + 1]) <= max_chars:
            excerpt = f"{excerpt} {sents[lo + 1]}"
    if len(excerpt) > max_chars:
        excerpt = excerpt[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    return excerpt


def _best_quote(paragraph: str, max_chars: int = 520) -> str:
    return _best_quote_by_predicate(paragraph, lambda sent: bool(_match_free_text_models(sent)[0]), max_chars=max_chars)


def _strip_html_bib(page_html: str) -> str:
    s = re.sub(r"<(script|style|nav|header|footer|noscript)\b[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)
    s = re.sub(r'<section\b[^>]*class="[^"]*ltx_bibliography[^"]*"[^>]*>.*?</section>', " ", s, flags=re.S | re.I)
    s = re.sub(r'<ul\b[^>]*class="[^"]*ltx_biblist[^"]*"[^>]*>.*?</ul>', " ", s, flags=re.S | re.I)
    s = re.sub(r'<ol\b[^>]*class="[^"]*ltx_biblist[^"]*"[^>]*>.*?</ol>', " ", s, flags=re.S | re.I)
    return s


def html_to_sections(page_html: str) -> list[tuple[str, str]]:
    cleaned = _strip_html_bib(page_html)
    sections: list[tuple[str, str]] = []

    for m in re.finditer(
        r'<(?:div|section)\b[^>]*class="[^"]*ltx_(?:acknowledg(?:e)?ments?|note)[^"]*"[^>]*>(.*?)</(?:div|section)>',
        cleaned,
        re.S | re.I,
    ):
        txt = S.clean(m.group(1))
        if txt:
            sections.append(("Acknowledgements", txt))

    for m in re.finditer(
        r'<span\b[^>]*class="[^"]*ltx_role_thanks[^"]*"[^>]*>(.*?)</span>',
        cleaned,
        re.S | re.I,
    ):
        txt = S.clean(m.group(1))
        if txt:
            sections.append(("Acknowledgements", txt))

    heading_pat = re.compile(r"<(?:h[1-6])\b[^>]*>(.*?)</h[1-6]>", re.S | re.I)
    matches = list(heading_pat.finditer(cleaned))
    if not matches:
        txt = S.clean(cleaned)
        if txt:
            sections.append(("", txt))
        return sections

    for idx, m in enumerate(matches):
        heading = S.clean(m.group(1))
        if BIB_HEADING_RE.match(heading):
            continue
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
        body_html = cleaned[start:end]
        paras = [S.clean(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", body_html, re.S | re.I)]
        body = "\n\n".join(p for p in paras if p) if paras else S.clean(body_html)
        if body:
            sections.append((heading, body))

    for m in re.finditer(
        r"<p\b[^>]*>\s*<(?:span|b|strong)\b[^>]*>(.*?)</(?:span|b|strong)>(.*?)</p>",
        cleaned,
        re.S | re.I,
    ):
        lead = S.clean(m.group(1)).rstrip(".:")
        if AI_HEADING_RE.match(lead) or ACK_HEADING_RE.match(lead):
            rest = S.clean(m.group(2))
            if rest:
                sections.append((lead, rest))

    return sections


def _tex_to_plain(tex: str) -> str:
    s = re.sub(r"(?<!\\)%[^\n]*", "", tex)
    bib = re.search(r"\\(?:begin\{thebibliography\}|bibliography\{|printbibliography)", s)
    if bib:
        s = s[: bib.start()]
    for _ in range(3):
        s = re.sub(r"\\(?:textbf|textit|emph|texttt|textrm|textsf|textsc|text|url|href\{[^}]*\})\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:cite|ref|eqref|label)\{[^}]*\}", "", s)
    s = s.replace("~", " ").replace("---", "—").replace("--", "–").replace("\\&", "&")
    s = re.sub(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?", " ", s)
    s = re.sub(r"[{}]", "", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def tex_to_sections(tex: str) -> list[tuple[str, str]]:
    s = re.sub(r"(?<!\\)%[^\n]*", "", tex)
    bib = re.search(r"\\(?:begin\{thebibliography\}|bibliography\{|printbibliography)", s)
    if bib:
        s = s[: bib.start()]
    sections: list[tuple[str, str]] = []

    for m in re.finditer(r"\\begin\{(acknowledg(?:e)?ments?|ai_disclosure)\}(.*?)\\end\{\1\}", s, re.S | re.I):
        body = _tex_to_plain(m.group(2))
        if body:
            sections.append(("Acknowledgements", body))
    for m in re.finditer(r"\\acks\{((?:[^{}]|\{[^{}]*\})*)\}", s, re.S | re.I):
        body = _tex_to_plain(m.group(1))
        if body:
            sections.append(("Acknowledgements", body))
    for m in re.finditer(r"\\thanks\{((?:[^{}]|\{[^{}]*\})*)\}", s, re.S | re.I):
        body = _tex_to_plain(m.group(1))
        if body:
            sections.append(("Acknowledgements", body))
    for m in re.finditer(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", s, re.S | re.I):
        body = _tex_to_plain(m.group(1))
        if body:
            sections.append(("Abstract", body))

    sec_pat = re.compile(r"\\(?:section|subsection|subsubsection|paragraph)\*?(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}", re.S)
    matches = list(sec_pat.finditer(s))
    for idx, m in enumerate(matches):
        heading = _tex_to_plain(m.group(1)).strip().rstrip(".:")
        if BIB_HEADING_RE.match(heading):
            continue
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(s)
        body = _tex_to_plain(s[start:end])
        if body:
            sections.append((heading, body))

    if not sections:
        plain = _tex_to_plain(s)
        if plain:
            sections.append(("", plain))
    return sections


def markdown_to_sections(md: str) -> list[tuple[str, str]]:
    heading_pat = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.M)
    matches = list(heading_pat.finditer(md))
    if not matches:
        return [("", S.markdown_text(md))]
    sections: list[tuple[str, str]] = []
    if matches[0].start() > 0:
        lead = S.markdown_text(md[: matches[0].start()])
        if lead:
            sections.append(("Overview", lead))
    for idx, m in enumerate(matches):
        heading = S.clean(m.group(1))
        if BIB_HEADING_RE.match(heading):
            continue
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md)
        body = S.markdown_text(md[start:end])
        if body:
            sections.append((heading, body))
    return sections


def extract_from_sections(
    sections: list[tuple[str, str]],
    *,
    is_ml_paper: bool = False,
    allow_body_fallback: bool = True,
) -> dict[str, Any] | None:
    best_tier = 99
    all_mids: list[str] = []
    best_quote = ""
    best_section = ""

    def _consider(tier: int, heading: str, text: str, require_usage: bool) -> None:
        nonlocal best_tier, best_quote, best_section
        if not FAST_MODEL_PREFILTER_RE.search(text):
            return
        section_ai_ctx = tier == 1 or (tier == 2 and bool(AI_CONTEXT_RE.search(f"{heading} {text[:2000]}")))
        for para in re.split(r"\n{2,}", text):
            para = para.strip()
            if len(para) < 12 or not FAST_MODEL_PREFILTER_RE.search(para):
                continue
            para_ai_ctx = section_ai_ctx or bool(AI_CONTEXT_RE.search(para))
            valid_sents: list[str] = []
            for sent in _split_sentences(para):
                if neg_m := NEGATION_SENTENCE_RE.search(sent):
                    # Preserve positive clauses in compound sentences like
                    # "No AI was used except Gemini and Claude" or "After AxiomProver generated..., written without AI".
                    if exc_m := SCOPED_EXCEPTION_RE.search(sent, neg_m.end()):
                        sent = sent[exc_m.end() :].strip()
                    elif neg_m.start() > 10:
                        sent = sent[: neg_m.start()].strip()
                    else:
                        continue
                    if len(sent) < 6 or NEGATION_SENTENCE_RE.search(sent):
                        continue
                if tier >= 3 and BENCHMARK_SENTENCE_RE.search(sent):
                    continue
                if tier == 2 and FUNDING_ONLY_RE.search(sent) and not USAGE_PHRASE_RE.search(sent):
                    continue
                valid_sents.append(sent)
            if not valid_sents:
                continue
            joined = " ".join(valid_sents)
            if require_usage and not USAGE_PHRASE_RE.search(joined):
                continue
            provs, mids, _ = _match_free_text_models(joined, force_ai_ctx=para_ai_ctx)
            if not provs:
                continue
            if tier >= 3 and is_ml_paper:
                if not re.search(
                    r"\b(?:in\s+preparing\s+this|in\s+writing\s+this|to\s+(?:proofread|copy-?edit|polish|draft|format|typeset)|"
                    r"ai\s+disclosure|use\s+of\s+(?:ai|llms?)|assisted\s+in\s+(?:writing|drafting|proofreading|formaliz\w*))\b",
                    joined,
                    re.I,
                ):
                    continue
            if tier <= 2 or best_tier >= 3:
                all_mids.extend(mids)
                if tier < best_tier or not best_quote:
                    best_tier = tier
                    best_section = heading or ("AI Disclosure" if tier == 1 else "Acknowledgements")
                    best_quote = _best_quote_by_predicate(
                        joined,
                        lambda s: bool(_match_free_text_models(s, force_ai_ctx=para_ai_ctx)[0]),
                    )

    for heading, body in sections:
        if heading and AI_HEADING_RE.match(heading):
            _consider(1, heading, body, require_usage=False)

    for heading, body in sections:
        if heading and ACK_HEADING_RE.match(heading) and not AI_HEADING_RE.match(heading):
            _consider(2, heading, body, require_usage=False)

    if not all_mids and allow_body_fallback:
        for heading, body in sections:
            if heading and (AI_HEADING_RE.match(heading) or ACK_HEADING_RE.match(heading)):
                continue
            if heading and SKIP_TIER3_HEADING_RE.match(heading) and not MANUSCRIPT_PREP_RE.search(body):
                continue
            _consider(3, heading or "Paper text", body, require_usage=True)

    provs, mids, labels = ids_to_providers_and_labels(all_mids)
    if not provs:
        return None
    return {
        "ai_providers": provs,
        "ai_model_ids": mids[:16],
        "ai_models": labels[:16],
        "quote": best_quote,
        "section": best_section,
    }


def extract_disclosure_from_sections(
    sections: list[tuple[str, str]],
    *,
    is_ml_paper: bool = False,
    allow_body_fallback: bool = True,
) -> dict[str, Any] | None:
    """Classifies inspected document sections into a 3-state AI disclosure:
      - 'declared': named AI providers/models, or generic positive AI assistance in AI/Ack sections
      - 'explicit_none': author explicitly declares no AI / generative AI was used
      - 'none_found': full text sections were inspected and neither positive nor negative disclosure was found
    Returns None only when sections are empty (nothing could be inspected).
    """
    if not any((body or "").strip() for _, body in sections):
        return None

    # 1. Positive named AI models / providers (highest priority)
    pos = extract_from_sections(sections, is_ml_paper=is_ml_paper, allow_body_fallback=allow_body_fallback)
    if pos:
        return {"ai_disclosure": "declared", **pos}

    # 2. Generic positive AI assistance declaration in dedicated AI or Acknowledgements sections (no specific lab named)
    for tier, matcher in ((1, lambda h: bool(h and AI_HEADING_RE.match(h))), (2, lambda h: bool(h and ACK_HEADING_RE.match(h) and not AI_HEADING_RE.match(h)))):
        for heading, body in sections:
            if not matcher(heading):
                continue
            for para in re.split(r"\n{2,}", body):
                para = para.strip()
                if len(para) < 12:
                    continue
                valid_sents = [
                    sent for sent in _split_sentences(para)
                    if not NEGATION_SENTENCE_RE.search(sent)
                    and not BENCHMARK_SENTENCE_RE.search(sent)
                    and not (FUNDING_ONLY_RE.search(sent) and not GENERIC_AI_USAGE_RE.search(sent))
                ]
                if not valid_sents:
                    continue
                joined = " ".join(valid_sents)
                if any(GENERIC_AI_TERM_RE.search(s) and GENERIC_AI_USAGE_RE.search(s) for s in valid_sents):
                    quote = _best_quote_by_predicate(
                        joined,
                        lambda sent: bool(GENERIC_AI_TERM_RE.search(sent) and GENERIC_AI_USAGE_RE.search(sent)),
                    )
                    return {
                        "ai_disclosure": "declared",
                        "ai_providers": ["other"],
                        "ai_model_ids": [],
                        "ai_models": [],
                        "quote": quote,
                        "section": heading or ("AI Disclosure" if tier == 1 else "Acknowledgements"),
                    }

    # 2b. Strict manuscript-preparation generic AI self-disclosure in body sections (e.g. unheaded Author Contributions / Notes)
    if allow_body_fallback:
        for heading, body in sections:
            if heading and (AI_HEADING_RE.match(heading) or ACK_HEADING_RE.match(heading)):
                continue
            if heading and SKIP_TIER3_HEADING_RE.match(heading) and not MANUSCRIPT_PREP_RE.search(body):
                continue
            for para in re.split(r"\n{2,}", body):
                para = para.strip()
                if len(para) < 20 or not FAST_NO_AI_PREFILTER_RE.search(para):
                    continue
                hit_sents = [
                    sent for sent in _split_sentences(para)
                    if BODY_GENERIC_SELF_DISCLOSURE_RE.search(sent)
                    and not NEGATION_SENTENCE_RE.search(sent)
                    and not BENCHMARK_SENTENCE_RE.search(sent)
                    and (
                        not is_ml_paper
                        or bool(
                            MANUSCRIPT_PREP_RE.search(sent)
                            or re.search(
                                r"\b(?:manuscript|proofread\w*|copy-?edit\w*|language\s+(?:editing|polishing|refinement)|formatting\s+assistance|typeset\w*)\b",
                                sent,
                                re.I,
                            )
                        )
                    )
                ]
                if hit_sents:
                    quote = _best_quote_by_predicate(
                        " ".join(hit_sents),
                        lambda sent: bool(BODY_GENERIC_SELF_DISCLOSURE_RE.search(sent)),
                    )
                    return {
                        "ai_disclosure": "declared",
                        "ai_providers": ["other"],
                        "ai_model_ids": [],
                        "ai_models": [],
                        "quote": quote,
                        "section": heading or "Paper text",
                    }

    # 3. Explicit "no AI used" author declaration
    def _find_explicit_none(tier: int, heading: str, body: str) -> dict[str, Any] | None:
        if tier > 1 and not FAST_NO_AI_PREFILTER_RE.search(body):
            return None
        # Never mark explicit_none if the same section positively states AI was used in another sentence.
        for s in _split_sentences(body):
            if not NEGATION_SENTENCE_RE.search(s) and GENERIC_AI_TERM_RE.search(s) and GENERIC_AI_USAGE_RE.search(s) and not BENCHMARK_SENTENCE_RE.search(s):
                return None
        for para in re.split(r"\n{2,}", body):
            para = para.strip()
            if not para:
                continue
            if tier == 1 and AI_SECTION_NONE_RE.match(para):
                return {
                    "ai_disclosure": "explicit_none",
                    "ai_providers": [],
                    "ai_model_ids": [],
                    "ai_models": [],
                    "quote": para[:520],
                    "section": heading or "AI Disclosure",
                }
            if len(para) < 12 or not FAST_NO_AI_PREFILTER_RE.search(para):
                continue
            if SCOPED_EXCEPTION_RE.search(para):
                continue
            # Reject partial-scope negations like "Most results were obtained without AI" or "After ... generated, humans wrote without AI"
            if re.search(r"\b(?:most\s+(?:of\s+the\s+)?(?:results|proofs|sections)|after\s+[^.;]{0,80}\b(?:generated|produced|solved|proved))\b", para, re.I):
                continue
            neg_sents = [
                sent for sent in _split_sentences(para)
                if NEGATION_SENTENCE_RE.search(sent)
                and not SCOPED_EXCEPTION_RE.search(sent)
                and not (NARROW_TASK_ONLY_RE.search(sent) and not WHOLE_WORK_NEGATION_SCOPE_RE.search(sent))
            ]
            if not neg_sents:
                continue
            if tier == 3 and not any(MANUSCRIPT_PREP_RE.search(s) for s in neg_sents):
                continue
            quote = _best_quote_by_predicate(
                para,
                lambda sent: bool(
                    NEGATION_SENTENCE_RE.search(sent)
                    and not (NARROW_TASK_ONLY_RE.search(sent) and not WHOLE_WORK_NEGATION_SCOPE_RE.search(sent))
                    and (tier < 3 or MANUSCRIPT_PREP_RE.search(sent))
                ),
            )
            return {
                "ai_disclosure": "explicit_none",
                "ai_providers": [],
                "ai_model_ids": [],
                "ai_models": [],
                "quote": quote,
                "section": heading or ("AI Disclosure" if tier == 1 else "Acknowledgements" if tier == 2 else "Paper text"),
            }
        return None

    for heading, body in sections:
        if heading and AI_HEADING_RE.match(heading):
            if hit := _find_explicit_none(1, heading, body):
                return hit

    for heading, body in sections:
        if heading and ACK_HEADING_RE.match(heading) and not AI_HEADING_RE.match(heading):
            if hit := _find_explicit_none(2, heading, body):
                return hit

    if allow_body_fallback:
        for heading, body in sections:
            if heading and (AI_HEADING_RE.match(heading) or ACK_HEADING_RE.match(heading)):
                continue
            if hit := _find_explicit_none(3, heading or "Paper text", body):
                return hit

    # 4. Inspected full text, neither positive nor negative AI disclosure found
    return {
        "ai_disclosure": "none_found",
        "ai_providers": [],
        "ai_model_ids": [],
        "ai_models": [],
    }


def extract_from_plain_text(
    text: str,
    *,
    section: str = "Provenance",
    require_usage: bool = False,
) -> dict[str, Any] | None:
    if not text or not text.strip():
        return None
    valid_sents = [s for s in _split_sentences(text) if not NEGATION_SENTENCE_RE.search(s)]
    joined = " ".join(valid_sents)
    if not joined:
        return None
    if require_usage and not USAGE_PHRASE_RE.search(joined):
        return None
    provs, mids, labels = _match_free_text_models(joined)
    if not provs:
        return None
    return {
        "ai_providers": provs,
        "ai_model_ids": mids[:16],
        "ai_models": labels[:16],
        "quote": _best_quote(joined),
        "section": section,
    }


# ---- Source-specific extractors across ALL registries ----

ML_DOMAINS = frozenset({"cs.CL", "cs.AI", "cs.LG", "cs.IR", "cs.CV", "cs.MA", "cs.SE", "cs.HC", "stat.ML"})
GH_CASE_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/|$)", re.I)


def _today() -> str:
    return dt.date.today().isoformat()


def _github_repo_exact_case(url: str) -> str:
    """Preserves original owner/repo case so SHA-1 cache lookups hit .cache/citations/github-files!"""
    m = GH_CASE_RE.search(url or "")
    return m.group(1) if m else ""


def _hexagon_tool_strings(work: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for t in work.get("tools") or []:
        if not isinstance(t, dict):
            continue
        name = S.clean(t.get("name") or "")
        version = S.clean(t.get("version") or "")
        provider = S.clean(t.get("provider") or "")
        if not name or name.lower() == "lean":
            continue
        parts = [p for p in (name, version) if p]
        label = " ".join(parts)
        if provider and provider.lower() not in label.lower() and provider.lower() not in ("lean", "python", "other", "unknown"):
            label = f"{provider} {label}"
        out.append(label)
    return out


def _extract_hexagon_cached_map() -> dict[str, dict[str, Any]]:
    hex_dir = _cache_root() / "hexagon"
    out: dict[str, dict[str, Any]] = {}
    if not hex_dir.exists():
        return out
    for p in hex_dir.iterdir():
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_bytes())
        except Exception:
            continue
        work = data.get("work") if isinstance(data, dict) else None
        if isinstance(work, dict) and work.get("identifier"):
            out[str(work["identifier"])] = work
    return out


def _extract_palomar_cached_map() -> dict[str, dict[str, Any]]:
    pal_dir = _cache_root() / "palomar"
    out: dict[str, dict[str, Any]] = {}
    if not pal_dir.exists():
        return out
    for p in pal_dir.iterdir():
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_bytes())
        except Exception:
            continue
        if isinstance(data, dict) and data.get("id"):
            out[str(data["id"])] = data
    return out


def _cached_github_texts(
    repo_slugs: list[str],
    *,
    branches: tuple[str, ...] = ("main", "master"),
    subdir: str = "",
    allow_fetch: bool = False,
) -> list[tuple[str, str]]:
    """Returns list of (content, raw_url) from .cache/citations/github-files (checking exact & lowercase case, branches, subdirs)."""
    found: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    fnames = ("README.md", "readme.md", "formalization.yaml", "AGENTS.md", "CLAUDE.md")
    paths = [f"{subdir.strip('/')}/{f}" for f in fnames] + list(fnames) if subdir.strip("/") else list(fnames)

    for slug in dict.fromkeys(s for s in repo_slugs if s and "/" in s):
        for branch in dict.fromkeys(b for b in branches if b):
            for path in paths:
                url = f"https://raw.githubusercontent.com/{slug}/{branch}/{urllib.parse.quote(path)}"
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
                for bucket_dir in (_cache_root() / "github-files", _ai_cache() / "gh-readme"):
                    cached = bucket_dir / key
                    if cached.exists():
                        raw = cached.read_bytes()
                        if raw == b"__404__":
                            continue
                        txt = raw.decode("utf-8", "replace")
                        if txt.strip():
                            found.append((txt, url))
                            break
    if not found and allow_fetch and repo_slugs:
        slug = repo_slugs[0]
        for branch in ("main", "master"):
            for fname in ("README.md", "AGENTS.md", "formalization.yaml"):
                url = f"https://raw.githubusercontent.com/{slug}/{branch}/{fname}"
                raw = CC.cached_bytes(url, "gh-readme", timeout=15, retries=1, cache_root=_ai_cache(), user_agent=S.USER_AGENT)
                if raw:
                    txt = raw.decode("utf-8", "replace")
                    if txt.strip():
                        found.append((txt, url))
            if found:
                break
    return found


def _extract_pdf_ack(pdf_bytes: bytes) -> dict[str, Any] | None:
    """Checks the title page and last 3 pages of a PDF for explicit AI acknowledgements."""
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        n = len(reader.pages)
        idxs = sorted(set([0, min(1, n - 1), max(0, n - 3), max(0, n - 2), max(0, n - 1)]))
        text = "\n\n".join((reader.pages[i].extract_text() or "") for i in idxs if i < n)
    except Exception:
        return None
    if not text.strip():
        return None
    # Strip references section onward if present
    ref = re.search(r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)\s*$", text)
    if ref:
        # Keep any text AFTER references only if there is an explicit AI/Acknowledgement heading after it
        tail = text[ref.end():]
        post_ack = re.search(r"(?im)^\s*(?:acknowledg(?:e)?ments?|ai\s+(?:disclosure|usage|statement)|use\s+of\s+ai)\b", tail)
        text = text[: ref.start()] + ("\n\n" + tail[post_ack.start():] if post_ack else "")
    sections: list[tuple[str, str]] = []
    # Split on standalone headings
    hdr = re.compile(r"(?im)^(?:\d+\.?\s+)?(acknowledg(?:e)?ments?|ai\s+(?:disclosure|usage|assistance|statement)|use\s+of\s+ai|author\s+contributions?|provenance)\s*[:.]?\s*$")
    matches = list(hdr.finditer(text))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append((m.group(1).strip(), text[start:end]))
    sections.append(("PDF", text))
    return extract_disclosure_from_sections(sections, is_ml_paper=False, allow_body_fallback=True)


def extract_for_non_arxiv_record(
    rec: dict[str, Any],
    *,
    hex_cache: dict[str, dict[str, Any]],
    pal_cache: dict[str, dict[str, Any]],
    allow_network: bool = True,
    fetch_readmes: bool = False,
) -> dict[str, Any] | None:
    """Computes {ai_providers, ai_model_ids, ai_models, ai_acknowledgement} across every non-arXiv registry."""
    rid = str(rec["id"])
    src = str(rec["source"])
    key = rid.split("/", 1)[1] if "/" in rid else rid
    today = _today()

    # 1. Hexagon: structured tools[] + provenance + abstract (+ live API fallback when cache misses)
    if src == "hexagon":
        work = hex_cache.get(key)
        if work is None and allow_network:
            data = CC.cached_json(
                f"https://hexagonmath.org/api/v1/works/{urllib.parse.quote(key)}",
                "hexagon-api",
                timeout=15,
                cache_root=_ai_cache(),
                user_agent=S.USER_AGENT,
            )
            if isinstance(data, dict) and isinstance(data.get("work"), dict):
                work = data["work"]
        raw_tools: list[str] = []
        if work:
            raw_tools.extend(_hexagon_tool_strings(work))
        raw_tools.extend(str(m) for m in (rec.get("ai_models") or []))
        provs, mids, labels = normalize_declared_models(raw_tools)

        quote = ""
        ack_src = "hexagon_tools" if provs else ""
        section = "Hexagon declared tools" if provs else ""
        if work and work.get("provenance"):
            prov_text = str(work["provenance"])
            add_m = re.search(r"Additional\s+provenance:\s*(.*)", prov_text, re.S | re.I)
            focus = add_m.group(1).strip() if add_m else prov_text
            ext = extract_from_plain_text(focus, section="Hexagon provenance", require_usage=False)
            if ext:
                provs, mids, labels = ids_to_providers_and_labels([*mids, *ext["ai_model_ids"]])
                quote = ext["quote"]
                section = "Hexagon provenance"
                ack_src = "hexagon_provenance"
            elif provs and add_m and len(add_m.group(1).strip()) >= 20:
                quote = add_m.group(1).strip()[:520]
                section = "Hexagon provenance"
        if not provs and rec.get("summary"):
            ext = extract_from_plain_text(str(rec["summary"]), section="Abstract", require_usage=True)
            if ext:
                provs, mids, labels = ext["ai_providers"], ext["ai_model_ids"], ext["ai_models"]
                quote = ext["quote"]
                section = "Abstract"
                ack_src = "metadata"
        if not provs:
            if work and work.get("provenance"):
                prov_raw = str(work["provenance"])
                add_m = re.search(r"Additional\s+provenance:\s*(.*)", prov_raw, re.S | re.I)
                focus = add_m.group(1).strip() if add_m else prov_raw
                decl_ai = bool(
                    rec.get("origin") == "ai-generated"
                    or re.search(r"Text\s+declaration:\s*(?:Primarily\s+AI-generated|A\s+mix\s+of\s+human-written\s+and\s+AI-generated)", prov_raw, re.I)
                )
                prov_sections = [("AI Disclosure" if decl_ai else "Hexagon provenance", focus)]
                discl = extract_disclosure_from_sections(prov_sections, allow_body_fallback=True)
                if decl_ai:
                    quote_text = (discl.get("quote") if discl and discl.get("ai_disclosure") == "declared" else "") or focus[:520]
                    return {
                        "ai_disclosure": "declared",
                        "ai_providers": ["other"],
                        "ai_model_ids": [],
                        "ai_models": [],
                        "ai_acknowledgement": {
                            "source": "hexagon_provenance",
                            "section": "Hexagon provenance",
                            "quote": quote_text,
                            "url": rec.get("url") or "",
                            "extracted_at": today,
                        },
                    }
                if discl and discl["ai_disclosure"] == "explicit_none":
                    return {
                        "ai_disclosure": "explicit_none",
                        "ai_providers": [],
                        "ai_model_ids": [],
                        "ai_models": [],
                        "ai_acknowledgement": {
                            "source": "hexagon_provenance",
                            "section": "Hexagon provenance",
                            "quote": discl["quote"],
                            "url": rec.get("url") or "",
                            "extracted_at": today,
                        },
                    }
                if discl and discl["ai_disclosure"] == "declared":
                    return {
                        "ai_disclosure": "declared",
                        "ai_providers": discl["ai_providers"],
                        "ai_model_ids": [],
                        "ai_models": [],
                        "ai_acknowledgement": {
                            "source": "hexagon_provenance",
                            "section": "Hexagon provenance",
                            "quote": discl["quote"],
                            "url": rec.get("url") or "",
                            "extracted_at": today,
                        },
                    }
                return {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []}
            if rec.get("origin") == "ai-generated":
                return {
                    "ai_disclosure": "declared",
                    "ai_providers": ["other"],
                    "ai_model_ids": [],
                    "ai_models": [],
                    "ai_acknowledgement": {
                        "source": "hexagon_provenance",
                        "section": "Hexagon authorship declaration",
                        "quote": "Declared as AI-assisted or AI-generated on Hexagon.",
                        "url": rec.get("url") or "",
                        "extracted_at": today,
                    },
                }
            return None
        ack: dict[str, Any] = {"source": ack_src or "hexagon_tools", "section": section or "Hexagon tools", "url": rec.get("url") or "", "extracted_at": today}
        if quote:
            ack["quote"] = quote
        return {
            "ai_disclosure": "declared",
            "ai_providers": provs,
            "ai_model_ids": mids[:16],
            "ai_models": labels[:16],
            "ai_acknowledgement": {k: v for k, v in ack.items() if v},
        }

    # 1b. aiXiv.online: native AI-assisted research packets (ai_models + API ai_process + repo README)
    if src == "aixiv-online":
        raw_models = [str(m) for m in (rec.get("ai_models") or [])]
        proc_notes: list[tuple[str, str]] = []
        slugs: list[str] = []
        if allow_network:
            adata = CC.cached_json(
                f"https://aixiv.online/api/v1/papers/{urllib.parse.quote(key)}",
                "aixiv-api",
                timeout=15,
                cache_root=_ai_cache(),
                user_agent=S.USER_AGENT,
            )
            if isinstance(adata, dict):
                proc = adata.get("ai_process") if isinstance(adata.get("ai_process"), dict) else {}
                if proc.get("models"):
                    raw_models.extend(x.strip() for x in str(proc["models"]).split(",") if x.strip())
                for k_note in ("summary", "description", "notes", "workflow", "harness"):
                    if proc.get(k_note):
                        proc_notes.append(("aiXiv AI process", str(proc[k_note])))
                repo_obj = adata.get("repository") if isinstance(adata.get("repository"), dict) else {}
                if exact := _github_repo_exact_case(str(repo_obj.get("url") or "")):
                    slugs.extend([exact, exact.lower()])
        if exact := _github_repo_exact_case(str(rec.get("repo") or "")):
            slugs.extend([exact, exact.lower()])
        provs, mids, labels = normalize_declared_models(raw_models)
        readme_url = ""
        for md, rurl in _cached_github_texts(slugs, allow_fetch=(allow_network and fetch_readmes)):
            if not readme_url:
                readme_url = rurl
            proc_notes.extend(markdown_to_sections(md))
        if rec.get("summary"):
            proc_notes.append(("Abstract", str(rec["summary"])))
        hit = extract_disclosure_from_sections(proc_notes, is_ml_paper=False, allow_body_fallback=True) if proc_notes else None
        if hit and hit["ai_disclosure"] == "declared":
            mids = [*mids, *hit["ai_model_ids"]]
            provs, mids, labels = ids_to_providers_and_labels(mids)
            if not provs:
                provs = hit["ai_providers"]
        if provs:
            ack = {
                "source": "aixiv_process" if not readme_url else "readme",
                "section": (hit["section"] if hit and hit["ai_disclosure"] == "declared" else "aiXiv.online AI process"),
                "url": rec.get("url") or f"https://aixiv.online/abs/{key}",
                "extracted_at": today,
            }
            if hit and hit["ai_disclosure"] == "declared" and hit.get("quote"):
                ack["quote"] = hit["quote"]
            return {
                "ai_disclosure": "declared",
                "ai_providers": provs,
                "ai_model_ids": mids[:16],
                "ai_models": labels[:16],
                "ai_acknowledgement": {k: v for k, v in ack.items() if v},
            }
        if rec.get("origin") == "ai-generated":
            return {
                "ai_disclosure": "declared",
                "ai_providers": ["other"],
                "ai_model_ids": [],
                "ai_models": [],
                "ai_acknowledgement": {
                    "source": "venue",
                    "section": "aiXiv.online submission",
                    "quote": "Declared as AI-assisted or AI-authored on aiXiv.online.",
                    "url": rec.get("url") or f"https://aixiv.online/abs/{key}",
                    "extracted_at": today,
                },
            }
        return None

    # 2. OpenAI Math: entire venue is OpenAI's internal math model collection
    if src == "openai-math":
        return {
            "ai_disclosure": "declared",
            "ai_providers": ["openai"],
            "ai_model_ids": ["openai-internal"],
            "ai_models": ["OpenAI (unnamed)"],
            "ai_acknowledgement": {
                "source": "venue",
                "section": "OpenAI Math repository",
                "quote": "Mathematical manuscript produced by an unnamed internal OpenAI model (github.com/openai/math).",
                "url": rec.get("url") or "https://github.com/openai/math",
                "extracted_at": today,
            },
        }

    # 3. Yang-Mills Group: OpenAI submissions
    if src == "yang-mills-group":
        authors_low = " ".join(str(a) for a in (rec.get("authors") or [])).lower()
        if "openai" in authors_low or key.lower().startswith("openai"):
            return {
                "ai_disclosure": "declared",
                "ai_providers": ["openai"],
                "ai_model_ids": ["openai-internal"],
                "ai_models": ["OpenAI (unnamed)"],
                "ai_acknowledgement": {
                    "source": "venue",
                    "section": "Yang–Mills group submission",
                    "quote": "Submitted by OpenAI to the KITP Yang–Mills group repository.",
                    "url": rec.get("url") or "",
                    "extracted_at": today,
                },
            }
        return None

    # 4. Anthropic Science: exact Claude version extraction from cached/fetched article
    if src == "anthropic-science":
        url = str(rec.get("url") or f"https://www.anthropic.com/research/{key}")
        page_html = ""
        hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        cached_web = _cache_root() / "web" / hkey
        if cached_web.exists():
            raw_web = cached_web.read_bytes()
            if raw_web != b"__404__":
                page_html = raw_web.decode("utf-8", "replace")
        elif allow_network:
            raw = CC.cached_bytes(url, "anthropic-web", timeout=20, retries=2, cache_root=_ai_cache(), user_agent=S.USER_AGENT)
            if raw:
                page_html = raw.decode("utf-8", "replace")
        text_probe = f"{rec.get('title') or ''}. {rec.get('summary') or ''} "
        if page_html:
            body = re.sub(r"<(script|style|nav|header|footer|noscript)\b[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)
            text_probe += S.clean(body)[:12000]
        _, all_mids, _ = _match_free_text_models(text_probe)
        anthropic_mids = [mid for mid in all_mids if MODEL_BY_ID[mid]["provider"] == "anthropic"]
        if not anthropic_mids:
            anthropic_mids = ["claude"]
        provs, mids, labels = ids_to_providers_and_labels(anthropic_mids)
        return {
            "ai_disclosure": "declared",
            "ai_providers": provs,
            "ai_model_ids": mids[:8],
            "ai_models": labels[:8],
            "ai_acknowledgement": {
                "source": "venue",
                "section": "Anthropic Science",
                "quote": S.clean(rec.get("summary") or rec.get("title") or "")[:400],
                "url": url,
                "extracted_at": today,
            },
        }

    # 5. Cogentic: Google DeepMind's Cogentic proof-discovery harness (Gemini)
    if src == "cogentic":
        _, mids, _ = normalize_declared_models(rec.get("ai_models") or [])
        mids = [*mids, "cogentic"]
        if not any(MODEL_BY_ID[m]["kind"] == "model" and MODEL_BY_ID[m]["provider"] == "google" for m in mids):
            mids.append("gemini")
        provs, mids, labels = ids_to_providers_and_labels(mids)
        return {
            "ai_disclosure": "declared",
            "ai_providers": provs,
            "ai_model_ids": mids[:8],
            "ai_models": labels[:8],
            "ai_acknowledgement": {
                "source": "venue",
                "section": "Cogentic repository",
                "quote": f"Produced by Google's Cogentic proof-discovery harness ({', '.join(labels)}).",
                "url": rec.get("url") or "",
                "extracted_at": today,
            },
        }

    # 6. Palomar: scan abstract + provenance notes + linked GitHub repo README/formalization.yaml (EXACT case + commit + subdir!)
    if src == "palomar":
        pal = pal_cache.get(key)
        texts: list[tuple[str, str]] = []
        slugs: list[str] = []
        branches: list[str] = ["main", "master"]
        subdir = ""
        if pal:
            if pal.get("abstract"):
                texts.append(("Palomar abstract", str(pal["abstract"])))
            prov = pal.get("provenance")
            if isinstance(prov, dict):
                for note_key in ("note", "notes", "ai_note", "method", "description"):
                    if prov.get(note_key):
                        texts.append(("Palomar provenance", str(prov[note_key])))
            psrc = pal.get("source")
            if isinstance(psrc, dict):
                if repo_val := str(psrc.get("repository") or "").strip():
                    exact = _github_repo_exact_case(repo_val) or (repo_val.strip("/") if "/" in repo_val and "://" not in repo_val else "")
                    if exact:
                        slugs.append(exact)
                        slugs.append(exact.lower())
                if psrc.get("commit"):
                    branches.insert(0, str(psrc["commit"]))
                if psrc.get("project_path"):
                    subdir = str(psrc["project_path"])
        elif rec.get("summary"):
            texts.append(("Palomar abstract", str(rec["summary"])))

        for field in ("repo", "url"):
            if exact := _github_repo_exact_case(str(rec.get(field) or "")):
                slugs.extend([exact, exact.lower()])

        readme_url = ""
        for md, rurl in _cached_github_texts(slugs, branches=tuple(branches), subdir=subdir, allow_fetch=(allow_network and fetch_readmes)):
            if not readme_url:
                readme_url = rurl
            for h, b in markdown_to_sections(md):
                texts.append((h or "README", b))

        hit = extract_disclosure_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
        if not hit:
            return None
        if hit["ai_disclosure"] == "none_found":
            return {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []} if readme_url else None
        return {
            "ai_disclosure": hit["ai_disclosure"],
            "ai_providers": hit["ai_providers"],
            "ai_model_ids": hit["ai_model_ids"],
            "ai_models": hit["ai_models"],
            "ai_acknowledgement": {
                "source": "palomar" if not readme_url or hit["section"].startswith("Palomar") else "readme",
                "section": hit["section"],
                "quote": hit["quote"],
                "url": readme_url if readme_url and not hit["section"].startswith("Palomar") else (rec.get("url") or ""),
                "extracted_at": today,
            },
        }

    # 7. Lean, GitHub, APP: declared ai_models + summary + cached/fetched README / AGENTS.md / formalization.yaml
    if src in ("lean", "github", "app"):
        _, mids, _ = normalize_declared_models(rec.get("ai_models") or [])
        slugs = []
        for field in ("repo", "url"):
            if exact := _github_repo_exact_case(str(rec.get(field) or "")):
                slugs.extend([exact, exact.lower()])
        low_slug = slugs[-1] if slugs else ""

        if src in ("lean", "github"):
            if low_slug.startswith("anthropics/") and not any(MODEL_BY_ID[m]["provider"] == "anthropic" for m in mids):
                mids.append("claude")
            elif low_slug.startswith("google-deepmind/formal-quantum") and not any(MODEL_BY_ID[m]["provider"] == "google" for m in mids):
                mids.append("gemini")

        texts = []
        if rec.get("summary"):
            texts.append(("Description", f"{rec.get('title') or ''}. {rec['summary']}"))
        readme_url = ""
        for md, rurl in _cached_github_texts(slugs, allow_fetch=(allow_network and (fetch_readmes or src in ("app", "lean")))):
            if not readme_url:
                readme_url = rurl
            texts.extend(markdown_to_sections(md))
        hit = extract_disclosure_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
        if hit and hit["ai_disclosure"] == "declared":
            mids.extend(hit["ai_model_ids"])
        provs, mids, labels = ids_to_providers_and_labels(mids)
        if not provs:
            if hit and hit["ai_disclosure"] == "declared":
                provs = hit["ai_providers"]
            elif hit and hit["ai_disclosure"] == "explicit_none":
                return {
                    "ai_disclosure": "explicit_none",
                    "ai_providers": [],
                    "ai_model_ids": [],
                    "ai_models": [],
                    "ai_acknowledgement": {
                        "source": "readme" if readme_url else "metadata",
                        "section": hit["section"],
                        "quote": hit["quote"],
                        "url": readme_url or rec.get("repo") or rec.get("url") or "",
                        "extracted_at": today,
                    },
                }
            elif readme_url:
                return {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []}
            else:
                return None
        ack = {
            "source": "readme" if readme_url and hit and hit["ai_disclosure"] == "declared" else ("venue" if src == "lean" else "metadata"),
            "section": hit["section"] if hit and hit["ai_disclosure"] == "declared" else "Repository metadata",
            "url": readme_url or rec.get("repo") or rec.get("url") or "",
            "extracted_at": today,
        }
        if hit and hit["ai_disclosure"] == "declared" and hit.get("quote"):
            ack["quote"] = hit["quote"]
        return {
            "ai_disclosure": "declared",
            "ai_providers": provs,
            "ai_model_ids": mids[:16],
            "ai_models": labels[:16],
            "ai_acknowledgement": {k: v for k, v in ack.items() if v},
        }

    # 8. Zenodo: cached Zenodo API metadata + cached PDF acknowledgements
    if src == "zenodo":
        texts = []
        if rec.get("summary"):
            texts.append(("Description", str(rec["summary"])))
        zurl = f"https://zenodo.org/api/records/{key}"
        zkey = hashlib.sha256(zurl.encode("utf-8")).hexdigest()[:24]
        zcached = _cache_root() / "zenodo" / zkey
        pdf_urls: list[str] = []
        if zcached.exists():
            try:
                zdata = json.loads(zcached.read_bytes())
                meta = zdata.get("metadata") or {}
                if meta.get("description"):
                    texts.append(("Zenodo description", S.clean(meta["description"])))
                if meta.get("notes"):
                    texts.append(("Acknowledgements", S.clean(meta["notes"])))
                for f in zdata.get("files") or []:
                    link = (f.get("links") or {}).get("self") or ""
                    if link and str(f.get("key") or "").lower().endswith(".pdf"):
                        pdf_urls.append(link)
            except Exception:
                pass
        hit = extract_disclosure_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
        src_kind = "metadata"
        inspected_pdf = False
        if not hit or hit["ai_disclosure"] == "none_found":
            for purl in pdf_urls[:2]:
                pkey = hashlib.sha256(purl.encode("utf-8")).hexdigest()[:24]
                pcached = _cache_root() / "pdf" / pkey
                if pcached.exists():
                    praw = pcached.read_bytes()
                    if praw != b"__404__":
                        pdf_hit = _extract_pdf_ack(praw)
                        if pdf_hit is not None:
                            inspected_pdf = True
                            if pdf_hit["ai_disclosure"] in ("declared", "explicit_none"):
                                hit = pdf_hit
                                src_kind = "pdf"
                                break
        if not hit:
            return None
        if hit["ai_disclosure"] == "none_found":
            return {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []} if inspected_pdf else None
        return {
            "ai_disclosure": hit["ai_disclosure"],
            "ai_providers": hit["ai_providers"],
            "ai_model_ids": hit["ai_model_ids"],
            "ai_models": hit["ai_models"],
            "ai_acknowledgement": {
                "source": src_kind,
                "section": hit["section"],
                "quote": hit["quote"],
                "url": rec.get("url") or "",
                "extracted_at": today,
            },
        }

    return None


# ---- Stage 1 & 2: arXiv AI Acknowledgement Discovery & Verification ----

INSPIRE_ACK_QUERIES: tuple[str, ...] = (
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
    'ft "acknowledgements" and ft "generative ai"',
    'ft "acknowledgments" and ft "generative ai"',
    'ft "acknowledgements" and ft "large language"',
    'ft "acknowledgments" and ft "large language"',
    'ft "acknowledgements" and ft "ai tools"',
    'ft "acknowledgments" and ft "ai tools"',
    'ft "acknowledgements" and ft "llm"',
    'ft "acknowledgments" and ft "llm"',
    'ft "acknowledgements" and ft "artificial intelligence"',
    'ft "acknowledgments" and ft "artificial intelligence"',
    'ft "acknowledgements" and ft "openai"',
    'ft "acknowledgments" and ft "openai"',
    'ft "acknowledgements" and ft "anthropic"',
    'ft "acknowledgments" and ft "anthropic"',
    'ft "acknowledgements" and ft "deepmind"',
    'ft "acknowledgments" and ft "deepmind"',
    'ft "claude opus"',
    'ft "claude fable"',
    'ft "claude mythos"',
    'ft "claude sonnet"',
    'ft "claude code"',
    'ft "claude 3.5" or ft "claude 3.7" or ft "claude 4" or ft "claude 4.5" or ft "claude 4.6"',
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
    'ft "acknowledgements" and ft "claude"',
    'ft "acknowledgments" and ft "claude"',
    'ft "acknowledgements" and ft "chatgpt"',
    'ft "acknowledgments" and ft "chatgpt"',
    'ft "acknowledgements" and ft "gemini"',
    'ft "acknowledgments" and ft "gemini"',
    'ft "acknowledgements" and ft "codex"',
    'ft "acknowledgments" and ft "codex"',
    'ft "acknowledgements" and ft "gpt-5"',
    'ft "acknowledgments" and ft "gpt-5"',
    'ft "acknowledgements" and ft "gpt-4"',
    'ft "acknowledgments" and ft "gpt-4"',
    'ft "acknowledgements" and ft "deepseek"',
    'ft "acknowledgments" and ft "deepseek"',
    'ft "acknowledgements" and ft "grok"',
    'ft "acknowledgments" and ft "grok"',
    'ft "acknowledgements" and ft "qwen"',
    'ft "acknowledgments" and ft "qwen"',
    'ft "acknowledgements" and ft "kimi"',
    'ft "acknowledgments" and ft "kimi"',
    'ft "acknowledgements" and ft "glm"',
    'ft "acknowledgments" and ft "glm"',
    'ft "acknowledgements" and ft "minimax"',
    'ft "acknowledgments" and ft "minimax"',
    'ft "acknowledgements" and ft "copilot"',
    'ft "acknowledgments" and ft "copilot"',
    'ft "acknowledgements" and ft "cursor"',
    'ft "acknowledgments" and ft "cursor"',
    'ft "acknowledgements" and ft "perplexity"',
    'ft "acknowledgments" and ft "perplexity"',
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
)

OPENALEX_ACK_QUERIES: tuple[str, ...] = (
    '(("use of ai" OR "ai disclosure" OR "ai statement" OR "ai assistance") AND ("claude" OR "gpt" OR "chatgpt" OR "gemini"))',
    '(("use of generative ai" OR "declaration of generative ai") AND ("writing" OR "manuscript" OR "paper" OR "proof"))',
    '("generative ai" AND "writing process")',
    '("ai-assisted" AND ("proof" OR "manuscript" OR "writing" OR "lean"))',
    '(("acknowledgements" OR "acknowledgments") AND "chatgpt")',
    '(("acknowledgements" OR "acknowledgments") AND "claude")',
    '(("acknowledgements" OR "acknowledgments") AND "gemini")',
    '(("acknowledgements" OR "acknowledgments") AND "gpt-5")',
    '(("acknowledgements" OR "acknowledgments") AND "gpt-4")',
    '(("acknowledgements" OR "acknowledgments") AND "gpt-4o")',
    '(("acknowledgements" OR "acknowledgments") AND "codex")',
    '(("acknowledgements" OR "acknowledgments") AND "deepseek")',
    '(("acknowledgements" OR "acknowledgments") AND "grok")',
    '(("acknowledgements" OR "acknowledgments") AND "qwen")',
    '(("acknowledgements" OR "acknowledgments") AND "kimi")',
    '(("acknowledgements" OR "acknowledgments") AND "copilot")',
    '(("acknowledgements" OR "acknowledgments") AND "cursor")',
    '(("acknowledgements" OR "acknowledgments") AND "openai")',
    '(("acknowledgements" OR "acknowledgments") AND "anthropic")',
    '(("acknowledgements" OR "acknowledgments") AND "generative ai")',
    '(("acknowledgements" OR "acknowledgments") AND "ai tools")',
    '(("acknowledgements" OR "acknowledgments") AND "large language model")',
    '("claude opus" OR "claude fable" OR "claude mythos" OR "claude sonnet" OR "claude code")',
    '("claude 3.5" OR "claude 3.7" OR "claude 4" OR "claude 4.5" OR "claude 4.6")',
    '("gpt-6" OR "gpt-5.5" OR "gpt-5.6")',
    '("gpt-5.1" OR "gpt-5.2" OR "gpt-5.3" OR "gpt-5.4")',
    '("o3-pro" OR "o3-mini" OR "o4-mini" OR "o1-pro")',
    '("o3" AND "openai" AND ("acknowledgements" OR "acknowledgments" OR "proof"))',
    '("gemini 4" OR "gemini 3" OR "gemini 2.5" OR "gemini deep think")',
    '("alphaproof" OR "alphaevolve" OR "axiomprover" OR "texra")',
    '("aristotle" AND ("lean" OR "harmonic"))',
    '("deepseek-r1" OR "deepseek-v3" OR "grok 3" OR "grok 4" OR "qwen 3" OR "kimi k2")',
)

ARXIV_COMMENT_POSITIVE_QUERIES: tuple[str, ...] = (
    'co:ChatGPT',
    'co:Claude',
    'co:Gemini',
    'co:GPT-4',
    'co:GPT-5',
    'co:GPT-6',
    'co:AI-assisted',
    'co:"generative AI"',
    'co:"AI assistance"',
    'co:"AI disclosure"',
    'co:"large language model"',
    'co:DeepSeek',
    'co:Codex',
    'co:Aristotle',
    'co:Copilot',
    'co:Antigravity',
)

ARXIV_COMMENT_NO_AI_QUERIES: tuple[str, ...] = (
    'co:"no generative AI"',
    'co:"no AI tools"',
    'co:"no AI"',
    'co:"without AI"',
    'co:"without the use of AI"',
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

OPENALEX_NO_AI_QUERIES: tuple[str, ...] = (
    '"no generative ai" "used"',
    '"no ai tools" "used"',
    '"without the use of ai" "paper"',
    '"did not use generative ai"',
    '"no large language models were used"',
    '"generative ai was not used"',
)

LOCAL_ARXIV_ABSTRACT_RE = (
    r"\y(?:ChatGPT|GPT-?[456](?:\.\d+)?|Codex|Claude(?:\s+(?:Opus|Sonnet|Fable|Mythos|Code|[\d.]+))?|"
    r"Gemini(?:\s+(?:[\d.]+|Pro|Neon|Carbon|Hydrogen|Argon|Deep\s*Think))?|DeepSeek|Grok|Kimi|Qwen|GLM-?[45]|MiniMax|"
    r"Muse\s+(?:Spark|Ember)|Aristotle|AxiomProver|AlphaProof|AlphaEvolve|Antigravity|AI-assisted|LLM-assisted|AI\s+assistance)\y"
)


def _strip_ver(aid: str) -> str:
    return re.sub(r"v\d+$", "", aid.strip())


def _date_windows(since: str, until: str = "", chunk_days: int = 62) -> list[tuple[str, str]]:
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


def discover_inspire_arxiv_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    until: str = "",
    max_pages: int = 8,
    refresh: bool = False,
    mode: str = "all",
) -> dict[str, set[str]]:
    queries: list[str] = []
    if mode in ("all", "positive"):
        queries.extend(INSPIRE_ACK_QUERIES)
    if mode in ("all", "no-ai"):
        queries.extend(INSPIRE_NO_AI_QUERIES)
    windows = _date_windows(since, until, chunk_days=62)
    found: dict[str, set[str]] = {}
    for w_start, w_end in windows:
        date_clause = f"de >= {w_start} and de < {w_end}"
        for qterm in queries:
            for page in range(1, max_pages + 1):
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
                    cache_root=_ai_cache(),
                    user_agent=S.USER_AGENT,
                )
                hits = ((data or {}).get("hits") or {}).get("hits") or []
                for h in hits:
                    eprints = ((h.get("metadata") or {}).get("arxiv_eprints")) or []
                    if not eprints or not eprints[0].get("value"):
                        continue
                    aid = _strip_ver(str(eprints[0]["value"]))
                    if aid in indexed_arxiv_ids:
                        found.setdefault(aid, set()).add("inspire_ft")
                if len(hits) < 100:
                    break
                time.sleep(0.12)
    return found


def discover_openalex_arxiv_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    until: str = "",
    max_pages: int = 5,
    refresh: bool = False,
    mode: str = "all",
) -> dict[str, set[str]]:
    if not os.environ.get("OPENALEX_API_KEY", "").strip():
        print("  OpenAlex skipped (OPENALEX_API_KEY not set)", flush=True)
        return {}
    queries: list[str] = []
    if mode in ("all", "positive"):
        queries.extend(OPENALEX_ACK_QUERIES)
    if mode in ("all", "no-ai"):
        queries.extend(OPENALEX_NO_AI_QUERIES)
    windows = _date_windows(since, until, chunk_days=62)
    found: dict[str, set[str]] = {}
    for w_start, w_end in windows:
        w_end_inc = (dt.date.fromisoformat(w_end) - dt.timedelta(days=1)).isoformat()
        for qterm in queries:
            cursor = "*"
            for _ in range(max_pages):
                url = CC.openalex_works_url({
                    "filter": f"fulltext.search:{qterm},locations.source.id:{CC.OPENALEX_ARXIV_SOURCE},from_publication_date:{w_start},to_publication_date:{w_end_inc}",
                    "select": "id,doi,locations",
                    "per-page": 200,
                    "cursor": cursor,
                })
                data = CC.cached_json(url, "openalex-ack", timeout=20, refresh=refresh, cache_root=_ai_cache(), user_agent=S.USER_AGENT)
                if not isinstance(data, dict):
                    break
                results = data.get("results") or []
                for w in results:
                    aid = CC.openalex_arxiv_id(w)
                    if aid and aid in indexed_arxiv_ids:
                        found.setdefault(aid, set()).add("openalex_ft")
                next_cursor = (data.get("meta") or {}).get("next_cursor")
                if not next_cursor or len(results) < 200:
                    break
                cursor = next_cursor
                time.sleep(0.12)
    return found


def discover_arxiv_comment_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    until: str = "",
    max_results: int = 200,
    refresh: bool = False,
    mode: str = "all",
    comments_out: dict[str, str] | None = None,
) -> dict[str, set[str]]:
    """Queries arXiv metadata Comments (co:) across all subjects (including pure math.* and cs.*), date-windowed."""
    queries: list[str] = []
    if mode in ("all", "positive"):
        queries.extend(ARXIV_COMMENT_POSITIVE_QUERIES)
    if mode in ("all", "no-ai"):
        queries.extend(ARXIV_COMMENT_NO_AI_QUERIES)
    windows = _date_windows(since, until, chunk_days=124) if since else [("", "")]
    found: dict[str, set[str]] = {}
    for w_start, w_end in windows:
        date_filter = ""
        if w_start and w_end:
            s_tok = w_start.replace("-", "") + "0000"
            e_tok = (dt.date.fromisoformat(w_end) - dt.timedelta(days=1)).isoformat().replace("-", "") + "2359"
            date_filter = f" AND submittedDate:[{s_tok} TO {e_tok}]"
        for qterm in queries:
            url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
                "search_query": f"{qterm}{date_filter}",
                "start": 0,
                "max_results": max_results,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            })
            xml = CC.cached_text(url, "arxiv-comments", timeout=35, refresh=refresh, cache_root=_ai_cache(), user_agent=S.USER_AGENT)
            if not xml:
                continue
            for entry_m in re.finditer(r"<entry>(.*?)</entry>", xml, re.S):
                entry_xml = entry_m.group(1)
                id_m = re.search(r"<id>https?://arxiv\.org/abs/([^<]+)</id>", entry_xml)
                if not id_m:
                    continue
                aid = _strip_ver(id_m.group(1))
                if aid not in indexed_arxiv_ids:
                    continue
                found.setdefault(aid, set()).add("arxiv_comment")
                if comments_out is not None and aid not in comments_out:
                    cmt_m = re.search(r"<arxiv:comment[^>]*>(.*?)</arxiv:comment>", entry_xml, re.S)
                    if cmt_m:
                        cmt_txt = S.clean(cmt_m.group(1))
                        if cmt_txt:
                            comments_out[aid] = cmt_txt
            time.sleep(0.35)
    return found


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


def _fetch_arxiv_html(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[str | None, str]:
    url = f"https://arxiv.org/html/{arxiv_id}"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    for path in (_ai_cache() / "html" / hkey, _arxiv_cit_cache() / "html" / hkey):
        if (offline or not refresh) and path.exists():
            raw = path.read_bytes()
            if raw != b"__404__" and (b"ltx_" in raw[:8000] or b"<article" in raw[:8000] or b"<section" in raw[:8000]):
                return raw.decode("utf-8", "replace"), url
    if offline:
        return None, url
    raw = CC.cached_bytes(url, "html", timeout=25, retries=2, refresh=refresh, cache_root=_ai_cache(), user_agent=S.USER_AGENT)
    if raw and (b"ltx_" in raw[:8000] or b"<article" in raw[:8000] or b"<section" in raw[:8000]):
        return raw.decode("utf-8", "replace"), url
    return None, url


def _fetch_arxiv_tex(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[str | None, str]:
    url = f"https://arxiv.org/e-print/{arxiv_id}"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    raw: bytes | None = None
    for path in (_ai_cache() / "src" / hkey, _arxiv_cit_cache() / "src" / hkey):
        if (offline or not refresh) and path.exists():
            cand = path.read_bytes()
            if cand != b"__404__":
                raw = cand
                break
    if raw is None and not offline:
        raw = CC.cached_bytes(url, "src", timeout=25, retries=2, refresh=refresh, cache_root=_ai_cache(), user_agent=S.USER_AGENT)
    if not raw or raw.lstrip()[:5] == b"%PDF-":
        return None, url

    tex_parts: list[str] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for m in tf.getmembers():
                if not m.isfile() or m.size > 3_000_000:
                    continue
                if m.name.lower().endswith(".tex"):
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

    return ("\n\n".join(tex_parts) if tex_parts else None), url


PARSER_VERSION = 4


def _build_arxiv_result(hit: dict[str, Any], *, source_kind: str, url: str, today: str) -> dict[str, Any]:
    state = hit["ai_disclosure"]
    if state == "none_found":
        return {
            "ai_disclosure": "none_found",
            "ai_providers": [],
            "ai_model_ids": [],
            "ai_models": [],
        }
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


def _extract_arxiv_comment_disclosure(comment: str, *, is_ml: bool) -> dict[str, Any] | None:
    """Checks an arXiv metadata Comment field for an explicit AI disclosure or explicit no-AI statement."""
    c = S.clean(comment)
    if not c or len(c) < 6:
        return None
    # Treat explicit AI-assisted / AI-disclosure arXiv comments as AI disclosure text
    sections = [("AI Disclosure", c)] if re.search(r"\b(?:ai[- ]assisted|ai\s+assistance|developed\s+with\s+ai|written\s+(?:up\s+)?with|no\s+(?:generative[- ])?ai|without\s+(?:the\s+use\s+of\s+)?(?:generative[- ])?ai)\b", c, re.I) else [("arXiv comment", c)]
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


def inspect_arxiv_paper(
    arxiv_id: str,
    *,
    subject: str = "",
    comment: str = "",
    refresh: bool = False,
    offline: bool = False,
) -> dict[str, Any] | None:
    parsed_dir = _ai_cache() / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)
    cache_file = parsed_dir / f"{arxiv_id.replace('/', '_')}.json"
    is_ml = subject in ML_DOMAINS
    today = _today()

    if not refresh and cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("v") == PARSER_VERSION:
                res = cached.get("result")
                if comment and (res is None or _effective_disclosure(res) == "none_found"):
                    cmt_hit = _extract_arxiv_comment_disclosure(comment, is_ml=is_ml)
                    if cmt_hit:
                        return _build_arxiv_result(cmt_hit, source_kind="arxiv_comment", url=f"https://arxiv.org/abs/{arxiv_id}", today=today)
                return res
        except Exception:
            pass

    result: dict[str, Any] | None = None

    page_html, html_url = _fetch_arxiv_html(arxiv_id, refresh=refresh, offline=offline)
    if page_html:
        sections = html_to_sections(page_html)
        hit = extract_disclosure_from_sections(sections, is_ml_paper=is_ml, allow_body_fallback=True)
        if hit:
            result = _build_arxiv_result(hit, source_kind="arxiv_html", url=html_url, today=today)

    if result is None and not page_html:
        tex, _ = _fetch_arxiv_tex(arxiv_id, refresh=refresh, offline=offline)
        if tex:
            sections = tex_to_sections(tex)
            hit = extract_disclosure_from_sections(sections, is_ml_paper=is_ml, allow_body_fallback=True)
            if hit:
                result = _build_arxiv_result(hit, source_kind="arxiv_tex", url=f"https://arxiv.org/abs/{arxiv_id}", today=today)

    if not offline or page_html or result is not None:
        try:
            cache_file.write_text(json.dumps({"v": PARSER_VERSION, "result": result}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    if comment and (result is None or _effective_disclosure(result) == "none_found"):
        cmt_hit = _extract_arxiv_comment_disclosure(comment, is_ml=is_ml)
        if cmt_hit:
            return _build_arxiv_result(cmt_hit, source_kind="arxiv_comment", url=f"https://arxiv.org/abs/{arxiv_id}", today=today)
    return result


# ---- Persistence back to open_index.entries, open_index.records, and open_index.record_ai_models ----


def _merge_ai_payload(
    existing: dict[str, Any],
    payload: dict[str, Any],
    *,
    prefer_new_ack: bool = False,
    replace_models: bool = False,
) -> tuple[dict[str, Any], bool]:
    old_discl = _effective_disclosure(existing)
    cand_discl = _effective_disclosure(payload)
    old_rank = DISCLOSURE_RANK.get(old_discl, 0)
    cand_rank = DISCLOSURE_RANK.get(cand_discl, 0)

    # Monotonic precedence: declared > explicit_none > none_found > ''
    if cand_rank < old_rank:
        out = dict(existing)
        if old_discl and out.get("ai_disclosure") != old_discl:
            out["ai_disclosure"] = old_discl
            return out, True
        return out, False

    if cand_discl == "none_found":
        out = dict(existing)
        out["ai_disclosure"] = "none_found"
        return out, out.get("ai_disclosure") != existing.get("ai_disclosure")

    if cand_discl == "explicit_none":
        out = dict(existing)
        out["ai_disclosure"] = "explicit_none"
        old_ack = existing.get("ai_acknowledgement") if isinstance(existing.get("ai_acknowledgement"), dict) else None
        cand_ack = payload.get("ai_acknowledgement") if isinstance(payload.get("ai_acknowledgement"), dict) else None
        new_ack = old_ack
        if cand_ack and (not old_ack or prefer_new_ack or not old_ack.get("quote")):
            new_ack = cand_ack
        if new_ack:
            out["ai_acknowledgement"] = new_ack
        changed = (
            out.get("ai_disclosure") != existing.get("ai_disclosure")
            or out.get("ai_acknowledgement") != existing.get("ai_acknowledgement")
        )
        return out, changed

    # cand_discl == "declared"
    cand_ids = [str(x) for x in (payload.get("ai_model_ids") or []) if x in MODEL_BY_ID]
    if not cand_ids and payload.get("ai_models"):
        _, cand_ids, _ = normalize_declared_models(payload.get("ai_models") or [])

    if replace_models and (cand_ids or payload.get("ai_providers")):
        provs, mids, labels = ids_to_providers_and_labels(cand_ids)
        provs = sort_providers([*provs, *(payload.get("ai_providers") or [])])
    else:
        _, old_mids, _ = normalize_declared_models(existing.get("ai_models") or [])
        prev_ids = [str(x) for x in (existing.get("ai_model_ids") or []) if x in MODEL_BY_ID]
        provs, mids, labels = ids_to_providers_and_labels([*cand_ids, *prev_ids, *old_mids])
        provs = sort_providers([*provs, *(payload.get("ai_providers") or []), *(existing.get("ai_providers") or [])])

    old_ack = existing.get("ai_acknowledgement") if isinstance(existing.get("ai_acknowledgement"), dict) else None
    cand_ack = payload.get("ai_acknowledgement") if isinstance(payload.get("ai_acknowledgement"), dict) else None
    new_ack = old_ack
    if cand_ack:
        if not old_ack or prefer_new_ack or old_discl == "explicit_none":
            new_ack = cand_ack
        elif not old_ack.get("quote") and cand_ack.get("quote"):
            new_ack = cand_ack
        elif old_ack.get("source") in ("hexagon_tools", "metadata") and cand_ack.get("source") in ("arxiv_html", "arxiv_tex", "hexagon_provenance", "readme"):
            new_ack = cand_ack

    out = dict(existing)
    if cand_discl:
        out["ai_disclosure"] = cand_discl
    if provs:
        out["ai_providers"] = provs
    if mids:
        out["ai_model_ids"] = mids[:16]
    if labels:
        out["ai_models"] = labels[:16]
    if new_ack:
        out["ai_acknowledgement"] = new_ack

    changed = (
        out.get("ai_disclosure") != existing.get("ai_disclosure")
        or out.get("ai_providers") != existing.get("ai_providers")
        or out.get("ai_model_ids") != existing.get("ai_model_ids")
        or out.get("ai_models") != existing.get("ai_models")
        or out.get("ai_acknowledgement") != existing.get("ai_acknowledgement")
    )
    return out, changed


def _normalized_model_rows(rid: str, provs: list[str], mids: list[str]) -> list[tuple[str, str, str, str, str, str, str]]:
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    for mid in mids:
        m = MODEL_BY_ID.get(mid)
        if not m:
            continue
        rows.append((rid, mid, m["provider"], m.get("family") or "", m.get("version") or "", m["label"], m["kind"]))
    if not rows:
        prov_name = {p["id"]: p["name"] for p in PROVIDERS}
        for p in provs:
            rows.append((rid, p, p, p, "", prov_name.get(p, p), "model"))
    return rows


def persist_updates(
    updates: dict[str, dict[str, Any]],
    *,
    prefer_new_ack: bool = False,
    replace_models: bool = False,
    batch_size: int = 400,
) -> tuple[int, int, int]:
    """Bulk-writes extracted AI metadata and 3-state disclosures to entries, records, and record_ai_models via unnest()."""
    if not updates:
        return 0, 0, 0
    ids = sorted(updates.keys())
    c = store.conn()
    has_model_ids_col = store.has_column(c, "records", "ai_model_ids")
    has_disclosure_col = store.has_column(c, "records", "ai_disclosure")
    has_rel_table = bool(c.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'open_index' AND table_name = 'record_ai_models'"
    ).fetchone())

    entries_written = 0
    records_written = 0
    model_rows_written = 0

    for start in range(0, len(ids), batch_size):
        batch_ids = ids[start : start + batch_size]

        # Prepare entry changes without holding write locks.
        entry_rows = c.execute(
            "SELECT id, version, entry FROM open_index.entries WHERE id = ANY(%s)",
            [batch_ids],
        ).fetchall()
        e_ids: list[str] = []
        e_vers: list[int] = []
        e_jsons: list[str] = []
        for rid, ver, entry in entry_rows:
            if not isinstance(entry, dict):
                continue
            merged, changed = _merge_ai_payload(entry, updates[rid], prefer_new_ack=prefer_new_ack, replace_models=replace_models)
            if not changed:
                continue
            try:
                data = store.checked(rid, merged)
            except ValueError as err:
                print(f"  [skip entry {rid}] {err}", file=sys.stderr)
                continue
            e_ids.append(rid)
            e_vers.append(int(ver))
            e_jsons.append(json.dumps(data.obj, ensure_ascii=False))

        # Prepare the matching public records and normalized model rows.
        sel_mids = "ai_model_ids" if has_model_ids_col else "'{}'::text[]"
        sel_discl = "ai_disclosure" if has_disclosure_col else "''::text"
        rec_rows = c.execute(
            f"SELECT id, record, ai_providers, {sel_mids}, {sel_discl} FROM open_index.records WHERE id = ANY(%s)",
            [batch_ids],
        ).fetchall()
        r_ids: list[str] = []
        r_provs_json: list[str] = []
        r_mids_json: list[str] = []
        r_discls: list[str] = []
        r_recs: list[str] = []
        r_hashes: list[str] = []
        rel_ids_to_sync: list[str] = []
        rel_rids: list[str] = []
        rel_mids: list[str] = []
        rel_provs: list[str] = []
        rel_fams: list[str] = []
        rel_vers: list[str] = []
        rel_labels: list[str] = []
        rel_kinds: list[str] = []

        for rid, rec, cur_provs, cur_mids, cur_discl in rec_rows:
            if not isinstance(rec, dict):
                continue
            merged, changed = _merge_ai_payload(rec, updates[rid], prefer_new_ack=prefer_new_ack, replace_models=replace_models)
            col_provs = sort_providers(merged.get("ai_providers") or [])
            canon_mids = [m for m in (merged.get("ai_model_ids") or []) if m in MODEL_BY_ID]
            idx_mids = expand_index_model_ids(canon_mids)
            col_discl = _effective_disclosure(merged)

            if has_rel_table and (col_provs or list(cur_provs or [])):
                rel_ids_to_sync.append(rid)
                for row in _normalized_model_rows(rid, col_provs, canon_mids):
                    rel_rids.append(row[0])
                    rel_mids.append(row[1])
                    rel_provs.append(row[2])
                    rel_fams.append(row[3])
                    rel_vers.append(row[4])
                    rel_labels.append(row[5])
                    rel_kinds.append(row[6])

            if (
                not changed
                and list(cur_provs or []) == col_provs
                and list(cur_mids or []) == idx_mids
                and (not has_disclosure_col or str(cur_discl or "") == col_discl)
            ):
                continue
            rec_json = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
            content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
            r_ids.append(rid)
            r_provs_json.append(json.dumps(col_provs))
            r_mids_json.append(json.dumps(idx_mids))
            r_discls.append(col_discl)
            r_recs.append(rec_json)
            r_hashes.append(content_hash)

        # Keep the source entry, public disclosure and model rows together across retries.
        with c.transaction(), c.cursor() as cur:
            if e_ids:
                cur.execute(
                    """
                    UPDATE open_index.entries AS e
                    SET entry = u.entry::jsonb, version = e.version + 1, updated_at = now()
                    FROM unnest(%s::text[], %s::int[], %s::text[]) AS u(id, ver, entry)
                    WHERE e.id = u.id AND e.version = u.ver
                    """,
                    [e_ids, e_vers, e_jsons],
                )
                entries_written += cur.rowcount

            if r_ids:
                if has_model_ids_col and has_disclosure_col:
                    cur.execute(
                        """
                        UPDATE open_index.records AS r
                        SET ai_providers = ARRAY(SELECT jsonb_array_elements_text(u.provs::jsonb)),
                            ai_model_ids = ARRAY(SELECT jsonb_array_elements_text(u.mids::jsonb)),
                            ai_disclosure = u.discl,
                            record = u.rec::jsonb,
                            content_hash = u.chash
                        FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[])
                             AS u(id, provs, mids, discl, rec, chash)
                        WHERE r.id = u.id
                        """,
                        [r_ids, r_provs_json, r_mids_json, r_discls, r_recs, r_hashes],
                    )
                elif has_model_ids_col:
                    cur.execute(
                        """
                        UPDATE open_index.records AS r
                        SET ai_providers = ARRAY(SELECT jsonb_array_elements_text(u.provs::jsonb)),
                            ai_model_ids = ARRAY(SELECT jsonb_array_elements_text(u.mids::jsonb)),
                            record = u.rec::jsonb,
                            content_hash = u.chash
                        FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[])
                             AS u(id, provs, mids, rec, chash)
                        WHERE r.id = u.id
                        """,
                        [r_ids, r_provs_json, r_mids_json, r_recs, r_hashes],
                    )
                else:
                    cur.execute(
                        """
                        UPDATE open_index.records AS r
                        SET ai_providers = ARRAY(SELECT jsonb_array_elements_text(u.provs::jsonb)),
                            record = u.rec::jsonb,
                            content_hash = u.chash
                        FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[])
                             AS u(id, provs, rec, chash)
                        WHERE r.id = u.id
                        """,
                        [r_ids, r_provs_json, r_recs, r_hashes],
                    )
                records_written += cur.rowcount

            if has_rel_table and rel_ids_to_sync:
                cur.execute(
                    "DELETE FROM open_index.record_ai_models WHERE record_id = ANY(%s)",
                    [rel_ids_to_sync],
                )
                if rel_rids:
                    cur.execute(
                        """
                        INSERT INTO open_index.record_ai_models (record_id, model_id, provider, family, version, label, kind)
                        SELECT * FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[])
                        ON CONFLICT (record_id, model_id) DO NOTHING
                        """,
                        [rel_rids, rel_mids, rel_provs, rel_fams, rel_vers, rel_labels, rel_kinds],
                    )
                    model_rows_written += len(rel_rids)

    return entries_written, records_written, model_rows_written


# ---- CLI subcommands ----


def cmd_crawl_non_arxiv(args: argparse.Namespace) -> int:
    c = store.conn()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()] if args.sources else [
        "hexagon", "aixiv-online", "openai-math", "anthropic-science", "cogentic",
        "yang-mills-group", "palomar", "app", "lean", "github", "zenodo",
    ]
    print("Loading local caches (hexagon, palomar)...", flush=True)
    hex_cache = _extract_hexagon_cached_map() if "hexagon" in sources else {}
    pal_cache = _extract_palomar_cached_map() if "palomar" in sources else {}
    print(f"  cached hexagon={len(hex_cache)}, palomar={len(pal_cache)}", flush=True)

    has_discl = store.has_column(c, "records", "ai_disclosure")
    skip_clause = " AND ai_disclosure = ''" if (getattr(args, "skip_checked", False) and has_discl) else ""
    days = int(getattr(args, "days", 0) or 0)
    params: list[Any] = [sources]
    days_clause = ""
    if days > 0:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
        days_clause = " AND (added_at >= %s OR updated_at >= %s)"
        params.extend([cutoff, cutoff])
    rows = c.execute(
        f"""
        SELECT id, source, record
        FROM open_index.records
        WHERE source = ANY(%s) AND NOT gone AND NOT (record ? 'problem'){skip_clause}{days_clause}
        ORDER BY added_at DESC NULLS LAST, updated_at DESC NULLS LAST, source, id
        """ + (f" LIMIT {int(args.limit)}" if args.limit else ""),
        params,
    ).fetchall()
    print(f"Scanning {len(rows)} non-arXiv records across {sources}...", flush=True)

    updates: dict[str, dict[str, Any]] = {}
    by_source: dict[str, int] = {}
    by_state: dict[str, int] = {}
    by_provider: dict[str, int] = {}
    by_model: dict[str, int] = {}

    for rid, src, rec in rows:
        if not isinstance(rec, dict):
            continue
        payload = extract_for_non_arxiv_record(
            {**rec, "id": rid, "source": src},
            hex_cache=hex_cache,
            pal_cache=pal_cache,
            allow_network=not args.offline,
            fetch_readmes=bool(getattr(args, "fetch_readmes", False)),
        )
        if not payload:
            continue
        updates[rid] = payload
        state = _effective_disclosure(payload)
        by_state[state] = by_state.get(state, 0) + 1
        if state == "declared":
            by_source[src] = by_source.get(src, 0) + 1
        for p in payload.get("ai_providers") or []:
            by_provider[p] = by_provider.get(p, 0) + 1
        for mid in payload.get("ai_model_ids") or []:
            by_model[mid] = by_model.get(mid, 0) + 1

    print(f"\nClassified {len(updates)} / {len(rows)} non-arXiv records:")
    print("  by disclosure:", dict(sorted(by_state.items(), key=lambda kv: -kv[1])))
    print("  declared by source:", dict(sorted(by_source.items(), key=lambda kv: -kv[1])))
    print("  by provider:", dict(sorted(by_provider.items(), key=lambda kv: -kv[1])))
    print("  top 15 model_ids:", dict(sorted(by_model.items(), key=lambda kv: -kv[1])[:15]))

    if args.dry_run:
        print("(dry-run: no DB writes)")
        return 0

    ew, rw, mw = persist_updates(updates, prefer_new_ack=args.refresh, replace_models=True)
    print(f"Persisted: entries={ew}, records={rw}, record_ai_models={mw}")
    return 0


def _resync_one_arxiv(args: tuple[str, str, str, bool]) -> tuple[str, dict[str, Any] | None]:
    aid, subj, cache_root_str, force_refresh = args
    if cache_root_str:
        _set_cache_root(Path(cache_root_str))
    return aid, inspect_arxiv_paper(aid, subject=subj, refresh=force_refresh, offline=True)


def cmd_resync_cached(args: argparse.Namespace) -> int:
    """Re-normalizes existing AI-tagged records AND re-classifies all cached arXiv HTML/TeX files into 3-state disclosures."""
    c = store.conn()
    arxiv_rows = c.execute(
        "SELECT id, subject FROM open_index.records WHERE source = 'arxiv' AND NOT gone"
    ).fetchall()
    subj_by_aid = {rid.split("/", 1)[1]: (subj or "") for rid, subj in arxiv_rows if "/" in rid}

    cached_aids: set[str] = set()
    for pdir in (_ai_cache() / "parsed", _arxiv_cit_cache() / "parsed"):
        if not pdir.exists():
            continue
        for p in pdir.iterdir():
            if p.name.endswith(".json"):
                aid = p.stem.replace("_", "/")
                if aid in subj_by_aid:
                    cached_aids.add(aid)

    updates: dict[str, dict[str, Any]] = {}
    by_state: dict[str, int] = {}
    cache_root_str = str(_cache_root())
    tasks = [(aid, subj_by_aid[aid], cache_root_str, bool(args.refresh)) for aid in sorted(cached_aids)]
    workers = max(1, int(getattr(args, "workers", 0) or min(8, os.cpu_count() or 4)))
    if workers > 1 and len(tasks) >= 50:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for aid, res in pool.map(_resync_one_arxiv, tasks, chunksize=32):
                if res:
                    updates[f"arxiv/{aid}"] = res
                    st = _effective_disclosure(res)
                    by_state[st] = by_state.get(st, 0) + 1
    else:
        for task in tasks:
            aid, res = _resync_one_arxiv(task)
            if res:
                updates[f"arxiv/{aid}"] = res
                st = _effective_disclosure(res)
                by_state[st] = by_state.get(st, 0) + 1
    print(f"Re-parsed {len(updates)} / {len(cached_aids)} cached arXiv papers -> {by_state}", flush=True)

    # 2. Also normalize any record already having ai_providers or ai_models in Postgres that wasn't in `updates`
    existing_rows = c.execute(
        """
        SELECT id, record
        FROM open_index.records
        WHERE NOT gone AND (cardinality(ai_providers) > 0 OR jsonb_array_length(coalesce(record->'ai_models', '[]'::jsonb)) > 0)
        """
    ).fetchall()
    re_norm = 0
    for rid, rec in existing_rows:
        if rid in updates or not isinstance(rec, dict):
            continue
        provs, mids, labels = normalize_declared_models(rec.get("ai_models") or [])
        ack = rec.get("ai_acknowledgement") if isinstance(rec.get("ai_acknowledgement"), dict) else None
        if ack and ack.get("quote"):
            _, q_mids, _ = _match_free_text_models(str(ack["quote"]))
            provs, mids, labels = ids_to_providers_and_labels([*mids, *q_mids])
        provs = sort_providers([*provs, *(rec.get("ai_providers") or [])])
        if provs:
            updates[rid] = {
                "ai_disclosure": "declared",
                "ai_providers": provs,
                "ai_model_ids": mids[:16],
                "ai_models": labels[:16],
                **({"ai_acknowledgement": ack} if ack else {}),
            }
            re_norm += 1
    print(f"Re-normalized {re_norm} existing DB records (total updates={len(updates)})", flush=True)

    if args.dry_run:
        print("(dry-run: no DB writes)")
        return 0

    ew, rw, mw = persist_updates(updates, prefer_new_ack=False, replace_models=True)
    print(f"Resynced: entries={ew}, records={rw}, record_ai_models={mw}")
    return 0


def _filter_candidates_by_date(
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


def cmd_crawl_arxiv(args: argparse.Namespace) -> int:
    c = store.conn()
    since = args.since
    if args.days:
        since = (dt.date.today() - dt.timedelta(days=args.days)).isoformat()

    has_discl = store.has_column(c, "records", "ai_disclosure")
    sel_discl = "ai_disclosure" if has_discl else "''"
    rows = c.execute(
        f"SELECT id, subject, published, ai_model_ids, {sel_discl} FROM open_index.records WHERE source = 'arxiv' AND NOT gone"
    ).fetchall()
    subj_by_aid: dict[str, str] = {}
    pub_by_aid: dict[str, str] = {}
    already_checked: set[str] = set()
    already_resolved: set[str] = set()
    for rid, subj, pub, cur_mids, cur_discl in rows:
        if "/" not in rid:
            continue
        aid = rid.split("/", 1)[1]
        subj_by_aid[aid] = subj or ""
        pub_by_aid[aid] = pub.isoformat()[:10] if hasattr(pub, "isoformat") else str(pub or "")[:10]
        if cur_mids or cur_discl:
            already_checked.add(aid)
        if cur_mids or cur_discl in ("declared", "explicit_none"):
            already_resolved.add(aid)
    indexed_ids = set(subj_by_aid)
    print(f"Indexed arXiv corpus: {len(indexed_ids)} papers ({len(already_checked)} already checked)", flush=True)

    candidates: dict[str, set[str]] = {}
    arxiv_comments: dict[str, str] = {}
    if args.arxiv:
        for raw in args.arxiv.split(","):
            aid = _strip_ver(raw)
            if aid:
                candidates[aid] = {"cli"}
    else:
        mode = args.mode
        until = args.until
        span_note = f"{since}..{until}" if until else f"since {since}"
        print(f"Stage 1a: INSPIRE-HEP fulltext candidate discovery ({span_note}, mode={mode})...", flush=True)
        ins = discover_inspire_arxiv_candidates(indexed_ids, since=since, until=until, max_pages=args.max_pages, refresh=args.refresh, mode=mode)
        for aid, via in ins.items():
            candidates.setdefault(aid, set()).update(via)
        print(f"  INSPIRE candidates in index: {len(ins)}", flush=True)

        oa = discover_openalex_arxiv_candidates(indexed_ids, since=since, until=until, max_pages=args.max_pages, refresh=args.refresh, mode=mode)
        for aid, via in oa.items():
            candidates.setdefault(aid, set()).update(via)
        if oa:
            print(f"  OpenAlex candidates in index: {len(oa)}", flush=True)

        co = discover_arxiv_comment_candidates(indexed_ids, since=since, until=until, refresh=args.refresh, mode=mode, comments_out=arxiv_comments)
        for aid, via in co.items():
            candidates.setdefault(aid, set()).update(via)
        if co:
            print(f"  arXiv comments candidates in index: {len(co)} (with comment text: {len(arxiv_comments)})", flush=True)

        if mode in ("all", "positive"):
            loc = discover_local_arxiv_candidates(since=since, until=until)
            for aid, via in loc.items():
                candidates.setdefault(aid, set()).update(via)
            print(f"  Local abstract/title candidates: {len(loc)}", flush=True)

            if (_arxiv_cit_cache() / "parsed").exists():
                cached_aids = 0
                for p in (_arxiv_cit_cache() / "parsed").iterdir():
                    aid = p.stem.replace("_", "/")
                    if aid in indexed_ids:
                        candidates.setdefault(aid, set()).add("cached_html")
                        cached_aids += 1
                if cached_aids:
                    print(f"  Cached arXiv citation HTML candidates: {cached_aids}", flush=True)

    cand_keys = (
        list(candidates.keys())
        if args.arxiv
        else _filter_candidates_by_date(candidates.keys(), pub_by_aid, since=since, until=args.until)
    )
    cand_list = sorted(cand_keys, reverse=True)
    if args.skip_existing and not args.refresh:
        cand_list = [aid for aid in cand_list if aid not in already_checked or (aid in arxiv_comments and aid not in already_resolved)]
    if args.limit:
        cand_list = cand_list[: args.limit]
    print(f"Stage 2: Verifying {len(cand_list)} arXiv candidates (workers={args.workers})...", flush=True)

    updates: dict[str, dict[str, Any]] = {}
    pending_flush: dict[str, dict[str, Any]] = {}
    by_state: dict[str, int] = {}
    by_provider: dict[str, int] = {}
    by_model: dict[str, int] = {}
    done = 0
    total_ew = total_rw = total_mw = 0

    def _work(aid: str) -> tuple[str, dict[str, Any] | None]:
        return aid, inspect_arxiv_paper(aid, subject=subj_by_aid.get(aid, ""), comment=arxiv_comments.get(aid, ""), refresh=args.refresh)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(_work, aid) for aid in cand_list]
        for fut in as_completed(futs):
            done += 1
            aid, res = fut.result()
            if res:
                rid = f"arxiv/{aid}"
                updates[rid] = res
                if aid in indexed_ids:
                    pending_flush[rid] = res
                st = _effective_disclosure(res)
                by_state[st] = by_state.get(st, 0) + 1
                for p in res.get("ai_providers") or []:
                    by_provider[p] = by_provider.get(p, 0) + 1
                for mid in res.get("ai_model_ids") or []:
                    by_model[mid] = by_model.get(mid, 0) + 1
            if not args.dry_run and len(pending_flush) >= 200:
                ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=True)
                total_ew += ew
                total_rw += rw
                total_mw += mw
                pending_flush.clear()
                print(f"  [checkpoint] verified {done}/{len(cand_list)}, states={by_state}, persisted_records={total_rw}, model_rows={total_mw}", flush=True)
            elif done % 100 == 0 or done == len(cand_list):
                print(f"  verified {done}/{len(cand_list)} -> states={by_state}", flush=True)

    print(f"\nVerified arXiv disclosures: {len(updates)} / {len(cand_list)} -> {by_state}")
    print("  by provider:", dict(sorted(by_provider.items(), key=lambda kv: -kv[1])))
    print("  top 15 model_ids:", dict(sorted(by_model.items(), key=lambda kv: -kv[1])[:15]))

    if args.dry_run:
        print("(dry-run: no DB writes)")
        return 0

    if pending_flush:
        ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=True)
        total_ew += ew
        total_rw += rw
        total_mw += mw
    print(f"Persisted: entries={total_ew}, records={total_rw}, record_ai_models={total_mw}")
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    c = store.conn()
    if store.has_column(c, "records", "ai_disclosure"):
        print("AI disclosure status (all live records):")
        for state, n in c.execute(
            """
            SELECT CASE WHEN ai_disclosure <> '' THEN ai_disclosure
                        WHEN cardinality(ai_providers) > 0 THEN 'declared'
                        ELSE 'unchecked' END AS st,
                   count(*)::int
            FROM open_index.records
            WHERE NOT gone
            GROUP BY 1
            ORDER BY 2 DESC
            """
        ).fetchall():
            print(f"  {state:16s} {n:7d}")
    tot = c.execute("SELECT count(*)::int FROM open_index.records WHERE NOT gone AND cardinality(ai_providers) > 0").fetchone()[0]
    multi = c.execute("SELECT count(*)::int FROM open_index.records WHERE NOT gone AND cardinality(ai_providers) >= 2").fetchone()[0]
    print(f"Records with ai_providers: {tot} (multi-lab: {multi})")
    print("By provider:")
    for prov, n in c.execute(
        "SELECT p, count(*)::int FROM open_index.records r, unnest(r.ai_providers) p WHERE NOT r.gone GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall():
        print(f"  {prov:14s} {n:6d}")
    print("By source:")
    for src, n in c.execute(
        "SELECT source, count(*)::int FROM open_index.records WHERE NOT gone AND cardinality(ai_providers) > 0 GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall():
        print(f"  {src:20s} {n:6d}")
    print("Top 20 canonical model versions (record_ai_models):")
    for mid, label, kind, n in c.execute(
        "SELECT model_id, label, kind, count(*)::int FROM open_index.record_ai_models GROUP BY 1, 2, 3 ORDER BY 4 DESC LIMIT 20"
    ).fetchall():
        print(f"  {mid:24s} {label:24s} [{kind:7s}] {n:6d}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crawl AI model acknowledgements and 3-state disclosures across Delphi.science records.")
    parser.add_argument("--cache-dir", default="", help="Override local citations cache directory (default: .cache/citations).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("crawl-non-arxiv", help="Crawl AI declarations & acknowledgements for all non-arXiv registries.")
    p1.add_argument("--sources", default="")
    p1.add_argument("--days", type=int, default=0, help="Only scan records added or updated within the last N days.")
    p1.add_argument("--limit", type=int, default=0)
    p1.add_argument("--skip-checked", action="store_true", help="Skip records that already have an ai_disclosure state.")
    p1.add_argument("--fetch-readmes", action="store_true", help="Fetch uncached GitHub READMEs for palomar/github/aixiv-online records.")
    p1.add_argument("--offline", action="store_true")
    p1.add_argument("--refresh", action="store_true")
    p1.add_argument("--dry-run", action="store_true")

    p2 = sub.add_parser("crawl-arxiv", help="Discover and verify AI acknowledgements and no-AI declarations on arXiv preprints.")
    p2.add_argument("--since", default="2026-01-01")
    p2.add_argument("--until", default="", help="Optional exclusive upper date bound YYYY-MM-DD.")
    p2.add_argument("--days", type=int, default=0)
    p2.add_argument("--arxiv", default="")
    p2.add_argument("--mode", choices=("all", "positive", "no-ai"), default="all")
    p2.add_argument("--max-pages", type=int, default=8)
    p2.add_argument("--workers", type=int, default=8)
    p2.add_argument("--limit", type=int, default=0)
    p2.add_argument("--skip-existing", action="store_true")
    p2.add_argument("--refresh", action="store_true")
    p2.add_argument("--dry-run", action="store_true")

    p3 = sub.add_parser("resync-cached", help="Re-normalize existing records and re-classify cached arXiv files into 3-state disclosures.")
    p3.add_argument("--workers", type=int, default=8)
    p3.add_argument("--refresh", action="store_true")
    p3.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="Show AI disclosure, provider, registry, and model version counts in Postgres.")

    args = parser.parse_args(argv)
    if args.cache_dir:
        _set_cache_root(Path(args.cache_dir))
    if args.cmd == "crawl-non-arxiv":
        return cmd_crawl_non_arxiv(args)
    if args.cmd == "crawl-arxiv":
        return cmd_crawl_arxiv(args)
    if args.cmd == "resync-cached":
        return cmd_resync_cached(args)
    if args.cmd == "stats":
        return cmd_stats(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
