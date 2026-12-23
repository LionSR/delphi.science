"""Title/author normalization and Next.js RSC/HTML parsers for public Prove2Me catalog and detail pages."""

from __future__ import annotations

import html as html_mod
import json
import re
import unicodedata
import urllib.parse
from typing import Any

from delphi.core.identity import clean_text
from .urls import (
    ARXIV_RE,
    DOI_RE,
    GITHUB_REPO_RE,
    GOAL_TITLE_RE,
    GREEK_MAP,
    HEXAGON_RE,
    HTML_TITLE_RE,
    MISSION_HREF_RE,
    MISSION_STATUS_RE,
    NEXT_F_RE,
    OPENAI_MATH_RE,
    PAGER_RE,
    PROVE2ME_PAPER_ARXIV,
    REF_HEADING_RE,
    RSC_TEXT_CHUNK_RE,
    SITE_BASE,
    STOPWORDS,
    THEOREM_STATUS_RE,
    canonical_prove2me_url,
    decode_mission_slug,
    encode_mission_slug,
)


def norm_title(text: Any) -> str:
    """Normalizes paper and mission titles across LaTeX spacing, Greek symbols, dashes, and punctuation."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = re.sub(r"\\\\\[[^\]]*\]", " ", s)
    s = s.replace("\\\\", " ").replace("`", "")
    for ch, word in GREEK_MAP.items():
        s = s.replace(ch, f" {word} ")
    s = re.sub(
        r"\\(?:mathrm|mathbf|mathcal|mathbb|mathsf|mathit|boldsymbol|boldmath|text|operatorname|rm|bf)\{([^}]*)\}",
        r"\1",
        s,
    )
    s = re.sub(r"\\([a-zA-Z]+)", r" \1 ", s)
    s = s.replace("$", " ")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def strip_mission_qualifier(name: str) -> list[str]:
    """Produces normalized candidate title variants for mission names with `(OpenAI)` or `: Theorem ...` suffixes."""
    variants: list[str] = []
    base = norm_title(name)
    if base:
        variants.append(base)
    trimmed = re.sub(r"\s*\((?:OpenAI|arXiv[^)]*|updated|revised|compact[^)]*)\)\s*$", "", name, flags=re.I).strip()
    if trimmed and trimmed != name:
        nv = norm_title(trimmed)
        if nv and nv not in variants:
            variants.append(nv)
    for sep in (" — ", " – ", ": Theorem ", ": theorem ", ": Main Theorem", ": Corollary ", ": Lemma "):
        if sep in name:
            prefix = name.split(sep, 1)[0].strip()
            np = norm_title(prefix)
            if len(np) >= 28 and len(np.split()) >= 4 and np not in variants:
                variants.append(np)
    return variants


def title_tokens(text: str) -> set[str]:
    return {t for t in norm_title(text).split() if len(t) >= 3 and t not in STOPWORDS}


def author_surnames(authors: list[str] | None) -> list[str]:
    """Extracts normalized non-trivial author surnames for corroborating title matches."""
    out: list[str] = []
    for raw in authors or []:
        s = unicodedata.normalize("NFKD", str(raw or ""))
        s = "".join(ch for ch in s if not unicodedata.combining(ch))
        s = re.sub(r"\([^)]*\)", "", s).strip()
        if not s:
            continue
        if "," in s:
            last = s.split(",", 1)[0].strip()
        else:
            parts = [p for p in re.split(r"\s+", s) if p and not p.endswith(".")]
            last = parts[-1] if parts else ""
        low = re.sub(r"[^a-z0-9-]", "", last.lower())
        if len(low) >= 4 and low not in out:
            out.append(low)
    return out


def decode_next_f(html: str) -> str:
    """Decodes Next.js App Router `self.__next_f.push([1, ...])` RSC payload chunks."""
    out: list[str] = []
    for raw in NEXT_F_RE.findall(html):
        try:
            out.append(json.loads(f'"{raw}"'))
        except ValueError:
            continue
    return "".join(out)


def extract_rsc_text_chunks(decoded: str) -> list[str]:
    """Extracts standalone `id:T<hexlen>,<utf8-text>` chunks from a decoded Next.js RSC stream."""
    chunks: list[str] = []
    pos = 0
    while m := RSC_TEXT_CHUNK_RE.search(decoded, pos):
        byte_len = int(m.group(2), 16)
        start = m.end()
        rest = decoded[start:]
        enc = rest.encode("utf-8")
        if byte_len <= len(enc):
            chunk = enc[:byte_len].decode("utf-8", "ignore")
            chunks.append(chunk)
            pos = start + len(chunk)
        else:
            chunks.append(rest)
            break
    return chunks


def parse_catalog_page(html: str) -> tuple[list[dict[str, Any]], int, int]:
    """Parses one public `/missions` HTML page into `(missions, current_page, total_pages)`."""
    decoded = decode_next_f(html)
    missions: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        idx = decoded.find('"mission":{"id":"', pos)
        if idx == -1:
            break
        start = idx + len('"mission":')
        try:
            obj, end = decoder.raw_decode(decoded, start)
            if isinstance(obj, dict) and obj.get("id") and obj.get("name"):
                missions.append(obj)
            pos = end
        except ValueError:
            pos = start + 1

    raw_hrefs = [html_mod.unescape(h) for h in MISSION_HREF_RE.findall(html)]
    hrefs: list[str] = []
    for h in raw_hrefs:
        canon = canonical_prove2me_url(h)
        if canon and canon not in hrefs:
            hrefs.append(canon)

    href_by_name: dict[str, str] = {}
    href_by_norm: dict[str, str] = {}
    for h in hrefs:
        slug = urllib.parse.urlsplit(h).path.removeprefix("/missions/")
        decoded_name = decode_mission_slug(slug)
        href_by_name.setdefault(decoded_name.strip().lower(), h)
        href_by_norm.setdefault(norm_title(decoded_name), h)

    for i, m in enumerate(missions):
        name = str(m.get("name") or "")
        url = (
            href_by_name.get(name.strip().lower())
            or href_by_norm.get(norm_title(name))
            or (hrefs[i] if len(hrefs) == len(missions) else "")
        )
        if not url:
            url = f"{SITE_BASE}/missions/{encode_mission_slug(name)}"
        m["url"] = canonical_prove2me_url(url)

    pager = PAGER_RE.search(decoded)
    cur_page, total_pages = (int(pager.group(1)), int(pager.group(2))) if pager else (1, 1)
    return missions, cur_page, total_pages


def _extract_identifiers(text: str) -> dict[str, list[str]]:
    arxivs = list(dict.fromkeys(
        m.group(1).lower() if "/" in m.group(1) else m.group(1)
        for m in ARXIV_RE.finditer(text)
        if m.group(1) != PROVE2ME_PAPER_ARXIV
    ))
    dois = list(dict.fromkeys(m.group(1).rstrip(".,;:)]").lower() for m in DOI_RE.finditer(text)))
    hexagons = list(dict.fromkeys(m.group(1) for m in HEXAGON_RE.finditer(text)))
    openai_paths = list(dict.fromkeys(m.group(1).rstrip(".,;:)]") for m in OPENAI_MATH_RE.finditer(text)))
    gh_repos = list(dict.fromkeys(m.group(1).lower() for m in GITHUB_REPO_RE.finditer(text)))
    return {
        "arxivs": arxivs,
        "dois": dois,
        "hexagons": hexagons,
        "openai_paths": openai_paths,
        "gh_repos": gh_repos,
    }


def parse_mission_detail(html: str, url: str) -> dict[str, Any]:
    """Parses a public `/missions/<slug>` page into goal statuses, goal titles, and primary/all identifiers."""
    decoded = decode_next_f(html)
    statuses = [s.strip().upper() for s in MISSION_STATUS_RE.findall(decoded) if s.strip()]
    goals: list[str] = []
    for raw_g in GOAL_TITLE_RE.findall(decoded):
        try:
            g = json.loads(f'"{raw_g}"')
        except ValueError:
            g = raw_g
        g = clean_text(g, 180)
        if g and g not in goals:
            goals.append(g)

    chunks = extract_rsc_text_chunks(decoded)
    goal_doc_texts: list[str] = []
    primary_texts: list[str] = []
    all_texts: list[str] = []
    lean_start_re = re.compile(r"^\s*(?:import|namespace|open|set_option|noncomputable|theorem|lemma|def|/--|/-!)\b")
    for ch in chunks:
        all_texts.append(ch)
        is_markdown_doc = bool(re.search(r"(?m)^##\s+(?:Motivation|Milestones|References|Overview|Goal)\b", ch))
        if not is_markdown_doc and lean_start_re.match(ch) and ("theorem " in ch or "/--" in ch):
            goal_doc_texts.append(ch)
            primary_texts.append(ch)
        else:
            parts = REF_HEADING_RE.split(ch, maxsplit=1)
            primary_texts.append(parts[0])

    all_blob = "\n".join(all_texts) if all_texts else decoded
    primary_blob = "\n".join(primary_texts) if primary_texts else decoded
    goal_blob = "\n".join(goal_doc_texts)

    if not statuses:
        outcome = "unknown"
    elif any(s == "OPEN" for s in statuses):
        outcome = "open"
    elif any(s == "DISPROVED" for s in statuses):
        outcome = "disproved"
    elif all(s == "PROVED" for s in statuses):
        outcome = "proved"
    else:
        outcome = "unknown"

    return {
        "url": canonical_prove2me_url(url),
        "outcome": outcome,
        "goal_statuses": statuses,
        "goals": goals[:5],
        "goal_ids": _extract_identifiers(goal_blob),
        "primary_ids": _extract_identifiers(primary_blob),
        "all_ids": _extract_identifiers(all_blob),
        "full_text": all_blob[:40000],
        "primary_text": primary_blob[:20000],
    }


def parse_theorem_detail(html: str, url: str) -> dict[str, Any]:
    """Parses a public `/theorems/<uuid>` page (for records linking directly to a Prove2Me theorem)."""
    decoded = decode_next_f(html)
    statuses = [s.strip().upper() for s in THEOREM_STATUS_RE.findall(decoded) if s.strip()]
    m_title = HTML_TITLE_RE.search(html)
    title = clean_text(html_mod.unescape(m_title.group(1)).removesuffix("· Prove2Me"), 200) if m_title else ""
    if "PROVED" in statuses:
        outcome = "proved"
    elif "DISPROVED" in statuses:
        outcome = "disproved"
    elif "OPEN" in statuses:
        outcome = "open"
    else:
        outcome = "unknown"
    return {
        "url": canonical_prove2me_url(url),
        "title": title,
        "outcome": outcome,
        "statuses": statuses,
    }
