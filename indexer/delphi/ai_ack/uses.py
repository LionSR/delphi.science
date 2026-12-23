"""Multi-label classification of how AI was used in a paper's declaration quote.

Five orthogonal categories (a single declaration may list several):
  - reasoning:     calculation, derivation, proof, verification, brainstorming/ideation
  - code:          code, scripts, numerical simulation, plotting, figures, diagrams
  - writing:       writing, drafting, editing, polishing, grammar, LaTeX/formatting, translation
  - formalization: Lean, Isabelle, Coq/Rocq, Agda, Mathlib, proof assistants, formal proofs
  - literature:    literature search/survey, related work, bibliography/references

Uses clause-level negation filtering so declarations like
"used only for grammar polishing, not for proofs or calculations"
do not trigger false positives on negated categories.
"""

from __future__ import annotations

import re

AI_USES: tuple[str, ...] = ("reasoning", "code", "writing", "formalization", "literature")
AI_USE_SET: frozenset[str] = frozenset(AI_USES)

# Clause boundary splitters: sentence punctuation, semicolons, or contrastive pivots.
_CLAUSE_SPLIT = re.compile(r"[.;\n]+|\b(?:but|however|whereas|although|though|while)\b", re.I)

# Trailing negation inside a single clause: "used for editing, not for proofs or calculations"
_INLINE_NEG_CUT = re.compile(
    r",?\s*(?:\b(?:and\s+)?not\s+(?:for|to|in|used\b|as\b|the\b)|\brather\s+than\b|\binstead\s+of\b|\bwithout\s+(?:using|relying|generating)\b|\bexcept\s+(?:for\s+)?(?:not\b)?)",
    re.I,
)

# Clauses that state what AI was NOT used for (or what humans did exclusively without AI).
_NEGATED_CLAUSE = re.compile(
    r"\b(?:"
    r"no\s+(?:ai|llm|large\s+language|generative|automated)\b"
    r"|not\s+(?:used|employed|relied|utilized|involved|applied|generated|written|created)\b"
    r"|did\s+not\s+use\b|were\s+not\s+used\b|was\s+not\s+used\b|never\s+used\b"
    r"|without\s+(?:any\s+|the\s+)?(?:(?:use|help|assistance|aid)\s+of\s+)?(?:ai|llms?|large\s+language\s+models?|generative\s+ai|automated\s+tools?)\b"
    r"|entirely\s+(?:by\s+(?:the\s+)?authors?|our\s+own|human|independent(?:ly)?)\b"
    r"|exclusively\s+(?:by\s+(?:the\s+)?authors?|human)\b"
    r"|performed\s+(?:entirely|solely|exclusively)\s+by\s+(?:the\s+)?(?:human|authors?)\b"
    r"|all\s+(?:scientific|mathematical|theoretical|analytical|proofs?|derivations?|calculations?|results?|ideas?|content|arguments?)\s+(?:were|are)\s+(?:entirely\s+)?(?:our\s+own|done\s+by|developed\s+by|performed\s+by|checked\s+by|verified\s+by)\s+(?:the\s+)?(?:human|authors?|us)\b"
    r")\b",
    re.I,
)

_USE_PATTERNS: dict[str, re.Pattern[str]] = {
    "reasoning": re.compile(
        r"\b(?:"
        r"proof|proofs|prove|proved|proving|disprov(?:e|ed|ing)"
        r"|derivation|derivations|derive|derived|deriving"
        r"|calculation|calculations|calculate|calculated|calculating"
        r"|computation|computations|compute|computed|computing"
        r"|algebra|algebraic|symbolic|calculus|integral|integrals"
        r"|lemma|lemmas|theorem|theorems|conjecture|conjectures|proposition|corollary"
        r"|analytic|analytical|analysis\s+of\s+the|asymptotic|bound|bounds|inequalit(?:y|ies)"
        r"|verif(?:y|ied|ying|ication)|sanity\s+check|cross[- ]?check"
        r"|reason(?:ing)?|deduc(?:e|ed|ing|tion)|brainstorm(?:ing)?|ideat(?:e|ion)|hypothes(?:is|es)"
        r"|counterexample|counterexamples|mathematical|math|problem[- ]solving|solv(?:e|ed|ing)"
        r"|exploring\s+(?:ideas|examples|proofs|conjectures|approaches)|core\s+ideas?"
        r")\b",
        re.I,
    ),
    "formalization": re.compile(
        r"\b(?:"
        r"lean\s*4?|isabelle|coq|rocq|agda|hol\s*light|metamath|mizar"
        r"|formaliz(?:e|ed|ing|ation|ations)"
        r"|formal\s+(?:proof|proofs|verif\w*|statement|statements|certification)"
        r"|theorem\s+prover|proof\s+assistant|mathlib|aristotle|type[- ]?check\w*"
        r")\b",
        re.I,
    ),
    "code": re.compile(
        r"\b(?:"
        r"code|codes|coding|codebase|script|scripts|program|programs|programming"
        r"|implement(?:ed|ing|ation|ations)?|software|debug(?:ging|ged)?|refactor(?:ing|ed)?"
        r"|plot|plots|plotting|figure|figures|fig\.\s*\d|visualiz\w*|diagram|diagrams|schematic|illustration"
        r"|tikz|pgfplots|matplotlib|python|julia|mathematica|matlab|c\+\+|rust|cuda"
        r"|simulat(?:e|ed|ing|ion|ions)|numerical|numerics|benchmark(?:s|ing)?|notebook|notebooks"
        r"|github|repository|algorithm|algorithms|data\s+(?:analysis|processing|cleaning|pipeline)"
        r")\b",
        re.I,
    ),
    "writing": re.compile(
        r"\b(?:"
        r"write|writing|written|draft|drafts|drafting|drafted"
        r"|edit|edits|editing|edited|copy[- ]?edit\w*"
        r"|polish|polishing|polished|proofread\w*|spell[- ]?check\w*"
        r"|grammar|grammatical|phrasing|wording|style|stylistic|clarity|readability|fluency"
        r"|latex|bibtex|tex|typeset\w*|formatting|format(?:ted)?\s+(?:the\s+)?(?:text|manuscript|paper|tables?|equations?)"
        r"|revis(?:e|ed|ing|ion)|reword\w*|rephras\w*|paraphras\w*|translat(?:e|ed|ing|ion)"
        r"|prose|exposition|presentation|language\s+(?:editing|polishing|refinement|improvement|assistance|check)"
        r"|manuscript\s+(?:preparation|drafting|editing|polishing|writing)"
        r"|summariz(?:e|ed|ing|ation)|text\s+(?:editing|polishing|generation|refinement)"
        r")\b",
        re.I,
    ),
    "literature": re.compile(
        r"\b(?:"
        r"literature|survey|bibliograph\w*|citation|citations|reference|references"
        r"|related\s+work|prior\s+work|background\s+(?:search|review|reading)"
        r"|finding\s+(?:relevant\s+)?papers|search(?:ing)?\s+(?:the\s+)?(?:literature|papers)"
        r")\b",
        re.I,
    ),
}

