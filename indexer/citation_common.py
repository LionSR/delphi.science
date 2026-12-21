"""Shared constants, HTTP caching, identity normalization, OpenAlex helpers, and citation DB persistence.

Leaf module for the citation pipeline: imports only stdlib, psycopg, sources, and store so
citations.py, software_citations.py, external_citations.py, repo_citations.py, arxiv_citations.py,
and repo_parsers.py share one canonical implementation without circular imports.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date as dt_date, timedelta
from pathlib import Path
from collections.abc import Iterable
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

import sources as S
import store

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".cache" / "citations"

# ---- Canonical source & relation registries ----

DEFAULT_SOURCES = (
    "hexagon", "aixiv-online", "palomar", "openai-math", "app", "cogentic",
    "yang-mills-group", "anthropic-science", "zenodo", "github", "lean",
)
PROBLEM_LIST_SOURCES = frozenset({
    "open-problem-garden", "unsolvedmath", "formal-conjectures",
    "qiqc", "iqoqi-oqp", "physics-commons", "physics-open-problems",
    "open-quantum-problems", "tnlean", "iamp",
})
VALID_RELATIONS = ("cites", "formalizes", "adapts", "extends", "uses", "reproduces", "background")
VALID_OUTCOMES = frozenset({"reproduced", "partial", "discrepancy", "failed"})

AI_CITED_SOURCES = (
    "openai-math", "hexagon", "aixiv-online", "palomar", "app", "cogentic",
    "yang-mills-group", "anthropic-science", "lean", "github",
)
AI_TARGET_SOURCES: frozenset[str] = frozenset({
    "openai-math", "hexagon", "aixiv-online", "palomar", "anthropic-science",
    "cogentic", "yang-mills-group", "app", "lean", "web",
})
# Core paper/preprint sources eligible as formalization targets (excludes problem lists and repos).
PAPER_SOURCES = (
    "arxiv", "openai-math", "hexagon", "app",
    "anthropic-science", "cogentic", "yang-mills-group", "web",
)
# Broader paper sources including Zenodo & aiXiv (used for cross-source work unification).
ALL_PAPER_SOURCES: frozenset[str] = frozenset((*PAPER_SOURCES, "aixiv-online", "zenodo"))


def strip_arxiv_version(aid: str) -> str:
    """Strips a trailing `vN` revision suffix from an arXiv identifier."""
    return re.sub(r"v\d+$", "", (aid or "").strip(), flags=re.IGNORECASE)


class UnionFind:
    """Path-compressed disjoint-set forest with deterministic lexicographic/numeric roots."""

    def __init__(self, items: Iterable[Any]):
        self.parent: dict[Any, Any] = {x: x for x in items}

    def find(self, x: Any) -> Any:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: Any, b: Any) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra < rb:
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb
        return True

GENERIC_AUTHORS = {
    "openai", "google", "anthropic", "deepmind", "google deepmind",
    "unknown", "anonymous", "et al", "et al.",
}
TWO_LETTER_NON_SURNAMES = frozenset({
    "jr", "sr", "ii", "iv", "vi", "et", "al", "dr", "mr", "ms",
    "of", "on", "in", "at", "by", "to", "an", "as", "or", "is", "it", "st",
})
COMMUNITY_GH_ORGS = frozenset({
    "leanprover-community", "leanprover", "google-deepmind", "google-research",
    "facebookresearch", "huggingface", "pytorch", "jax-ml",
})

# Standard Lean 4 / Mathlib toolchain & build-infrastructure repositories excluded from research dependency edges.
LEAN_STDLIB_NAMES = frozenset({
    "lean4", "mathlib", "mathlib4", "batteries", "std", "std4", "aesop", "proofwidgets", "proofwidgets4",
    "qq", "quote4", "importgraph", "import-graph", "leansearchclient", "plausible", "cli", "lean4-cli",
    "doc-gen4", "docgen4", "unicodebasic", "md4lean", "bibtexquery", "subverso", "verso", "checkdecls", "lake",
    "leanarchitect", "lean4checker", "elan", "leansqlite", "lean4-parser", "alloy", "lean4-alloy",
})
LEAN_INFRA_REPOS: frozenset[str] = frozenset({
    "leanprover-community/mathlib",
    "leanprover-community/mathlib4",
    "leanprover-community/batteries",
    "leanprover-community/aesop",
    "leanprover-community/quote4",
    "leanprover-community/import-graph",
    "leanprover-community/leansearchclient",
    "leanprover-community/plausible",
    "leanprover-community/proofwidgets4",
    "leanprover-community/proofwidgets",
    "leanprover-community/lean4-cli",
    "leanprover-community/llm",
    "leanprover-community/repl",
    "leanprover/doc-gen4",
    "leanprover/lean4-cli",
    "leanprover/verso",
    "leanprover/std4",
    "leanprover/lean4",
    "leanprover/lake",
    "leanprover/subverso",
    "leanprover/lean4checker",
    "leanprover/reservoir-index",
    "leanprover/elan",
    "leanprover/verso-blueprint",
    "leanprover/verso-slides",
    "leanprover/leansqlite",
    "leanprover/illuminate",
    "leanprover-community/intentions",
    "dupuisf/bibtexquery",
    "acmepjz/md4lean",
    "patrickmassot/checkdecls",
    "patrickmassot/leanarchitect",
    "mhuisi/lean4-cli",
    "edayers/proofwidgets4",
    "fgdorais/lean4-unicode-basic",
    "fgdorais/lean4-parser",
    "tydeu/lean4-alloy",
})
LEAN_STDLIB_REPOS = LEAN_INFRA_REPOS

# General developer tooling, packaging, container, runtime, build-system, and blocked paper-factory
# organizations/repos (shared with site/lib/records/resolve.ts via site/lib/records/blocklist.json).
_BLOCKLIST = json.loads((ROOT / "site" / "lib" / "records" / "blocklist.json").read_text(encoding="utf-8"))
DEV_INFRA_OWNERS: frozenset[str] = frozenset(_BLOCKLIST["dev_infra_owners"]) | frozenset(_BLOCKLIST["venue_github_owners"])
DEV_INFRA_REPOS: frozenset[str] = frozenset(_BLOCKLIST["dev_infra_repos"])

RESEARCH_REPO_TOPICS: frozenset[str] = frozenset({
    "math", "mathematics", "physics", "quantum", "formal-verification", "formalization",
    "theorem-proving", "smt", "sat", "computer-algebra", "symbolic-computation",
    "scientific-computing", "combinatorics", "additive-combinatorics", "number-theory",
    "probability", "measure-theory", "algebra", "algebraic-geometry", "analysis", "geometry",
    "topology", "cryptography", "zero-knowledge", "logic", "category-theory", "spectral-theory",
    "palomar", "benchmark", "science", "chemistry", "biology", "numerical-analysis", "tensor-networks",
})
RESEARCH_REPO_DESC_RE = re.compile(
    r"\b(?:theorem|proofs?\s+of|formal\s+proofs?|proving|formaliz\w*|formal\s+verif\w*|machine-checked|"
    r"mathemat\w*|physics|quantum|conjectur\w*|scientific\s+computing|computer\s+algebra|smt\s+solver|"
    r"sat\s+solver|type\s+theory|type\s+inference|separation\s+logic|relativist\w*|semiring|"
    r"relational\s+algebra|axiomatic|manuscript|preprint|certificate|monograph|open\s+problems?|"
    r"blueprint|research\s+(?:paper|artifact|code|benchmark|workbench))\b",
    re.I,
)
DEV_TOOL_TOPICS: frozenset[str] = frozenset({
    "package-manager", "packaging", "command-runner", "task-runner", "build-tool", "build-system",
    "linter", "formatter", "sandbox", "sandbox-environment", "landlock", "flatpak", "containers",
    "devops", "devcontainer", "cli-tool", "dotfiles", "static-site", "personal-website", "astro",
    "blog", "mysql", "postgres", "postgresql", "sqlite", "redis", "http-client", "advent-of-code",
    "devtool", "devtools", "web", "http", "database", "ffi", "cli", "tui", "gui", "game",
    "editor", "lsp", "parser", "serialization", "json", "xml", "yaml",
})
DEV_TOOL_DESC_RE = re.compile(
    r"package\s+(?:and\s+project\s+)?manager|command\s+runner|task\s+runner|unprivileged\s+sandbox|"
    r"sandboxing\s+tool|using\s+landlock|static\s+(?:astro|hugo|jekyll|next\.?js|web)?\s*site|"
    r"personal\s+website|code\s+formatter|custom\s+linters?|formatter\s+and\s+linter|"
    r"(?:mysql|postgres(?:ql)?|sqlite3?|redis|hiredis)\s+(?:api|bindings?|client|driver)|"
    r"(?:async|mini[- ]?)redis|curl\s+wrapper.*http[- ]client|"
    r"terminal\s+(?:formatting|output)|ansi\s+escape|vscode\s+devcontainer|"
    r"development\s+environment\s+using\s+vscode|advent\s+of\s+code|playing\s+sudoku|"
    r"chess\s+in\s+lean|simple\s+raytracer|language\s+server\s+protocol\s+\(lsp\)\s+framework|"
    r"bitmap\s+utilities\s+with\s+png|render\s+slides\s+from\s+markdown|"
    r"claim\s+tasks\s+via\s+github\s+issue\s+comments",
    re.I,
)
DEV_TOOL_NAME_RE = re.compile(
    r"^(?:lean[-_]?(?:fmt|postgres|mysql|redis|http[-_]?client|markdown|slides|devcontainer.*)|"
    r"leanfmt|leanters|sqlite[-_]?lean|redis[-_]?lean|mini[-_]?redis|aoc\d{4}|advents?|"
    r"leansudoku|chess\.lean|lean4-raytracer|lean4-devcontainer-template|leansi|colorized)$",
    re.I,
)

# Shared multi-paper monorepos already represented by dedicated Delphi source adapters.
DEDICATED_MONOREPOS: frozenset[str] = frozenset({
    "openai/math",
    "google-deepmind/formal-conjectures",
    "google-research/google-research",
    "anthropics/formal-math",
    "anthropics/fermats-last-theorem",
    "google-deepmind/formal-quantum-computation",
})
MONOREPO_ROOTS = DEDICATED_MONOREPOS

# Common English / generic repo names excluded from bare-name matching and standalone search queries.
GENERIC_REPO_NAMES: frozenset[str] = frozenset({
    "code", "paper", "papers", "data", "docs", "math", "lean", "lean4", "proof", "proofs",
    "test", "tests", "scripts", "examples", "benchmarks", "notes", "formalization", "formalizations",
    "research", "formal", "physics", "quantum", "models", "theory", "book", "index", "bench",
    "benchmark", "intmul", "tengoku", "descent", "yui", "clew", "atlas", "corpus", "kernel",
    "bridge", "delphi",
})
PYTHON_STD_ECOSYSTEM_PKGS: frozenset[str] = frozenset({
    "numpy", "scipy", "pandas", "matplotlib", "seaborn", "sympy", "numba", "cython",
    "jax", "jaxlib", "optax", "equinox", "diffrax", "flax", "chex", "orbax-checkpoint",
    "torch", "torchvision", "torchaudio", "tensorflow", "keras", "scikit-learn", "sklearn",
    "pytest", "pytest-cov", "pytest-xdist", "hypothesis", "ruff", "black", "isort", "mypy",
    "flake8", "pylint", "pre-commit", "tox", "nox", "coverage", "twine", "build", "wheel",
    "setuptools", "hatch", "hatchling", "poetry", "flit", "pdm", "pip", "uv",
    "sphinx", "mkdocs", "mkdocs-material", "jupyter", "jupyterlab", "notebook", "ipython", "ipykernel",
    "tqdm", "click", "typer", "rich", "pydantic", "pyyaml", "yaml", "toml", "tomli", "tomlkit",
    "requests", "httpx", "aiohttp", "urllib3", "fastapi", "uvicorn", "flask", "django", "starlette",
    "h5py", "zarr", "netcdf4", "xarray", "dask", "pillow", "opencv-python", "networkx",
    "typing-extensions", "packaging", "attrs", "dataclasses", "einops", "safetensors",
    "transformers", "datasets", "accelerate", "huggingface-hub", "tokenizers", "openai", "anthropic",
})
DEV_OPTIONAL_GROUPS: frozenset[str] = frozenset({
    "dev", "test", "tests", "testing", "docs", "doc", "lint", "linting", "format",
    "typing", "ci", "build", "release", "notebook", "notebooks",
})
MAX_BIB_ENTRIES = 500
MAX_BENCH_READMES = 100

CATALOG_REPO_RE = re.compile(
    r"(?:^|/)(?:awesome[-_.]|reservoir-index$|sorrydb|mit-cba-gigalean$|ai_repo_submodules$|lean-index|"
    r"open_quantum_problems$|awesome-lean|lean-builds|paper-list|curated-list)",
    re.I,
)
CATALOG_PATH_RE = re.compile(
    r"(?:^|/)(?:awesome|directory/by-repo|directory/by-domain|catalog|census/raw|update_report\.md|metadata\.json)",
    re.I,
)
SPAM_TITLE_RE = re.compile(
    r"\b(?:theory of everything|all (?:seven|7) millennium|grand unified.*proof|disproof of relativity|perpetual motion)\b",
    re.I,
)
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
ZENODO_EXCLUDED_LANGUAGES: frozenset[str] = frozenset({"ru", "rus", "uk", "ukr", "be", "bel"})
ZENODO_SUSPICIOUS_RE = re.compile(
    r"^\s*p\s*=\s*np\s*$|"
    r"^\s*(?:the\s+)?yang[-– ]mills\s+(?:existence\s+and\s+)?mass\s+gap(?:\s*\(mechanically addressed\))?\s*$|"
    r"\b(?:prime\s+harmonics\s+and\s+the\s+riemann\s+hypothesis|"
    r"causal\s+field\s+theory\s+of\s+interaction\s+geometry|"
    r"1155[- ]?d(?:imensional)?\b|"
    r"prelocal\s+(?:quantum|ot[-– ]gksl)|"
    r"homeopathy\s+for|"
    r"fundamental\s+science\s+of\s+the\s+matrix|"
    r"metric\s+limit\s+mechanics|"
    r"post[- ]darwinian\b|"
    r"100\s+(?:new\s+)?conjectures\s+across)\b",
    re.I,
)
ZENODO_BLOCKED_VENUE_RE = re.compile(
    r"\b(?:" + "|".join(_BLOCKLIST["venue_metadata_patterns"]) + r")\b",
    re.I,
)
SKIP_README_HOSTS = (
    "img.shields.io", "badge.fury.io", "codecov.io", "github.com/actions",
    "opensource.org", "spdx.org", "creativecommons.org", "apache.org",
    "lean-lang.org", "leanprover.github.io", "leanprover-community.github.io",
)

# ---- Shared regexes ----

ARXIV_RE = re.compile(
    r"\b(?:arXiv:?\s*|arxiv\.org/(?:abs|pdf|html)/)((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?)\b",
    re.I,
)
ARXIV_DOI_RE = re.compile(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
ARXIV_URL_RE = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s,;}\])>\"']+)", re.I)
URL_RE = re.compile(r"https?://[^\s<>\"'}\])\\]+")
HEX_RE = re.compile(r"\b(?:hexagon[:\s]+|hexagonmath\.org/(?:abs/|pdf/|src/)?)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
AIXIV_ONLINE_RE = re.compile(r"\b(?:aixiv-online[:\s]+|aixiv\.online/(?:abs|pdf|api/v1/papers)/)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
PALOMAR_RE = re.compile(r"\b(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})\b")
APP_RE = re.compile(r"\b(APP-\d{6}-\d{4})\b")
FC_LEAN_RE = re.compile(r"FormalConjectures/([A-Za-z0-9_./-]+?)\.lean")
GH_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/|$)", re.I)
GH_URL_RE = re.compile(r"https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/|$|[)\]>\"',;:\s])")
GH_SUBPATH_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(?:tree|blob)/[^/\s]+/([A-Za-z0-9_.-]+)", re.I)
OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
BARE_YYMM_RE = re.compile(r"\b(26(?:10|11|12)\.\d{5})(?:v\d+)?\b")
OAI_FAMILY_RE = re.compile(r"(?:lean/docs/(\d{3})\.md|\b(?:family|project)\s+(\d{3})\b)", re.I)
YEAR_RE = re.compile(r"\b(19\d{2}|20[0-2]\d)\b")
STOP = set(
    "a an and are as at be by for from in into is it of on or our the this to via we with without new "
    "proof proofs paper note result results theorem conjecture problem problems open some two one via over".split()
)

# ---- HTTP caching & per-host concurrency / rate limiting ----


def github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


GH_TOKEN: str | None = None
_HOST_LOCKS_GUARD = threading.Lock()
_HOST_SEMS: dict[str, threading.Semaphore] = {}
_HOST_RATE_LOCKS: dict[str, threading.Lock] = {}
_HOST_LAST: dict[str, float] = {}
HOST_CONCURRENCY = {
    "hexagonmath.org": 4,
    "aixiv.online": 4,
    "data.palomar-registry.org": 6,
    "api.github.com": 6,
    "api.openalex.org": 5,
    "arxiv.org": 3,
}
HOST_DELAY = {"arxiv.org": 0.45, "api.openalex.org": 0.12}


def _host_sem(url: str) -> threading.Semaphore:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    with _HOST_LOCKS_GUARD:
        sem = _HOST_SEMS.get(host)
        if sem is None:
            sem = threading.Semaphore(HOST_CONCURRENCY.get(host, 8))
            _HOST_SEMS[host] = sem
        return sem


def _throttle_host(host: str, delay: float) -> None:
    if delay <= 0:
        return
    with _HOST_LOCKS_GUARD:
        lock = _HOST_RATE_LOCKS.setdefault(host, threading.Lock())
    with lock:
        wait = delay - (time.time() - _HOST_LAST.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        _HOST_LAST[host] = time.time()


def cached_bytes(
    url: str,
    bucket: str,
    timeout: int = 15,
    retries: int = 4,
    *,
    refresh: bool = False,
    cache_root: Path | None = None,
    user_agent: str = "delphi-citations/1.0",
    delay: float | None = None,
    token: str | None = None,
) -> bytes | None:
    """Fetches a URL with persistent disk caching, per-host concurrency cap, optional delay, and retry."""
    key = hashlib.sha256(url.encode()).hexdigest()[:24]
    path = (cache_root or CACHE) / bucket / key
    if not refresh and path.exists():
        raw = path.read_bytes()
        return None if raw == b"__404__" else raw
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": user_agent}
    tok = token if token is not None else GH_TOKEN
    if tok and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {tok}"
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    eff_delay = HOST_DELAY.get(host, 0.0) if delay is None else delay
    sem = _host_sem(url)
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            _throttle_host(host, eff_delay)
            with sem:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read()
            path.write_bytes(raw)
            return raw
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                path.write_bytes(b"__404__")
                return None
            if err.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                retry_after = err.headers.get("Retry-After") if err.headers else None
                if retry_after and retry_after.isdigit():
                    ra = float(retry_after)
                    if ra > 60:
                        return None
                    wait = min(20.0, ra)
                else:
                    wait = min(12.0, 1.0 * (2 ** attempt))
                time.sleep(wait)
                continue
            return None
        except (OSError, urllib.error.URLError, TimeoutError):
            if attempt + 1 < retries:
                time.sleep(min(8.0, 0.75 * (2 ** attempt)))
                continue
            return None
    return None


def cached_json(
    url: str,
    bucket: str,
    timeout: int = 12,
    *,
    refresh: bool = False,
    cache_root: Path | None = None,
    user_agent: str = "delphi-citations/1.0",
    token: str | None = None,
) -> Any:
    raw = cached_bytes(url, bucket, timeout=timeout, refresh=refresh, cache_root=cache_root, user_agent=user_agent, token=token)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None


def cached_text(
    url: str,
    bucket: str,
    timeout: int = 12,
    *,
    refresh: bool = False,
    cache_root: Path | None = None,
    user_agent: str = "delphi-citations/1.0",
    token: str | None = None,
) -> str | None:
    raw = cached_bytes(url, bucket, timeout=timeout, refresh=refresh, cache_root=cache_root, user_agent=user_agent, token=token)
    return raw.decode("utf-8", "replace") if raw else None


# ---- Normalization, repo identity & author overlap ----


def clean_text(value: Any, limit: int = 0) -> str:
    """Collapses whitespace to single spaces and optionally truncates with an ellipsis."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def strip_ver(s: str) -> str:
    return re.sub(r"v\d+$", "", s.strip())


