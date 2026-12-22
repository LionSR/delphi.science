"""DB-free LaTeXML HTML parser, hardware inference, and multi-signal experimental-implementation matcher."""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any

from delphi.core.constants import ARXIV_DOI_RE, ARXIV_URL_RE
from delphi.core.http import cached_bytes
from delphi.core.identity import clean_text, normalize_doi, strip_arxiv_version
import delphi.sources.base as SB
from delphi.experiments.schema import (
    CACHE,
    EXPERIMENTAL_PLATFORMS,
    BibEntry,
    HardwareSpec,
    ImplementationMatch,
    ScaleSpec,
)

# ---- Candidate filtering & hardware inference ----

CANDIDATE_TITLE_RE = (
    r"experimental (?:realization|realisation|implementation|demonstration|observation|simulation|test|verification)"
    r"|on a (?:trapped[- ]ion|superconducting|neutral[- ]atom|photonic|quantum|digital|programmable|noisy) (?:processor|computer|simulator|device|hardware)"
    r"|with (?:trapped ions|superconducting qubits|rydberg atoms|ultracold atoms|optical lattices|photons|programmable)"
    r"|(?:realizing|implementing|demonstrating|observing|probing) .{0,60}(?:quantum processor|quantum computer|quantum simulator|trapped[- ]ion|superconducting|rydberg|optical lattice)"
)
CANDIDATE_ABSTRACT_RE = (
    r"we experimentally|experimental (?:realization|realisation|implementation|demonstration|observation|verification)"
    r"|on (?:a|an|the|our) (?:\d+[- ]?(?:qubit|atom|ion|mode|site) )?(?:programmable )?(?:superconducting|trapped[- ]ion|ion[- ]trap|neutral[- ]atom|rydberg|photonic|quantum) (?:processor|computer|simulator|device|chip)"
    r"|quantinuum|ibm_(?:kingston|torino|brisbane|sherbrooke|marrakesh|fez|kyoto|osaka|heron|eagle|basquecountry)|zuchongzhi|sycamore|willow"
    r"|(?:we|here,?\s+we) (?:experimentally )?(?:implement|realiz|realis|demonstrat|execut|observ|prob|prepar|measur|train|test)\w*"
    r".{0,110}(?:trapped[- ]ion|superconducting|rydberg|neutral[- ]atom|optical lattice|photonic|nv[- ]center|nitrogen[- ]vacancy|nmr|ionq)"
)

# Titles that indicate review/perspective/comment/theory-proposal/comparison papers rather than primary hardware experiments.
NON_EXPERIMENTAL_TITLE_RE = re.compile(
    r"(?:^\s*(?:a\s+)?comment\s+on\b|^\s*reply\s+to\b|^\s*erratum\b|"
    r"\b(?:assessment\s+and\s+proposals?|comparison\s+of\s+[\w\s-]{0,40}protocols?|"
    r"review\s+of|a\s+review\b|roadmap\s+for|perspective\s+on|tutorial\s+on|"
    r"proposal\s+for|proposals\s+for|blueprints?\s+for|architecture\s+proposal)\b)",
    re.I,
)

PLATFORM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("trapped-ion", re.compile(r"\b(?:trapped[- ]ions?|ion[- ]trap|quantinuum\s+h[12](?:-\d+)?|ionq)\b", re.I)),
    ("superconducting", re.compile(r"\b(?:superconducting\s+(?:qubits?|processors?|circuits?|quantum\s+(?:processors?|computers?|chips?|devices?))|transmon\s+qubits?|sycamore|willow|ibm_[a-z]+|zuchongzhi)\b", re.I)),
    ("neutral-atom", re.compile(r"\b(?:rydberg\s+atoms?|neutral[- ]atom\s+(?:arrays?|processors?|simulators?|quantum)|atom\s+arrays?|optical\s+tweezers?|aquila)\b", re.I)),
    ("optical-lattice", re.compile(r"\b(?:optical\s+lattices?|ultracold\s+(?:atoms?|fermions?|bosons?)|cold[- ]atom\s+(?:simulators?|experiments?))\b", re.I)),
    ("nv-center", re.compile(r"\b(?:nitrogen[- ]vacancy|nv[- ]centers?|nv\s+spins?|diamond\s+nv)\b", re.I)),
    ("photonic", re.compile(r"\b(?:photonic\s+(?:processors?|chips?|circuits?|quantum|setup|states?)|linear[- ]optical|single[- ]photon|quantum\s+optical\s+experiment)\b", re.I)),
    ("nmr", re.compile(r"\b(?:nuclear\s+magnetic\s+resonance|nmr\s+(?:quantum|processor|simulator|experiment))\b", re.I)),
    ("spin-qubit", re.compile(r"\b(?:silicon\s+spin\s+qubits?|semiconductor\s+spin\s+qubits?|quantum[- ]dot\s+(?:spin\s+)?qubits?)\b", re.I)),
)

