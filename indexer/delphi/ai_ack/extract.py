"""Document section parsers (HTML, LaTeX, Markdown, PDF) and 3-state AI disclosure classification."""

from __future__ import annotations

import io
import logging
import re
from typing import Any, Callable

import delphi.sources as S

from .catalog import (
    AI_CONTEXT_RE,
    FAST_MODEL_PREFILTER_RE,
    NEGATION_SENTENCE_RE,
    ids_to_providers_and_labels,
    match_free_text_models,
)

FAST_NO_AI_PREFILTER_RE = re.compile(
    r"\b(?:ai|a\.i\.|llms?|large\s+language\s+models?|language\s+models?|artificial\s+intelligence|chatgpt|claude|gemini|gpt)\b",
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
    r"llms?|large[- ]language[- ]models?|ai[- ]assisted|llm[- ]assisted|ai|a\.i\.)\b",
    re.I,
)
GENERIC_AI_USAGE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?(?:\(s\))?)\s+(?:used|use|utilized|utilize|employed|employ|leveraged|consulted|relied\s+on|made\s+use\s+of|asked|guided|directed|prompted)\b|"
    r"acknowledg(?:e|es|ed|ing)\s+(?:the\s+)?(?:exploratory\s+)?use\s+of\b|"
    r"(?:assisted|helped|aided|prepared|drafted|written|edited|proofread|polished|translated|typeset|coded|implemented|checked|verified|formalized|guided)\s+(?:in\s+part\s+)?(?:by|with|using|via)\b|"
    r"(?:was|were|has\s+been|have\s+been|have\s+only\s+be(?:en)?)\s+(?:(?:solely|only|exclusively|primarily|extensively|widely|partially|occasionally)\s+)?(?:used|utilized|employed)\s+(?:(?:solely|only|exclusively|primarily|extensively|widely|partially|occasionally)\s+)?(?:to|for|in|during|throughout|as\s+(?:a\s+|an\s+)?(?:research|writing|coding|editorial|proof)\s+assistants?)\b|"
    r"(?:interactions?\s+(?:between\s+[^.;]{0,50}\s+and|with)\s+(?:a\s+|an\s+|the\s+)?(?:large[- ]language[- ]models?|llms?|ai))\b|"
    r"with\s+the\s+(?:help|assistance|aid)\s+of\b|"
    r"(?:ai|llm)\s+assistance\s+(?:was|has\s+been)\s+used\b|"
    r"(?:all\s+)?(?:ai|llm)[- ]assisted\s+(?:code|text|content|writing|editing|language|proofs?|analyses|drafts?)\b|"
    r"(?:(?:solely|only|exclusively)\s+)?for\s+(?:proofreading|copy-?editing|language\s+(?:editing|polishing|refinement|revision)|polishing|drafting|coding|formaliz\w*|checking\s+proofs|literature\s+search|brainstorming|exposition|translation\s+assistance|formatting\s+assistance|structuring\s+the\s+manuscript))\b",
    re.I,
)
BODY_GENERIC_SELF_DISCLOSURE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?(?:\(s\))?)\s+(?:used|utilized|employed|acknowledge(?:s|d)?\s+(?:the\s+)?use\s+of)\s+(?:a\s+|an\s+)?(?:generative[- ]ai(?:\s+tools?)?|ai[- ]based\s+tools?|ai\s+tools?|large\s+language\s+models?(?:\s*\(llms?\))?|llms?)\b[^.;]{0,90}\b(?:for|to|during|throughout)\s+(?:language\s+(?:editing|polishing|refinement|checking|improvement|correction|clarity)|writing|editing|polishing|refinement|proofreading|copy-?editing|formatting|drafting|typesetting|translation\s+assistance|manuscript\s+preparation)|"
    r"(?:generative[- ]ai(?:\s+tools?)?|ai[- ]based\s+tools?|ai\s+tools?|large\s+language\s+models?(?:\s*\(llms?\))?|llms?)\s+(?:was|were|has\s+been|have\s+been)\s+(?:used|utilized|employed)\s+(?:(?:solely|only|exclusively|primarily)\s+)?(?:during\s+manuscript\s+preparation|throughout\s+this\s+(?:work|paper|manuscript)|(?:to\s+assist\s+with|for)\s+(?:language\s+(?:editing|polishing|refinement|checking|improvement|correction|clarity)|writing|editing|polishing|refinement|proofreading|copy-?editing|formatting|drafting|typesetting|translation\s+assistance)))\b",
    re.I,
)
BENCHMARK_SENTENCE_RE = re.compile(
    r"\b(?:we\s+(?:evaluat(?:e|ed)|benchmark(?:ed)?|test(?:ed)?|compar(?:e|ed)|prob(?:e|ed)|prompt(?:ed)?|"
    r"fine-?tun(?:e|ed)|train(?:ed)?|distill(?:ed)?|audit(?:ed)?|red-?team(?:ed)?|assess(?:ed)?|remov(?:e|ed))\b|"
    r"(?:as\s+baselines?\b|backbone\s+llms?\b|benchmark\s+instances?\b)|"
    r"(?:dataset\b[^.;]{0,140}\b(?:all\s+)?generated\s+by\b)|"
    r"(?:outperforms?|underperforms?|surpasses?|compared\s+(?:with|to|against)|baseline(?:s)?\s+(?:include|such\s+as|in\s+)|"
    r"evaluation\s+on|benchmark\s+results?|accuracy\s+of|score(?:s|d)?\s+on|api\s+calls?\s+to\s+evaluate|"
    r"temperature\s+set\s+to|with\s+identical\s+instructions|similarity\s+scores?|"
    r"(?:et\s+al\.?|[A-Z][a-z]+\s*(?:&|and)\s*[A-Z][a-z]+)\s*(?:\[\s*\d+\s*\]|\(\s*20\d{2}[a-z]?\s*\))(?:\s*</cite>)?\s+"
    r"(?:used|use|employed|deployed|leveraged|leverage|showed|found|demonstrated|introduced|conjectured)))\b",
    re.I,
)
SKIP_TIER3_HEADING_RE = re.compile(
    r"^(?:[\dA-Z.]+\s+)?(?:related\s+work|prior\s+work|background|experiments?|experimental\s+\w+|"
    r"evaluation|benchmarks?|baselines?|comparison\s+with\b|discussion\s+of\s+other|(?:backbone\s+)?llms?(?:\s+in\s+|\s*$)|"
    r"large\s+language\s+models?(?:\s*$)|llm\s+and\s+prompting|llm-based\s+|datasets?|ai\s+for\s+|examples?)\b",
    re.I,
)
USAGE_PHRASE_RE = re.compile(
    r"\b(?:(?:we|i|the\s+authors?(?:\(s\))?)\s+(?:(?:would\s+like\s+to|wish(?:es)?\s+to|gratefully)\s+)?(?:used|utilized|employed|leveraged|consulted|relied\s+on|made\s+use\s+of|worked\s+with|collaborated\s+with|deployed|thank|thanks|acknowledge(?:s|d)?|are\s+grateful\s+to)\b|"
    r"acknowledg(?:e|es|ed|ing)\s+(?:the\s+)?(?:exploratory\s+)?use\s+of\b|"
    r"(?:has\s+been|have\s+been|was|were)\s+(?:used|utilized|employed)\s+(?:(?:solely|only|exclusively|primarily)\s+)?(?:to|for|in|during|throughout|as\s+(?:a\s+|an\s+)?(?:research|writing|coding|editorial|proof)\s+assistants?)\b|"
    r"(?:assisted|helped|aided|supported|prepared|drafted|written|authored|generated|produced|created|built|developed|constructed|synthesized|proved|proven|solved|verified|checked|formalized|edited|proofread|polished|translated|typeset|coded|implemented|discovered|found|curated|directed|conducted|performed|carried\s+out|powered)\s+(?:in\s+part\s+)?(?:by|with|using|via|through|upon|in\s+(?:the\s+)?(?:preparation|writing|drafting|proving|proof|development|editing|formalization))\b|"
    r"(?:useful\s+)?(?:conversations?|dialogues?)\s+with\b|"
    r"(?:papers?|proofs?|disproofs?|results?|manuscripts?|work|formalizations?|solutions?|responses?|excerpts?)\s+(?:by|from|attributed\s+to)\b|"
    r"attributed\s+to\b|"
    r"(?:assistance|help|aid|support|contribution|input|suggestions?|feedback|collaboration)\s+(?:from|of|by)\b|"
    r"(?:use|usage|utilization|employment|role)\s+of\s+(?:generative[- ])?(?:ai|llms?|large[- ]language[- ]models?|chatgpt|gpt|claude|gemini|codex|deepseek|grok|kimi|qwen|glm|minimax|copilot)|"
    r"ai[- ]assisted|ai[- ]generated|with\s+the\s+(?:help|assistance|aid)\s+of|in\s+preparing\s+this\s+(?:paper|manuscript|work|article|note|proof)|"
    r"for\s+(?:proofreading|copy-?editing|language\s+(?:editing|polishing|refinement|revision)|polishing|drafting|coding|code\s+generation|formaliz\w*|checking\s+proofs|literature\s+search|brainstorming|exposition|editing\s+this\s+paper|symbolic\s+analysis))\b",
    re.I,
)
FUNDING_ONLY_RE = re.compile(
    r"\b(?:funded\s+by|financial\s+support|grant\s+(?:no\.?|number|#)?|fellowship|scholarship|research\s+award|gift\s+from|"
    r"supported\s+in\s+part\s+by\s+(?:a\s+)?(?:google|openai|anthropic|meta)\s+(?:grant|fellowship|award|gift|faculty))\b",
    re.I,
)
AI_HEADING_RE = re.compile(
    r"^(?:(?:appendix\s+)?[IVX\dA-Z.]+[:.\s]+)?(?:(?:acknowledg(?:e)?ments?|author\s+contributions?)\s*(?:[:—–-]|and|of)\s*)?(?:on\s+the\s+)?(?:"
    r"(?:declaration\s+(?:of|on)\s+(?:the\s+)?(?:use\s+of\s+)?|statement\s+(?:of|on)\s+(?:the\s+)?(?:use\s+of\s+)?|disclosure\s+(?:of|on)\s+(?:the\s+)?(?:use\s+of\s+)?|note\s+on\s+(?:the\s+)?(?:use\s+of\s+)?|use\s+of\s+|role\s+of\s+)"
    r"(?:generative[- ])?(?:ai|a\.i\.|artificial\s+intelligence|llms?|large[- ]language[- ]models?|ai[- ]assisted|ai[- ]generated)(?:\s*\((?:ai|llms?|generative[- ]ai)\))?"
    r"(?:[- ](?:and\s+(?:llm|ai[- ]assisted)\s+)?(?:usage|use|assistance|disclosure|statement|declaration|disclaimer|methodology|preparation|content|tools?|models?|technologies?|contributions?|compliant\s+acknowledg(?:e)?ments?|acknowledg(?:e)?ments?|attribution|policy|provenance|note)){0,3}"
    r"(?:\s+(?:in|for)\s+(?:this\s+(?:work|paper|manuscript)|the\s+(?:writing|manuscript(?:\s+preparation)?|research)\s+process|scientific\s+writing))?|"
    r"(?:generative[- ])?(?:ai|a\.i\.|artificial\s+intelligence|llms?|large[- ]language[- ]models?|ai[- ]assisted|ai[- ]generated)(?:\s*\((?:ai|llms?|generative[- ]ai)\))?"
    r"(?:[- ](?:and\s+(?:llm|ai[- ]assisted)\s+)?(?:usage|use|assistance|disclosure|statement|declaration|disclaimer|methodology|preparation|content|tools?|contributions?|compliant\s+acknowledg(?:e)?ments?|acknowledg(?:e)?ments?|attribution|policy|provenance|note)){1,3}"
    r"(?:\s+(?:in|for)\s+(?:this\s+(?:work|paper|manuscript)|the\s+(?:writing|manuscript(?:\s+preparation)?|research)\s+process|scientific\s+writing))?|"
    r"(?:generative[- ])?(?:ai|a\.i\.)|"
    r"(?:ai|tool)\s+(?:and\s+(?:tool|software|computational(?:\s+resource)?)\s+)?disclosure(?:\s*(?:&|and)\s*code\s+availability)?"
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

_ML_BODY_USAGE_RE = re.compile(
    r"\b(?:in\s+preparing\s+this|in\s+writing\s+this|to\s+(?:proofread|copy-?edit|polish|draft|format|typeset)|"
    r"ai\s+disclosure|use\s+of\s+(?:ai|llms?)|assisted\s+in\s+(?:writing|drafting|proofreading|formaliz\w*))\b",
    re.I,
)
_ML_MANUSCRIPT_PREP_RE = re.compile(
    r"\b(?:manuscript|proofread\w*|copy-?edit\w*|language\s+(?:editing|polishing|refinement)|formatting\s+assistance|typeset\w*)\b",
    re.I,
)
_PARTIAL_NEGATION_RE = re.compile(
    r"\b(?:most\s+(?:of\s+the\s+)?(?:results|proofs|sections)|after\s+[^.;]{0,80}\b(?:generated|produced|solved|proved))\b",
    re.I,
)


def split_sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", clean)
    return [p.strip() for p in parts if p.strip()]


def best_quote_by_predicate(paragraph: str, pred: Callable[[str], bool], max_chars: int = 520) -> str:
    sents = split_sentences(paragraph)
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


def best_quote(paragraph: str, max_chars: int = 520) -> str:
    return best_quote_by_predicate(paragraph, lambda sent: bool(match_free_text_models(sent)[0]), max_chars=max_chars)


def strip_html_bib(page_html: str) -> str:
    s = re.sub(r"<(script|style|nav|header|footer|noscript)\b[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)
    s = re.sub(r'<section\b[^>]*class="[^"]*ltx_bibliography[^"]*"[^>]*>.*?</section>', " ", s, flags=re.S | re.I)
    s = re.sub(r'<ul\b[^>]*class="[^"]*ltx_biblist[^"]*"[^>]*>.*?</ul>', " ", s, flags=re.S | re.I)
    s = re.sub(r'<ol\b[^>]*class="[^"]*ltx_biblist[^"]*"[^>]*>.*?</ol>', " ", s, flags=re.S | re.I)
    return s


_SPAN_TOKEN_RE = re.compile(r"<span\b[^>]*>|</span>", re.I)
_LTX_P_OPEN_RE = re.compile(r'<span\b[^>]*class="[^"]*\bltx_p\b[^"]*"[^>]*>', re.I)


def _extract_ltx_p_blocks(html_text: str) -> list[str]:
    """Extracts complete balanced inner HTML of LaTeXML <span class='ltx_p'> blocks (e.g. framed callout boxes)."""
    out: list[str] = []
    pos = 0
    while m := _LTX_P_OPEN_RE.search(html_text, pos):
        depth = 1
        start = m.end()
        end = -1
        for tok in _SPAN_TOKEN_RE.finditer(html_text, start):
            if tok.group(0).startswith("</"):
                depth -= 1
                if depth == 0:
                    end = tok.start()
                    pos = tok.end()
                    break
            else:
                depth += 1
        if end == -1:
            break
        out.append(html_text[start:end])
    return out


def html_to_sections(page_html: str) -> list[tuple[str, str]]:
    cleaned = strip_html_bib(page_html)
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
        for blk in _extract_ltx_p_blocks(body_html):
            txt = S.clean(blk)
            if txt:
                paras.append(txt)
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

    for blk in _extract_ltx_p_blocks(cleaned):
        lm = re.match(r"\s*<(?:span|b|strong)\b[^>]*>(.*?)</(?:span|b|strong)>(.*)$", blk, re.S | re.I)
        if not lm:
            continue
        lead = S.clean(lm.group(1)).rstrip(".:")
        if AI_HEADING_RE.match(lead) or ACK_HEADING_RE.match(lead):
            rest = S.clean(lm.group(2)).lstrip(":—–- ")
            if rest:
                sections.append((lead, rest))

    return sections


def tex_to_plain(tex: str) -> str:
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
        body = tex_to_plain(m.group(2))
        if body:
            sections.append(("Acknowledgements", body))
    for m in re.finditer(r"\\acks\{((?:[^{}]|\{[^{}]*\})*)\}", s, re.S | re.I):
        body = tex_to_plain(m.group(1))
        if body:
            sections.append(("Acknowledgements", body))
    for m in re.finditer(r"\\thanks\{((?:[^{}]|\{[^{}]*\})*)\}", s, re.S | re.I):
        body = tex_to_plain(m.group(1))
        if body:
            sections.append(("Acknowledgements", body))
    for m in re.finditer(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", s, re.S | re.I):
        body = tex_to_plain(m.group(1))
        if body:
            sections.append(("Abstract", body))

    sec_pat = re.compile(r"\\(?:section|subsection|subsubsection|paragraph)\*?(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}", re.S)
    matches = list(sec_pat.finditer(s))
    for idx, m in enumerate(matches):
        heading = tex_to_plain(m.group(1)).strip().rstrip(".:")
        if BIB_HEADING_RE.match(heading):
            continue
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(s)
        body = tex_to_plain(s[start:end])
        if body:
            sections.append((heading, body))

    if not sections:
        plain = tex_to_plain(s)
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


def extract_pdf_ack(pdf_bytes: bytes, *, is_ml_paper: bool = False) -> dict[str, Any] | None:
    """Checks the title page and last 3 pages of a PDF for explicit AI acknowledgements."""
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
        logging.getLogger("pypdf").setLevel(logging.ERROR)
    except ImportError:
        return None
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        n = len(reader.pages)
        idxs = sorted({0, min(1, n - 1), max(0, n - 3), max(0, n - 2), max(0, n - 1)})
        text = "\n\n".join((reader.pages[i].extract_text() or "") for i in idxs if i < n)
    except Exception:
        return None
    if not text.strip():
        return None
    ref = re.search(r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)\s*$", text)
    if ref:
        tail = text[ref.end() :]
        post_ack = re.search(r"(?im)^\s*(?:acknowledg(?:e)?ments?|ai\s+(?:disclosure|usage|statement)|use\s+of\s+ai)\b", tail)
        text = text[: ref.start()] + ("\n\n" + tail[post_ack.start() :] if post_ack else "")
    sections: list[tuple[str, str]] = []
    hdr = re.compile(r"(?im)^(?:\d+\.?\s+)?(acknowledg(?:e)?ments?|ai\s+(?:disclosure|usage|assistance|statement)|use\s+of\s+ai|author\s+contributions?|provenance)\s*[:.]?\s*$")
    matches = list(hdr.finditer(text))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append((m.group(1).strip(), text[start:end]))
    sections.append(("PDF", text))
    return extract_disclosure_from_sections(sections, is_ml_paper=is_ml_paper, allow_body_fallback=True)


def _iter_tiered_sections(
    sections: list[tuple[str, str]], *, allow_body_fallback: bool
) -> list[tuple[int, str, str]]:
    """Orders sections into priority tiers: 1=AI disclosure, 2=Acknowledgements, 3=Paper body."""
    t1 = [(1, h, b) for h, b in sections if h and AI_HEADING_RE.match(h)]
    t2 = [(2, h, b) for h, b in sections if h and ACK_HEADING_RE.match(h) and not AI_HEADING_RE.match(h)]
    if not allow_body_fallback:
        return t1 + t2
    t3 = [(3, h or "Paper text", b) for h, b in sections if not (h and (AI_HEADING_RE.match(h) or ACK_HEADING_RE.match(h)))]
    return t1 + t2 + t3


def _strip_negated_clause(sent: str) -> str | None:
    """Preserves positive clauses in compound sentences like 'No AI was used except Gemini and Claude'."""
    neg_m = NEGATION_SENTENCE_RE.search(sent)
    if not neg_m:
        return sent
    if exc_m := SCOPED_EXCEPTION_RE.search(sent, neg_m.end()):
        sent = sent[exc_m.end() :].strip()
    elif neg_m.start() > 10:
        sent = sent[: neg_m.start()].strip()
    else:
        return None
    if len(sent) < 6 or NEGATION_SENTENCE_RE.search(sent):
        return None
    return sent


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
            for sent in split_sentences(para):
                cleaned = _strip_negated_clause(sent)
                if not cleaned:
                    continue
                if tier >= 3 and BENCHMARK_SENTENCE_RE.search(cleaned):
                    continue
                if tier == 2 and FUNDING_ONLY_RE.search(cleaned) and not USAGE_PHRASE_RE.search(cleaned):
                    continue
                valid_sents.append(cleaned)
            if not valid_sents:
                continue
            joined = " ".join(valid_sents)
            if require_usage and not USAGE_PHRASE_RE.search(joined):
                continue
            provs, mids, _ = match_free_text_models(joined, force_ai_ctx=para_ai_ctx)
            if not provs:
                continue
            if tier >= 3 and is_ml_paper and not _ML_BODY_USAGE_RE.search(joined):
                continue
            if tier <= 2 or best_tier >= 3:
                all_mids.extend(mids)
                if tier < best_tier or not best_quote:
                    best_tier = tier
                    best_section = heading or ("AI Disclosure" if tier == 1 else "Acknowledgements")
                    best_quote = best_quote_by_predicate(
                        joined,
                        lambda s: bool(match_free_text_models(s, force_ai_ctx=para_ai_ctx)[0]),
                    )

    tiered = _iter_tiered_sections(sections, allow_body_fallback=allow_body_fallback)
    for tier, heading, body in tiered:
        if tier <= 2:
            _consider(tier, heading, body, require_usage=False)
    if not all_mids:
        for tier, heading, body in tiered:
            if tier == 3:
                if heading and SKIP_TIER3_HEADING_RE.match(heading) and not MANUSCRIPT_PREP_RE.search(body):
                    continue
                _consider(tier, heading, body, require_usage=True)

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


def _find_generic_positive(sections: list[tuple[str, str]]) -> dict[str, Any] | None:
    for tier, heading, body in _iter_tiered_sections(sections, allow_body_fallback=False):
        for para in re.split(r"\n{2,}", body):
            para = para.strip()
            if len(para) < 12:
                continue
            valid_sents = [
                sent for sent in split_sentences(para)
                if not NEGATION_SENTENCE_RE.search(sent)
                and not BENCHMARK_SENTENCE_RE.search(sent)
                and not (FUNDING_ONLY_RE.search(sent) and not GENERIC_AI_USAGE_RE.search(sent))
            ]
            if not valid_sents:
                continue
            joined = " ".join(valid_sents)
            if any(GENERIC_AI_TERM_RE.search(s) and GENERIC_AI_USAGE_RE.search(s) for s in valid_sents):
                quote = best_quote_by_predicate(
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
    return None


def _find_body_generic_positive(sections: list[tuple[str, str]], *, is_ml_paper: bool) -> dict[str, Any] | None:
    """Strict manuscript-preparation generic AI self-disclosure in body sections (e.g. unheaded Author Contributions / Notes)."""
    for tier, heading, body in _iter_tiered_sections(sections, allow_body_fallback=True):
        if tier < 3:
            continue
        if heading and SKIP_TIER3_HEADING_RE.match(heading) and not MANUSCRIPT_PREP_RE.search(body):
            continue
        for para in re.split(r"\n{2,}", body):
            para = para.strip()
            if len(para) < 20 or not FAST_NO_AI_PREFILTER_RE.search(para):
                continue
            hit_sents = [
                sent for sent in split_sentences(para)
                if BODY_GENERIC_SELF_DISCLOSURE_RE.search(sent)
                and not NEGATION_SENTENCE_RE.search(sent)
                and not BENCHMARK_SENTENCE_RE.search(sent)
                and (
                    not is_ml_paper
                    or bool(MANUSCRIPT_PREP_RE.search(sent) or _ML_MANUSCRIPT_PREP_RE.search(sent))
                )
            ]
            if hit_sents:
                quote = best_quote_by_predicate(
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
    return None


def _is_whole_work_negation(sent: str) -> bool:
    return bool(
        NEGATION_SENTENCE_RE.search(sent)
        and not SCOPED_EXCEPTION_RE.search(sent)
        and not (NARROW_TASK_ONLY_RE.search(sent) and not WHOLE_WORK_NEGATION_SCOPE_RE.search(sent))
    )


def _find_explicit_none(tier: int, heading: str, body: str) -> dict[str, Any] | None:
    if tier > 1 and not FAST_NO_AI_PREFILTER_RE.search(body):
        return None
    for s in split_sentences(body):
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
        if SCOPED_EXCEPTION_RE.search(para) or _PARTIAL_NEGATION_RE.search(para):
            continue
        neg_sents = [sent for sent in split_sentences(para) if _is_whole_work_negation(sent)]
        if not neg_sents:
            continue
        if tier == 3 and not any(MANUSCRIPT_PREP_RE.search(s) for s in neg_sents):
            continue
        quote = best_quote_by_predicate(
            para,
            lambda sent: _is_whole_work_negation(sent) and (tier < 3 or bool(MANUSCRIPT_PREP_RE.search(sent))),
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


def extract_disclosure_from_sections(
    sections: list[tuple[str, str]],
    *,
    is_ml_paper: bool = False,
    allow_body_fallback: bool = True,
) -> dict[str, Any] | None:
    """Classifies inspected document sections into a 3-state AI disclosure:
    'declared', 'explicit_none', or 'none_found' (or None if sections are empty)."""
    if not any((body or "").strip() for _, body in sections):
        return None

    if pos := extract_from_sections(sections, is_ml_paper=is_ml_paper, allow_body_fallback=allow_body_fallback):
        return {"ai_disclosure": "declared", **pos}

    if generic := _find_generic_positive(sections):
        return generic

    if allow_body_fallback:
        if body_generic := _find_body_generic_positive(sections, is_ml_paper=is_ml_paper):
            return body_generic

    for tier, heading, body in _iter_tiered_sections(sections, allow_body_fallback=allow_body_fallback):
        if hit := _find_explicit_none(tier, heading, body):
            return hit

    return {"ai_disclosure": "none_found", "ai_providers": [], "ai_model_ids": [], "ai_models": []}


def extract_from_plain_text(
    text: str,
    *,
    section: str = "Provenance",
    require_usage: bool = False,
) -> dict[str, Any] | None:
    if not text or not text.strip():
        return None
    valid_sents = [s for s in split_sentences(text) if not NEGATION_SENTENCE_RE.search(s)]
    joined = " ".join(valid_sents)
    if not joined:
        return None
    if require_usage and not USAGE_PHRASE_RE.search(joined):
        return None
    provs, mids, labels = match_free_text_models(joined)
    if not provs:
        return None
    return {
        "ai_providers": provs,
        "ai_model_ids": mids[:16],
        "ai_models": labels[:16],
        "quote": best_quote(joined),
        "section": section,
    }