_URL_RANGE_SPLIT_RE = re.compile(r"(?:--|–|—)(?=https?://)")
_URL_LATEX_TAIL_RE = re.compile(r"(?:\\\\|\\(?:par|newline|linebreak|textbf|emph|textit|url|href)\b|\\).*$")
_LATEX_ACCENT_BRACED_RE = re.compile(r"""\\(["'`^~=.Hvcu rk])\{([A-Za-z])\}""")
_LATEX_ACCENT_BARE_RE = re.compile(r"""\\(["'`^~=])([A-Za-z])""")
_LATEX_SPECIAL_LETTERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\{\\([oOlL])\}"), r"\1"),
    (re.compile(r"\\([oOlL])(?![A-Za-z])"), r"\1"),
    (re.compile(r"\{\\(ae|AE|oe|OE|aa|AA|ss)\}"), r"\1"),
    (re.compile(r"\\(ae|AE|oe|OE|aa|AA|ss)(?![A-Za-z])"), r"\1"),
)
# Standalone non-ASCII Latin letters that PDF extraction frequently splits with surrounding spaces
# (e.g. "Alp ö ge", "Schr ö der", "Erd ős", "Slijep č evi ć"); excludes single-letter Romance words (à, é, ó, ...).
_SPACED_DIACRITIC_RE = re.compile(
    r"(?<=[A-Za-z])\s+([^\x00-\x7F]{1,2})\s+(?=[a-z])"
)
_TRAILING_DIACRITIC_RE = re.compile(
    r"(?<=[A-Za-z]{2})\s+([^\x00-\x7F])(?=$|[^A-Za-z])"
)
_STANDALONE_ACCENT_WORDS = frozenset("àáâéèêíìóòôúùýÀÁÂÉÈÊÍÌÓÒÔÚÙÝ")