SCALE_RE = re.compile(
    r"\b(?:up\s+to\s+)?(\d{1,4})[- ]?(qubit|ion|atom|photon|transmon|orbital|site|mode)s?\b",
    re.I,
)
DEVICE_NAME_RE = re.compile(
    r"\b(Quantinuum\s+H[12](?:-\d+)?|Google\s+Sycamore|Sycamore|Willow|ibm_[a-z]+|IBM\s+(?:Brisbane|Kyoto|Osaka|Sherbrooke|Torino|Marrakesh|Kingston|Fez|Heron|Eagle)|IonQ\s+[A-Z][a-z]+|Zuchongzhi(?:\s*\d+(?:\.\d+)?)?|Aquila)\b",
    re.I,
)
SKIP_BIB_RE = re.compile(
    r"\b(?:quantum\s+computation\s+and\s+quantum\s+information|nielsen\s*(?:&|and)\s*chuang|"
    r"rev\.?\s*mod\.?\s*phys\.?|rep\.?\s*prog\.?\s*phys\.?|nat\.?\s*rev\.?\s*phys\.?|annu\.?\s*rev\.?|"
    r"phys\.?\s*rep\.?|chem\.?\s*rev\.?|adv\.?\s*phys\.?|"
    r"qiskit|pennylane|scipy|numpy|pytorch|tensorflow|cirq|qutip|jax:|matplotlib|"
    r"supplemental\s+material|supplementary\s+information|see\s+appendix)\b",
    re.I,
)

_OBJ_NOUN = (
    r"(?:sub[- ]?routine|algorithm|protocol|proposal|scheme|method|procedure|construction|architecture|"
    r"framework|hamiltonian|model|circuit|classifier|code|ansatz|estimator|technique|strategy|"
    r"benchmark(?:ing)?|tomography|mitigation|filter(?:ing)?|cooling|defense|attack|gate|oracle|measurement)s?"
)
_IMPL_OBJ = r"(?:(?:[\w-]+\s+){0,6}" + _OBJ_NOUN + r")"
_PROPOSED_BY = r"(?:proposed|introduced|put\s+forward|developed|presented|outlined|predicted|formulated|suggested|devised|pioneered)"
_CITE_REF = r"(?:refs?\.?\s*)?@@CITE_(?P<cid>\d+)@@"

STRONG_IMPL_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:we|here,?\s+we|in\s+this\s+(?:work|paper|study|letter),?\s+we)\s+"
        r"(?:experimentally\s+)?(?:implement|realiz|realis|demonstrat|execut|assess|adopt|employ|use|perform|prepar|simulat|prob|verif|test)\w*\s+"
        r"(?:the\s+(?:feasibility\s+(?:on\s+[\w\s-]{0,30}\s+)?of\s+)?|an?\s+)?"
        + _IMPL_OBJ
        + r"\s+(?:of|from|" + _PROPOSED_BY + r"\s+(?:in|by))\s+" + _CITE_REF,
        re.I,
    ),
    re.compile(
        r"\bexperimental\s+(?:realization|realisation|implementation|demonstration|verification|test)\s+of\s+"
        r"[^.;]{3,140}?\s+" + _PROPOSED_BY + r"\s+(?:in|by)\s+" + _CITE_REF,
        re.I,
    ),
    re.compile(
        r"\bexperimental\s+(?:realization|realisation|implementation|demonstration|verification|test)\s+of\s+"
        r"(?:the\s+|an?\s+)?" + _IMPL_OBJ + r"\s+(?:of|from)\s+" + _CITE_REF,
        re.I,
    ),
    re.compile(
        r"\b(?:we|here,?\s+we)\s+(?:experimentally\s+)?(?:implement|realiz|realis|demonstrat|prepar|simulat|execut|prob|observ|verif)\w*\s+"
        r"[^.;]{3,110}?\s+(?:as\s+)?" + _PROPOSED_BY + r"\s+(?:in|by)\s+" + _CITE_REF,
        re.I,
    ),
)

