"""Lean artifacts in text: which repository links and arXiv ancillary files a comment or abstract offers as a formalization."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

import delphi.core as CC
import delphi.manifests as RP

# A Lean mention strong enough to stand on its own (bare "lean" is also an ordinary English word).
STRONG_LEAN_RE = re.compile(
    r"\blean\s?4\b|\bmathlib4?\b|\blean\s+(?:formali[sz]ation|formali[sz]ed|proof|proofs|code|project|"
    r"repository|development|verification|verified|files?|sources?|library|certificates?|encodings?|checks?|"
    r"companion|illustration|ancillary)\b|\blean\s*/\s*coq\s+formal\s+checks\b|"
    r"\b(?:formali[sz]ed|formali[sz]ation|verified|checked|proved|proven)\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\blean\s+(?:theorem\s+)?prover\b",
    re.I,
)
DECLARED_LEAN_RE = re.compile(
    r"\blean\s?4?\s+(?:formali[sz]ation|verification|proofs?|sources?|files?|certificates?|encodings?|checks)\b|"
    r"\b(?:formali[sz]ed|formali[sz]ation|verified|checked|proved|proven)\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\bwe\s+(?:\w+\s+){0,3}formali[sz]\w*\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\bmachine[- ]check(?:ed|s|ing)?\s+(?:\w+\s+){0,3}in\s+lean\b|"
    r"\b(?:full\s+)?generated\s+lean\s+code\b",
    re.I,
)
ANY_LEAN_RE = re.compile(r"\blean\b|\bmathlib\b", re.I)
FORMALIZATION_CONTEXT_RE = re.compile(r"\bformali[sz](?:ation|ed)\b", re.I)
REPO_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(github\.com|gitlab\.com|codeberg\.org)/"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)((?:/(?:-/)?(?:tree|blob|pull|commit|commits)/[^\s,;)\]}>\"']+)?)",
    re.I,
)
REPO_HOST_RE = re.compile(r"(?:github\.com|gitlab\.com|codeberg\.org)/", re.I)
ANCILLARY_RE = re.compile(r"\bancillary\b|\banc/", re.I)
SKIP_OWNERS = frozenset({"leanprover", "leanprover-community", "lean-forward", "lean-dojo"})
# Statement-only catalogs, blanket library root manifests, and multi-package corpora handled by `sync-corpora`.
SKIP_REPOS = frozenset({
    "google-deepmind/formal-conjectures",
    "n1stal/conjecture-lab",
    "ajt60gaibb/openproblemsinnla",
    "facebookresearch/atlas-lean",
    "leanpool/lean-pool",
    "openai/math",
})


def _is_skipped_repo(slug: str) -> bool:
    low = (slug or "").lower()
    return low in SKIP_REPOS or low.startswith("google-deepmind/formal-papers")


SKIP_TARGET_IDS = RP.SKIP_FORMALIZE_TARGETS
PLATFORM_LABELS = {
    "palomar": "Palomar",
    "github": "GitHub",
    "gitlab": "GitLab",
    "codeberg": "Codeberg",
    "arxiv-anc": "arXiv ancillary files",
    "lean": "Lean repository",
}


def extract_artifacts(text: str, arxiv_id: str = "", *, context: str = "") -> list[dict[str, Any]]:
    """Finds Lean formalization artifacts (repository URLs, arXiv ancillary files) in an arXiv comment/abstract.

    Each artifact carries `strong=True` when the text or supplied paper context has an unambiguous Lean mention;
    callers confirm weak ones (bare "Lean") against the repository's language statistics before trusting them.
    """
    text = str(text or "")
    if not REPO_HOST_RE.search(text) and not (arxiv_id and ANCILLARY_RE.search(text)):
        return []
    context = str(context or text)
    if not ANY_LEAN_RE.search(context) and not FORMALIZATION_CONTEXT_RE.search(context):
        return []
    strong = bool(STRONG_LEAN_RE.search(context))
    declared = bool(DECLARED_LEAN_RE.search(context))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in REPO_URL_RE.finditer(text):
        host, owner, name, sub = m.group(1).lower(), m.group(2), m.group(3), m.group(4) or ""
        name = re.sub(r"\.git$", "", name.rstrip("."))
        sub = sub.rstrip(".")
        slug = f"{owner}/{name}".lower()
        proof_subpath = bool(re.search(r"^/(?:pull|commit|commits)/", sub, re.I))
        if not name or owner.lower() in SKIP_OWNERS or (slug in SKIP_REPOS and not proof_subpath):
            continue
        platform = host.split(".", 1)[0]
        key = f"{platform}:{owner.lower()}/{name.lower()}"
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "platform": platform,
            "repo": f"{owner}/{name}",
            "url": f"https://{host}/{owner}/{name}{sub}",
            "key": key,
            "strong": strong,
            "declared": declared,
        })
    ancillary_sources = bool(STRONG_LEAN_RE.search(text) or re.search(r"\bsources?\b", text, re.I))
    if arxiv_id and strong and ancillary_sources and ANCILLARY_RE.search(text):
        aid = CC.strip_arxiv_version(arxiv_id)
        out.append({
            "platform": "arxiv-anc",
            "repo": "",
            "url": f"https://arxiv.org/src/{aid}/anc",
            "key": f"arxiv-anc:{aid}",
            "strong": True,
            "declared": declared,
        })
    return out


def _github_raw_url(blob_url: str) -> str:
    m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", (blob_url or "").strip())
    if not m:
        return ""
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}/{m.group(4)}"


def _github_subpath(url: str) -> str:
    """Extracts a directory subpath from a GitHub /tree/<branch>/<dir> or /blob/<branch>/<dir>/<file> URL."""
    m = re.match(r"https?://github\.com/[^/]+/[^/]+/(?:tree|blob)/[^/]+/(.+)$", (url or "").strip())
    if not m:
        return ""
    sub = m.group(1).strip("/")
    if "/blob/" in (url or "") and "." in sub.rsplit("/", 1)[-1]:
        sub = sub.rsplit("/", 1)[0] if "/" in sub else ""
    return sub


def _palomar_entry_url(record_id: str) -> str:
    return f"https://palomar-registry.org/entry?id={urllib.parse.quote(record_id.split('/', 1)[-1], safe='')}"


def _repo_key(url: str) -> str:
    m = REPO_URL_RE.search(url or "")
    if not m:
        return ""
    name = re.sub(r"\.git$", "", m.group(3))
    return f"{m.group(1).lower().split('.', 1)[0]}:{m.group(2).lower()}/{name.lower()}"


def _repo_slug(url: str) -> str:
    m = REPO_URL_RE.search(url or "")
    if not m:
        return ""
    name = re.sub(r"\.git$", "", m.group(3))
    return f"{m.group(2)}/{name}"