def _is_latin_diacritic_fragment(frag: str) -> bool:
    if len(frag) == 1 and frag in _STANDALONE_ACCENT_WORDS:
        return False
    return all(ord(ch) > 127 and unicodedata.name(ch, "").startswith("LATIN ") for ch in frag)


def fold_latex_text(text: str | None) -> str:
    """Decodes LaTeX diacritics (Alp\\"oge, Erd\\H{o}s), heals PDF-spaced accents (Alp ö ge), and folds to ASCII."""
    s = text or ""
    if not s:
        return ""
    if "\\" in s:
        s = re.sub(r"""\{\\(["'`^~=.Hvcu rk])([A-Za-z])\}""", r"\2", s)
        s = _LATEX_ACCENT_BRACED_RE.sub(r"\2", s)
        s = _LATEX_ACCENT_BARE_RE.sub(r"\2", s)
        for pat, repl in _LATEX_SPECIAL_LETTERS:
            s = pat.sub(repl, s)
    if any(ord(ch) > 127 for ch in s):
        # Run twice for consecutive split diacritics such as "Slijep č evi ć".
        for _ in range(2):
            s = _SPACED_DIACRITIC_RE.sub(lambda m: m[1] if _is_latin_diacritic_fragment(m[1]) else m[0], s)
        s = _TRAILING_DIACRITIC_RE.sub(lambda m: m[1] if _is_latin_diacritic_fragment(m[1]) else m[0], s)
    return _fold_ascii(s)