_NEEDS_LLM_HINT = re.compile(
    r"\b(not|never|no\s+ai|without|except|neither|nor|rather\s+than|instead\s+of|solely|exclusively|only|merely|strictly|entirely\s+(?:by|our|human)|human[- ]only|own\s+work)\b",
    re.I,
)


def _positive_clauses(quote: str) -> list[str]:
    out: list[str] = []
    for raw in _CLAUSE_SPLIT.split(quote):
        clause = raw.strip()
        if not clause:
            continue
        # Reject whole-clause negations (e.g. "Results and proofs obtained without AI") before inline cuts.
        if _NEGATED_CLAUSE.search(clause):
            continue
        # Cut off trailing exclusion inside a positive clause ("for editing, not for proofs").
        m = _INLINE_NEG_CUT.search(clause)
        if m:
            clause = clause[: m.start()].strip()
        if not clause:
            continue
        out.append(clause)
    return out


_PRODUCT_MASK_CODE = re.compile(r"\b(?:claude\s+code|vs\s*code|visual\s+studio\s+code|github\s+copilot)\b", re.I)
_PRODUCT_MASK_REASONING = re.compile(r"\b(?:computational\s+codes?|reasoning\s+models?)\b", re.I)
_NON_PROSE_WRITING = re.compile(
    r"\b(?:writ(?:e|ing|ten)\s+(?:and\s+(?:test(?:ing)?|debug(?:ging)?|run(?:ning)?)\s+)?(?:the\s+|some\s+|our\s+|all\s+)?(?:(?:lean\s*4?|python|julia|matlab|mathematica|c\+\+|rust|simulation|numerical|analysis|plotting|helper|test|benchmark|auxiliary|formal)\s+)*(?:code|codes|scripts?|programs?|software|proofs?|lemmas?|theorems?|formalizations?)"
    r"|(?:lean\s*4?\s+)?(?:proofs?|code|scripts?|programs?|formalizations?)\s+(?:were|was|are)\s+written)\b",
    re.I,
)


def classify_ai_uses(quote: str | None) -> list[str]:
    """Returns sorted canonical AI use labels present in `quote` (negation-aware)."""
    text = (quote or "").strip()
    if not text:
        return []
    clauses = _positive_clauses(text)
    if not clauses:
        return []
    joined = " ; ".join(clauses)
    found: list[str] = []
    for use in AI_USES:
        candidate = joined
        if use == "code":
            candidate = _PRODUCT_MASK_CODE.sub(" ", candidate)
        elif use == "reasoning":
            candidate = _PRODUCT_MASK_REASONING.sub(" ", candidate)
        elif use == "writing":
            candidate = _NON_PROSE_WRITING.sub(" ", candidate)
        if _USE_PATTERNS[use].search(candidate):
            found.append(use)
    return found


def needs_llm_review(quote: str | None, rule_uses: list[str]) -> bool:
    """True when a declaration quote has negation/exclusivity nuance or produced no rule match."""
    text = (quote or "").strip()
    if not text:
        return False
    # Skip boilerplate metadata-only templates that explicitly carry no task description.
    if re.match(r"^(?:models:|Text declaration:|Prepared with AI assistance\.|Produced in concert with )", text, re.I):
        return False
    if _NEEDS_LLM_HINT.search(text):
        return True
    return len(rule_uses) == 0
