"""Canonical source registries, repository/Zenodo filters, blocklists, and shared bibliographic regexes."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_FILE = Path(__file__).resolve()
HERE = _FILE.parents[2]
ROOT = _FILE.parents[3] if len(_FILE.parents) > 3 else HERE.parent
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
VALID_RELATIONS = ("cites", "formalizes", "implements", "adapts", "extends", "uses", "reproduces", "background")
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


def _load_blocklist(path: Path | None = None) -> dict[str, list[str]]:
    """Loads shared site/indexer blocklist JSON when present, falling back safely for standalone installs."""
    target = path or (ROOT / "site" / "lib" / "records" / "blocklist.json")
    if target.exists():
        data: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
        return {
            "hosts": list(data.get("hosts") or ()),
            "dev_infra_owners": list(data.get("dev_infra_owners") or ()),
            "venue_github_owners": list(data.get("venue_github_owners") or ()),
            "dev_infra_repos": list(data.get("dev_infra_repos") or ()),
            "venue_metadata_patterns": list(data.get("venue_metadata_patterns") or ()),
        }
    return {
        "hosts": [],
        "dev_infra_owners": [],
        "venue_github_owners": [],
        "dev_infra_repos": [],
        "venue_metadata_patterns": [],
    }


def _compile_venue_pattern(patterns: list[str]) -> re.Pattern[str]:
    cleaned = [p for p in patterns if p]
    if not cleaned:
        return re.compile(r"(?!)")
    return re.compile(r"\b(?:" + "|".join(cleaned) + r")\b", re.I)


# General developer tooling, packaging, container, runtime, build-system, and blocked paper-factory
# organizations/repos (shared with site/lib/records/resolve.ts via site/lib/records/blocklist.json).
_BLOCKLIST = _load_blocklist()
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
ZENODO_BLOCKED_VENUE_RE = _compile_venue_pattern(_BLOCKLIST["venue_metadata_patterns"])
SKIP_README_HOSTS = (
    "img.shields.io", "badge.fury.io", "codecov.io", "github.com/actions",
    "opensource.org", "spdx.org", "creativecommons.org", "apache.org",
    "lean-lang.org", "leanprover.github.io", "leanprover-community.github.io",
)
NON_REPO_GH_OWNERS = frozenset({
    "topics", "orgs", "users", "settings", "features", "marketplace", "sponsors", "apps",
    "codespaces", "user-attachments", "notifications", "pulls", "issues", "explore", "login", "signup",
})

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


def facade_attr(module_name: str, attr_name: str, default: Any) -> Any:
    """Returns `getattr(sys.modules[module_name], attr_name)` if a legacy facade is loaded, else `default`."""
    mod = sys.modules.get(module_name)
    if mod is not None and hasattr(mod, attr_name):
        return getattr(mod, attr_name)
    return default
