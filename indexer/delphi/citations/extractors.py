"""Per-source bibliographic reference extractors (Hexagon, Palomar, OpenAI Math, Zenodo, aiXiv.online, PDFs, repos)."""

from __future__ import annotations

import functools
import re
import urllib.parse
from collections import defaultdict
from typing import Any

from delphi.core.pdf import pdf_pages_text
import delphi.citations.software as SW
import delphi.core as CC
import delphi.sources as S
from delphi.citations.software import extract_lean_deps_from_repo
from delphi.core import OWNER_REPO_RE, VALID_RELATIONS, clean_url, parse_bibtex, parse_tex_bibitems
from delphi.core.identity import bibtex_reference, reference


def _numbered(rec: dict[str, Any], refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The references as rows of record_references, in the order the work lists them."""
    return [{"citing_id": rec["id"], "ref_index": i, **ref} for i, ref in enumerate(refs)]


def _pdf_references(url: str, *, timeout: int = 25) -> list[dict[str, Any]]:
    pdf = CC.cached_bytes(url, "pdf", timeout=timeout) if url else None
    return [reference(item["raw_text"], item["parsed"], "pdf_refs") for item in parse_pdf_references(pdf)] if pdf else []


def extract_hexagon(rec: dict[str, Any]) -> list[dict[str, Any]]:
    key = rec["id"].split("/", 1)[1]
    version = (rec["record"] or {}).get("version")
    work = None
    for name in (f"{key}v{version}", key) if version else (key,):
        data = CC.cached_json(f"https://hexagonmath.org/api/v1/works/{name}", "hexagon")
        if data and isinstance(data.get("work"), dict):
            work = data["work"]
            break
    if not work:
        return []
    out = []
    for idx, b in enumerate(work.get("bibliography") or []):
        raw = (b.get("displayText") or "").strip()[:1200]
        if not raw:
            continue
        parsed = {k: b.get(k) for k in ("citationKey", "doi", "arxivId", "mathlakeId", "externalUrl") if b.get(k)}
        ref = reference(raw, parsed, "hexagon_api", arxiv_id=b.get("arxivId"), hex_id=b.get("mathlakeId"), doi=b.get("doi"), url=b.get("externalUrl"))
        out.append({**ref, "ref_index": idx})  # its place in the bibliography, counting entries without text
    return _numbered(rec, out)


def extract_palomar(rec: dict[str, Any]) -> list[dict[str, Any]]:
    json_url = (rec["record"] or {}).get("json")
    if not json_url:
        key = rec["id"].split("/", 1)[1]
        json_url = f"https://data.palomar-registry.org/entries/{key}.json"
    full = CC.cached_json(json_url, "palomar")
    if not isinstance(full, dict):
        return []
    prov = full.get("provenance") or {}
    out = []
    for m in prov.get("mathematical_sources") or []:
        rel = m.get("relationship") or "cites"
        if rel not in VALID_RELATIONS:
            rel = "cites"
        ident = m.get("identifier") or m.get("location") or ""
        title = m.get("title") or ""
        raw = f"{title} ({ident})".strip()[:1200]
        parsed = {k: m.get(k) for k in ("title", "identifier", "location", "relationship", "type") if m.get(k)}
        out.append(reference(
            raw or ident or "(untitled source)", parsed, "palomar_api", rel, url=m.get("location") or ident, raw_text=f"{ident} {title}",
        ))
    for rf in prov.get("related_formalizations") or []:
        ident = rf.get("identifier") or ""
        note = (rf.get("note") or "")[:400]
        if not ident and not note:
            continue
        out.append(reference(
            f"{ident}: {note}".strip(": ")[:1200], {"identifier": ident, "note": note}, "palomar_api", "uses", url=ident, raw_text=f"{ident} {note}",
        ))
    # Also extract direct Lean 4 project dependencies (lakefile.toml / lakefile.lean / lake-manifest.json) at the pinned commit.
    src_info = full.get("source") or {}
    repo = (src_info.get("repository") or "").strip()
    commit = (src_info.get("commit") or "").strip() or "main"
    proj_path = (src_info.get("project_path") or "").strip().strip("/")
    if repo and OWNER_REPO_RE.match(repo):
        out += extract_lean_deps_from_repo(rec["id"], repo, commit, subpath=proj_path)
    return _numbered(rec, out)


@functools.lru_cache(maxsize=1)
def openai_math_tree() -> dict[str, list[str]]:
    root = CC.cached_json("https://api.github.com/repos/openai/math/git/trees/main", "github-tree", timeout=20)
    if not root:
        return {}
    pre = next((x["sha"] for x in root.get("tree") or [] if x["path"] == "preprints"), None)
    if not pre:
        return {}
    tree = CC.cached_json(f"https://api.github.com/repos/openai/math/git/trees/{pre}?recursive=1", "github-tree", timeout=25)
    by_folder: dict[str, list[str]] = defaultdict(list)
    for item in (tree or {}).get("tree") or []:
        if item.get("type") == "blob":
            p = item["path"]
            by_folder[p.split("/", 1)[0]].append(p)
    return dict(by_folder)


def extract_openai_math(rec: dict[str, Any]) -> list[dict[str, Any]]:
    tree = openai_math_tree()
    url = rec["url"] or ""
    m = re.search(r"/preprints/([^/?#]+)", url)
    folder = urllib.parse.unquote(m[1]) if m else ""
    if folder not in tree:
        key = rec["id"].split("/", 1)[1]
        oai = S.OpenAIMath()
        hits = sorted(f for f in tree if oai.DATED.sub("", f) == key)
        folder = hits[-1] if hits else ""
    if not folder or folder not in tree:
        return []
    paths = tree[folder]

    def read(path: str) -> str:
        return CC.cached_text(f"https://raw.githubusercontent.com/openai/math/main/preprints/{urllib.parse.quote(path)}", "openai-math") or ""

    if bibs := sorted(p for p in paths if p.endswith(".bib")):
        return _numbered(rec, [bibtex_reference(item) for item in parse_bibtex(read(bibs[0]))])

    texs = [p for p in paths if p.endswith(".tex")]
    texs.sort(key=lambda x: (0 if re.search(r"ref|bib", x.rsplit("/", 1)[-1], re.I) else 1 if x.endswith(("paper.tex", "main.tex")) else 2, len(x)))
    for path in texs[:4]:
        if found := parse_tex_bibitems(read(path)):
            return _numbered(rec, [reference(item["raw_text"], item["parsed"], "tex_bibitem") for item in found])
    return []


def parse_reference_text(full: str) -> list[dict[str, Any]]:
    """Extracts bracketed or numbered entries from a plain-text bibliography."""
    matches = list(re.finditer(
        r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)(?:\s+and\s+(?:prior\s+art|related\s+work))?\s*$",
        full,
    ))
    ref_text = full[matches[-1].end() :] if matches else full
    end = re.search(
        r"(?im)^\s*(?:contributions\s+and\s+review\s+status|acknowledg(?:e)?ments?|appendix(?:\s+[A-Z0-9]+)?)\s*$",
        ref_text,
    )
    if end:
        ref_text = ref_text[: end.start()]
    for _ in range(4):
        repaired = re.sub(r"(https?://[^\s]+)-\s+([A-Za-z0-9_.-]+)", r"\1-\2", ref_text)
        if repaired == ref_text:
            break
        ref_text = repaired
    parts = re.split(r"(?m)^\s*(?:\[([^\]]{1,24})\]|(\d{1,3})[.)])\s+", ref_text)
    out = []
    for i in range(1, len(parts) - 2, 3):
        key = (parts[i] or parts[i + 1]).strip()
        txt = re.sub(r"\s+", " ", parts[i + 2]).strip()
        if len(txt) >= 15:
            out.append({"raw_text": txt[:1200], "parsed": {"citation_key": key}})
    return out if matches or len(out) >= 2 else []


def parse_pdf_references(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """Extracts numbered or bracketed reference entries from the References section of a PDF."""
    pages = pdf_pages_text(pdf_bytes, lambda n: range(max(0, n - 18), n))
    full = "\n\n".join(pages)
    matches = list(re.finditer(
        r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)(?:\s+and\s+(?:prior\s+art|related\s+work))?\s*$",
        full,
    ))
    return parse_reference_text(full if matches else "\n\n".join(pages[-3:]))


def extract_zenodo(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts structured Zenodo references, or the bibliography in the primary manuscript PDF."""
    key = rec["id"].split("/", 1)[1]
    data = CC.cached_json(f"https://zenodo.org/api/records/{key}", "zenodo", timeout=20)
    if not isinstance(data, dict):
        return []
    metadata = data.get("metadata") or {}
    out = []
    for item in metadata.get("references") or []:
        if isinstance(item, str):
            raw, parsed = item.strip(), {}
        elif isinstance(item, dict):
            identifier = str(item.get("identifier") or "").strip()
            raw = str(item.get("reference") or item.get("title") or identifier).strip()
            parsed = {k: item.get(k) for k in ("reference", "title", "identifier", "scheme") if item.get(k)}
            scheme = str(item.get("scheme") or "").lower()
            if identifier and scheme == "doi":
                parsed["doi"] = identifier
            elif identifier and scheme == "url":
                parsed["url"] = identifier
        else:
            continue
        if not raw:
            continue
        out.append(reference(raw[:1200], parsed, "zenodo_api", doi=parsed.get("doi"), url=parsed.get("url"), raw_text=raw))
    if out:
        return _numbered(rec, out)

    def pdf_rank(f: dict[str, Any]) -> tuple[int, int, str]:
        name = str(f.get("key") or "").lower()
        supplementary = bool(re.search(r"supp(?:lement|lementary)|appendix", name))
        manuscript = bool(re.search(r"manuscript|preprint|paper|main", name))
        return supplementary, not manuscript, name

    pdfs = sorted(
        (f for f in data.get("files") or [] if str(f.get("key") or "").lower().endswith(".pdf")),
        key=pdf_rank,
    )
    for f in pdfs[:3]:
        if refs := _pdf_references((f.get("links") or {}).get("self") or "", timeout=30):
            return _numbered(rec, refs)
    return []


def extract_github_like(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts references from Anthropic Science, Cogentic PDFs, or GitHub/Lean/APP/Yang–Mills repos."""
    src = rec["source"]
    if src == "anthropic-science":
        html_text = CC.cached_text(rec["url"], "web")
        if not html_text:
            return []
        urls = dict.fromkeys(clean_url(m[1]) for m in re.finditer(r'href=["\']?(https?://[^"\'\s>]+)', html_text))
        links = [reference(u, {"url": u}, "html_href", url=u) for u in urls if u]
        return _numbered(rec, [link for link in links if link["target_id"] and link["target_id"] != rec["id"]])

    # Cogentic & Anthropic Crypto Notes live inside huge monorepos: fetch their PDFs directly instead of listing the monorepo tree.
    if src in ("cogentic", "anthropic-crypto-notes"):
        pdf_url = (rec["record"] or {}).get("pdf") or ""
        return _numbered(rec, _pdf_references(pdf_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")))

    return SW.extract_github_repo_refs(rec)


def extract_repo(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Single-pass repository extractor (Lake, CITATION.cff, formalization.yaml, NOTICE, pyproject, bibliographies, forks)."""
    return SW.extract_github_repo_refs(rec)


def extract_aixiv_online(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts references from an aixiv-online packet's verified GitHub repo and (if no bib/tex found) its PDF bibliography."""
    refs = SW.extract_github_repo_refs(rec)
    has_bib = any(r.get("extractor") in ("bibtex", "tex_bibitem", "pdf_refs") for r in refs)
    if has_bib:
        return refs
    seen = {(r.get("target_id"), r.get("target_url")) for r in refs if r.get("target_id") or r.get("target_url")}
    out = list(refs)
    for ref in _pdf_references(str((rec["record"] or {}).get("pdf") or "").strip()):
        named = (ref["target_id"], ref["target_url"])
        if named in seen:
            continue
        if any(named):
            seen.add(named)
        out.append({"citing_id": rec["id"], "ref_index": len(out), **ref})
    return out


EXTRACTORS = {
    "hexagon": extract_hexagon,
    "aixiv-online": extract_aixiv_online,
    "palomar": extract_palomar,
    "openai-math": extract_openai_math,
    "app": extract_github_like,
    "cogentic": extract_github_like,
    "yang-mills-group": extract_github_like,
    "anthropic-science": extract_github_like,
    "anthropic-crypto-notes": extract_github_like,
    "zenodo": extract_zenodo,
    "github": extract_repo,
    "lean": extract_repo,
}
