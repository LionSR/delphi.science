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
from concurrent.futures import ThreadPoolExecutor, as_completed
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

CACHE = CC.CACHE / "ai-ack"
ARXIV_CIT_CACHE = CC.CACHE / "arxiv-ai"
INSPIRE_LIT = "https://inspirehep.net/api/literature"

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
    r"(?<![A-Za-z-])\bClaude\b(?!(?:-[A-Za-z]|\s+(?!(?:Opus|Sonnet|Haiku|Fable|Mythos|Code|Science|AI|Pro|Max|Instant|API|App|Chat|Desktop|Models?|Enterprise|Team)\b)[A-Z][a-z]{2,}))"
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
FAST_MODEL_PREFILTER_RE = re.compile(
    r"(?:gpt|chatgpt|codex|claude|opus|sonnet|haiku|fable|mythos|gemini|antigravity|cogentic|"
    r"alphaproof|alphaevolve|deepseek|grok|kimi|moonshot|qwen|qwq|glm|zhipu|minimax|llama|"
    r"muse|mistral|mixtral|codestral|aristotle|harmonic|axiom|cursor|copilot|perplexity|"
    r"bolzano|aleph|texra|openai|anthropic|deepmind|astra|sol|terra|luna|neon|carbon|hydrogen|argon|"
    r"doubao|poe|le\s+chat|\bo[134](?:[- ]?(?:pro|mini|preview|deep))?\b)",
    re.I,
)

# ---- Context & Negative Guards for Free-Text AI Acknowledgements ----

AI_CONTEXT_RE = re.compile(
    r"\b(?:ai|a\.i\.|artificial\s+intelligence|llms?|large\s+language\s+models?|language\s+models?|"
    r"generative\s+ai|ai[- ]assisted|ai[- ]generated|chatbot|coding\s+agent|ai\s+assistant|"
    r"openai|anthropic|deepmind|chatgpt|gpt[- ]?[456]|codex|claude\s+(?:opus|sonnet|fable|mythos|code)|"
    r"gemini\s+[234]|deepseek|grok|kimi|qwen|glm|minimax|lean\s*4?|formaliz\w*|proofread\w*|draft\w*|manuscript|typeset\w*)\b",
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
    r"\b(?:no\s+(?:generative\s+)?(?:ai|llms?|large\s+language\s+models?|chatgpt|claude|gemini|gpt|artificial\s+intelligence)[^.;]{0,90}\b(?:was|were)\s+(?:used|utilized|employed)|"
    r"(?:we|i|the\s+authors?)\s+(?:did\s+not|have\s+not|never|do\s+not)\s+(?:use|utilize|employ)[^.;]{0,90}\b(?:ai|llms?|large\s+language\s+models?|chatgpt|claude|gemini|gpt)|"
    r"without\s+(?:the\s+)?(?:use|assistance|help|aid)\s+of[^.;]{0,80}\b(?:ai|llms?|large\s+language\s+models?|chatgpt|claude|gemini|gpt)|"
    r"not\s+(?:generated|written|drafted|assisted)\s+(?:by|with|using)[^.;]{0,60}\b(?:ai|llms?|chatgpt|claude|gemini|gpt))\b",
    re.I,
)
BENCHMARK_SENTENCE_RE = re.compile(
    r"\b(?:we\s+(?:evaluate|benchmark|test|compare|probe|prompt|fine-?tune|train|distill|audit|red-?team|assess)\b|"
    r"(?:outperforms?|underperforms?|surpasses?|compared\s+(?:with|to|against)|baseline(?:s)?\s+(?:include|such\s+as)|"
    r"evaluation\s+on|benchmark\s+results?|accuracy\s+of|score(?:s|d)?\s+on|api\s+calls?\s+to\s+evaluate))\b",
    re.I,
)
USAGE_PHRASE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?)\s+(?:used|utilized|employed|leveraged|consulted|relied\s+on|worked\s+with|collaborated\s+with|thank|acknowledge|are\s+grateful\s+to)\b|"
    r"(?:assisted|helped|aided|supported|prepared|drafted|written|authored|generated|produced|created|built|developed|constructed|synthesized|proved|proven|solved|verified|checked|formalized|edited|proofread|polished|translated|typeset|coded|implemented|discovered|found|curated|directed)\s+(?:in\s+part\s+)?(?:by|with|using|via|through)\b|"
    r"(?:papers?|proofs?|disproofs?|results?|manuscripts?|work|formalizations?|solutions?)\s+(?:by|from|attributed\s+to)\b|"
    r"attributed\s+to\b|"
    r"(?:assistance|help|aid|support|contribution|input|suggestions?|feedback|collaboration)\s+(?:from|of|by)\b|"
    r"(?:use|usage|utilization|employment|role)\s+of\s+(?:generative\s+)?(?:ai|llms?|large\s+language\s+models?|chatgpt|gpt|claude|gemini|codex|deepseek|grok|kimi|qwen|glm|minimax)|"
    r"ai[- ]assisted|ai[- ]generated|with\s+the\s+(?:help|assistance|aid)\s+of|in\s+preparing\s+this\s+(?:paper|manuscript|work|article|note|proof)|"
    r"for\s+(?:proofreading|copy-?editing|language\s+editing|polishing|drafting|coding|formaliz\w*|checking\s+proofs|literature\s+search|brainstorming|exposition))\b",
    re.I,
)
FUNDING_ONLY_RE = re.compile(
    r"\b(?:funded\s+by|financial\s+support|grant\s+(?:no\.?|number|#)?|fellowship|scholarship|research\s+award|gift\s+from|"
    r"supported\s+in\s+part\s+by\s+(?:a\s+)?(?:google|openai|anthropic|meta)\s+(?:grant|fellowship|award|gift|faculty))\b",
    re.I,
)

