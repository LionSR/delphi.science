"""Prove2Me URL/slug canonicalization, shared constants, regexes, and formalization-list helpers."""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path
from typing import Any

import citation_common as CC

MISSION_URL_RE = re.compile(r"^https?://(?:www\.)?prove2\.me/missions/([^/?#]+)", re.IGNORECASE)
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
CACHE_DIR = ROOT / ".cache" / "prove2me"
API_BASE = "https://prove2.me/api/v1"
SITE_BASE = "https://prove2.me"
PROVE2ME_PAPER_ARXIV = "2608.28433"  # Prove2Me's own platform paper, always linked in the site footer.
USER_AGENT = "Delphi.science/1.0 (+https://delphi.science; formal-verification-sync)"

PAPER_SOURCES = frozenset({
    "arxiv", "hexagon", "openai-math", "app", "cogentic", "yang-mills-group",
    "anthropic-science", "zenodo", "doi", "web",
})
PROBLEM_SOURCES = frozenset({
    "formal-conjectures", "unsolvedmath", "open-problem-garden", "iqoqi-oqp",
    "open-quantum-problems", "physics-commons", "physics-open-problems",
    "tnlean", "iamp", "qiqc",
})

NEXT_F_RE = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', re.S)
RSC_TEXT_CHUNK_RE = re.compile(r"(?:^|\n)([0-9a-f]+):T([0-9a-f]+),")
MISSION_HREF_RE = re.compile(r'href="(/missions/[^"?#]+)"')
PAGER_RE = re.compile(r'"Page ",(\d+)," of ",(\d+)')
MISSION_STATUS_RE = re.compile(r'"className":"h-mh-status[^"]*","children":"([^"]+)"')
THEOREM_STATUS_RE = re.compile(r'"className":"h-pedia-status[^"]*","children":"([^"]+)"')
GOAL_TITLE_RE = re.compile(r'"Goal"," · ",\["\$","\$L[^"]+",null,\{"text":"((?:\\.|[^"\\])*)"\}\]')
HTML_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)

ARXIV_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|html)/|arXiv:\s*)(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?",
    re.I,
)
DOI_RE = re.compile(r"(?:doi\.org/|doi:\s*)(10\.\d{4,9}/[^\s\"\\)>,\];]+)", re.I)
HEXAGON_RE = re.compile(r"hexagonmath\.org/abs/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
OPENAI_MATH_RE = re.compile(r"github\.com/openai/math/(?:blob|tree)/[^/\s\"\\)\]]+/([^\s\"\\)\]]+)", re.I)
GITHUB_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
REF_HEADING_RE = re.compile(r"(?m)^#{1,3}\s+References\b")

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is",
    "it", "of", "on", "or", "that", "the", "to", "via", "with", "without", "using",
})

GREEK_MAP = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon",
    "ζ": "zeta", "η": "eta", "θ": "theta", "κ": "kappa", "λ": "lambda",
    "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma",
    "τ": "tau", "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "gamma", "Δ": "delta", "Θ": "theta", "Λ": "lambda", "Ξ": "xi",
    "Π": "pi", "Σ": "sigma", "Φ": "phi", "Ψ": "psi", "Ω": "omega",
}


def _clean(value: Any, limit: int = 240) -> str:
    return CC.clean_text(value, limit)


def encode_mission_slug(name: str) -> str:
    """Encodes a Prove2Me mission name into its canonical URL slug (`~` -> `~t`, `_` -> `~u`, `/` -> `~s`, ` ` -> `_`)."""
    escaped = str(name or "").replace("~", "~t").replace("_", "~u").replace("/", "~s").replace(" ", "_")
    return urllib.parse.quote(escaped, safe="-_.!~*'()")


def decode_mission_slug(slug: str) -> str:
    """Reverses Prove2Me's mission slug encoding back to the raw mission name."""
    raw = urllib.parse.unquote(slug)
    return raw.replace("_", " ").replace("~u", "_").replace("~s", "/").replace("~t", "~")


def canonical_prove2me_url(url: str) -> str:
    """Normalizes a Prove2Me mission or theorem URL (strips query strings/fragments, normalizes host)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    if raw.startswith("/"):
        raw = f"{SITE_BASE}{raw}"
    p = urllib.parse.urlsplit(raw)
    host = p.netloc.lower().removeprefix("www.")
    if host != "prove2.me":
        return ""
    path = p.path.rstrip("/")
    if not (path.startswith("/missions/") or path.startswith("/theorems/")):
        return ""
    return f"{SITE_BASE}{path}"


def prove2me_path_key(url: str) -> str:
    """Stable decoded path key for deduplicating Prove2Me URLs across encoding variants."""
    canon = canonical_prove2me_url(url)
    if not canon:
        return ""
    path = urllib.parse.urlsplit(canon).path
    return urllib.parse.unquote(path).strip("/")


def _mission_url(mission_id: str, mission_name: str = "") -> str:
    if mission_name and re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", mission_id, re.I):
        return f"{SITE_BASE}/missions/{encode_mission_slug(mission_name)}"
    return f"{SITE_BASE}/missions/{urllib.parse.quote(mission_id, safe='')}"


def _theorem_url(theorem_id: str) -> str:
    return f"{SITE_BASE}/theorems/{urllib.parse.quote(theorem_id, safe='')}"


def mission_id_from_url(url: str) -> str:
    """Extracts the mission ID from a https://prove2.me/missions/<id> URL, or empty string."""
    match = MISSION_URL_RE.match(str(url or "").strip())
    if not match:
        return ""
    return urllib.parse.unquote(match.group(1)).strip()


def stale_prove2me_keys(
    existing: list[tuple[str, str]],
    emitted: set[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Returns previously synced (target_id, artifact_url) keys no longer present in a full Prove2me sync."""
    return [key for key in existing if key not in emitted]


def merge_formalizations_list(existing: list[str] | None, new_url: str) -> list[str]:
    """Deduplicates a record's `formalizations[]` while stripping `?invite=1` from Prove2Me URLs."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in [*(existing or []), new_url]:
        s = str(raw or "").strip()
        if not s:
            continue
        canon = canonical_prove2me_url(s) or s
        key = prove2me_path_key(canon) or canon
        if key not in seen:
            seen.add(key)
            out.append(canon)
    return out