MEDIUM_IMPL_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:based\s+on|following|building\s+on|implementing|realizing|realising|adopting|adapting|using|employing)\s+"
        r"(?:the\s+|an?\s+)?" + _IMPL_OBJ
        + r"\s+(?:of|from|in|" + _PROPOSED_BY + r"\s+(?:in|by))\s+" + _CITE_REF,
        re.I,
    ),
    re.compile(
        r"\b(?:we|our\s+(?:experiment|protocol|circuit|implementation|work|setup|method))\s+"
        r"(?:follow|adopt|adapt|implement|use|employ|rely\s+on|build\s+on|extend)\w*\s+"
        r"[^.;]{0,70}?\b(?:in|of|from)\s+(?:refs?\.?\s*)?@@CITE_(?P<cid>\d+)@@",
        re.I,
    ),
    re.compile(
        r"\b(?:algorithm|protocol|proposal|scheme|method|subroutine|circuit|model|hamiltonian)\s+"
        r"(?:of|in|from|" + _PROPOSED_BY + r"\s+(?:in|by))\s+" + _CITE_REF,
        re.I,
    ),
)

PROTOCOL_SECTION_RE = re.compile(
    r"\b(?:protocol|algorithm|method|methods|model|experimental|setup|implementation|theory|framework|circuit|review|scheme|background)\b",
    re.I,
)
OUTLOOK_SECTION_RE = re.compile(r"\b(?:outlook|future|conclusion|acknowledg|related\s+work|discussion)\b", re.I)

NON_EXPERIMENTAL_SENT_RE = re.compile(
    r"(?:^\s*figure\s+\d+\s*:|"
    r"\b(?:could\s+be\s+implemented|can\s+be\s+implemented|may\s+be\s+implemented|might\s+be\s+implemented|"
    r"has\s+not\s+been\s+implemented|have\s+not\s+been\s+implemented|was\s+not\s+implemented|"
    r"was\s+pioneered\s+in|have\s+so\s+far\s+been|has\s+so\s+far\s+been|"
    r"compared\s+to\s+(?:prior|previous|earlier)|cannot\s+be\s+said\s+to\s+have|"
    r"position\s+our\s+work\s+relative\s+to|in\s+this\s+appendix,?\s+we\s+review|we\s+begin\s+with\s+a\s+summary\s+of|"
    r"for\s+example,?\s+a\s+recent\s+proposal\s+in|analytical\s+insight\s+into\s+the\s+physics|"
    r"the\s+baseline\s+is\s+the|denotes\s+the\s+method\s+of|theoretical\s+curve\s+calculated\s+according\s+to|"
    r"to\s+model\s+the\s+[\w\s-]{0,40},?\s+as\s+used\s+in|generalize\s+the\s+transformation\s+of\s+the\s+density\s+matrix|"
    r"use\s+syndrome\s+data|adopt\s+the\s+simulation\s+framework|adapting\s+it\s+to\s+[^.;]{0,40}\bsimulations?|"
    r"future\s+(?:experiments?|implementations?|work)|we\s+propose\s+a\s+(?:theoretical|new)\s+(?:proposal|scheme|protocol)|"
    r"numerical(?:ly)?\s+simulat(?:e|ion|ing)\s+only|classical\s+simulation\s+only|"
    r"however,?\s+the\s+original\s+method|very\s+demanding\s+for\s+hardware|infeasible\s+on\s+(?:current|near[- ]term))\b)",
    re.I,
)
EXPERIMENT_ASSERTION_RE = re.compile(
    r"\b(?:experimentally\s+(?:implement|realiz|realis|demonstrat|observ|measur|prepar|prob|assess|train|test|verif|explor|investigat)\w*"
    r"|experimental\s+(?:realization|realisation|implementation|demonstration|observation|data|results?|setup|measurement|validation)"
    r"|on\s+(?:a|an|the|our|quantinuum(?:'s|\u2019s)?|google(?:'s|\u2019s)?|ibm(?:'s|\u2019s)?|ionq(?:'s|\u2019s)?)\s+"
    r"(?:[\w'-]+\s+){0,5}(?:quantum\s+(?:computer|processor|device|simulator|hardware)|processor|device|ion[- ]trap|superconducting\s+(?:chip|qubit|processor)|rydberg\s+array|optical\s+lattice|h[12](?:-\d+)?|sycamore|willow|ibm_\w+|zuchongzhi)"
    r"|(?:with|using)\s+(?:a\s+)?(?:\d+[- ]?(?:qubit|atom|ion|photon|transmon)\s+)?(?:programmable\s+)?(?:superconducting\s+(?:qubits?|processors?)|trapped[- ]ions?|rydberg\s+atom\s+arrays?|ultracold\s+atoms?|optical\s+lattices?|nitrogen[- ]vacancy\s+center|nv[- ]center|photonic\s+(?:chips?|processors?)))\b",
    re.I,
)
ACTION_VERB_RE = re.compile(
    r"\b(?:implement|realiz|realis|demonstrat|execut|adopt|employ|prepar|measur|simulat|prob|verif|test|assess|train|follow|use|compute)\w*\b",
    re.I,
)