def norm_title(text: str | None) -> str:
    t = fold_latex_text(text)
    t = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", t)
    t = re.sub(r"[^a-z0-9]+", " ", S.clean(t).lower())
    return re.sub(r"\s+", " ", t).strip()


def title_words(text: str | None) -> list[str]:
    found = re.findall(r"[a-z][a-z0-9-]+", norm_title(text))
    return [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in found if w not in STOP and len(w) > 2]


def clean_url(u: str | None) -> str | None:
    if not u:
        return None
    u = _URL_LATEX_TAIL_RE.sub("", u.strip())
    u = _URL_RANGE_SPLIT_RE.split(u, maxsplit=1)[0]
    u = u.rstrip(".,;:)>]}")
    return u if u.startswith(("http://", "https://")) else None


def extract_urls(text: str | None) -> list[str]:
    """Extracts all deduplicated cleaned http(s) URLs from text, splitting glued URL ranges (url1--url2)."""
    if not text:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw_u in URL_RE.findall(text):
        for part in _URL_RANGE_SPLIT_RE.split(raw_u):
            u = clean_url(part)
            if u and u not in seen:
                seen.add(u)
                out.append(u)
    return out


NON_REPO_GH_OWNERS = frozenset({
    "topics", "orgs", "users", "settings", "features", "marketplace", "sponsors", "apps",
    "codespaces", "user-attachments", "notifications", "pulls", "issues", "explore", "login", "signup",
})


def norm_gh_repo(url_or_slug: str | None) -> str | None:
    """Extracts case-preserved 'owner/repo' from a GitHub URL or bare slug, filtering non-repo GitHub paths."""
    if not url_or_slug:
        return None
    s = url_or_slug.strip().rstrip("/")
    if m := GH_URL_RE.search(s):
        slug = m[1]
    elif re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", s):
        slug = s
    else:
        return None
    if slug.lower().endswith(".git"):
        slug = slug[:-4]
    owner, name = slug.split("/", 1)
    if owner.lower() in NON_REPO_GH_OWNERS:
        return None
    return f"{owner}/{name}"


def github_repo(url: str | None) -> str | None:
    """Lowercased 'owner/repo' extracted from a GitHub URL, or None."""
    if not url:
        return None
    m = GH_REPO_RE.search(url)
    if not m:
        return None
    slug = m[1].lower()
    owner = slug.split("/", 1)[0]
    return None if owner in NON_REPO_GH_OWNERS else slug


def is_lean_infra(owner_repo: str) -> bool:
    return owner_repo.lower() in LEAN_INFRA_REPOS


def is_dev_infra_repo(owner_repo: str) -> bool:
    """True for general developer, packaging, build, sandbox, and runtime repositories."""
    low = owner_repo.strip().lower()
    if not low or "/" not in low:
        return False
    owner = low.split("/", 1)[0]
    return low in DEV_INFRA_REPOS or owner in DEV_INFRA_OWNERS


def is_non_research_infra(owner_repo: str) -> bool:
    """True for Lean core/build infrastructure or general developer-tooling repositories."""
    return is_lean_infra(owner_repo) or is_dev_infra_repo(owner_repo)


def is_non_research_github_repo(
    owner_repo: str,
    *,
    title: str = "",
    description: str = "",
    topics: Iterable[str] = (),
    has_citation_cff: bool = False,
) -> bool:
    """Whether a GitHub repository is developer tooling, infrastructure, or a non-research demo/site."""
    low = owner_repo.strip().lower()
    if not low or "/" not in low:
        return True
    if is_non_research_infra(low) or low in DEDICATED_MONOREPOS or is_catalog_repo(low):
        return True
    name = low.split("/", 1)[1]
    desc = (description or "").strip()
    topic_set = {str(t).strip().lower() for t in (topics or ()) if str(t).strip()}
    if has_citation_cff or (topic_set & RESEARCH_REPO_TOPICS) or RESEARCH_REPO_DESC_RE.search(desc):
        return False
    non_lean_topics = topic_set - {"lean", "lean4"}
    if non_lean_topics and non_lean_topics <= DEV_TOOL_TOPICS:
        return True
    if DEV_TOOL_DESC_RE.search(desc) or DEV_TOOL_DESC_RE.search(title or ""):
        return True
    if DEV_TOOL_NAME_RE.match(name):
        return True
    return False


