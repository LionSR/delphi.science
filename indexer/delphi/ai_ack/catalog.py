"""Canonical `llm-zoo` model catalog loading, alias regex compilation, and normalization."""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Iterable

import delphi.sources as S

from .cache import TAXONOMY_PATH

TAXONOMY: dict[str, Any] = (
    json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    if TAXONOMY_PATH.exists()
    else {"providers": [], "families": [], "models": []}
)
PROVIDERS: list[dict[str, Any]] = TAXONOMY["providers"]
FAMILIES: list[dict[str, Any]] = TAXONOMY.get("families") or []
MODELS: list[dict[str, Any]] = TAXONOMY.get("models") or []

PROVIDER_ORDER: dict[str, int] = {p["id"]: idx for idx, p in enumerate(PROVIDERS)}
VALID_PROVIDERS: frozenset[str] = frozenset(PROVIDER_ORDER)
MODEL_BY_ID: dict[str, dict[str, Any]] = {m["id"]: m for m in MODELS}

_DEFAULT_NON_AI_PATTERN = (
    r"^(?:python(?:\s*3(?:\.\d+)?)?|cpython|sympy|numpy|scipy|pandas|matplotlib|"
    r"sagemath|sage|mathematica|magma|maple|matlab|pari/?gp|gap|macaulay2|singular|normaliz|"
    r"flint|arb|python-flint|mpmath|gmp|gmpy2|cadical|kissat|pysat|drat-trim|lrat-check|"
    r"z3(?:\s+smt\s+solver)?|nauty|bliss|highs|gfan|walnut|oscar\.jl|rust|c\+\+|c|g\+\+|gcc|"
    r"clang|apple\s+clang|zig|julia|node\.js|lean(?:\s*4)?|mathlib4?|lake|nanoda(?:_bin)?|"
    r"con-ron|lean4export|comparator|palomar\s+comparator|hol\s+light|isabelle|agda|coq|rocq|"
    r"mace4|prover9|pdflatex|xelatex|lualatex|latexmk|tex\s+live|microsoft\s+word|ec2|"
    r"google\s+cloud\s+vm|networkx|decimal|pandsysroots|pandroots|sl2reps|symtex|sage-flatsurf|"
    r"cake_lpr|primesum|programming\s+language|exact\s+rational.*|computational.*|"
    r"smt\s+and\s+horn.*|outward-rounded.*|pro|q)$"
)
NON_AI_TOOL_RE = re.compile(TAXONOMY.get("nonAiToolPattern") or _DEFAULT_NON_AI_PATTERN, re.I)

# Short/ambiguous aliases that require explicit AI context in free text (or are only safe in structured declarations).
DECLARED_ONLY_ALIASES = frozenset({
    "openai", "gpt", "anthropic", "google", "google ai", "google ai models", "google ai studio",
    "harmonic", "lyra", "openai lyra",
    "meta", "meta ai", "muse", "poe", "aleph", "bolzano", "cursor", "copilot", "perplexity",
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
    "opus 4", "opus 4.5", "opus 4.6", "opus 4.7", "opus 4.8", "opus 5", "opus 5.5", "opus 5.6",
    "fable 5", "fable 5.1", "fable 5.2", "mythos 5", "mythos 5.1", "mythos 5.2",
    "sonnet 3.5", "sonnet 3.7", "sonnet 4", "sonnet 4.5", "sonnet 4.6", "sonnet 5", "sonnet 5.5", "sonnet 5.6",
    "haiku 3.5", "haiku 4.5", "haiku 5.5",
    "muse spark", "muse ember", "muse wonder",
})

HARMONIC_CTX_ALIASES = frozenset({"aristotle"})

