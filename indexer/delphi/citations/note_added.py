"""Deterministic extraction, resolution, and backfill of "Note added" sections across Delphi."""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

import delphi.core as CC
import delphi.sources as S
import delphi.sources.base as SB
from delphi.core import schema
from delphi.core.openalex import openalex_arxiv_id, openalex_works_url

NOTE_ADDED_REF_INDEX_BASE = 900_000
MAX_NOTE_CHARS = 800
MAX_RESPONSE_TEXT_CHARS = 500
INSPIRE_LIT = "https://inspirehep.net/api/literature"

INSPIRE_NOTE_ADDED_QUERIES: tuple[str, ...] = (
    'ft "note added"',
    'ft "note added in proof"',
    'ft "note added after"',
    'ft "while preparing this manuscript"',
    'ft "after the completion of this work"',
)

OPENALEX_NOTE_ADDED_QUERIES: tuple[str, ...] = (
    '"note added"',
    '"note added in proof"',
    '"note on concurrent work"',
    '"note on related work"',
    '"note on independent work"',
    '"note on subsequent work"',
)

# Fast byte/string prefilter so scanning thousands of cached HTML files skips ~97% immediately.
_HTML_PREFILTER_RE = re.compile(
    rb"note\s+added|added\s+in\s+proof|"
    rb"note\s+on\s+(?:related|concurrent|independent|subsequent)\s+work|"
    rb"author(?:'s|s'|\xe2\x80\x99s|s\xe2\x80\x99)?\s+comments?",
    re.I,
)

# Heading pattern (matched against cleaned heading text with leading section numbers stripped).
_LEADING_SEC_NUM_RE = re.compile(
    r"^(?:appendix\s+)?(?:[IVX]+|\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)[.:)\s]+\s*",
    re.I,
)
NOTE_HEADING_RE = re.compile(
    r"^(?:"
    r"note\s+added(?:\s+(?:in\s+proof|in\s+revision|after\s+[^.;]{1,60}|upon\s+[^.;]{1,60}|during\s+[^.;]{1,60}|"
    r"following\s+[^.;]{1,60}|since\s+[^.;]{1,60}|prior\s+to\s+[^.;]{1,60}|on\s+[^.;]{1,60}|to\s+[^.;]{1,40}))?"
    r"|added\s+in\s+proof"
    r"|note\s+on\s+(?:related|concurrent|independent|subsequent)\s+work"
    r"|author(?:'s|s'|’s|s’)?\s+comments?"
    r")[\s.:;—–-]*$",
    re.I,
)

# Lead-in label inside a paragraph (bold/italic span or plain-text prefix).
_NOTE_LEAD_LABEL_CORE = (
    r"(?:note\s+added(?:\s+(?:in\s+proof|in\s+revision|after\s+[^.:;—–-]{1,60}|upon\s+[^.:;—–-]{1,60}|"
    r"during\s+[^.:;—–-]{1,60}|following\s+[^.:;—–-]{1,60}|since\s+[^.:;—–-]{1,60}|prior\s+to\s+[^.:;—–-]{1,60}))?"
    r"|added\s+in\s+proof"
    r"|note\s+on\s+(?:related|concurrent|independent|subsequent)\s+work"
    r"|author(?:'s|s'|’s|s’)?\s+comments?)"
)
_STYLED_LEAD_IN_RE = re.compile(
    r"^\s*(?:<span\b[^>]*class=[\"'][^\"']*ltx_tag[^\"']*[\"'][^>]*>.*?</span>\s*)?"
    r"<(span|strong|b|em|i)\b([^>]*)>\s*(" + _NOTE_LEAD_LABEL_CORE + r"[\s.:;—–-]*)\s*</\1>[\s.:;—–-]*",
    re.S | re.I,
)
_PLAIN_LEAD_IN_RE = re.compile(
    r"^\s*(" + _NOTE_LEAD_LABEL_CORE + r")\s*(?:[:;—–-]+|\.(?=\s|$))\s*",
    re.I,
)
_STYLED_HINT_RE = re.compile(r"ltx_font_(?:bold|italic)|ltx_title", re.I)

# Abstract patterns.
_ABSTRACT_BRACKET_OPEN_RE = re.compile(
    r"\[\s*(note\s+added(?:\s+(?:in\s+proof|in\s+revision|after|upon|during|following|since|prior\s+to)[^:.\]]{0,50})?"
    r"|added\s+in\s+proof|note\s+on\s+related\s+work)\s*[:.—–-]?\s*",
    re.I,
)
_ABSTRACT_INLINE_RE = re.compile(
    r"(?:^|(?<=[.!?\n]\s)|(?<=\n))\s*(" + _NOTE_LEAD_LABEL_CORE + r")\s*(?:[:;—–-]+|\.)\s+(.+)",
    re.S | re.I,
)

# Bibliography item parsing in LaTeXML HTML.
_LTX_BIBITEM_OPEN_RE = re.compile(r"<li\b([^>]*\bltx_bibitem\b[^>]*)>", re.I)
_ID_ATTR_RE = re.compile(r'\bid=["\']([^"\']+)["\']', re.I)
_HREF_ATTR_RE = re.compile(r'\bhref=["\']([^"\']+)["\']', re.I)
_HEADING_RE = re.compile(r"<(h[2-6])\b[^>]*>(.*?)</\1>", re.S | re.I)
_PARA_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
_NEXT_HEADING_RE = re.compile(r"<h[2-6]\b|<section\b", re.I)
_LTX_TAG_SPAN_RE = re.compile(r"<span\b[^>]*class=[\"'][^\"']*ltx_tag[^\"']*[\"'][^>]*>.*?</span>", re.S | re.I)

# Inline lab / preprint identifiers in free text and URLs.
_OPENAI_MATH_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:github\.com|raw\.githubusercontent\.com)/openai/math/[^\s\"'<>)\],;]+",
    re.I,
)
_ANTHROPIC_CRYPTO_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:github\.com|raw\.githubusercontent\.com)/anthropics/crypto-notes/[^\s\"'<>)\],;]+",
    re.I,
)