LTX_ABSTRACT_RE = re.compile(r'<div\b[^>]*class=["\'][^"\']*ltx_abstract[^"\']*["\'][^>]*>(.*?)</div>', re.S | re.I)
LTX_TITLE_RE = re.compile(r'<h1\b[^>]*class=["\'][^"\']*ltx_title[^"\']*["\'][^>]*>(.*?)</h1>', re.S | re.I)
LTX_BIBITEM_RE = re.compile(r'<li\b[^>]*\bid=["\']([^"\']+)["\'][^>]*class=["\'][^"\']*ltx_bibitem[^"\']*["\'][^>]*>(.*?)</li>', re.S | re.I)
LTX_BIBITEM_ALT_RE = re.compile(r'<li\b[^>]*class=["\'][^"\']*ltx_bibitem[^"\']*["\'][^>]*\bid=["\']([^"\']+)["\'][^>]*>(.*?)</li>', re.S | re.I)
LTX_CITE_RE = re.compile(r'<cite\b[^>]*class=["\'][^"\']*ltx_cite[^"\']*["\'][^>]*>(.*?)</cite>', re.S | re.I)
HREF_ANCHOR_RE = re.compile(r'href=["\']#([^"\']+)["\']', re.I)
HEADING_RE = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.S | re.I)
FIGCAPTION_RE = re.compile(r"<figcaption\b[^>]*>(.*?)</figcaption>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")
MATH_BLOCK_RE = re.compile(r"<math\b[^>]*>.*?</math>", re.S | re.I)
SCRIPT_STYLE_RE = re.compile(r"<(?:script|style|nav|header|footer|table)\b[^>]*>.*?</(?:script|style|nav|header|footer|table)>", re.S | re.I)
BIB_SECTION_RE = re.compile(r"<section\b[^>]*class=[\"'][^\"']*ltx_bibliography[^\"']*[\"'][^>]*>.*</section>", re.S | re.I)

MAX_CITE_CLUSTER = 2
MAX_LINKS_PER_EXPERIMENT = 4