def is_suspicious_zenodo_record(
    title: str,
    *,
    authors: str | Iterable[str] = "",
    summary: str = "",
    language: str = "",
    published: str = "",
    today: str | None = None,
) -> bool:
    """Rejects Russian/Cyrillic Zenodo dumps, ALL-CAPS conference dumps, future-dated uploads, and crackpot titles."""
    t = (title or "").strip()
    if not t:
        return True
    lang = (language or "").strip().lower()
    if lang in ZENODO_EXCLUDED_LANGUAGES:
        return True
    author_text = authors if isinstance(authors, str) else " ".join(str(a) for a in (authors or ()))
    if CYRILLIC_RE.search(t) or CYRILLIC_RE.search(author_text) or CYRILLIC_RE.search(summary or ""):
        return True
    alpha = [ch for ch in t if ch.isalpha()]
    if len(alpha) >= 20 and sum(ch.isupper() for ch in alpha) / len(alpha) >= 0.75:
        return True
    if SPAM_TITLE_RE.search(t) or ZENODO_SUSPICIOUS_RE.search(t):
        return True
    if (
        ZENODO_BLOCKED_VENUE_RE.search(author_text)
        or ZENODO_BLOCKED_VENUE_RE.search(summary or "")
        or ZENODO_BLOCKED_VENUE_RE.search(t)
    ):
        return True
    pub = (published or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub):
        ref_day = dt_date.fromisoformat(today) if today else dt_date.today()
        if pub > (ref_day + timedelta(days=1)).isoformat():
            return True
    return False


def is_lean_stdlib_dep(name: str, url: str) -> bool:
    if name.strip().lower() in LEAN_STDLIB_NAMES:
        return True
    gh = github_repo(url)
    return bool(gh and gh in LEAN_INFRA_REPOS)


def is_catalog_repo(owner_repo: str, path: str = "") -> bool:
    return bool(CATALOG_REPO_RE.search(owner_repo) or (path and CATALOG_PATH_RE.search(path)))


def is_distinctive_repo_name(name: str) -> bool:
    """Whether a repository name is specific enough to query by bare name in OpenAlex/Zenodo without false positives."""
    if len(name) < 6 or name.lower() in GENERIC_REPO_NAMES:
        return False
    has_upper = any(c.isupper() for c in name)
    has_lower = any(c.islower() for c in name)
    internal_upper = any(c.isupper() for c in name[1:])
    if has_upper and has_lower and internal_upper and "-" not in name and "_" not in name:
        return True
    low = name.lower()
    if "-" in low and len(low) >= 10 and any(tok in low.split("-") for tok in ("lean", "lean4", "qec", "sslp", "mipstarre", "qiclean", "tnlean")):
        return True
    return False


def _fold_ascii(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch))


def normalize_doi(raw: str | None) -> str:
    """Normalizes a DOI URL/prefix into a canonical lowercase DOI, or '' if invalid."""
    doi = (raw or "").strip()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I)
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.I).rstrip(".,;").lower()
    return doi if re.match(r"^10\.\d{4,9}/\S+$", doi) else ""


def normalize_orcid(raw: str | None) -> str:
    """Validates ISO 7064 Mod 11-2 checksum and returns canonical https://orcid.org/XXXX-XXXX-XXXX-XXXX, or ''."""
    value = (raw or "").strip().upper()
    value = re.sub(r"^HTTPS?://ORCID\.ORG/", "", value)
    value = re.sub(r"^ORCID:\s*", "", value)
    compact = value.replace("-", "")
    if not re.match(r"^\d{15}[\dX]$", compact):
        return ""
    total = 0
    for char in compact[:15]:
        total = (total + int(char)) * 2
    check = (12 - total % 11) % 11
    if compact[-1] != ("X" if check == 10 else str(check)):
        return ""
    return f"https://orcid.org/{compact[:4]}-{compact[4:8]}-{compact[8:12]}-{compact[12:]}"


def surnames(authors_str: str) -> set[str]:
    out = set()
    for part in (authors_str or "").split(";"):
        name = part.strip()
        if not name or name.lower() in GENERIC_AUTHORS:
            continue
        last = name.split(",", 1)[0].strip() if "," in name else name.split()[-1]
        last = re.sub(r"[^a-zA-Z-]", "", fold_latex_text(last)).lower()
        if len(last) >= 2 and last not in GENERIC_AUTHORS and last not in TWO_LETTER_NON_SURNAMES:
            out.add(last)
    return out


def full_names(authors_str: str) -> set[str]:
    """Normalized full author names ('first last'), so 2-letter surnames like 'Sirui Lu' or 'Xi He' match accurately."""
    out = set()
    for part in (authors_str or "").split(";"):
        name = part.strip()
        if not name or name.lower() in GENERIC_AUTHORS:
            continue
        if "," in name:
            last, first = [x.strip() for x in name.split(",", 1)]
            name = f"{first} {last}".strip()
        norm = re.sub(r"[^a-z]+", " ", fold_latex_text(name).lower()).strip()
        if len(norm.split()) >= 2 and norm not in GENERIC_AUTHORS:
            out.add(norm)
    return out


def authors_overlap(
    a_authors: str = "",
    b_authors: str = "",
    *,
    a_surnames: set[str] | None = None,
    b_surnames: set[str] | None = None,
    a_full: set[str] | None = None,
    b_full: set[str] | None = None,
) -> bool:
    """True when two author lists share a non-generic surname or normalized full name."""
    sa = surnames(a_authors) if a_surnames is None else a_surnames
    sb = surnames(b_authors) if b_surnames is None else b_surnames
    if sa and sb and (sa & sb):
        return True
    fa = full_names(a_authors) if a_full is None else a_full
    fb = full_names(b_authors) if b_full is None else b_full
    return bool(fa and fb and (fa & fb))