# Conservative stance patterns.
_NEGATED_QUESTION_RE = re.compile(
    r"\b(?:no|without(?:\s+any)?|free\s+of|found\s+no|neither)\s+"
    r"(?:discrepanc\w*|errors?|flaws?|gaps?|mistakes?|bugs?|issues?|inconsistenc\w*|contradictions?)\b"
    r"|\bdoes\s+not\s+(?:affect|contradict|conflict\s+with|disagree\s+with)\b"
    r"|\bnot\s+(?:a\s+flaw|an\s+error|inconsistent)\b",
    re.I,
)
_QUESTION_RE = re.compile(
    r"\b(?:discrepanc(?:y|ies)|counterexamples?|erroneous|subtle\s+(?:bug|error|flaw|gap|issue)|"
    r"(?:major|serious|minor|critical|technical|proof)?\s*(?:error|flaw|gap|mistake|bug)\s+in\b|"
    r"incomplete\s+proof|fails?\s+to\s+(?:prove|hold|establish|account|converge)|"
    r"contradicts?|inconsistent\s+with|conflicts?\s+with|disagrees?\s+with|"
    r"incorrect(?:ly)?\s+(?:claim|state|bound|proof|result|assumed)|"
    r"not\s+valid|invalidates?|priority\s+(?:claim|issue|dispute)|"
    r"we\s+(?:note|point\s+out|find|identify)\s+(?:a|an|that)\s+(?:gap|error|flaw|mistake|issue|discrepancy|bug)|"
    r"should\s+have\s+cited|overlooked\s+(?:our|the|an\s+earlier)|missed\s+citing)\b",
    re.I,
)
_NEGATED_CONFIRM_RE = re.compile(
    r"\b(?:do|does|did)\s+not\s+(?:agree|confirm|match|corroborate|reproduce|recover)\b"
    r"|\bnot\s+(?:consistent\s+with|in\s+agreement\s+with)\b",
    re.I,
)
_CONFIRM_RE = re.compile(
    r"\b(?:agrees?\s+with|in\s+(?:full\s+|complete\s+)?agreement\s+with|"
    r"independently\s+(?:prov(?:e|ed|es|en)|verif(?:y|ied|ies)|establish(?:ed|es)?|deriv(?:e|ed|es)|"
    r"obtain(?:ed|s)?|show(?:ed|n|s)?|demonstrat(?:e|ed|es)|construct(?:ed|s)?|reach(?:ed|es)?|find|found|comput(?:e|ed|es))|"
    r"also\s+(?:prov(?:e|ed|es|en)|obtain(?:ed|s)?|establish(?:ed|es)?|deriv(?:e|ed|es)|confirm(?:ed|s)?|verif(?:y|ied|ies)|found|show(?:ed|n|s)?)|"
    r"confirm(?:s|ed|ing)?\s+(?:our|the|their|this|these|an|that)|"
    r"consistent\s+with\s+(?:our|the|their|this|these|that)|"
    r"matches?\s+(?:our|the|their)|corroborat(?:e|es|ed|ing)|"
    r"reproduces?\s+(?:our|the)|recovers?\s+(?:our|the)|"
    r"same\s+(?:result|bound|theorem|conclusion|answer|scaling|exponent|rate)s?)\b",
    re.I,
)
# Directional extends: only when the citing work explicitly states it extends/generalizes/improves on the cited work.
_EXTEND_RE = re.compile(
    r"\b(?:we\s+(?:also\s+|further\s+|here\s+)?(?:extend|generalize|improve\s+(?:upon|on)|sharpen|refine|build\s+(?:upon|on)|subsume)"
    r"|(?:our|this)\s+(?:work|paper|note|manuscript|result|results|theorem|theorems|method|proof|approach|construction|bound|bounds|analysis)\s+"
    r"(?:also\s+|further\s+)?(?:extends?|generalizes?|improves?\s+(?:upon|on)|sharpens?|refines?|builds?\s+(?:upon|on)|subsumes?))\b",
    re.I,
)

# Tags whose entire balanced subtree should be removed before scanning for "Note added" sections.
_STRIP_TAG_OPEN_RE = re.compile(
    r"<(script|style|nav|section|div|ol|ul)\b([^>]*)>",
    re.I,
)
_SKIP_CLASS_RE = re.compile(r"\b(?:ltx_TOC|ltx_tocentry|ltx_bibliography)\b", re.I)
_SKIP_ID_RE = re.compile(r'\bid=["\'](?:bib|bibliography)["\']', re.I)


def _find_matching_close(doc: str, open_end: int, tag_name: str) -> int:
    """Finds the end offset (right after `</tag_name>`) matching an already-opened tag."""
    pattern = re.compile(rf"<(/?){re.escape(tag_name)}\b[^>]*>", re.I)
    depth = 1
    for m in pattern.finditer(doc, open_end):
        if m.group(1):
            depth -= 1
            if depth == 0:
                return m.end()
        elif not m.group(0).rstrip().endswith("/>"):
            depth += 1
    return len(doc)


def _strip_ignored_regions(doc: str) -> str:
    """Removes script, style, nav, TOC, and bibliography subtrees without breaking character offsets of siblings."""
    out: list[str] = []
    pos = 0
    while True:
        m = _STRIP_TAG_OPEN_RE.search(doc, pos)
        if not m:
            out.append(doc[pos:])
            break
        tag = m.group(1).lower()
        attrs = m.group(2)
        should_strip = (
            tag in ("script", "style", "nav")
            or bool(_SKIP_CLASS_RE.search(attrs))
            or (tag == "section" and bool(_SKIP_ID_RE.search(attrs)))
        )
        if not should_strip:
            out.append(doc[pos : m.end()])
            pos = m.end()
            continue
        out.append(doc[pos : m.start()])
        close_end = _find_matching_close(doc, m.end(), tag)
        # Keep a newline sentinel so adjacent blocks don't fuse together.
        out.append("\n")
        pos = close_end
    return "".join(out)


def _clean_ltx_text(fragment: str) -> str:
    """Converts a LaTeXML HTML fragment into readable plain text, avoiding doubled MathML+TeX annotations."""
    # Prefer readable TeX annotation inside <math> elements over concatenated MathML tokens.
    def _math_repl(m: re.Match[str]) -> str:
        inner = m.group(1)
        ann = re.search(r'<annotation\b[^>]*encoding=["\']application/x-tex["\'][^>]*>(.*?)</annotation>', inner, re.S | re.I)
        if ann:
            return " " + html.unescape(ann.group(1)).strip() + " "
        return " " + re.sub(r"<annotation[^>]*>.*?</annotation>", " ", inner, flags=re.S | re.I) + " "

    cleaned = re.sub(r"<math\b[^>]*>(.*?)</math>", _math_repl, fragment, flags=re.S | re.I)
    cleaned = re.sub(r"<(?:script|style)[^>]*>.*?</(?:script|style)>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<br\s*/?>", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"</p>\s*<p\b[^>]*>", " ", cleaned, flags=re.I)
    cleaned = CC.clean_html_text(cleaned)
    # Normalize odd spacing before punctuation left by tag removal (e.g. "Ref. [1]" or "Eq. (2)").
    cleaned = re.sub(r"\s+([,.;:?!])", r"\1", cleaned)
    cleaned = re.sub(r"\(\s+", "(", cleaned)
    cleaned = re.sub(r"\s+\)", ")", cleaned)
    return cleaned.strip()