# Base stems for the fast single-pass prefilter; `_init_catalog_matchers()` automatically augments
# this with leading stems from every model/harness in `ai-models.json` so newly added models can never
# be silently dropped by the prefilter.
_BASE_PREFILTER_SUBSTRINGS = (
    r"gpt", r"chatgpt", r"claude", r"sonnet", r"haiku", r"fable", r"mythos", r"gemini",
    r"antigravity", r"cogentic", r"alphaproof", r"alphaevolve", r"deepseek", r"moonshot",
    r"qwen", r"qwq", r"qvq", r"zhipu", r"chatglm", r"minimax", r"llama", r"mistral",
    r"mixtral", r"codestral", r"aristotle", r"harmonic", r"axiomprover", r"cursor",
    r"copilot", r"perplexity", r"bolzano", r"aleph", r"texra", r"autoresearch",
    r"openai", r"anthropic", r"deepmind", r"google\s+ai", r"doubao", r"le\s+chat",
)
_BASE_PREFILTER_WORDS = (
    r"codex", r"opus", r"grok", r"kimi", r"glm(?=\b|\d)", r"muse", r"axiom",
    r"astra", r"sol", r"terra", r"luna", r"neon", r"carbon", r"hydrogen", r"argon",
    r"poe", r"lyra", r"o[134](?:[- ]?(?:pro|mini|preview|deep))?",
)
_PREFILTER_STOPWORDS = frozenset({"ai", "model", "models", "pro", "max", "mini", "nano", "flash", "turbo"})
FAST_MODEL_PREFILTER_RE: re.Pattern[str] = re.compile(
    r"(?:" + "|".join(_BASE_PREFILTER_SUBSTRINGS) + r"|\b(?:" + "|".join(_BASE_PREFILTER_WORDS) + r")\b)",
    re.I,
)

