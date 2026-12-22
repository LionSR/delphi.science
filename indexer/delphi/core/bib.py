"""Pure bibliography parsers for BibTeX entries and LaTeX `\\bibitem` lists."""

from __future__ import annotations

import re
from typing import Any


def parse_bibtex(bib_text: str) -> list[dict[str, Any]]:
    entries = []
    starts = [m.start() for m in re.finditer(r"(?m)^\s*@\w+\s*\{", bib_text)]
    for i, st in enumerate(starts):
        chunk = bib_text[st : starts[i + 1] if i + 1 < len(starts) else len(bib_text)].strip()
        if chunk.lower().startswith(("@comment", "@preamble", "@string")):
            continue
        hdr = re.match(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", chunk)
        if not hdr:
            continue
        fields: dict[str, Any] = {"entry_type": hdr[1].lower(), "citation_key": hdr[2]}
        for fm in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))", chunk, re.S):
            k = fm[1].lower()
            v = re.sub(r"\s+", " ", (fm[2] if fm[2] is not None else fm[3] if fm[3] is not None else fm[4])).strip()
            fields[k] = v
        entries.append({"raw_text": chunk[:1200], "parsed": fields})
    return entries


def parse_tex_bibitems(tex_text: str) -> list[dict[str, Any]]:
    """The entries of a thebibliography, also in a file that holds only its \\bibitem lines (the environment is in the
    file that inputs it), and when the paper writes them with a one-argument macro of its own around \\bibitem."""
    for macro in re.findall(r"\\(?:re)?newcommand\*?\s*\{?\\([A-Za-z]+)\}?\s*\[1\]\s*\{\s*\\bibitem", tex_text):
        tex_text = re.sub(rf"(?m)^(\s*)\\{macro}(?=\{{)", r"\1\\bibitem", tex_text)
    idx = tex_text.find("\\begin{thebibliography}")
    if idx == -1:
        first = re.search(r"(?m)^\s*\\bibitem\b", tex_text)
        if not first:
            return []
        idx = first.start()
    end = tex_text.find("\\end{thebibliography}", idx)
    body = tex_text[idx : end if end != -1 else len(tex_text)]
    parts = re.split(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", body)
    out = []
    for i in range(1, len(parts), 2):
        key = parts[i].strip()
        txt = re.sub(r"\s+", " ", parts[i + 1]).strip()
        if txt:
            out.append({"raw_text": txt[:1200], "parsed": {"citation_key": key}})
    return out