def _strip_tags(fragment: str) -> str:
    text = MATH_BLOCK_RE.sub(" ", fragment)
    text = TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def detect_hardware(text: str) -> HardwareSpec | None:
    """Detects structured hardware platform, device name, and scale from title/abstract/intro text."""
    s = str(text or "")
    platform = ""
    for slug, pat in PLATFORM_PATTERNS:
        if pat.search(s):
            platform = slug
            break
    if not platform:
        return None
    label = EXPERIMENTAL_PLATFORMS[platform]
    dev_m = DEVICE_NAME_RE.search(s)
    device = dev_m.group(1).strip() if dev_m else ""
    scale: ScaleSpec | None = None
    if sm := SCALE_RE.search(s):
        cnt = int(sm.group(1))
        unit_raw = sm.group(2).lower()
        unit = unit_raw if cnt == 1 else (unit_raw + "s" if not unit_raw.endswith("s") else unit_raw)
        if cnt > 0:
            scale = ScaleSpec(count=cnt, unit=unit)
    parts: list[str] = []
    if device:
        parts.append(device)
    if scale:
        scale_str = f"{scale.count} {scale.unit}"
        if not parts or scale_str.lower() not in parts[0].lower():
            parts.append(scale_str)
    if not parts:
        parts.append(label)
    elif label.lower() not in " ".join(parts).lower():
        parts.append(label.lower())
    return HardwareSpec(
        platform=platform,
        platform_label=label,
        device=device,
        scale=scale,
        summary=clean_text(" · ".join(parts), 140),
    )


def _extract_bib_title(raw_text: str) -> str:
    """Best-effort title extraction from a formatted bibliography entry."""
    s = re.sub(r"^\s*\[[^\]]+\]\s*", "", raw_text).strip()
    qm = re.search(r'[“"]([^"”]{12,220})["”]', s)
    if qm:
        return clean_text(qm.group(1).rstrip(".,;"), 200)
    ym = re.search(r"\(\d{4}\)\s+([^.]{12,220})\.", s)
    if ym:
        cand = ym.group(1).strip()
        if not re.match(r"^(?:arXiv|Phys|Nat|Sci|PRX|J\.|Rev|Proc|Ann|IEEE)", cand, re.I):
            return clean_text(cand, 200)
    parts = [p.strip() for p in s.split(",") if p.strip()]
    for seg in parts[1:]:
        if len(seg) >= 24 and " " in seg and not re.search(r"\b(?:Phys\.|Rev\.|Nat\.|PRX|arXiv|vol\.|pp\.|doi:|http)\b", seg, re.I):
            if not re.match(r"^(?:[A-Z]\.\s*)+[A-Z][a-z]+$", seg):
                return clean_text(seg.rstrip("."), 200)
    return ""


def parse_bibitems(page_html: str) -> dict[str, BibEntry]:
    """Parses LaTeXML `ltx_bibitem` entries into typed `BibEntry` records keyed by anchor ID."""
    out: dict[str, BibEntry] = {}
    matches = list(LTX_BIBITEM_RE.finditer(page_html)) + list(LTX_BIBITEM_ALT_RE.finditer(page_html))
    for m in matches:
        bid = m.group(1).strip()
        if not bid or bid in out:
            continue
        body = m.group(2)
        hrefs = re.findall(r'href=["\'](https?://[^"\']+)["\']', body, re.I)
        raw_text = _strip_tags(body)
        blob = " ".join([raw_text, *hrefs])
        arxiv_id = ""
        if am := ARXIV_URL_RE.search(blob):
            arxiv_id = strip_arxiv_version(am.group(1))
        elif am := ARXIV_DOI_RE.search(blob):
            arxiv_id = strip_arxiv_version(am.group(1))
        elif am := re.search(r"\b(?:arXiv|eprint)[:\s]+(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?\b", raw_text, re.I):
            arxiv_id = strip_arxiv_version(am.group(1))
        doi = ""
        for u in hrefs:
            if dm := re.search(r"doi\.org/(10\.\d{4,9}/[^\s\"'<>]+)", u, re.I):
                cand = normalize_doi(dm.group(1))
                if cand and not cand.startswith("10.48550/arxiv."):
                    doi = cand
                    break
        if not doi:
            if dm := re.search(r"\b(10\.\d{4,9}/[^\s,;)\]}]+)", raw_text):
                cand = normalize_doi(dm.group(1))
                if cand and not cand.startswith("10.48550/arxiv."):
                    doi = cand
        out[bid] = BibEntry(
            bib_id=bid,
            raw=raw_text[:500],
            title=_extract_bib_title(raw_text),
            arxiv_id=arxiv_id,
            doi=doi,
            target_id=f"arxiv/{arxiv_id}" if arxiv_id else "",
            skip=bool(SKIP_BIB_RE.search(raw_text)),
        )
    return out