def _truncate_note(text: str, limit: int = MAX_NOTE_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-—–")
    return (cut or text[:limit]).rstrip() + "…"


def _parse_bib_map(page_html: str) -> dict[str, dict[str, Any]]:
    """Maps every `<li id="bib..." class="ltx_bibitem">` ID to its cleaned text and href URLs."""
    bib_map: dict[str, dict[str, Any]] = {}
    for m in _LTX_BIBITEM_OPEN_RE.finditer(page_html):
        attrs = m.group(1)
        id_m = _ID_ATTR_RE.search(attrs)
        if not id_m:
            continue
        bid = html.unescape(id_m.group(1)).strip()
        close_end = _find_matching_close(page_html, m.end(), "li")
        body_html = page_html[m.end() : close_end]
        raw_text = _clean_ltx_text(body_html)
        if not raw_text:
            continue
        urls: list[str] = []
        seen_u: set[str] = set()
        for href in _HREF_ATTR_RE.findall(body_html):
            u = CC.clean_url(html.unescape(href))
            if u and u not in seen_u:
                seen_u.add(u)
                urls.append(u)
        for u in CC.extract_urls(raw_text):
            if u not in seen_u:
                seen_u.add(u)
                urls.append(u)
        bib_map[bid] = {"id": bid, "raw_text": raw_text[:1400], "urls": urls}
    return bib_map


def _extract_inline_urls_and_ids(block_html: str, block_text: str) -> tuple[list[str], list[str]]:
    """Collects deduplicated external URLs and canonical inline record IDs from a note block."""
    inline_urls: list[str] = []
    seen_u: set[str] = set()

    def _add_url(raw_u: str | None) -> None:
        u = CC.clean_url(html.unescape(raw_u or ""))
        if u and u not in seen_u:
            seen_u.add(u)
            inline_urls.append(u)

    for href in _HREF_ATTR_RE.findall(block_html):
        h = html.unescape(href).strip()
        if h.startswith(("http://", "https://")):
            _add_url(h)
    for u in CC.extract_urls(block_text):
        _add_url(u)
    for pat in (_OPENAI_MATH_URL_RE, _ANTHROPIC_CRYPTO_URL_RE):
        for m in pat.finditer(block_text):
            _add_url(m.group(0))

    inline_ids: list[str] = []
    seen_id: set[str] = set()

    def _add_id(rid: str | None) -> None:
        if rid and rid not in seen_id:
            seen_id.add(rid)
            inline_ids.append(rid)

    blob = " ".join([*inline_urls, block_text])
    for m in CC.HEX_RE.finditer(blob):
        _add_id(f"hexagon/{CC.strip_ver(m.group(1))}")
    for m in CC.AIXIV_ONLINE_RE.finditer(blob):
        _add_id(f"aixiv-online/{CC.strip_ver(m.group(1))}")
    for m in CC.IACR_RE.finditer(blob):
        _add_id(f"iacr/{m.group(1).replace('/', '__')}")
    for m in CC.ARXIV_RE.finditer(blob):
        _add_id(f"arxiv/{CC.strip_ver(m.group(1))}")
    for m in CC.PALOMAR_RE.finditer(blob):
        _add_id(f"palomar/{m.group(1)}")
    for m in CC.APP_RE.finditer(blob):
        _add_id(f"app/{m.group(1)}")
    for m in CC.DOI_RE.finditer(blob):
        d = m.group(1).rstrip(".,;)").lower()
        if d.startswith("10.48550/arxiv."):
            _add_id(f"arxiv/{CC.strip_ver(d.split('arxiv.', 1)[1])}")
        else:
            _add_id(f"doi/{d.replace('/', '__')}")

    return inline_urls, inline_ids


def _extract_bib_refs(block_html: str, bib_map: dict[str, dict[str, Any]]) -> tuple[list[str], list[dict[str, Any]]]:
    """Extracts ordered `#bib...` anchor IDs cited in a note block and maps them to their bibitem records."""
    bib_ids: list[str] = []
    bib_items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for href in _HREF_ATTR_RE.findall(block_html):
        h = html.unescape(href).strip()
        if not h.startswith("#"):
            continue
        target = urllib.parse.unquote(h[1:]).strip()
        if not target or target in seen:
            continue
        if target in bib_map:
            seen.add(target)
            bib_ids.append(target)
            bib_items.append(bib_map[target])
        elif target.lower().startswith("bib"):
            seen.add(target)
            bib_ids.append(target)
    return bib_ids, bib_items


def _normalize_heading_label(heading_html: str) -> str:
    stripped = _LTX_TAG_SPAN_RE.sub(" ", heading_html)
    txt = _clean_ltx_text(stripped)
    txt = _LEADING_SEC_NUM_RE.sub("", txt).strip()
    return txt


def _build_note_record(
    *,
    heading: str,
    body_html: str,
    body_text: str,
    bib_map: dict[str, dict[str, Any]],
    kind: str,
) -> dict[str, Any] | None:
    raw_body = body_text.strip(" —–-:")
    text_clean = _truncate_note(raw_body, MAX_NOTE_CHARS)
    if len(text_clean) < 25:
        return None
    bib_ids, bib_items = _extract_bib_refs(body_html, bib_map)
    inline_urls, inline_ids = _extract_inline_urls_and_ids(body_html, raw_body)
    return {
        "heading": heading.strip(" .:;,—–-"),
        "text": text_clean,
        "bib_ids": bib_ids,
        "bib_items": bib_items,
        "inline_urls": inline_urls,
        "inline_ids": inline_ids,
        "kind": kind,
    }


def _extract_section_body(stripped_html: str, heading_end: int) -> tuple[str, int]:
    """Extracts HTML immediately following a Note added heading up to the next heading or enclosing section close."""
    limit = min(len(stripped_html), heading_end + 20_000)
    window = stripped_html[heading_end:limit]
    # Stop at the next heading, nested section, or unmatched closing </section>.
    stop = len(window)
    nh = _NEXT_HEADING_RE.search(window)
    if nh:
        stop = min(stop, nh.start())
    sec_close = re.search(r"</section\b[^>]*>", window, re.I)
    if sec_close:
        stop = min(stop, sec_close.start())
    body_html = window[:stop]
    return body_html, heading_end + stop


def extract_note_added_from_html(page_html: str) -> list[dict[str, Any]]:
    """Extracts verbatim 'Note added' blocks, cited `#bib...` anchors, and inline URLs/IDs from arXiv HTML."""
    if not page_html:
        return []
    raw_bytes = page_html.encode("utf-8", "replace")
    if not _HTML_PREFILTER_RE.search(raw_bytes):
        return []

    bib_map = _parse_bib_map(page_html)
    stripped = _strip_ignored_regions(page_html)

    notes: list[dict[str, Any]] = []
    covered_spans: list[tuple[int, int]] = []
    seen_texts: set[str] = set()

    def _overlaps_covered(start: int, end: int) -> bool:
        return any(start < ce and end > cs for cs, ce in covered_spans)

    # Pass 1: Heading-delimited "Note added" sections (<h2>-<h6>).
    for hm in _HEADING_RE.finditer(stripped):
        label = _normalize_heading_label(hm.group(2))
        if not label or not NOTE_HEADING_RE.match(label):
            continue
        body_html, body_end = _extract_section_body(stripped, hm.end())
        body_text = _clean_ltx_text(body_html)
        rec = _build_note_record(
            heading=label,
            body_html=body_html,
            body_text=body_text,
            bib_map=bib_map,
            kind="section",
        )
        if not rec:
            continue
        sig = rec["text"][:160].lower()
        if sig not in seen_texts:
            seen_texts.add(sig)
            notes.append(rec)
            covered_spans.append((hm.start(), body_end))

    # Pass 2: Bold/italic/plain paragraph lead-ins ("Note added.— ...").
    for pm in _PARA_RE.finditer(stripped):
        if _overlaps_covered(pm.start(), pm.end()):
            continue
        p_inner = pm.group(1)
        # Fast inner prefilter.
        if not re.search(r"note\s+added|added\s+in\s+proof|note\s+on\s+(?:related|concurrent|independent|subsequent)\s+work|author(?:'s|s'|’s|s’)?\s+comments?", p_inner[:400], re.I):
            continue

        lead_label = ""
        body_html = ""
        sm = _STYLED_LEAD_IN_RE.match(p_inner)
        if sm:
            tag, attrs, raw_lbl = sm.group(1).lower(), sm.group(2), sm.group(3)
            if tag in ("strong", "b", "em", "i") or _STYLED_HINT_RE.search(attrs):
                lead_label = _clean_ltx_text(raw_lbl)
                body_html = p_inner[sm.end() :]
        if not lead_label:
            plain_check = _clean_ltx_text(p_inner)
            plm = _PLAIN_LEAD_IN_RE.match(plain_check)
            if plm:
                lead_label = plm.group(1)
                # Keep full paragraph HTML so we don't drop bib links, then strip the leading text label.
                body_html = p_inner
        if not lead_label:
            continue

        body_text = _clean_ltx_text(body_html)
        if body_html is p_inner:
            body_text = _PLAIN_LEAD_IN_RE.sub("", body_text, count=1).strip()

        rec = _build_note_record(
            heading=lead_label,
            body_html=body_html,
            body_text=body_text,
            bib_map=bib_map,
            kind="lead_in",
        )
        if not rec:
            continue
        sig = rec["text"][:160].lower()
        if sig not in seen_texts:
            seen_texts.add(sig)
            notes.append(rec)
            covered_spans.append((pm.start(), pm.end()))

    return notes


def extract_note_added_from_abstract(abstract: str) -> list[dict[str, Any]]:
    """Extracts `[Note added ...]` or `Note added: ...` blocks from paper abstracts/summaries."""
    if not abstract:
        return []
    text = re.sub(r"\s+", " ", abstract).strip()
    if not re.search(r"note\s+added|added\s+in\s+proof|note\s+on\s+related\s+work", text, re.I):
        return []

    notes: list[dict[str, Any]] = []
    covered: list[tuple[int, int]] = []
    seen: set[str] = set()

    for m in _ABSTRACT_BRACKET_OPEN_RE.finditer(text):
        heading = m.group(1).strip(" .:;,—–-")
        depth = 1
        end = len(text)
        for pos in range(m.end(), len(text)):
            ch = text[pos]
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    end = pos
                    break
        raw_body = text[m.end() : end].strip(" .:;,—–-")
        body = _truncate_note(raw_body, MAX_NOTE_CHARS)
        span_end = min(len(text), end + 1)
        if len(body) < 20:
            continue
        urls, ids = _extract_inline_urls_and_ids("", raw_body)
        sig = body[:140].lower()
        if sig not in seen:
            seen.add(sig)
            covered.append((m.start(), span_end))
            notes.append({
                "heading": heading,
                "text": body,
                "bib_ids": [],
                "bib_items": [],
                "inline_urls": urls,
                "inline_ids": ids,
                "kind": "abstract",
            })

    for m in _ABSTRACT_INLINE_RE.finditer(text):
        if any(m.start() < ce and m.end() > cs for cs, ce in covered):
            continue
        heading = m.group(1).strip(" .:;,—–-")
        raw_body = m.group(2).strip(" .:;,—–-")
        body = _truncate_note(raw_body, MAX_NOTE_CHARS)
        if len(body) < 20:
            continue
        urls, ids = _extract_inline_urls_and_ids("", raw_body)
        sig = body[:140].lower()
        if sig not in seen:
            seen.add(sig)
            notes.append({
                "heading": heading,
                "text": body,
                "bib_ids": [],
                "bib_items": [],
                "inline_urls": urls,
                "inline_ids": ids,
                "kind": "abstract",
            })

    return notes


def infer_note_stance(note_text: str) -> str:
    """Conservative deterministic stance classifier for a 'Note added' passage."""
    t = (note_text or "").strip()
    if not t:
        return "reacts"
    # Strip negated error/discrepancy phrases before checking questioning markers.
    sanitized_q = _NEGATED_QUESTION_RE.sub(" ", t)
    if _QUESTION_RE.search(sanitized_q):
        return "questions"
    sanitized_c = _NEGATED_CONFIRM_RE.sub(" ", t)
    if _CONFIRM_RE.search(sanitized_c):
        return "confirms"
    if _EXTEND_RE.search(t):
        return "extends"
    return "reacts"


def _resolve_against_dict(
    ref: dict[str, Any],
    lookup: dict[str, Any],
    citing_id: str,
) -> list[tuple[str, str, float]]:
    """Lightweight deterministic resolver accepting either a structured dict or a `{id: meta}` map."""
    if "resolver" in lookup and hasattr(lookup["resolver"], "resolve_all"):
        return lookup["resolver"].resolve_all(ref)

    by_id: dict[str, Any] = lookup.get("by_id") if isinstance(lookup.get("by_id"), dict) else lookup
    aliases: dict[str, str] = lookup.get("aliases") if isinstance(lookup.get("aliases"), dict) else {}
    by_url: dict[str, str] = lookup.get("by_url") if isinstance(lookup.get("by_url"), dict) else {}
    by_doi: dict[str, str] = lookup.get("by_doi") if isinstance(lookup.get("by_doi"), dict) else {}
    by_norm_title: dict[str, list[str]] = lookup.get("by_norm_title") if isinstance(lookup.get("by_norm_title"), dict) else {}

    def _canon(rid: str | None) -> str | None:
        if not rid:
            return None
        if rid in by_id:
            return rid
        mapped = aliases.get(rid)
        return mapped if mapped and mapped in by_id else None

    out: list[tuple[str, str, float]] = []
    seen: set[str] = set()

    def _push(rid: str | None, method: str, conf: float) -> None:
        c = _canon(rid)
        if c and c != citing_id and c not in seen:
            seen.add(c)
            out.append((c, method, conf))

    raw = ref.get("raw_text") or ""
    turl = ref.get("target_url")
    tid = ref.get("target_id")
    parsed = ref.get("parsed") or {}

    # 1. Explicit target_id
    _push(tid, "id", 1.0)

    # 2. URLs (exact canonical identity or source detection)
    urls = [u for u in (CC.clean_url(turl),) if u]
    for u in CC.extract_urls(raw):
        if u not in urls:
            urls.append(u)
    for u in urls:
        try:
            ident = S.identity(u)
        except ValueError:
            ident = u
        if hit := by_url.get(ident):
            _push(hit, "url", 1.0)
            continue
        try:
            src, key = S.detect(u)
            if src.name != "web":
                _push(f"{src.name}/{key}", "url", 1.0)
        except ValueError:
            pass

    # 3. Embedded canonical IDs & DOIs in raw text
    if raw:
        det_id, _, det_doi = CC.canonical_target(raw_text=raw)
        _push(det_id, "id", 1.0)
        if det_doi and (hit := by_doi.get(det_doi.lower())):
            _push(hit, "doi", 1.0)
        for m in CC.HEX_RE.finditer(raw):
            _push(f"hexagon/{CC.strip_ver(m.group(1))}", "id", 1.0)
        for m in CC.IACR_RE.finditer(raw):
            _push(f"iacr/{m.group(1).replace('/', '__')}", "id", 1.0)
        for m in CC.ARXIV_RE.finditer(raw):
            _push(f"arxiv/{CC.strip_ver(m.group(1))}", "id", 1.0)
        for m in CC.PALOMAR_RE.finditer(raw):
            _push(f"palomar/{m.group(1)}", "id", 1.0)
        for m in CC.APP_RE.finditer(raw):
            _push(f"app/{m.group(1)}", "id", 1.0)
        for m in CC.DOI_RE.finditer(raw):
            d = m.group(1).rstrip(".,;)").lower()
            if d.startswith("10.48550/arxiv."):
                _push(f"arxiv/{CC.strip_ver(d.split('arxiv.', 1)[1])}", "doi", 1.0)
            elif hit := by_doi.get(d):
                _push(hit, "doi", 1.0)

    # 4. Parsed DOI
    if doi := (parsed.get("doi") or "").lower().strip():
        if hit := by_doi.get(doi):
            _push(hit, "doi", 1.0)

    # 5. Exact unique normalized title match
    cand_title = parsed.get("title") or ""
    if not out and cand_title and by_norm_title:
        nt = CC.norm_title(cand_title)
        if len(nt) >= 18:
            hits = [h for h in by_norm_title.get(nt, []) if h != citing_id and h in by_id]
            if len(hits) == 1:
                _push(hits[0], "title_exact", 0.95)

    return out


def _resolve_targets(ref: dict[str, Any], lookup: Any, citing_id: str) -> list[tuple[str, str, float]]:
    if hasattr(lookup, "resolve_all"):
        return lookup.resolve_all(ref)
    if isinstance(lookup, dict):
        return _resolve_against_dict(ref, lookup, citing_id)
    return []


def resolve_note_references(
    note: dict[str, Any],
    *,
    lookup: Any,
    citing_id: str = "",
) -> list[dict[str, Any]]:
    """Deterministically resolves all bib items and inline URLs/IDs in a note block against indexed records."""
    stance = infer_note_stance(note.get("text") or "")
    relation = "extends" if stance == "extends" else "cites"
    if relation not in CC.VALID_RELATIONS:
        relation = "cites"

    resolved: list[dict[str, Any]] = []
    seen_targets: set[str] = set()

    def _emit(
        target_id: str,
        method: str,
        conf: float,
        *,
        raw_text: str,
        raw_target_id: str | None,
        raw_target_url: str | None,
        origin: str,
        bib_id: str = "",
    ) -> None:
        if not target_id or target_id == citing_id or target_id in seen_targets:
            return
        seen_targets.add(target_id)
        resolved.append({
            "citing_id": citing_id,
            "cited_id": target_id,
            "target_id": raw_target_id,
            "target_url": raw_target_url,
            "raw_text": raw_text[:1200],
            "match_method": method,
            "confidence": round(float(conf), 3),
            "origin": origin,
            "bib_id": bib_id,
            "relation": relation,
            "stance": stance,
            "heading": note.get("heading") or "Note added",
            "note_text": note.get("text") or "",
        })

    # 1. Bibliography items explicitly cited inside the note block.
    for item in note.get("bib_items") or []:
        raw_text = (item.get("raw_text") or "").strip()
        urls = list(item.get("urls") or [])
        bid = str(item.get("id") or "")
        primary_url = urls[0] if urls else None
        tid, turl, doi = CC.canonical_target(url=primary_url, raw_text=f"{raw_text} {' '.join(urls)}")
        parsed: dict[str, Any] = {}
        if doi:
            parsed["doi"] = doi
        if bid:
            parsed["bib_id"] = bid
        ref = {
            "citing_id": citing_id,
            "raw_text": f"{raw_text} {' '.join(urls)}".strip(),
            "target_id": tid,
            "target_url": turl or primary_url,
            "parsed": parsed,
        }
        for hit_id, method, conf in _resolve_targets(ref, lookup, citing_id):
            _emit(
                hit_id,
                method,
                conf,
                raw_text=raw_text or (primary_url or hit_id),
                raw_target_id=tid,
                raw_target_url=turl or primary_url,
                origin="bib_item",
                bib_id=bid,
            )

    # 2. Inline URLs inside the note block.
    for u in note.get("inline_urls") or []:
        tid, turl, doi = CC.canonical_target(url=u, raw_text=u)
        parsed = {"doi": doi} if doi else {}
        ref = {
            "citing_id": citing_id,
            "raw_text": u,
            "target_id": tid,
            "target_url": turl or u,
            "parsed": parsed,
        }
        for hit_id, method, conf in _resolve_targets(ref, lookup, citing_id):
            _emit(
                hit_id,
                method,
                conf,
                raw_text=u,
                raw_target_id=tid,
                raw_target_url=turl or u,
                origin="inline_url",
            )

    # 3. Inline canonical IDs inside the note block.
    for iid in note.get("inline_ids") or []:
        ref = {
            "citing_id": citing_id,
            "raw_text": iid,
            "target_id": iid,
            "target_url": None,
            "parsed": {},
        }
        for hit_id, method, conf in _resolve_targets(ref, lookup, citing_id):
            _emit(
                hit_id,
                method,
                conf,
                raw_text=iid,
                raw_target_id=iid,
                raw_target_url=None,
                origin="inline_id",
            )

    return resolved


def _site_for_url(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")
    if host == "arxiv.org":
        return "arXiv"
    if host == "eprint.iacr.org":
        return "IACR ePrint"
    if host == "hexagonmath.org":
        return "Hexagon"
    return host or "arXiv"


def format_authors(authors: str | Iterable[str]) -> str:
    """Formats a record's author string (`;` separated) or list cleanly for a discussion link."""
    if isinstance(authors, str):
        parts = [a.strip() for a in authors.split(";") if a.strip()]
    else:
        parts = [str(a).strip() for a in authors if str(a).strip()]
    if not parts:
        return ""
    if len(parts) <= 4:
        return ", ".join(parts)
    return ", ".join(parts[:3]) + ", et al."


def build_discussion_entry(
    *,
    citing_url: str,
    citing_title: str,
    citing_authors: str | Iterable[str],
    citing_date: str | None,
    note_text: str,
    stance: str,
    added: str | None = None,
    allow_disputing: bool = False,
) -> dict[str, Any]:
    """Builds a schema-valid `Entry.discussion[]` dict for a resolved 'Note added' link.

    Note: `Entry.discussion[]` is closed (`additionalProperties: false`) and does not store `record`;
    `delphi.index.consolidate.crosslink()` derives `link["record"]` automatically on `Record.discussion[]`.
    """
    added_iso = added or dt.date.today().isoformat()
    item: dict[str, Any] = {
        "kind": "web",
        "type": "paper",
        "url": citing_url,
        "title": SB.clean(citing_title),
        "author": format_authors(citing_authors),
        "site": _site_for_url(citing_url),
        "text": SB.clean(note_text)[:MAX_RESPONSE_TEXT_CHARS],
        "added": added_iso,
    }
    date_str = str(citing_date or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        item["date"] = date_str
    # Per repo policy, disputing stances ("questions"/"refutes"), "priority", and "solves" require human approval.
    if stance in ("confirms", "simplifies", "extends", "reacts") or (allow_disputing and stance == "questions"):
        item["stance"] = stance
    return {k: v for k, v in item.items() if v not in (None, "")}


def append_note_discussion(
    entry: dict[str, Any],
    link: dict[str, Any],
    *,
    validate_record_id: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Idempotently appends a `Note added` discussion item to an Entry dict without overwriting existing links."""
    existing = list(entry.get("discussion") or [])
    new_ident = S.identity(link["url"])
    if any(S.identity(d["url"]) == new_ident for d in existing if d.get("url")):
        return entry, False
    updated = {
        **entry,
        "discussion": sorted([*existing, link], key=lambda d: d.get("date", "")),
    }
    if validate_record_id:
        schema.check(updated, "Entry", validate_record_id)
    return updated, True


def _cache_html_dirs(cache_root: Path) -> tuple[Path, Path]:
    """Returns `(ai_ack_html_dir, arxiv_ai_html_dir)` under `<cache_root>/citations/`."""
    base = cache_root / "citations" if (cache_root / "citations").is_dir() else cache_root
    return base / "ai-ack" / "html", base / "arxiv-ai" / "html"


def arxiv_html_hash(arxiv_id: str) -> str:
    return hashlib.sha256(f"https://arxiv.org/html/{arxiv_id}".encode("utf-8")).hexdigest()[:24]


def _read_cached_html_file(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if not raw or raw == b"__404__":
        return None
    if not _HTML_PREFILTER_RE.search(raw):
        return None
    head = raw[:8000]
    if b"ltx_" not in head and b"<article" not in head and b"<section" not in head:
        return None
    return raw.decode("utf-8", "replace")


def discover_inspire_note_added_candidates(
    indexed_arxiv_ids: set[str],
    *,
    since: str = "2026-01-01",
    until: str = "",
    max_pages: int = 8,
    refresh: bool = False,
    cache_root: Path | None = None,
) -> dict[str, set[str]]:
    """Queries INSPIRE-HEP full-text for 'note added' phrases with date-window bisection."""
    from delphi.ai_ack.arxiv import date_windows, strip_ver
    from delphi.ai_ack.cache import ai_cache

    eff_cache = (cache_root / "citations" / "ai-ack") if cache_root else ai_cache()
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
            "inspire-note-added",
            timeout=20,
            refresh=refresh,
            cache_root=eff_cache,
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
                    "inspire-note-added",
                    timeout=20,
                    refresh=refresh,
                    cache_root=eff_cache,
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
        for qterm in INSPIRE_NOTE_ADDED_QUERIES:
            _query_window(qterm, w_start, w_end)
    return found


def discover_openalex_candidates(
    *,
    since: str = "2026-01-01",
    until: str = "",
    limit: int | None = None,
    queries: Iterable[str] = OPENALEX_NOTE_ADDED_QUERIES,
    max_pages: int = 50,
    refresh: bool = False,
    cache_root: Path | None = None,
) -> list[str]:
    """Queries OpenAlex full-text search across all arXiv fields for 'Note added' candidates.

    Uses `page=1..N` pagination (`per-page=200`) by default because OpenAlex rejects `cursor=*`
    with HTTP 401 when `OPENALEX_API_KEY` is not set. When `OPENALEX_API_KEY` is set, uses
    `cursor=*` and falls back to `page=1..N` if the initial cursor request fails.
    """
    if limit is not None and limit <= 0:
        return []

    from delphi.ai_ack.cache import ai_cache

    eff_cache = (cache_root / "citations" / "ai-ack") if cache_root else ai_cache()
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip() or "admin@delphi.science"
    use_cursor = bool(os.environ.get("OPENALEX_API_KEY", "").strip())
    per_page = 200
    found: set[str] = set()

    def _collect_results(results: Any) -> int:
        if not isinstance(results, list):
            return 0
        for work in results:
            if not isinstance(work, dict):
                continue
            aid = openalex_arxiv_id(work)
            if aid:
                found.add(aid)
        return len(results)

    def _fetch(params: dict[str, Any]) -> dict[str, Any] | None:
        url = openalex_works_url(params)
        data = CC.cached_json(
            url,
            "openalex-note-added",
            timeout=20,
            refresh=refresh,
            cache_root=eff_cache,
            user_agent=SB.USER_AGENT,
        )
        return data if isinstance(data, dict) else None

    def _paginate_by_page(base_params: dict[str, Any]) -> None:
        for page in range(1, max(1, max_pages) + 1):
            if limit is not None and len(found) >= limit:
                return
            data = _fetch({**base_params, "page": page})
            if data is None:
                return
            results = data.get("results") or []
            n = _collect_results(results)
            if n == 0 or n < per_page:
                return
            meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
            count = meta.get("count")
            if isinstance(count, int) and page * per_page >= count:
                return
            time.sleep(0.12)

    def _paginate_by_cursor(base_params: dict[str, Any]) -> bool:
        cursor = "*"
        for _ in range(max(1, max_pages)):
            if limit is not None and len(found) >= limit:
                return True
            data = _fetch({**base_params, "cursor": cursor})
            if data is None:
                return cursor != "*"
            results = data.get("results") or []
            n = _collect_results(results)
            meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
            next_cursor = meta.get("next_cursor")
            if n == 0 or n < per_page or not next_cursor:
                return True
            cursor = str(next_cursor)
            time.sleep(0.12)
        return True

    for qterm in queries:
        if limit is not None and len(found) >= limit:
            break
        filters = [
            f"fulltext.search:{qterm}",
            f"primary_location.source.id:{CC.OPENALEX_ARXIV_SOURCE}",
        ]
        if since:
            filters.append(f"from_publication_date:{since}")
        if until:
            filters.append(f"to_publication_date:{until}")
        base_params: dict[str, Any] = {
            "filter": ",".join(filters),
            "select": "id,doi,ids,primary_location,locations",
            "per-page": per_page,
            "mailto": mailto,
        }
        if use_cursor:
            if not _paginate_by_cursor(base_params):
                use_cursor = False
                _paginate_by_page(base_params)
        else:
            _paginate_by_page(base_params)

    ordered = sorted(found)
    return ordered[:limit] if limit is not None else ordered


def print_extract(
    arxiv_id: str,
    *,
    cache_root: Path | None = None,
    refresh: bool = False,
    offline: bool = False,
) -> int:
    """DB-free inspection of a single arXiv paper's 'Note added' section(s)."""
    from delphi.ai_ack.arxiv import fetch_arxiv_html, strip_ver
    from delphi.ai_ack.cache import set_cache_root

    if cache_root is not None:
        cit_dir = cache_root / "citations" if (cache_root / "citations").is_dir() else cache_root
        set_cache_root(cit_dir)
    aid = strip_ver(arxiv_id.removeprefix("arxiv/"))
    page_html, url = fetch_arxiv_html(aid, refresh=refresh, offline=offline)
    if not page_html:
        print(f"No arXiv HTML available for {aid} ({url})")
        return 1
    notes = extract_note_added_from_html(page_html)
    print(f"{aid}: {len(notes)} Note added section(s) found ({url})")
    for i, note in enumerate(notes, 1):
        stance = infer_note_stance(note["text"])
        out = {
            "index": i,
            "kind": note["kind"],
            "heading": note["heading"],
            "stance": stance,
            "text": note["text"],
            "bib_ids": note["bib_ids"],
            "bib_items": note["bib_items"],
            "inline_urls": note["inline_urls"],
            "inline_ids": note["inline_ids"],
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def _load_arxiv_candidates(
    *,
    since: str = "",
    until: str = "",
    division: str = "",
    explicit_ids: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Loads indexed arXiv record metadata keyed by bare arXiv ID."""
    import delphi.db.store as store

    clauses = ["source = 'arxiv'", "NOT gone", "NOT withdrawn"]
    params: list[Any] = []
    if explicit_ids:
        norm_ids = [x if x.startswith("arxiv/") else f"arxiv/{x}" for x in explicit_ids]
        clauses.append("id = ANY(%s)")
        params.append(norm_ids)
    else:
        if since:
            clauses.append("(published IS NULL OR published >= %s::date)")
            params.append(since)
        if until:
            clauses.append("(published IS NULL OR published < %s::date)")
            params.append(until)
        if division:
            clauses.append("division = %s")
            params.append(division)

    rows = store.retrying(lambda conn: conn.execute(
        f"""
        SELECT id, url, title, authors, division, subject, published
        FROM open_index.records
        WHERE {' AND '.join(clauses)}
        """,
        params,
    ).fetchall())
    out: dict[str, dict[str, Any]] = {}
    for rid, url, title, authors, div, subj, pub in rows:
        if "/" not in rid:
            continue
        aid = rid.split("/", 1)[1]
        out[aid] = {
            "id": rid,
            "url": url or f"https://arxiv.org/abs/{aid}",
            "title": title or "",
            "authors": authors or "",
            "division": div or "other",
            "subject": subj or "",
            "published": pub.isoformat() if hasattr(pub, "isoformat") else str(pub or ""),
        }
    return out


def _apply_db_writes(
    all_edges: list[dict[str, Any]],
    citing_meta: dict[str, dict[str, Any]],
    resolver: Any,
    *,
    attach_responses: bool,
    allow_disputing: bool = False,
) -> tuple[int, int, int, int]:
    """Upserts verified note_added citation edges and optionally attaches responses onto target entries."""
    from psycopg.types.json import Jsonb

    import delphi.db.citations as citation_db
    import delphi.db.store as store
    from delphi.citations.storage import build_citation_row
    from delphi.index.common import saved

    # Group ref_index deterministically per citing_id starting at NOTE_ADDED_REF_INDEX_BASE.
    ref_counters: Counter[str] = Counter()
    ref_payload: list[dict[str, Any]] = []
    cit_payload: list[dict[str, Any]] = []
    seen_cits: set[tuple[str, str, str]] = set()
    by_target: dict[str, list[dict[str, Any]]] = {}

    for edge in all_edges:
        cid = edge["citing_id"]
        tid = edge["cited_id"]
        rel = edge["relation"] if edge["relation"] in CC.VALID_RELATIONS else "cites"
        ridx = NOTE_ADDED_REF_INDEX_BASE + ref_counters[cid]
        ref_counters[cid] += 1
        ref_payload.append({
            "citing_id": cid,
            "ref_index": ridx,
            "raw_text": edge["raw_text"],
            "parsed": {
                "note_added": True,
                "heading": edge["heading"],
                "stance": edge["stance"],
                "origin": edge["origin"],
                "excerpt": edge["note_text"][:MAX_RESPONSE_TEXT_CHARS],
                **({"bib_id": edge["bib_id"]} if edge["bib_id"] else {}),
            },
            "target_id": edge["target_id"],
            "target_url": edge["target_url"],
            "resolved_id": tid,
            "relation": rel,
            "extractor": "note_added",
            "match_method": edge["match_method"],
            "confidence": edge["confidence"],
        })
        ckey = (cid, tid, rel)
        if ckey not in seen_cits:
            seen_cits.add(ckey)
            cit_payload.append(
                build_citation_row(
                    citing_id=cid,
                    cited_id=tid,
                    relation=rel,
                    extractor="note_added",
                    confidence=edge["confidence"],
                    resolver=resolver,
                    context=edge["note_text"][:280],
                )
            )
        by_target.setdefault(tid, []).append(edge)

    for i in range(0, len(ref_payload), 1000):
        chunk = Jsonb(ref_payload[i : i + 1000])
        store.retrying(lambda conn: conn.execute(
            """
            INSERT INTO open_index.record_references
              (citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence)
            SELECT citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence
            FROM jsonb_to_recordset(%s::jsonb) AS x(
              citing_id text, ref_index integer, raw_text text, parsed jsonb, target_id text, target_url text,
              resolved_id text, relation text, extractor text, match_method text, confidence real
            )
            ON CONFLICT (citing_id, ref_index) DO UPDATE SET
              raw_text = excluded.raw_text,
              parsed = excluded.parsed,
              target_id = excluded.target_id,
              target_url = excluded.target_url,
              resolved_id = coalesce(excluded.resolved_id, open_index.record_references.resolved_id),
              relation = excluded.relation,
              extractor = excluded.extractor,
              match_method = coalesce(excluded.match_method, open_index.record_references.match_method),
              confidence = excluded.confidence,
              extracted_at = now()
            """,
            [chunk],
        ))

    for i in range(0, len(cit_payload), 1000):
        citation_db.upsert_citations(cit_payload[i : i + 1000], mode="enrich")

    attached = skipped_existing = 0
    if attach_responses:
        for target_id, edges in by_target.items():
            found = store.get(target_id)
            if not found:
                continue
            ref, entry = found
            cur_entry = entry
            changed_any = False
            for edge in edges:
                cid = edge["citing_id"]
                cm = citing_meta.get(cid) or resolver.by_id.get(cid) or {}
                c_url = str(cm.get("url") or f"https://arxiv.org/abs/{cid.split('/', 1)[1]}")
                disc_item = build_discussion_entry(
                    citing_url=c_url,
                    citing_title=str(cm.get("title") or cid),
                    citing_authors=cm.get("authors") or "",
                    citing_date=str(cm.get("published") or ""),
                    note_text=edge["note_text"],
                    stance=edge["stance"],
                    allow_disputing=allow_disputing,
                )
                cur_entry, added = append_note_discussion(cur_entry, disc_item, validate_record_id=target_id)
                if added:
                    attached += 1
                    changed_any = True
                else:
                    skipped_existing += 1
            if changed_any:
                saved(ref, cur_entry)

    return len(ref_payload), len(cit_payload), attached, skipped_existing


def scan(
    *,
    cached_only: bool = False,
    inspire: bool = False,
    openalex: bool = False,
    abstracts: bool = False,
    ids: list[str] | None = None,
    since: str = "2026-01-01",
    until: str = "",
    division: str = "",
    cache_root: Path | None = None,
    limit: int | None = None,
    workers: int = 8,
    dry_run: bool = True,
    apply: bool = False,
    attach_responses: bool = False,
    target_sources: str = "",
    samples: int = 10,
) -> int:
    """Scans cached arXiv HTML, OpenAlex/INSPIRE full-text, or abstracts for 'Note added' cross-references."""
    import delphi.db.store as store
    from delphi.ai_ack.arxiv import fetch_arxiv_html, strip_ver
    from delphi.ai_ack.cache import set_cache_root
    from delphi.citations.resolver import load_resolver

    effective_apply = bool(apply)
    if effective_apply:
        dry_run = False

    if not (cached_only or inspire or openalex or abstracts or ids):
        cached_only = True

    root_cache = cache_root if cache_root is not None else (CC.ROOT / ".cache")
    cit_cache = root_cache / "citations" if (root_cache / "citations").is_dir() else root_cache
    set_cache_root(cit_cache)

    allowed_targets = {s.strip() for s in target_sources.split(",") if s.strip()}

    print("Loading record index for resolution...", flush=True)
    resolver = load_resolver()
    print(f"Loaded {len(resolver.by_id):,} indexed records.", flush=True)

    all_edges: list[dict[str, Any]] = []
    citing_meta: dict[str, dict[str, Any]] = {}
    scanned_files = 0
    papers_with_notes = 0
    total_notes = 0
    by_div_papers: Counter[str] = Counter()
    by_div_notes: Counter[str] = Counter()
    by_div_edges: Counter[str] = Counter()
    by_target_src: Counter[str] = Counter()
    by_stance: Counter[str] = Counter()
    by_origin: Counter[str] = Counter()

    def _record_notes(cid: str, meta: dict[str, Any], notes: list[dict[str, Any]]) -> None:
        nonlocal papers_with_notes, total_notes
        if not notes:
            return
        papers_with_notes += 1
        div = meta.get("division") or "other"
        by_div_papers[div] += 1
        citing_meta[cid] = meta
        for note in notes:
            total_notes += 1
            by_div_notes[div] += 1
            for edge in resolve_note_references(note, lookup=resolver, citing_id=cid):
                tsrc = edge["cited_id"].split("/", 1)[0]
                if allowed_targets and tsrc not in allowed_targets:
                    continue
                edge["division"] = div
                all_edges.append(edge)
                by_div_edges[div] += 1
                by_target_src[tsrc] += 1
                by_stance[edge["stance"]] += 1
                by_origin[edge["origin"]] += 1

    # Mode: abstracts
    if abstracts:
        clauses = [
            "NOT gone",
            "NOT withdrawn",
            "abstract ~* '(note\\s+added|added\\s+in\\s+proof|note\\s+on\\s+related\\s+work)'",
        ]
        params: list[Any] = []
        if since:
            clauses.append("(published IS NULL OR published >= %s::date)")
            params.append(since)
        if until:
            clauses.append("(published IS NULL OR published < %s::date)")
            params.append(until)
        if division:
            clauses.append("division = %s")
            params.append(division)
        rows = store.retrying(lambda conn: conn.execute(
            f"SELECT id, url, title, authors, division, published, abstract FROM open_index.records WHERE {' AND '.join(clauses)}",
            params,
        ).fetchall())
        if limit is not None:
            rows = rows[:limit]
        print(f"Scanning {len(rows):,} live record abstracts matching 'Note added'...", flush=True)
        for rid, url, title, authors, div, pub, abstract in rows:
            scanned_files += 1
            notes = extract_note_added_from_abstract(abstract or "")
            meta = {
                "id": rid,
                "url": url or "",
                "title": title or "",
                "authors": authors or "",
                "division": div or "other",
                "published": pub.isoformat() if hasattr(pub, "isoformat") else str(pub or ""),
            }
            _record_notes(rid, meta, notes)

    # Mode: cached-only / openalex / inspire / explicit ids
    if cached_only or inspire or openalex or ids:
        explicit = [strip_ver(x.removeprefix("arxiv/")) for x in (ids or [])]
        arxiv_meta = _load_arxiv_candidates(since=since, until=until, division=division, explicit_ids=explicit or None)
        print(f"Loaded {len(arxiv_meta):,} indexed arXiv candidate metadata rows.", flush=True)

        work_items: list[tuple[str, list[Path]]] = []
        if ids:
            for aid in explicit:
                if aid in arxiv_meta:
                    work_items.append((aid, []))
        elif cached_only:
            ai_dir, cit_dir = _cache_html_dirs(root_cache)
            avail: dict[str, list[Path]] = {}
            for d in (ai_dir, cit_dir):
                if d.is_dir():
                    for p in d.iterdir():
                        if p.is_file() and len(p.name) == 24:
                            avail.setdefault(p.name, []).append(p)
            print(f"Indexed {len(avail):,} cached arXiv HTML files in {ai_dir} and {cit_dir}.", flush=True)
            for aid in sorted(arxiv_meta):
                hk = arxiv_html_hash(aid)
                if hk in avail:
                    work_items.append((aid, avail[hk]))
        else:
            discovered_ids: set[str] = set()
            if openalex:
                oa_ids = discover_openalex_candidates(
                    since=since,
                    until=until,
                    limit=None,
                    cache_root=root_cache,
                )
                oa_indexed = [aid for aid in oa_ids if aid in arxiv_meta]
                discovered_ids.update(oa_indexed)
                print(
                    f"OpenAlex full-text discovered {len(oa_ids):,} arXiv candidates "
                    f"({len(oa_indexed):,} indexed).",
                    flush=True,
                )
            if inspire:
                cand_map = discover_inspire_note_added_candidates(
                    set(arxiv_meta),
                    since=since,
                    until=until,
                    cache_root=root_cache,
                )
                discovered_ids.update(cand_map)
                print(f"INSPIRE full-text discovered {len(cand_map):,} indexed arXiv candidates.", flush=True)
            if openalex and inspire:
                print(f"Combined unique indexed arXiv candidates: {len(discovered_ids):,}.", flush=True)
            for aid in sorted(discovered_ids):
                work_items.append((aid, []))

        if limit is not None:
            work_items = work_items[:limit]
        print(f"Scanning {len(work_items):,} arXiv HTML documents (workers={workers})...", flush=True)

        def _process_one(item: tuple[str, list[Path]]) -> tuple[str, list[dict[str, Any]]]:
            aid, local_paths = item
            page_html: str | None = None
            if local_paths:
                for p in local_paths:
                    page_html = _read_cached_html_file(p)
                    if page_html:
                        break
            else:
                page_html, _ = fetch_arxiv_html(aid, offline=cached_only)
            if not page_html:
                return aid, []
            return aid, extract_note_added_from_html(page_html)

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for aid, notes in pool.map(_process_one, work_items):
                scanned_files += 1
                if notes:
                    meta = arxiv_meta[aid]
                    _record_notes(meta["id"], meta, notes)
                if scanned_files % 2000 == 0 or scanned_files == len(work_items):
                    print(
                        f"  progress {scanned_files:,}/{len(work_items):,} "
                        f"(papers_with_notes={papers_with_notes:,}, notes={total_notes:,}, resolved_edges={len(all_edges):,})",
                        flush=True,
                    )

    print(
        f"\nSummary: scanned={scanned_files:,}  papers_with_notes={papers_with_notes:,}  "
        f"notes={total_notes:,}  resolved_edges={len(all_edges):,}"
    )
    print(f"By division (papers / notes / resolved_edges):")
    for div in sorted(set(by_div_papers) | set(by_div_edges), key=lambda d: (-by_div_edges[d], -by_div_papers[d], d)):
        print(f"  {div:16s} {by_div_papers[div]:5d} papers  {by_div_notes[div]:5d} notes  {by_div_edges[div]:5d} edges")
    if by_target_src:
        print("By target source:")
        for src, n in by_target_src.most_common():
            print(f"  {src:22s} {n:5d}")
    if by_stance:
        print("By inferred stance:")
        for st, n in by_stance.most_common():
            print(f"  {st:12s} {n:5d}")
    if by_origin:
        print("By resolution origin:")
        for orig, n in by_origin.most_common():
            print(f"  {orig:12s} {n:5d}")

    if samples and all_edges:
        # Prioritize non-arxiv / interesting stances first, then show diverse samples.
        def _sample_rank(e: dict[str, Any]) -> tuple[int, int, str]:
            tsrc = e["cited_id"].split("/", 1)[0]
            non_arxiv = 0 if tsrc != "arxiv" else 1
            interesting = 0 if e["stance"] in ("confirms", "extends", "questions") else 1
            return (non_arxiv, interesting, e["citing_id"])

        print(f"\nTop {min(samples, len(all_edges))} resolved samples:")
        shown: set[tuple[str, str]] = set()
        count = 0
        for e in sorted(all_edges, key=_sample_rank):
            pair = (e["citing_id"], e["cited_id"])
            if pair in shown:
                continue
            shown.add(pair)
            count += 1
            cm = citing_meta.get(e["citing_id"]) or {}
            tm = resolver.by_id.get(e["cited_id"]) or {}
            print(
                f"  [{count:2d}] ({e.get('division', '?')}, stance={e['stance']}, via={e['origin']}/{e['match_method']}) "
                f"{e['citing_id']} -> {e['cited_id']}"
            )
            print(f"       citing: {(cm.get('title') or '')[:90]}")
            print(f"       target: {(tm.get('title') or '')[:90]}")
            print(f"       note:   {e['note_text'][:220]}")
            if count >= samples:
                break

    if not effective_apply:
        print("\n[dry-run] No database writes performed.")
        return 0

    n_refs, n_cits, n_att, n_skip = _apply_db_writes(
        all_edges,
        citing_meta,
        resolver,
        attach_responses=attach_responses,
    )
    print(
        f"\nApplied: record_references={n_refs:,}  citations={n_cits:,}  "
        f"discussion_attached={n_att:,}  discussion_skipped_existing={n_skip:,}"
    )
    return 0