def canonical_target(
    *,
    arxiv_id: str | None = None,
    hex_id: str | None = None,
    doi: str | None = None,
    url: str | None = None,
    raw_text: str = "",
) -> tuple[str | None, str | None, str | None]:
    """Extracts deterministic (target_id, target_url, doi) from structured fields and raw text."""
    norm_doi = (doi or "").strip().rstrip(".,;)") or None
    if norm_doi and norm_doi.lower().startswith("https://doi.org/"):
        norm_doi = norm_doi.split("doi.org/", 1)[1]
    if hex_id:
        hid = strip_ver(hex_id)
        return f"hexagon/{hid}", f"https://hexagonmath.org/abs/{hid}", norm_doi
    if arxiv_id:
        aid = strip_ver(re.sub(r"^arXiv:\s*", "", arxiv_id, flags=re.I))
        return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
    if m := FC_LEAN_RE.search(f"{url or ''} {raw_text}"):
        fc_key = m[1].replace("/", "__")
        return f"formal-conjectures/{fc_key}", f"https://github.com/google-deepmind/formal-conjectures/blob/main/FormalConjectures/{m[1]}.lean", norm_doi
    if m := PALOMAR_RE.search(raw_text):
        return f"palomar/{m[1]}", f"https://data.palomar-registry.org/entries/{m[1]}", norm_doi
    if m := APP_RE.search(raw_text):
        return f"app/{m[1]}", f"https://agenticpapers.app/papers/{m[1]}/", norm_doi

    urls = [u for u in (clean_url(url),) if u] or extract_urls(raw_text)
    for u in urls:
        try:
            src, key = S.detect(u)
            if src.name != "web":
                return f"{src.name}/{key}", u, norm_doi
        except ValueError:
            pass

    if m := HEX_RE.search(raw_text):
        hid = strip_ver(m[1])
        return f"hexagon/{hid}", f"https://hexagonmath.org/abs/{hid}", norm_doi
    if m := AIXIV_ONLINE_RE.search(raw_text):
        aid = strip_ver(m[1])
        return f"aixiv-online/{aid}", f"https://aixiv.online/abs/{aid}", norm_doi
    if m := ARXIV_RE.search(raw_text):
        aid = strip_ver(m[1])
        return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
    if norm_doi:
        if norm_doi.lower().startswith("10.48550/arxiv."):
            aid = strip_ver(norm_doi.lower().split("arxiv.", 1)[1])
            return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
        return f"doi/{norm_doi.replace('/', '__')}", f"https://doi.org/{norm_doi}", norm_doi
    if m := DOI_RE.search(raw_text):
        d = m[1].rstrip(".,;)")
        if d.lower().startswith("10.48550/arxiv."):
            aid = strip_ver(d.lower().split("arxiv.", 1)[1])
            return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", d
        return f"doi/{d.replace('/', '__')}", f"https://doi.org/{d}", d

    return None, (urls[0] if urls else None), norm_doi


# ---- Pure bibliography parsers (BibTeX & TeX \bibitem) ----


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
    idx = tex_text.find("\\begin{thebibliography}")
    if idx == -1:
        return []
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


# ---- OpenAlex helpers ----

OPENALEX_WORKS = "https://api.openalex.org/works"
OPENALEX_ARXIV_SOURCE = "S4306400194"
OPENALEX_ZENODO_SOURCE = "s4306400562"


def oa_short(oa_id: str) -> str:
    return (oa_id or "").rstrip("/").rsplit("/", 1)[-1]


def openalex_works_url(params: dict[str, Any]) -> str:
    q = dict(params)
    if mail := os.environ.get("OPENALEX_MAILTO", "").strip():
        q.setdefault("mailto", mail)
    if key := os.environ.get("OPENALEX_API_KEY", "").strip():
        q.setdefault("api_key", key)
    return f"{OPENALEX_WORKS}?" + urllib.parse.urlencode(q, safe=":,|*/")


def openalex_work_url(doi: str) -> str:
    """Builds a single-work OpenAlex DOI lookup URL with mailto/api_key parameters attached."""
    base = f"{OPENALEX_WORKS}/https://doi.org/{urllib.parse.quote(doi)}"
    q: dict[str, str] = {}
    if mail := os.environ.get("OPENALEX_MAILTO", "").strip():
        q["mailto"] = mail
    if key := os.environ.get("OPENALEX_API_KEY", "").strip():
        q["api_key"] = key
    return f"{base}?{urllib.parse.urlencode(q)}" if q else base


def openalex_doi_for_record(rid: str, source: str, doi: str = "") -> str | None:
    """Derives the canonical DOI used to look up a human-indexable Delphi record in OpenAlex."""
    if d := normalize_doi(doi):
        return d
    if source == "doi" and "/" in rid:
        return rid.split("/", 1)[1].replace("__", "/").lower()
    if source == "arxiv" and "/" in rid:
        aid = strip_ver(rid.split("/", 1)[1])
        if re.match(r"^\d{4}\.\d{4,5}$", aid):
            return f"10.48550/arxiv.{aid}".lower()
    if source == "zenodo" and "/" in rid:
        zid = rid.split("/", 1)[1]
        if zid.isdigit():
            return f"10.5281/zenodo.{zid}"
    return None


def unresolved_cited_github_repos(
    min_cites: int,
    limit: int,
    *,
    exclude_stored: set[str] | None = None,
    exclude_repos: set[str] | None = None,
) -> list[tuple[str, int, int]]:
    """Returns unresolved research GitHub repos cited by >= min_cites distinct works as (owner/repo, n_citing, n_refs)."""
    try:
        rows = store.conn().execute(
            """
            SELECT target_id, count(distinct citing_id) AS n_citing, count(*) AS n_refs
            FROM open_index.record_references
            WHERE resolved_id IS NULL AND target_id LIKE 'github/%%'
            GROUP BY 1
            HAVING count(distinct citing_id) >= %s
            ORDER BY 2 DESC, 3 DESC, 1
            """,
            [min_cites],
        ).fetchall()
    except Exception:
        return []
    stored_low = {s.lower() for s in exclude_stored} if exclude_stored else set()
    claimed_low = {r.lower() for r in exclude_repos} if exclude_repos else set()
    out: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    for tid, n_cit, n_ref in rows:
        if stored_low and tid.lower() in stored_low:
            continue
        repo = tid[7:].replace("__", "/", 1)
        if "/" not in repo or repo.lower() in seen or repo.lower() in claimed_low:
            continue
        if is_non_research_infra(repo) or repo.lower() in DEDICATED_MONOREPOS or is_catalog_repo(repo):
            continue
        seen.add(repo.lower())
        out.append((repo, int(n_cit), int(n_ref)))
        if len(out) >= limit:
            break
    return out


def openalex_arxiv_id(work: dict[str, Any]) -> str | None:
    """Extracts a canonical arXiv ID (without version suffix) from an OpenAlex work."""
    ids = work.get("ids") or {}
    doi = str(work.get("doi") or (ids.get("doi") if isinstance(ids, dict) else "") or "")
    if m := ARXIV_DOI_RE.search(doi):
        return m[1]
    if isinstance(ids, dict) and isinstance(ids.get("arxiv"), str):
        if m := ARXIV_RE.search(ids["arxiv"]):
            return strip_ver(m[1])
    for loc in (work.get("primary_location"), *(work.get("locations") or [])):
        if not isinstance(loc, dict):
            continue
        if m := ARXIV_URL_RE.search((loc.get("landing_page_url") or "") + " " + (loc.get("pdf_url") or "")):
            return m[1]
    return None


def openalex_authors(work: dict[str, Any], max_authors: int = 10) -> str:
    names = [
        S.clean(str((a.get("author") or {}).get("display_name") or ""))
        for a in (work.get("authorships") or [])[:max_authors]
        if isinstance(a, dict)
    ]
    return "; ".join(n for n in names if n)