AI_CONTEXT_RE = re.compile(
    r"\b(?:ai|a\.i\.|artificial\s+intelligence|llms?|large[- ]language[- ]models?|language\s+models?|"
    r"generative[- ]ai|ai[- ]assisted|ai[- ]generated|ai[- ]based\s+tools?|chatbot|coding\s+agent|ai\s+assistant|writing\s+assistant|"
    r"openai|anthropic|deepmind|chatgpt|gpt[- ]?(?:[456]|ada)|codex|claude\s*[\(\s]+(?:opus|sonnet|haiku|fable|mythos|code|anthropic|\d)|"
    r"gemini\s+[234]|deepseek|grok|kimi|qwen|glm|minimax|lean\s*4?|formaliz\w*|proofread\w*|draft\w*|manuscript|typeset\w*|"
    r"code\s+generation|codebase|code\s+debugging|language\s+(?:editing|polishing|refinement|revision)|copy-?editing|"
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
    r"no\s+(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|language\s+models?|chatgpt|claude|gemini|gpt|artificial\s+intelligence)[^.;]{0,110}\b(?:was|were|has\s+been|have\s+been)\s+(?:used|utilized|employed|involved|consulted)|"
    r"(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence)(?:\s+(?:tools?|models?|systems?|technologies?|assistance))?\s+(?:was|were|has|have)\s+not\s+(?:been\s+)?(?:used|utilized|employed|involved)|"
    r"(?:we|i|the\s+authors?)\s+(?:did\s+not|have\s+not|never|do\s+not)\s+(?:use|utilize|employ|rely\s+on|consult)[^.;]{0,110}\b(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"without\s+(?:the\s+)?(?:use|assistance|help|aid|involvement)\s+of[^.;]{0,90}\b(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"without\s+(?:any\s+)?(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence)(?:\s+(?:assistance|tools?|help|aid|involvement|use))?\b(?![^.]*;\s*(?:ai|llm|chatgpt|claude|gemini|gpt))(?![^.]*\b(?:before|later|except|however|but|only\s+for)\b)|"
    r"without\s+using\s+(?:any\s+)?(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"not\s+(?:generated|written|drafted|assisted|authored|produced|prepared)\s+(?:in\s+(?:whole|part)\s+or\s+in\s+part\s+)?(?:by|with|using)[^.;]{0,80}\b(?:generative[- ])?(?:ai|a\.i\.|llms?|large\s+language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b|"
    r"neither\s+(?:generative[- ])?(?:ai|llms?|large\s+language\s+models?)\s+nor\b[^.;]{0,80}\b(?:was|were|has\s+been|have\s+been)\s+(?:used|utilized|employed)"
    r")\b",
    re.I,
)

BARE_CLAUDE_RE = re.compile(
    r"(?<![A-Za-z-])\bClaude\b(?!(?:-[A-Za-z]|\s+(?!(?:Opus|Sonnet|Haiku|Fable|Mythos|Code|Science|AI|Anthropic|Assistant|Agent|Pro|Max|Instant|API|App|Chat|Desktop|Models?|Enterprise|Team|Research|Tools?|Web|For|Is|Was|Has|Can|Did|Helped|Assisted)\b)[A-Z][a-z]{2,}))"
)
BARE_GEMINI_RE = re.compile(
    r"\bGemini\b(?!\s+(?:Observatory|North|South|Telescope|Spectrograph|Planet|Multi-Object|constellation|mission|spacecraft|program)|-[NS]\b)",
    re.I,
)


def alias_to_pattern(alias: str) -> str:
    """Converts a human/API alias string into a clean word-boundary regex branch allowing flexible [- ] separators."""
    s = alias.strip()
    tokens = [t for t in re.split(r"[\s-]+", s) if t]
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
    # Disallow preceding '.' so fractional versions ("5.6 Sol") and dotted identifiers ("e.grok") cannot false-match.
    left = r"(?<![A-Za-z0-9.])"
    if re.search(r"\d$", s):
        return rf"{left}{body}(?![0-9]|\.\d)"
    return rf"{left}{body}(?![A-Za-z0-9])"


_GLUED_MODEL_RE = re.compile(
    r"\b(chatgpt|gpt|gemini|claude|opus|sonnet|haiku|fable|mythos)(\d+(?:\.\d+)?)(astra|sol|terra|luna|pro|mini|nano|flash|max)?\b",
    re.I,
)
_PAREN_VERSION_RE = re.compile(
    r"\b(chatgpt|gpt|gemini|claude(?:\s+(?:opus|sonnet|haiku|fable|mythos))?)\s*\(\s*([^()]{2,64})\s*\)",
    re.I,
)
_VER_CODENAME_RE = re.compile(
    r"\bv?(\d+(?:\.\d+)?)(?:\s*(?:pro\s+)?(astra|sol|terra|luna|pro|mini|nano|flash|max))?\b",
    re.I,
)
_SHORTHAND_LIST_RE = re.compile(
    r"\b(chatgpt|gpt(?:\s+codex)?|claude\s+(?:opus|sonnet|haiku|fable|mythos)|gemini|grok|glm|qwen)"
    r"[- ]+v?(\d+(?:\.\d+)?)"
    r"((?:\s*(?:/|&|\band\b|,)\s*v?\d+(?:\.\d+)?)+)"
    r"(?:\s+(astra|sol|terra|luna|pro|mini|nano|flash|max))?",
    re.I,
)
_SHORTHAND_TAIL_ITEM_RE = re.compile(r"(/|&|\band\b|,)\s*v?(\d+(?:\.\d+)?)", re.I)


def _expand_model_shorthand(text: str) -> str:
    """Expands glued names, parenthetical versions, and slash/and version lists on a scratch copy for matching."""
    if not text:
        return text

    work = _GLUED_MODEL_RE.sub(
        lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}".strip() if m.group(3) else f"{m.group(1)} {m.group(2)}",
        text,
    )
    additions: list[str] = []

    for m in _PAREN_VERSION_RE.finditer(work):
        brand, inner = m.group(1).strip(), m.group(2).strip()
        if re.fullmatch(
            r"(?:v?\d+(?:\.\d+)?(?:\s+(?:pro|mini|nano|flash|max|astra|sol|terra|luna)){0,2}"
            r"(?:\s*(?:/|&|,|\band\b|-)\s*)?)+",
            inner,
            re.I,
        ):
            for vm in _VER_CODENAME_RE.finditer(inner):
                additions.append(f"{brand} {vm.group(1)} {vm.group(2) or ''}".strip())

    for m in _SHORTHAND_LIST_RE.finditer(work):
        brand = re.sub(r"\s+codex$", "", m.group(1).strip(), flags=re.I)
        first_ver = m.group(2)
        suffix = (m.group(4) or "").strip()
        first_major = int(first_ver.split(".")[0])
        vers = [first_ver]
        for sep, tv in _SHORTHAND_TAIL_ITEM_RE.findall(m.group(3)):
            if "." in tv:
                vers.append(tv)
            elif tv in ("4", "5", "6") and abs(int(tv) - first_major) <= 1 and ("." in first_ver or sep in ("/", "&")):
                vers.append(tv)
        if len(vers) > 1:
            for v in vers:
                additions.append(f"{brand} {v} {suffix}".strip())

    return f"{work} ; " + ", ".join(dict.fromkeys(additions)) if additions else work


def model_release_date(model_id: str) -> str:
    """Returns the YYYY-MM-DD public release date for a canonical model ID, or '' if unknown."""
    m = MODEL_BY_ID.get(model_id)
    return str(m.get("released") or "") if m else ""


def is_prerelease_model(model_id: str, published: str, *, grace_days: int = 3) -> bool:
    """True when `published` (YYYY-MM-DD) is strictly more than `grace_days` before the model's release date."""
    rel = model_release_date(model_id)
    if not rel or not published or len(published) < 10:
        return False
    try:
        return (dt.date.fromisoformat(rel[:10]) - dt.date.fromisoformat(published[:10])).days > grace_days
    except ValueError:
        return False


def compile_alternation(patterns: list[str]) -> re.Pattern[str] | None:
    clean = [p for p in dict.fromkeys(patterns) if p]
    return re.compile("(?:" + "|".join(clean) + ")", re.I) if clean else None


def norm_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[–—_]+", "-", s.strip().lower()))


def norm_loose(s: str) -> str:
    nk = norm_key(s)
    nk = re.sub(r"(\d)-(\d)", r"\1.\2", nk)
    nk = re.sub(r"[-/]+", " ", nk)
    return re.sub(r"\s+", " ", nk).strip()


# Precomputed O(1) lookup + combined per-tier alternation regexes.
EXACT_MODEL_LOOKUP: dict[str, str] = {}
DECLARED_TIER_RES: list[tuple[int, re.Pattern[str]]] = []
FREE_SPECIAL_SPECIFIC: list[tuple[re.Pattern[str], str, str]] = []
FREE_SPECIAL_GENERIC: list[tuple[re.Pattern[str], str, str]] = []
FREE_TIER_RES: list[tuple[int, str, re.Pattern[str]]] = []

_ALLOWED_REF_PREFIXES = (
    "openai/", "anthropic/", "google/", "deepseek/", "xai/",
    "glm/", "meta/", "minimax/", "moonshot/", "dashscope/",
)


def _init_catalog_matchers() -> None:
    def _spec_tier(mid: str) -> int:
        m = MODEL_BY_ID[mid]
        if mid in GENERIC_LAB_STUBS:
            return 2
        if m["kind"] == "model" and m.get("version"):
            return 0
        return 1

    ordered = sorted(MODELS, key=lambda m: (_spec_tier(m["id"]), -len(m["id"]), m["id"]))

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
            nk = norm_key(raw_a)
            nl = norm_loose(raw_a)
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
            if "/" in nk and not nk.startswith(_ALLOWED_REF_PREFIXES):
                continue
            if nk in HARMONIC_CTX_ALIASES:
                req = "harmonic"
            elif nk in AI_CTX_REQUIRED_ALIASES or re.fullmatch(
                r"(?:opus|sonnet|haiku|fable|mythos|astra|sol|terra|luna)\s+\d+(?:\.\d+)?", nl
            ):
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
        (re.compile(r"\bMiniMax(?:\s+(?:AI|models?|agent|LLM)|\.io)\b"), "minimax", "always"),
        (re.compile(r"\b(?:Zhipu(?:\s+AI)?|Z\.ai)\s+GLM\b", re.I), "glm", "always"),
    ])
    FREE_SPECIAL_GENERIC.extend([
        (re.compile(r"\bOpenAI(?:'s|’s)?(?:\s+and\s+Anthropic(?:'s|’s)?)?\s+(?:language\s+models?|models?|LLMs?|AI\s+(?:models?|assistants?|systems?)|reasoning\s+models?)\b", re.I), "openai-internal", "always"),
        (re.compile(r"\bAnthropic(?:'s|’s)?(?:\s+and\s+OpenAI(?:'s|’s)?)?\s+(?:Claude|language\s+models?|models?|LLMs?|AI\s+(?:models?|assistants?|systems?))\b", re.I), "claude", "always"),
        (re.compile(r"\bGoogle(?:'s|’s)?\s+(?:Gemini|DeepMind(?:'s)?\s+(?:Gemini|AlphaProof|AlphaEvolve|AI))\b", re.I), "gemini", "always"),
        (re.compile(r"\b(?:(?:models?|tools?|llms?|assistants?|systems?)\s+(?:(?:developed|provided|built|created)\s+)?(?:from|by|of)(?:\s+Anthropic\s+and)?|(?:used|utilized|employed|consulted|made\s+use\s+of|(?:the\s+)?use\s+of)\s+(?:the\s+)?(?:Anthropic\s+and\s+)?)\s*OpenAI\b|\b(?:Anthropic\s+and\s+)?OpenAI(?:\s+and\s+Anthropic)?\s+(?:to\s+assist|for\s+(?:language|editing|writing|coding|proof))", re.I), "openai-internal", "ai"),
        (re.compile(r"\b(?:(?:models?|tools?|llms?|assistants?|systems?)\s+(?:(?:developed|provided|built|created)\s+)?(?:from|by|of)(?:\s+OpenAI\s+and)?|(?:used|utilized|employed|consulted|made\s+use\s+of|(?:the\s+)?use\s+of)\s+(?:the\s+)?(?:OpenAI\s+and\s+)?)\s*Anthropic\b|\b(?:OpenAI\s+and\s+)?Anthropic(?:\s+and\s+OpenAI)?\s+(?:to\s+assist|for\s+(?:language|editing|writing|coding|proof))", re.I), "claude", "ai"),
        (re.compile(r"\b(?:(?:models?|tools?|llms?|assistants?|systems?)\s+(?:(?:developed|provided|built|created)\s+)?(?:from|by|of)|(?:used|utilized|employed|consulted|made\s+use\s+of|(?:the\s+)?use\s+of)\s+(?:the\s+)?)\s*(?:Google\s+)?DeepMind\b|\b(?:Google\s+)?DeepMind\s+(?:to\s+assist|for\s+(?:language|editing|writing|coding|proof))", re.I), "gemini", "ai"),
    ])

    decl_entries.sort()
    free_entries.sort()

    for tier in (0, 1, 2):
        pats = [alias_to_pattern(alias) for t, _, alias, _ in decl_entries if t == tier]
        if rx := compile_alternation(pats):
            DECLARED_TIER_RES.append((tier, rx))

    for tier in (0, 1, 2):
        for req in ("always", "ai", "harmonic"):
            pats = [alias_to_pattern(alias) for t, _, alias, _, r in free_entries if t == tier and r == req]
            if rx := compile_alternation(pats):
                FREE_TIER_RES.append((tier, req, rx))

    # Auto-augment FAST_MODEL_PREFILTER_RE with any catalog alias not already matched by the base stems,
    # guaranteeing no newly added model/harness in ai-models.json can ever be silently dropped.
    global FAST_MODEL_PREFILTER_RE
    extra_branches: list[str] = []
    for m in ordered:
        for raw_a in (m["id"], m["label"], *(m.get("aliases") or [])):
            nk = norm_key(raw_a)
            if not nk or len(nk) < 3 or nk in _PREFILTER_STOPWORDS or FAST_MODEL_PREFILTER_RE.search(nk):
                continue
            if "/" in nk and not nk.startswith(_ALLOWED_REF_PREFIXES):
                continue
            pat = alias_to_pattern(nk)
            if pat:
                extra_branches.append(pat)
    if extra_branches:
        dedup_extra = list(dict.fromkeys(extra_branches))
        FAST_MODEL_PREFILTER_RE = re.compile(
            r"(?:"
            + "|".join(_BASE_PREFILTER_SUBSTRINGS)
            + r"|\b(?:"
            + "|".join(_BASE_PREFILTER_WORDS)
            + r")\b|"
            + "|".join(dedup_extra)
            + r")",
            re.I,
        )