AI_HEADING_RE = re.compile(
    r"^(?:(?:appendix\s+)?[\dA-Z.]+[:.\s]+)?(?:on\s+the\s+)?(?:"
    r"(?:declaration\s+of\s+|statement\s+on\s+|note\s+on\s+|use\s+of\s+|role\s+of\s+)?"
    r"(?:generative\s+)?(?:ai|a\.i\.|artificial\s+intelligence|llms?|large\s+language\s+models?)"
    r"(?:\s+(?:usage|use|assistance|disclosure|statement|declaration|tools?|models?|contributions?|acknowledg(?:e)?ments?|attribution|policy|provenance|note|in\s+this\s+work))?|"
    r"ai\s+use\s+disclosure|"
    r"ai\s+and\s+(?:tool|software|computational)\s+disclosure|"
    r"disclosure\s+of\s+(?:ai|llm|generative\s+ai)\s+(?:use|usage|assistance)"
    r")[:.\s]*$",
    re.I,
)
ACK_HEADING_RE = re.compile(
    r"^(?:[\dA-Z.]+\s+)?(?:"
    r"acknowledg(?:e)?ments?(?:\s+and\s+(?:funding|disclosures?|ai\s+\w+|contributions?|declarations?))?|"
    r"author\s+contributions?|"
    r"contributions?\s+and\s+(?:review\s+status|acknowledg(?:e)?ments?)|"
    r"colophon|provenance|declarations?|disclosures?|statements?\s+and\s+declarations?|"
    r"notes?\s+on\s+preparation|tools?\s+and\s+(?:methods|provenance)"
    r")[:.\s]*$",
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


def _match_free_text_models(text: str) -> tuple[list[str], list[str], list[str]]:
    """Extracts (ai_providers, ai_model_ids, ai_models) from an already-validated acknowledgement/disclosure excerpt."""
    if not text or not FAST_MODEL_PREFILTER_RE.search(text) or NEGATION_SENTENCE_RE.search(text):
        return [], [], []
    masked = HUMAN_CLAUDE_RE.sub(" ", text)
    masked = ASTRONOMY_GEMINI_RE.sub(" ", masked)
    masked = CODEX_MANUSCRIPT_RE.sub(" ", masked)

    has_ai_ctx = bool(AI_CONTEXT_RE.search(masked))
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


def _best_quote(paragraph: str, max_chars: int = 520) -> str:
    sents = _split_sentences(paragraph)
    if not sents:
        return paragraph[:max_chars].strip()
    hit_indices = [i for i, sent in enumerate(sents) if _match_free_text_models(sent)[0]]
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
        for para in re.split(r"\n{2,}", text):
            para = para.strip()
            if len(para) < 12:
                continue
            valid_sents: list[str] = []
            for sent in _split_sentences(para):
                if NEGATION_SENTENCE_RE.search(sent):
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
            provs, mids, _ = _match_free_text_models(joined)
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
                    best_quote = _best_quote(joined)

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
    hex_dir = CC.CACHE / "hexagon"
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
    pal_dir = CC.CACHE / "palomar"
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
                for bucket_dir in (CC.CACHE / "github-files", CACHE / "gh-readme"):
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
                raw = CC.cached_bytes(url, "gh-readme", timeout=15, retries=1, cache_root=CACHE, user_agent=S.USER_AGENT)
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
    return extract_from_sections(sections, is_ml_paper=False, allow_body_fallback=True)


def extract_for_non_arxiv_record(
    rec: dict[str, Any],
    *,
    hex_cache: dict[str, dict[str, Any]],
    pal_cache: dict[str, dict[str, Any]],
    allow_network: bool = True,
) -> dict[str, Any] | None:
    """Computes {ai_providers, ai_model_ids, ai_models, ai_acknowledgement} across every non-arXiv registry."""
    rid = str(rec["id"])
    src = str(rec["source"])
    key = rid.split("/", 1)[1] if "/" in rid else rid
    today = _today()

    # 1. Hexagon: structured tools[] + provenance + abstract
    if src == "hexagon":
        work = hex_cache.get(key)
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
            return None
        ack: dict[str, Any] = {"source": ack_src or "hexagon_tools", "section": section or "Hexagon tools", "url": rec.get("url") or "", "extracted_at": today}
        if quote:
            ack["quote"] = quote
        return {
            "ai_providers": provs,
            "ai_model_ids": mids[:16],
            "ai_models": labels[:16],
            "ai_acknowledgement": {k: v for k, v in ack.items() if v},
        }

    # 2. OpenAI Math: entire venue is OpenAI's internal math model collection
    if src == "openai-math":
        return {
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
        cached_web = CC.CACHE / "web" / hkey
        if cached_web.exists():
            raw_web = cached_web.read_bytes()
            if raw_web != b"__404__":
                page_html = raw_web.decode("utf-8", "replace")
        elif allow_network:
            raw = CC.cached_bytes(url, "anthropic-web", timeout=20, retries=2, cache_root=CACHE, user_agent=S.USER_AGENT)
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
        for md, rurl in _cached_github_texts(slugs, branches=tuple(branches), subdir=subdir, allow_fetch=False):
            if not readme_url:
                readme_url = rurl
            for h, b in markdown_to_sections(md):
                texts.append((h or "README", b))

        hit = extract_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
        if not hit:
            return None
        return {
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
        for md, rurl in _cached_github_texts(slugs, allow_fetch=(allow_network and src in ("app", "lean"))):
            if not readme_url:
                readme_url = rurl
            texts.extend(markdown_to_sections(md))
        hit = extract_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
        if hit:
            mids.extend(hit["ai_model_ids"])
        provs, mids, labels = ids_to_providers_and_labels(mids)
        if not provs:
            return None
        ack = {
            "source": "readme" if readme_url and hit else ("venue" if src == "lean" else "metadata"),
            "section": hit["section"] if hit else "Repository metadata",
            "url": readme_url or rec.get("repo") or rec.get("url") or "",
            "extracted_at": today,
        }
        if hit and hit.get("quote"):
            ack["quote"] = hit["quote"]
        return {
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
        zcached = CC.CACHE / "zenodo" / zkey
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
        hit = extract_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
        src_kind = "metadata"
        if not hit:
            for purl in pdf_urls[:2]:
                pkey = hashlib.sha256(purl.encode("utf-8")).hexdigest()[:24]
                pcached = CC.CACHE / "pdf" / pkey
                if pcached.exists():
                    praw = pcached.read_bytes()
                    if praw != b"__404__":
                        hit = _extract_pdf_ack(praw)
                    if hit:
                        src_kind = "pdf"
                        break
        if not hit:
            return None
        return {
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
    'ft "ai disclosure"',
    'ft "ai assistance"',
    'ft "ai-assisted"',
    'ft "generative ai" and ft "acknowledg*"',
    'ft "claude opus"',
    'ft "claude fable"',
    'ft "claude mythos"',
    'ft "claude sonnet"',
    'ft "claude code"',
    'ft "gpt-6"',
    'ft "gpt-5.5"',
    'ft "gpt-5.6"',
    'ft "gemini 4"',
    'ft "gemini 3"',
    'ft "gemini 2.5"',
    'ft "antigravity" and ft "gemini"',
    'ft "aristotle" and ft "lean"',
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
    'ft "acknowledgements" and ft "kimi"',
    'ft "acknowledgements" and ft "glm"',
    'ft "acknowledgements" and ft "minimax"',
)

OPENALEX_ACK_QUERIES: tuple[str, ...] = (
    '"use of ai" "claude"',
    '"use of ai" "gpt"',
    '"use of ai" "chatgpt"',
    '"use of ai" "gemini"',
    '"ai disclosure" "claude"',
    '"ai disclosure" "gpt"',
    '"ai disclosure" "chatgpt"',
    '"ai disclosure" "gemini"',
    '"ai assistance" "claude"',
    '"ai assistance" "chatgpt"',
    '"ai assistance" "gemini"',
    '"claude opus"',
    '"claude fable"',
    '"claude sonnet" "acknowledgements"',
    '"claude code" "acknowledgements"',
    '"gpt-6"',
    '"gpt-5.5" OR "gpt-5.6"',
    '"gemini 4"',
    '"gemini 2.5" "acknowledgements"',
    '"codex" "acknowledgements"',
    '"aristotle" "lean" "harmonic"',
    '"deepseek" "acknowledgements"',
    '"grok" "acknowledgements"',
    '"chatgpt" "acknowledgements"',
    '"chatgpt" "acknowledgments"',
    '"claude" "acknowledgements"',
    '"claude" "acknowledgments"',
)

LOCAL_ARXIV_ABSTRACT_RE = (
    r"\y(?:ChatGPT|GPT-?[456](?:\.\d+)?|Codex|Claude(?:\s+(?:Opus|Sonnet|Fable|Mythos|Code|[\d.]+))?|"
    r"Gemini(?:\s+(?:[\d.]+|Pro|Neon|Carbon|Hydrogen|Argon|Deep\s*Think))?|DeepSeek|Grok|Kimi|Qwen|GLM-?[45]|MiniMax|"
    r"Muse\s+(?:Spark|Ember)|Aristotle|AxiomProver|AlphaProof|AlphaEvolve|Antigravity|AI-assisted|LLM-assisted|AI\s+assistance)\y"
)


def _strip_ver(aid: str) -> str:
    return re.sub(r"v\d+$", "", aid.strip())


def discover_inspire_arxiv_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    max_pages: int = 8,
    refresh: bool = False,
) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for qterm in INSPIRE_ACK_QUERIES:
        for page in range(1, max_pages + 1):
            params = urllib.parse.urlencode({
                "q": f"{qterm} and de >= {since}",
                "size": 100,
                "page": page,
                "fields": "arxiv_eprints",
            })
            data = CC.cached_json(
                f"{INSPIRE_LIT}?{params}",
                "inspire-ack",
                timeout=20,
                refresh=refresh,
                cache_root=CACHE,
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
            time.sleep(0.15)
    return found


def discover_openalex_arxiv_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    max_pages: int = 5,
    refresh: bool = False,
) -> dict[str, set[str]]:
    if not os.environ.get("OPENALEX_API_KEY", "").strip():
        return {}
    found: dict[str, set[str]] = {}
    for qterm in OPENALEX_ACK_QUERIES:
        cursor = "*"
        for _ in range(max_pages):
            url = CC.openalex_works_url({
                "filter": f"fulltext.search:{qterm},locations.source.id:{CC.OPENALEX_ARXIV_SOURCE},from_publication_date:{since}",
                "select": "id,doi,locations",
                "per-page": 200,
                "cursor": cursor,
            })
            data = CC.cached_json(url, "openalex-ack", timeout=20, refresh=refresh, cache_root=CACHE, user_agent=S.USER_AGENT)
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


def discover_local_arxiv_candidates(since: str = "2026-01-01") -> dict[str, set[str]]:
    rows = store.conn().execute(
        """
        SELECT id
        FROM open_index.records
        WHERE source = 'arxiv'
          AND (published IS NULL OR published >= %s::date)
          AND (abstract ~* %s OR title ~* %s)
        """,
        [since, LOCAL_ARXIV_ABSTRACT_RE, LOCAL_ARXIV_ABSTRACT_RE],
    ).fetchall()
    return {rid.split("/", 1)[1]: {"local_abstract"} for (rid,) in rows if "/" in rid}


def _fetch_arxiv_html(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[str | None, str]:
    url = f"https://arxiv.org/html/{arxiv_id}"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    for path in (CACHE / "html" / hkey, ARXIV_CIT_CACHE / "html" / hkey):
        if (offline or not refresh) and path.exists():
            raw = path.read_bytes()
            if raw != b"__404__" and (b"ltx_" in raw[:8000] or b"<article" in raw[:8000] or b"<section" in raw[:8000]):
                return raw.decode("utf-8", "replace"), url
    if offline:
        return None, url
    raw = CC.cached_bytes(url, "html", timeout=25, retries=2, refresh=refresh, cache_root=CACHE, user_agent=S.USER_AGENT)
    if raw and (b"ltx_" in raw[:8000] or b"<article" in raw[:8000] or b"<section" in raw[:8000]):
        return raw.decode("utf-8", "replace"), url
    return None, url


def _fetch_arxiv_tex(arxiv_id: str, *, refresh: bool = False, offline: bool = False) -> tuple[str | None, str]:
    url = f"https://arxiv.org/e-print/{arxiv_id}"
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    raw: bytes | None = None
    for path in (CACHE / "src" / hkey, ARXIV_CIT_CACHE / "src" / hkey):
        if (offline or not refresh) and path.exists():
            cand = path.read_bytes()
            if cand != b"__404__":
                raw = cand
                break
    if raw is None and not offline:
        raw = CC.cached_bytes(url, "src", timeout=25, retries=2, refresh=refresh, cache_root=CACHE, user_agent=S.USER_AGENT)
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


PARSER_VERSION = 2


def inspect_arxiv_paper(
    arxiv_id: str,
    *,
    subject: str = "",
    refresh: bool = False,
    offline: bool = False,
) -> dict[str, Any] | None:
    parsed_dir = CACHE / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)
    cache_file = parsed_dir / f"{arxiv_id.replace('/', '_')}.json"
    if not refresh and cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("v") == PARSER_VERSION:
                return cached.get("result")
        except Exception:
            pass

    is_ml = subject in ML_DOMAINS
    result: dict[str, Any] | None = None
    today = _today()

    page_html, html_url = _fetch_arxiv_html(arxiv_id, refresh=refresh, offline=offline)
    if page_html:
        sections = html_to_sections(page_html)
        hit = extract_from_sections(sections, is_ml_paper=is_ml, allow_body_fallback=True)
        if hit:
            result = {
                "ai_providers": hit["ai_providers"],
                "ai_model_ids": hit["ai_model_ids"],
                "ai_models": hit["ai_models"],
                "ai_acknowledgement": {
                    "source": "arxiv_html",
                    "section": hit["section"],
                    "quote": hit["quote"],
                    "url": html_url,
                    "extracted_at": today,
                },
            }

    if result is None and not page_html:
        tex, _ = _fetch_arxiv_tex(arxiv_id, refresh=refresh, offline=offline)
        if tex:
            sections = tex_to_sections(tex)
            hit = extract_from_sections(sections, is_ml_paper=is_ml, allow_body_fallback=True)
            if hit:
                result = {
                    "ai_providers": hit["ai_providers"],
                    "ai_model_ids": hit["ai_model_ids"],
                    "ai_models": hit["ai_models"],
                    "ai_acknowledgement": {
                        "source": "arxiv_tex",
                        "section": hit["section"],
                        "quote": hit["quote"],
                        "url": f"https://arxiv.org/abs/{arxiv_id}",
                        "extracted_at": today,
                    },
                }

    if not offline or page_html or result is not None:
        try:
            cache_file.write_text(json.dumps({"v": PARSER_VERSION, "result": result}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return result


# ---- Persistence back to open_index.entries, open_index.records, and open_index.record_ai_models ----


def _merge_ai_payload(
    existing: dict[str, Any],
    payload: dict[str, Any],
    *,
    prefer_new_ack: bool = False,
    replace_models: bool = False,
) -> tuple[dict[str, Any], bool]:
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
        if not old_ack or prefer_new_ack:
            new_ack = cand_ack
        elif not old_ack.get("quote") and cand_ack.get("quote"):
            new_ack = cand_ack
        elif old_ack.get("source") in ("hexagon_tools", "metadata") and cand_ack.get("source") in ("arxiv_html", "arxiv_tex", "hexagon_provenance", "readme"):
            new_ack = cand_ack

    out = dict(existing)
    if provs:
        out["ai_providers"] = provs
    if mids:
        out["ai_model_ids"] = mids[:16]
    if labels:
        out["ai_models"] = labels[:16]
    if new_ack:
        out["ai_acknowledgement"] = new_ack

    changed = (
        out.get("ai_providers") != existing.get("ai_providers")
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
    """Bulk-writes extracted AI metadata to open_index.entries, open_index.records, and open_index.record_ai_models via unnest()."""
    if not updates:
        return 0, 0, 0
    ids = sorted(updates.keys())
    c = store.conn()
    has_model_ids_col = store.has_column(c, "records", "ai_model_ids")
    has_rel_table = bool(c.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'open_index' AND table_name = 'record_ai_models'"
    ).fetchone())

    entries_written = 0
    records_written = 0
    model_rows_written = 0

    for start in range(0, len(ids), batch_size):
        batch_ids = ids[start : start + batch_size]

        # 1. Bulk update open_index.entries in one roundtrip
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
        if e_ids:
            with c.cursor() as cur:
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

        # 2. Build the record and model updates for one batch.
        cols_sel = "id, record, ai_providers, ai_model_ids" if has_model_ids_col else "id, record, ai_providers, '{}'::text[]"
        rec_rows = c.execute(
            f"SELECT {cols_sel} FROM open_index.records WHERE id = ANY(%s)",
            [batch_ids],
        ).fetchall()
        r_ids: list[str] = []
        r_provs_json: list[str] = []
        r_mids_json: list[str] = []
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

        for rid, rec, cur_provs, cur_mids in rec_rows:
            if not isinstance(rec, dict):
                continue
            merged, changed = _merge_ai_payload(rec, updates[rid], prefer_new_ack=prefer_new_ack, replace_models=replace_models)
            col_provs = sort_providers(merged.get("ai_providers") or [])
            canon_mids = [m for m in (merged.get("ai_model_ids") or []) if m in MODEL_BY_ID]
            idx_mids = expand_index_model_ids(canon_mids)

            if has_rel_table:
                rel_ids_to_sync.append(rid)
                for row in _normalized_model_rows(rid, col_provs, canon_mids):
                    rel_rids.append(row[0])
                    rel_mids.append(row[1])
                    rel_provs.append(row[2])
                    rel_fams.append(row[3])
                    rel_vers.append(row[4])
                    rel_labels.append(row[5])
                    rel_kinds.append(row[6])

            if not changed and list(cur_provs or []) == col_provs and list(cur_mids or []) == idx_mids:
                continue
            rec_json = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
            content_hash = hashlib.sha256(rec_json.encode("utf-8")).hexdigest()
            r_ids.append(rid)
            r_provs_json.append(json.dumps(col_provs))
            r_mids_json.append(json.dumps(idx_mids))
            r_recs.append(rec_json)
            r_hashes.append(content_hash)

        # Readers must see the old or the new declarations together, including during a resync.
        with c.transaction(), c.cursor() as cur:
            if r_ids:
                if has_model_ids_col:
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
        "hexagon", "openai-math", "anthropic-science", "cogentic",
        "yang-mills-group", "palomar", "app", "lean", "github", "zenodo",
    ]
    print("Loading local caches (hexagon, palomar)...", flush=True)
    hex_cache = _extract_hexagon_cached_map() if "hexagon" in sources else {}
    pal_cache = _extract_palomar_cached_map() if "palomar" in sources else {}
    print(f"  cached hexagon={len(hex_cache)}, palomar={len(pal_cache)}", flush=True)

    rows = c.execute(
        """
        SELECT id, source, record
        FROM open_index.records
        WHERE source = ANY(%s) AND NOT gone AND NOT (record ? 'problem')
        ORDER BY source, id
        """ + (f" LIMIT {int(args.limit)}" if args.limit else ""),
        [sources],
    ).fetchall()
    print(f"Scanning {len(rows)} non-arXiv records across {sources}...", flush=True)

    updates: dict[str, dict[str, Any]] = {}
    by_source: dict[str, int] = {}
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
        )
        if not payload:
            continue
        updates[rid] = payload
        by_source[src] = by_source.get(src, 0) + 1
        for p in payload["ai_providers"]:
            by_provider[p] = by_provider.get(p, 0) + 1
        for mid in payload.get("ai_model_ids") or []:
            by_model[mid] = by_model.get(mid, 0) + 1

    print(f"\nFound AI model metadata on {len(updates)} / {len(rows)} non-arXiv records:")
    print("  by source:", dict(sorted(by_source.items(), key=lambda kv: -kv[1])))
    print("  by provider:", dict(sorted(by_provider.items(), key=lambda kv: -kv[1])))
    print("  top 15 model_ids:", dict(sorted(by_model.items(), key=lambda kv: -kv[1])[:15]))

    if args.dry_run:
        print("(dry-run: no DB writes)")
        return 0

    ew, rw, mw = persist_updates(updates, prefer_new_ack=args.refresh, replace_models=True)
    print(f"Persisted: entries={ew}, records={rw}, record_ai_models={mw}")
    return 0


def cmd_resync_cached(args: argparse.Namespace) -> int:
    """Re-normalizes all existing AI-tagged records AND re-parses all cached arXiv HTML/TeX files using the llm-zoo catalog."""
    c = store.conn()
    # 1. Re-parse all cached arXiv papers already downloaded to .cache/citations/ai-ack/parsed/
    arxiv_rows = c.execute(
        "SELECT id, subject FROM open_index.records WHERE source = 'arxiv' AND NOT gone"
    ).fetchall()
    subj_by_aid = {rid.split("/", 1)[1]: (subj or "") for rid, subj in arxiv_rows if "/" in rid}

    updates: dict[str, dict[str, Any]] = {}
    parsed_dir = CACHE / "parsed"
    re_parsed = 0
    if parsed_dir.exists():
        for p in parsed_dir.iterdir():
            if not p.name.endswith(".json"):
                continue
            aid = p.stem.replace("_", "/")
            if aid not in subj_by_aid:
                continue
            res = inspect_arxiv_paper(aid, subject=subj_by_aid[aid], refresh=True, offline=True)
            if res:
                updates[f"arxiv/{aid}"] = res
                re_parsed += 1
    print(f"Re-parsed {re_parsed} cached arXiv papers with llm-zoo catalog", flush=True)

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


def cmd_crawl_arxiv(args: argparse.Namespace) -> int:
    c = store.conn()
    since = args.since
    if args.days:
        since = (dt.date.today() - dt.timedelta(days=args.days)).isoformat()

    rows = c.execute(
        "SELECT id, subject, ai_model_ids FROM open_index.records WHERE source = 'arxiv' AND NOT gone"
    ).fetchall()
    subj_by_aid: dict[str, str] = {}
    already_has: set[str] = set()
    for rid, subj, cur_mids in rows:
        if "/" not in rid:
            continue
        aid = rid.split("/", 1)[1]
        subj_by_aid[aid] = subj or ""
        if cur_mids:
            already_has.add(aid)
    indexed_ids = set(subj_by_aid)
    print(f"Indexed arXiv corpus: {len(indexed_ids)} papers ({len(already_has)} already have ai_model_ids)", flush=True)

    candidates: dict[str, set[str]] = {}
    if args.arxiv:
        for raw in args.arxiv.split(","):
            aid = _strip_ver(raw)
            if aid:
                candidates[aid] = {"cli"}
    else:
        print(f"Stage 1a: INSPIRE-HEP fulltext candidate discovery (since {since})...", flush=True)
        ins = discover_inspire_arxiv_candidates(indexed_ids, since=since, max_pages=args.max_pages, refresh=args.refresh)
        for aid, via in ins.items():
            candidates.setdefault(aid, set()).update(via)
        print(f"  INSPIRE candidates in index: {len(ins)}", flush=True)

        oa = discover_openalex_arxiv_candidates(indexed_ids, since=since, max_pages=args.max_pages, refresh=args.refresh)
        for aid, via in oa.items():
            candidates.setdefault(aid, set()).update(via)
        if oa:
            print(f"  OpenAlex candidates in index: {len(oa)}", flush=True)

        loc = discover_local_arxiv_candidates(since=since)
        for aid, via in loc.items():
            candidates.setdefault(aid, set()).update(via)
        print(f"  Local abstract/title candidates: {len(loc)}", flush=True)

        if (ARXIV_CIT_CACHE / "parsed").exists():
            cached_aids = 0
            for p in (ARXIV_CIT_CACHE / "parsed").iterdir():
                aid = p.stem.replace("_", "/")
                if aid in indexed_ids:
                    candidates.setdefault(aid, set()).add("cached_html")
                    cached_aids += 1
            if cached_aids:
                print(f"  Cached arXiv citation HTML candidates: {cached_aids}", flush=True)

    cand_list = sorted(candidates.keys(), reverse=True)
    if args.skip_existing and not args.refresh:
        cand_list = [aid for aid in cand_list if aid not in already_has]
    if args.limit:
        cand_list = cand_list[: args.limit]
    print(f"Stage 2: Verifying {len(cand_list)} arXiv candidates (workers={args.workers})...", flush=True)

    updates: dict[str, dict[str, Any]] = {}
    pending_flush: dict[str, dict[str, Any]] = {}
    by_provider: dict[str, int] = {}
    by_model: dict[str, int] = {}
    done = 0
    total_ew = total_rw = total_mw = 0

    def _work(aid: str) -> tuple[str, dict[str, Any] | None]:
        return aid, inspect_arxiv_paper(aid, subject=subj_by_aid.get(aid, ""), refresh=args.refresh)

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
                for p in res["ai_providers"]:
                    by_provider[p] = by_provider.get(p, 0) + 1
                for mid in res.get("ai_model_ids") or []:
                    by_model[mid] = by_model.get(mid, 0) + 1
            if not args.dry_run and len(pending_flush) >= 200:
                ew, rw, mw = persist_updates(pending_flush, prefer_new_ack=True)
                total_ew += ew
                total_rw += rw
                total_mw += mw
                pending_flush.clear()
                print(f"  [checkpoint] verified {done}/{len(cand_list)}, found={len(updates)}, persisted_records={total_rw}, model_rows={total_mw}", flush=True)
            elif done % 100 == 0 or done == len(cand_list):
                print(f"  verified {done}/{len(cand_list)} -> {len(updates)} verified AI acknowledgements", flush=True)

    print(f"\nVerified arXiv AI acknowledgements: {len(updates)} / {len(cand_list)}")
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
    parser = argparse.ArgumentParser(description="Crawl AI model acknowledgements across Delphi.science records.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("crawl-non-arxiv", help="Crawl AI declarations & acknowledgements for all non-arXiv registries.")
    p1.add_argument("--sources", default="")
    p1.add_argument("--limit", type=int, default=0)
    p1.add_argument("--offline", action="store_true")
    p1.add_argument("--refresh", action="store_true")
    p1.add_argument("--dry-run", action="store_true")

    p2 = sub.add_parser("crawl-arxiv", help="Discover and verify AI acknowledgements on arXiv preprints.")
    p2.add_argument("--since", default="2026-01-01")
    p2.add_argument("--days", type=int, default=0)
    p2.add_argument("--arxiv", default="")
    p2.add_argument("--max-pages", type=int, default=8)
    p2.add_argument("--workers", type=int, default=8)
    p2.add_argument("--limit", type=int, default=0)
    p2.add_argument("--skip-existing", action="store_true")
    p2.add_argument("--refresh", action="store_true")
    p2.add_argument("--dry-run", action="store_true")

    p3 = sub.add_parser("resync-cached", help="Re-normalize existing records and cached arXiv files into record_ai_models.")
    p3.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="Show AI provider, registry, and model version counts in Postgres.")

    args = parser.parse_args(argv)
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