def openalex_abstract(work: dict[str, Any]) -> str:
    inv = work.get("abstract_inverted_index")
    if not isinstance(inv, dict) or not inv:
        return ""
    pos_to_word: dict[int, str] = {}
    for word, positions in inv.items():
        for p in positions or ():
            if isinstance(p, int):
                pos_to_word[p] = word
    return " ".join(pos_to_word[i] for i in sorted(pos_to_word))


def openalex_citing_key(work: dict[str, Any]) -> tuple[str | None, str, str]:
    """Maps an OpenAlex work to (citing_key, citing_source, citing_url)."""
    ids = work.get("ids") or {}
    doi = str(work.get("doi") or (ids.get("doi") if isinstance(ids, dict) else "") or "").strip()
    if doi.lower().startswith(("https://doi.org/", "http://doi.org/")):
        doi = doi.split("doi.org/", 1)[1]
    if aid := openalex_arxiv_id(work):
        return f"arxiv/{aid}", "arxiv", f"https://arxiv.org/abs/{aid}"
    if doi:
        low = doi.lower()
        if low.startswith("10.5281/zenodo."):
            zid = low.split("zenodo.", 1)[1].split("/")[0]
            if zid.isdigit():
                return f"zenodo/{zid}", "zenodo", f"https://zenodo.org/records/{zid}"
        return f"doi/{doi.replace('/', '__')}", "doi", f"https://doi.org/{doi}"
    oa_url = str(work.get("id") or "").strip()
    short_id = oa_short(oa_url)
    if short_id:
        return f"openalex/{short_id}", "doi", oa_url
    return None, "", ""


def parse_openalex_work(work: dict[str, Any], synced_at: str | None = None) -> dict[str, Any] | None:
    """Extracts a compact external_citations summary from an OpenAlex work payload."""
    if not isinstance(work, dict):
        return None
    short_id = oa_short(str(work.get("id") or ""))
    if not short_id.startswith("W"):
        return None
    return {
        "source": "openalex",
        "id": short_id,
        "count": int(work.get("cited_by_count") or 0),
        "url": f"https://openalex.org/works?filter=cites:{short_id}",
        "synced_at": synced_at or dt_date.today().isoformat(),
    }


def parse_openalex_citing_work(work: dict[str, Any], *, max_authors: int = 8) -> dict[str, Any] | None:
    """Maps an OpenAlex citing work into a Delphi citation-edge payload."""
    if not isinstance(work, dict):
        return None
    citing_key, citing_source, citing_url = openalex_citing_key(work)
    if not citing_key:
        return None
    pub_date = str(work.get("publication_date") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub_date):
        yr = work.get("publication_year")
        pub_date = f"{yr}-01-01" if isinstance(yr, int) else ""
    return {
        "citing_key": citing_key,
        "citing_source": citing_source,
        "citing_title": S.clean(str(work.get("display_name") or work.get("title") or ""))[:300],
        "citing_authors": openalex_authors(work, max_authors=max_authors),
        "citing_url": citing_url,
        "cited_at": pub_date or None,
    }


# ---- Unified open_index.citations SQL persistence ----

_CIT_SQL_BASE = """
INSERT INTO open_index.citations
  (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
   citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at)
SELECT citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
       citing_title, citing_authors, citing_url, extractor, confidence, context, cited_at
FROM jsonb_to_recordset(%s::jsonb) AS x(
  citing_key text, citing_id text, citing_source text, cited_id text, relation text,
  same_group boolean, eligible boolean, evidence_url text,
  citing_title text, citing_authors text, citing_url text,
  extractor text, confidence real, context text, cited_at date
)
"""

_CIT_CONFLICT_SQL = {
    "ignore": "ON CONFLICT (citing_key, cited_id, relation) DO NOTHING",
    "enrich": """ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
      citing_id    = coalesce(excluded.citing_id, open_index.citations.citing_id),
      same_group   = excluded.same_group,
      eligible     = excluded.eligible,
      evidence_url = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url),
      confidence   = greatest(open_index.citations.confidence, excluded.confidence),
      cited_at     = coalesce(excluded.cited_at, open_index.citations.cited_at)""",
    "external": """ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
      citing_id      = coalesce(excluded.citing_id, open_index.citations.citing_id),
      same_group     = excluded.same_group,
      eligible       = excluded.eligible,
      evidence_url   = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url),
      confidence     = greatest(open_index.citations.confidence, excluded.confidence),
      context        = CASE WHEN open_index.citations.context = '' THEN excluded.context ELSE open_index.citations.context END,
      citing_title   = CASE WHEN open_index.citations.citing_title = '' THEN excluded.citing_title ELSE open_index.citations.citing_title END,
      citing_authors = CASE WHEN open_index.citations.citing_authors = '' THEN excluded.citing_authors ELSE open_index.citations.citing_authors END,
      citing_url     = CASE WHEN open_index.citations.citing_url = '' THEN excluded.citing_url ELSE open_index.citations.citing_url END,
      cited_at       = coalesce(excluded.cited_at, open_index.citations.cited_at)""",
}


def _normalize_citation_row(row: dict[str, Any]) -> dict[str, Any]:
    citing_key = str(row["citing_key"] or "").strip()
    if re.match(r"^https?://openalex\.org/W\d+", citing_key, re.I):
        citing_key = f"openalex/{oa_short(citing_key)}"
    return {
        "citing_key": citing_key,
        "citing_id": row.get("citing_id"),
        "citing_source": row.get("citing_source") or citing_key.split("/", 1)[0],
        "cited_id": row["cited_id"],
        "relation": row.get("relation") or "cites",
        "same_group": bool(row.get("same_group", False)),
        "eligible": bool(row.get("eligible", True)),
        "evidence_url": str(row.get("evidence_url") or ""),
        "citing_title": str(row.get("citing_title") or ""),
        "citing_authors": str(row.get("citing_authors") or ""),
        "citing_url": str(row.get("citing_url") or ""),
        "extractor": str(row.get("extractor") or ""),
        "confidence": float(row.get("confidence", 1.0)),
        "context": str(row.get("context") or ""),
        "cited_at": row.get("cited_at"),
    }


def upsert_citations(
    rows: list[dict[str, Any]],
    *,
    mode: str = "enrich",
    dry_run: bool = False,
    cursor: Any = None,
) -> int:
    """Single schema-consistent upsert into open_index.citations with retry on transient pooler drops."""
    if not rows:
        return 0
    if dry_run:
        return len(rows)
    if mode not in _CIT_CONFLICT_SQL:
        raise ValueError(f"unknown upsert_citations mode: {mode}")
    payload = [_normalize_citation_row(r) for r in rows]
    sql = _CIT_SQL_BASE + _CIT_CONFLICT_SQL[mode]
    if cursor is not None:
        cursor.execute(sql, [Jsonb(payload)])
        return len(payload)
    for attempt in range(3):
        try:
            with store.conn().cursor() as cur:
                cur.execute(sql, [Jsonb(payload)])
            return len(payload)
        except (psycopg.OperationalError, psycopg.errors.ReadOnlySqlTransaction):
            store.reset()
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    return len(payload)