_init_catalog_matchers()


def sort_providers(providers: Iterable[str]) -> list[str]:
    unique = {p for p in providers if p in VALID_PROVIDERS}
    if len(unique) > 1:
        unique.discard("other")
    return sorted(unique, key=lambda p: PROVIDER_ORDER.get(p, 99))


def prune_subsumed_model_ids(model_ids: Iterable[str]) -> list[str]:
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
        if not ver and (mid in GENERIC_LAB_STUBS or mid == prov):
            if any(o["id"] != mid for o in by_provider.get(prov, [])):
                continue
        if not ver and fam:
            if any(o["id"] != mid and o.get("version") for o in by_family.get(fam, [])):
                continue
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
    pruned = prune_subsumed_model_ids(model_ids)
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
        nk = norm_key(s)
        nl = norm_loose(s)
        matched_here: list[str] = []
        if mid := EXACT_MODEL_LOOKUP.get(nk) or EXACT_MODEL_LOOKUP.get(nl):
            matched_here.append(mid)
            if not re.search(r"[(),/+;]|\band\b|\bwith\b|\bvia\b", s, re.I):
                found_ids.extend(matched_here)
                continue
        if not FAST_MODEL_PREFILTER_RE.search(s):
            continue
        masked = _expand_model_shorthand(s)
        for tier, rx in DECLARED_TIER_RES:
            hits_in_tier = False
            for m in rx.finditer(masked):
                g = m.group(0)
                mid = EXACT_MODEL_LOOKUP.get(norm_key(g)) or EXACT_MODEL_LOOKUP.get(norm_loose(g))
                if mid:
                    matched_here.append(mid)
                    hits_in_tier = True
            if tier == 0 and hits_in_tier:
                masked = rx.sub(" ", masked)
        if matched_here:
            found_ids.extend(matched_here)
        elif re.search(r"\b(?:ai\s+(?:models?|assistants?)|language\s+models?|frontier\s+llms?)\b", s, re.I):
            extra_providers.append("other")

    provs, mids, labels = ids_to_providers_and_labels(found_ids)
    provs = sort_providers([*provs, *extra_providers])
    return provs, mids, labels