def extract_implementations(
    page_html: str,
    *,
    source_arxiv_id: str = "",
    title: str = "",
    summary: str = "",
) -> list[ImplementationMatch]:
    """Extracts experimental-implementation matches from an arXiv HTML paper via multi-signal scoring."""
    if not page_html:
        return []
    bibs = parse_bibitems(page_html)
    if not bibs:
        return []

    if not title:
        if tm := LTX_TITLE_RE.search(page_html):
            title = _strip_tags(tm.group(1))
    if title and NON_EXPERIMENTAL_TITLE_RE.search(title):
        return []
    if not summary:
        if am := LTX_ABSTRACT_RE.search(page_html):
            summary = _strip_tags(am.group(1))

    body_html = BIB_SECTION_RE.sub(" ", SCRIPT_STYLE_RE.sub(" ", page_html))
    clusters: list[list[str]] = []

    def _replace_cite(m: re.Match[str]) -> str:
        anchors = list(dict.fromkeys(urllib.parse.unquote(a) for a in HREF_ANCHOR_RE.findall(m.group(1))))
        idx = len(clusters)
        clusters.append(anchors)
        return f" @@CITE_{idx}@@ "

    marked_html = LTX_CITE_RE.sub(_replace_cite, body_html)
    marked_html = HEADING_RE.sub(lambda m: f"\n@@HEADING:{_strip_tags(m.group(2))}@@\n", marked_html)
    marked_html = FIGCAPTION_RE.sub(lambda m: f"\n@@CAPTION@@ {_strip_tags(m.group(1))}\n", marked_html)
    body_text = _strip_tags(marked_html)

    lead_text = " ".join(part for part in (title, summary) if part)
    intro_text = " ".join(part for part in (lead_text, body_text[:12000]) if part)
    if not EXPERIMENT_ASSERTION_RE.search(intro_text):
        return []
    hardware = detect_hardware(lead_text) or detect_hardware(intro_text)
    if not hardware:
        return []

    source_clean = strip_arxiv_version(source_arxiv_id) if source_arxiv_id else ""
    evidence: dict[str, dict[str, Any]] = {}

    def _rec(bid: str) -> dict[str, Any]:
        return evidence.setdefault(bid, {
            "score": 0, "strong": 0, "medium": 0, "targeted": 0,
            "caption_hits": 0, "best_quote": "", "best_quote_score": -1, "best_section": "",
        })

    current_section = ""
    for line in body_text.split("@@HEADING:"):
        if "@@" in line and not line.startswith("@@CAPTION@@"):
            h_end = line.find("@@")
            cand_head = line[:h_end].strip()
            if len(cand_head) <= 160:
                current_section = cand_head
                line = line[h_end + 2 :]
        in_protocol = bool(PROTOCOL_SECTION_RE.search(current_section))
        in_outlook = bool(OUTLOOK_SECTION_RE.search(current_section))

        chunks = re.split(r"(?<!\bRef)(?<!\bRefs)(?<!\bFig)(?<!\bFigs)(?<!\bSec)(?<!\bEq)(?<!\bal)[.!?]\s+", line)
        for chunk in chunks:
            if "@@CITE_" not in chunk or len(chunk) > 850:
                continue
            is_caption = "@@CAPTION@@" in chunk
            sent = chunk.replace("@@CAPTION@@", "").strip()
            if NON_EXPERIMENTAL_SENT_RE.search(sent):
                continue

            clean_quote = clean_text(re.sub(r"\s*@@CITE_\d+@@\s*", " [Ref.] ", sent), 280)
            strong_cids: set[int] = set()
            medium_cids: set[int] = set()

            for pat in STRONG_IMPL_RES:
                for m in pat.finditer(sent):
                    strong_cids.add(int(m.group("cid")))
            for pat in MEDIUM_IMPL_RES:
                for m in pat.finditer(sent):
                    cid = int(m.group("cid"))
                    if cid not in strong_cids:
                        medium_cids.add(cid)

            all_cids = [int(x) for x in re.findall(r"@@CITE_(\d+)@@", sent)]
            has_action = bool(ACTION_VERB_RE.search(sent))

            for cid in dict.fromkeys(all_cids):
                anchors = clusters[cid] if 0 <= cid < len(clusters) else []
                if not anchors or len(anchors) > MAX_CITE_CLUSTER:
                    continue
                for bid in anchors:
                    binfo = bibs.get(bid)
                    if not binfo or binfo.skip:
                        continue
                    if source_clean and binfo.target_id == f"arxiv/{source_clean}":
                        continue
                    if not (binfo.target_id or binfo.doi or binfo.title):
                        continue

                    st = _rec(bid)
                    st["targeted"] += 1
                    pts = 0
                    if cid in strong_cids:
                        st["strong"] += 1
                        pts = 5 if not in_outlook else 3
                    elif cid in medium_cids:
                        st["medium"] += 1
                        pts = 3 if (in_protocol or is_caption) else (2 if not in_outlook else 1)
                    elif is_caption and has_action:
                        st["caption_hits"] += 1
                        pts = 2
                    elif has_action and not in_outlook:
                        pts = 1
                    st["score"] += pts
                    if pts > st["best_quote_score"] or (pts == st["best_quote_score"] and len(clean_quote) > len(st["best_quote"])):
                        st["best_quote"] = clean_quote
                        st["best_quote_score"] = pts
                        st["best_section"] = current_section

    ranked: list[tuple[int, int, str, ImplementationMatch]] = []
    for bid, st in evidence.items():
        qualifies = (
            st["strong"] >= 1
            or (st["medium"] >= 1 and (st["targeted"] >= 2 or st["caption_hits"] >= 1) and st["score"] >= 5)
        )
        if not qualifies:
            continue
        binfo = bibs[bid]
        ranked.append((st["score"], st["targeted"], bid, ImplementationMatch(
            target_id=binfo.target_id,
            target_doi=binfo.doi,
            target_title=binfo.title,
            bib_raw=binfo.raw,
            hardware=hardware,
            quote=st["best_quote"],
            section=clean_text(st["best_section"], 80),
            score=st["score"],
            mentions=st["targeted"],
            strong_hits=st["strong"],
        )))

    ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))
    out: list[ImplementationMatch] = []
    seen_targets: set[str] = set()
    for _, _, _, hit in ranked:
        dedup = hit.target_id or (f"doi:{hit.target_doi}" if hit.target_doi else f"title:{hit.target_title.lower()}")
        if dedup in seen_targets:
            continue
        seen_targets.add(dedup)
        out.append(hit)
        if len(out) >= MAX_LINKS_PER_EXPERIMENT:
            break
    return out