# ---- Unified open_index.reproductions SQL persistence ----

_REPRO_UPSERT_SQL = """
INSERT INTO open_index.reproductions
  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
   compute, runtime, metrics, source_kind, verified)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
DO UPDATE SET
  library_id  = excluded.library_id,
  coverage    = excluded.coverage,
  outcome     = excluded.outcome,
  discrepancy = excluded.discrepancy,
  compute     = excluded.compute,
  runtime     = excluded.runtime,
  metrics     = excluded.metrics,
  verified    = excluded.verified,
  updated_at  = now()
"""


_REPRO_UPSERT_BATCH_SQL = """
INSERT INTO open_index.reproductions
  (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
   compute, runtime, metrics, source_kind, verified)
SELECT
  x.target_id, x.source_record_id, x.library_id, x.artifact_url, x.coverage, x.outcome,
  x.discrepancy, x.compute, x.runtime, x.metrics, x.source_kind, x.verified
FROM jsonb_to_recordset(%s::jsonb) AS x(
  target_id text, source_record_id text, library_id text, artifact_url text,
  coverage text, outcome text, discrepancy text, compute text, runtime text,
  metrics jsonb, source_kind text, verified boolean
)
ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url)
DO UPDATE SET
  library_id  = excluded.library_id,
  coverage    = excluded.coverage,
  outcome     = excluded.outcome,
  discrepancy = excluded.discrepancy,
  compute     = excluded.compute,
  runtime     = excluded.runtime,
  metrics     = excluded.metrics,
  verified    = excluded.verified,
  updated_at  = now()
"""


def _normalize_repro_row(rep: dict[str, Any]) -> dict[str, Any]:
    return {
        "target_id": rep["target_id"],
        "source_record_id": rep.get("source_record_id"),
        "library_id": rep.get("library_id"),
        "artifact_url": rep["artifact_url"],
        "coverage": str(rep.get("coverage") or ""),
        "outcome": rep["outcome"],
        "discrepancy": str(rep.get("discrepancy") or ""),
        "compute": str(rep.get("compute") or ""),
        "runtime": str(rep.get("runtime") or ""),
        "metrics": rep.get("metrics") or {},
        "source_kind": str(rep.get("source_kind") or "manifest"),
        "verified": bool(rep.get("verified", False)),
    }


def existing_rich_formal_pairs(
    conn: Any,
    *,
    fallback_syncs: Iterable[str] = ("lean-links", "formalizes-backfill"),
) -> set[tuple[str, str]]:
    """Returns `(target_id, source_record_id)` pairs already backed by a curated/corpus formal row.

    Fallback linkers (`lean-links`, `formalizes-backfill`) check this set so they never emit a
    lower-grade duplicate pointing at a different URL (e.g. repo root vs specific theorem file).
    """
    excluded = ["", *[str(s) for s in fallback_syncs if s]]
    return {
        (tid, srid)
        for tid, srid in conn.execute(
            """
            SELECT target_id, source_record_id
            FROM open_index.reproductions
            WHERE source_record_id IS NOT NULL
              AND metrics->>'kind' = 'formal'
              AND coalesce(metrics->>'sync', '') <> ALL(%s)
            """,
            [excluded],
        ).fetchall()
    }


def upsert_reproductions(
    rows: list[dict[str, Any]],
    *,
    cursor: Any = None,
    dry_run: bool = False,
    only_overwrite_sync: str | None = None,
    batch_size: int = 500,
) -> int:
    """Schema-consistent upsert into open_index.reproductions for repo manifests and external verifiers.

    When `only_overwrite_sync` is given, conflicting rows are updated only when their existing
    `metrics->>'sync'` is empty or matches `only_overwrite_sync` (so fallback syncs never clobber
    richer curated/manifest rows). Batches multi-row payloads via `jsonb_to_recordset` so syncing
    thousands of formalization rows completes in seconds.
    """
    if not rows:
        return 0
    if dry_run:
        return len(rows)

    def _run(cur: Any) -> int:
        if len(rows) == 1:
            norm = _normalize_repro_row(rows[0])
            sql = (
                _REPRO_UPSERT_SQL
                + "WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)\n"
                if only_overwrite_sync
                else _REPRO_UPSERT_SQL
            )
            params: list[Any] = [
                norm["target_id"], norm["source_record_id"], norm["library_id"], norm["artifact_url"],
                norm["coverage"], norm["outcome"], norm["discrepancy"], norm["compute"],
                norm["runtime"], Jsonb(norm["metrics"]), norm["source_kind"], norm["verified"],
            ]
            if only_overwrite_sync:
                params.append(only_overwrite_sync)
            cur.execute(sql, params)
            return cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 1

        # Deduplicate on the unique conflict key within the batch (Postgres rejects duplicate keys in one INSERT).
        dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
        for rep in rows:
            norm = _normalize_repro_row(rep)
            dedup[(norm["target_id"], norm["source_record_id"] or "", norm["artifact_url"])] = norm
        payload = list(dedup.values())
        sql = (
            _REPRO_UPSERT_BATCH_SQL
            + "WHERE coalesce(open_index.reproductions.metrics->>'sync', '') IN ('', %s)\n"
            if only_overwrite_sync
            else _REPRO_UPSERT_BATCH_SQL
        )
        written = 0
        for i in range(0, len(payload), batch_size):
            chunk = payload[i : i + batch_size]
            params_b: list[Any] = [Jsonb(chunk)]
            if only_overwrite_sync:
                params_b.append(only_overwrite_sync)
            cur.execute(sql, params_b)
            written += cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else len(chunk)
        return written

    if cursor is not None:
        return _run(cursor)
    with store.conn().cursor() as cur:
        return _run(cur)


def prune_manifest_reproductions(
    *,
    keep_keys: Iterable[tuple[str, str]],
    cursor: Any,
    source_record_id: str | None = None,
    platform: str | None = None,
) -> int:
    """Removes stale manifest rows in open_index.reproductions for one source repository or external platform."""
    if bool(source_record_id) == bool(platform):
        raise ValueError("pass exactly one of source_record_id or platform")
    keep = [f"{tid}\t{url}" for tid, url in keep_keys]
    if source_record_id:
        cursor.execute(
            """
            DELETE FROM open_index.reproductions
            WHERE source_record_id = %s AND source_kind = 'manifest'
              AND NOT ((target_id || E'\\t' || artifact_url) = ANY(%s))
            """,
            [source_record_id, keep],
        )
    else:
        cursor.execute(
            """
            DELETE FROM open_index.reproductions
            WHERE source_kind = 'manifest' AND metrics->>'platform' = %s
              AND NOT ((target_id || E'\\t' || artifact_url) = ANY(%s))
            """,
            [platform, keep],
        )
    return int(cursor.rowcount or 0)