def match_free_text_models(text: str, *, force_ai_ctx: bool = False) -> tuple[list[str], list[str], list[str]]:
    """Extracts (ai_providers, ai_model_ids, ai_models) from an already-validated acknowledgement excerpt."""
    if not text or not FAST_MODEL_PREFILTER_RE.search(text) or NEGATION_SENTENCE_RE.search(text):
        return [], [], []
    masked = CODEX_MANUSCRIPT_RE.sub(" ", ASTRONOMY_GEMINI_RE.sub(" ", HUMAN_CLAUDE_RE.sub(" ", text)))

    has_ai_ctx = force_ai_ctx or bool(AI_CONTEXT_RE.search(masked))
    has_harmonic_ctx = bool(HARMONIC_CONTEXT_RE.search(masked))

    found_ids: list[str] = []
    work = _expand_model_shorthand(masked)
    for pat, mid, _ in FREE_SPECIAL_SPECIFIC:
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
            mid = EXACT_MODEL_LOOKUP.get(norm_key(g)) or EXACT_MODEL_LOOKUP.get(norm_loose(g))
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

    for pat, mid, req in FREE_SPECIAL_GENERIC:
        if req == "ai" and not has_ai_ctx:
            continue
        if pat.search(work):
            found_ids.append(mid)

    return ids_to_providers_and_labels(found_ids)