def fetch_arxiv_html(arxiv_id: str, *, refresh: bool = False, user_agent: str = "delphi-experiments/1.0") -> str | None:
    clean_id = strip_arxiv_version(arxiv_id)
    url = f"https://arxiv.org/html/{clean_id}"
    raw = cached_bytes(url, "html", timeout=25, retries=2, refresh=refresh, cache_root=CACHE, user_agent=user_agent)
    if raw and (b"ltx_" in raw[:12000] or b"<article" in raw[:12000]):
        return raw.decode("utf-8", "replace")
    return None


def _arxiv_id(value: str) -> str:
    return strip_arxiv_version(re.sub(r"^arxiv/", "", value.strip()).removesuffix("/"))


def print_implementations(*, ids: list[str], refresh: bool = False) -> int:
    """Prints the experimental implementations found in each paper's arXiv HTML."""
    for raw_id in ids:
        aid = _arxiv_id(raw_id)
        page = fetch_arxiv_html(aid, refresh=refresh, user_agent=SB.USER_AGENT)
        if not page:
            print(f"arxiv/{aid}: no LaTeXML HTML available")
            continue
        hits = extract_implementations(page, source_arxiv_id=aid)
        print(f"arxiv/{aid}: {len(hits)} experimental implementation match(es)")
        for h in hits:
            target = h.target_id or (f"doi:{h.target_doi}" if h.target_doi else f"title:{h.target_title[:70]}")
            print(f"  -> {target} [score={h.score} mentions={h.mentions} {h.hardware.platform}: {h.hardware.summary}]")
            print(f"     {h.quote}")
    return 0
