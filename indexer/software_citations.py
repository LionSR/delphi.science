"""Software, Lean 4 Lake, CITATION.cff, GitHub fork, and reproduction.yaml/mission.yaml citation extractors.

Separated from indexer/citations.py so core bibliographic parsing and resolution stay small and focused.
"""

from __future__ import annotations

import argparse
import json
import re
import tomllib
import urllib.parse
from typing import Any

from psycopg.types.json import Jsonb

import sources as S
import store

LEAN_STDLIB_NAMES = frozenset({
    "lean4", "mathlib", "mathlib4", "batteries", "std", "std4", "aesop", "proofwidgets", "proofwidgets4",
    "qq", "quote4", "importgraph", "import-graph", "leansearchclient", "plausible", "cli", "lean4-cli",
    "doc-gen4", "docgen4", "unicodebasic", "md4lean", "bibtexquery", "subverso", "verso", "checkdecls", "lake",
})
LEAN_STDLIB_REPOS = frozenset({
    "leanprover/lean4", "leanprover-community/mathlib4", "leanprover-community/batteries",
    "leanprover-community/aesop", "leanprover-community/proofwidgets4", "leanprover-community/quote4",
    "leanprover-community/import-graph", "leanprover-community/leansearchclient", "leanprover-community/plausible",
    "leanprover/lean4-cli", "leanprover/doc-gen4", "leanprover/verso", "leanprover/subverso",
    "leanprover/std4", "leanprover-community/mathlib", "fgdorais/lean4-unicode-basic",
    "acmepjz/md4lean", "dupuisf/bibtexquery", "patrickmassot/checkdecls",
})
GENERIC_REPO_NAMES = frozenset({
    "code", "paper", "papers", "data", "docs", "math", "lean", "proof", "proofs",
    "test", "tests", "scripts", "examples", "benchmarks", "notes", "formalization", "formalizations",
})
PYTHON_STD_ECOSYSTEM_PKGS = frozenset({
    "numpy", "scipy", "jax", "jaxlib", "torch", "torchvision", "tensorflow", "flax", "optax", "equinox",
    "lineax", "optimistix", "diffrax", "jaxtyping", "chex", "einops", "matplotlib", "seaborn", "plotly",
    "pandas", "polars", "pyarrow", "scikit-learn", "sympy", "networkx", "h5py", "zarr", "numba", "cython",
    "pillow", "opencv-python", "pydantic", "msgspec", "attrs", "pyyaml", "toml", "tomli", "click", "typer",
    "tqdm", "rich", "httpx", "requests", "aiohttp", "urllib3", "fastapi", "uvicorn", "flask", "gradio",
    "pytest", "pytest-cov", "pytest-xdist", "hypothesis", "ruff", "mypy", "pyright", "black", "isort",
    "flake8", "pre-commit", "coverage", "tox", "nox", "setuptools", "wheel", "hatchling", "flit-core",
    "poetry-core", "typing-extensions", "packaging", "jinja2", "markdown", "sphinx", "mkdocs", "mkdocs-material",
    "ipython", "jupyter", "jupyterlab", "notebook", "ipykernel", "wandb", "tensorboard", "psutil",
})
DEV_OPTIONAL_GROUPS = frozenset({"dev", "test", "tests", "testing", "lint", "docs", "doc", "typing", "ci", "format", "build"})
MAX_BIB_ENTRIES = 500
MAX_BENCH_READMES = 100
VALID_OUTCOMES = frozenset({"reproduced", "partial", "discrepancy", "failed"})
GH_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/|$)", re.I)


def _gh_repo(url: str | None) -> str | None:
    if not url:
        return None
    m = GH_REPO_RE.search(url)
    return m[1].lower() if m else None


def _is_lean_stdlib_dep(name: str, url: str) -> bool:
    if name.strip().lower() in LEAN_STDLIB_NAMES:
        return True
    gh = _gh_repo(url)
    return bool(gh and gh in LEAN_STDLIB_REPOS)


def is_diverged_fork(info: dict[str, Any]) -> bool:
    """True unless the GitHub repo is an unmodified fork with no commits pushed after creation."""
    if not bool(info.get("fork")):
        return True
    parent_obj = info.get("parent") or info.get("template_repository") or {}
    return (
        bool(info.get("pushed_at"))
        and bool(info.get("created_at"))
        and str(info["pushed_at"]) > str(info["created_at"])
        and str(info["pushed_at"]) != str(parent_obj.get("pushed_at") or "")
    )


# ---- Pure parsers (fully unit-testable offline) ----


def parse_lakefile_toml(text: str) -> list[dict[str, str]]:
    """Parses direct [[require]] dependencies from a Lean 4 lakefile.toml."""
    try:
        doc = tomllib.loads(text)
    except Exception:
        return []
    reqs = doc.get("require") or []
    if not isinstance(reqs, list):
        return []
    out: list[dict[str, str]] = []
    for r in reqs:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "").strip()
        git_url = str(r.get("git") or "").strip()
        scope = str(r.get("scope") or "").strip()
        rev = str(r.get("rev") or "").strip()
        if not git_url and scope and name:
            git_url = f"https://github.com/{scope}/{name}"
        if not git_url or _is_lean_stdlib_dep(name, git_url):
            continue
        out.append({"name": name or (_gh_repo(git_url) or git_url), "url": git_url.rstrip("/").removesuffix(".git"), "rev": rev, "source": "lakefile.toml"})
    return out


def parse_lakefile_lean(text: str) -> list[dict[str, str]]:
    """Parses direct `require ... from git "..."` and Reservoir dependencies from lakefile.lean."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in re.finditer(
        r"""(?m)^\s*require\s+(?:"([^"]+)"|([A-Za-z0-9_.-]+))\s+from\s+git\s+"([^"]+)"(?:\s*@\s*"([^"]+)")?""",
        text,
    ):
        name = (m[1] or m[2] or "").strip()
        git_url = m[3].strip().rstrip("/").removesuffix(".git")
        rev = (m[4] or "").strip()
        if not git_url or _is_lean_stdlib_dep(name, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": name, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    for m in re.finditer(r"""(?m)^\s*require\s+"([A-Za-z0-9_.-]+)"\s*/\s*"([A-Za-z0-9_.-]+)"(?:\s*@\s*(?:git\s+)?"([^"]+)")?""", text):
        scope, pkg, rev = m[1].strip(), m[2].strip(), (m[3] or "").strip()
        git_url = f"https://github.com/{scope}/{pkg}"
        if _is_lean_stdlib_dep(pkg, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": pkg, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    return out


def parse_lake_manifest(text: str, direct_names: set[str] | None = None) -> list[dict[str, str]]:
    """Parses direct (non-inherited) git dependencies from a Lean 4 lake-manifest.json."""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return []
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return []
    out: list[dict[str, str]] = []
    for p in pkgs:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        url = str(p.get("url") or "").strip().rstrip("/").removesuffix(".git")
        rev = str(p.get("rev") or "").strip()
        if p.get("inherited") is True and (not direct_names or name.lower() not in direct_names):
            continue
        if not url or _is_lean_stdlib_dep(name, url):
            continue
        out.append({"name": name, "url": url, "rev": rev, "source": "lake-manifest.json"})
    return out


def parse_citation_cff_refs(text: str, citing_id: str, evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts `preferred-citation` and `references:` entries from a CITATION.cff (CFF 1.2) file."""
    import citations as C

    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return []
    if not isinstance(doc, dict):
        return []

    def build_ref(item: dict[str, Any], role: str) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        title = S.clean(str(item.get("title") or ""))
        doi = str(item.get("doi") or "").strip()
        arxiv_id = ""
        url = str(item.get("repository-code") or item.get("url") or "").strip()
        for ident in item.get("identifiers") or []:
            if not isinstance(ident, dict):
                continue
            it, val = str(ident.get("type") or "").lower(), str(ident.get("value") or "").strip()
            if it == "doi" and val and not doi:
                doi = val
            elif it == "url" and val and not url:
                url = val
            elif "arxiv" in val.lower() and not arxiv_id:
                arxiv_id = val
        if not any((title, doi, url, arxiv_id)):
            return None
        authors = []
        for a in item.get("authors") or []:
            if isinstance(a, dict):
                full = a.get("name") or " ".join(str(a.get(k) or "").strip() for k in ("given-names", "family-names") if a.get(k))
                if full:
                    authors.append(S.clean(str(full)))
        year = str(item.get("year") or "")
        raw = " ".join(p for p in (", ".join(authors[:4]), title, f"({year})" if year else "", doi, url) if p).strip()[:1200]
        tid, turl, norm_doi = C.canonical_target(arxiv_id=arxiv_id or None, doi=doi or None, url=url or None, raw_text=raw)
        if tid == citing_id:
            return None
        ref_type = str(item.get("type") or "").lower()
        relation = "uses" if ref_type == "software" and role != "preferred-citation" else "cites"
        parsed: dict[str, Any] = {"cff_role": role}
        for k, v in (("title", title), ("doi", norm_doi), ("url", url), ("type", ref_type), ("evidence_url", evidence_url)):
            if v:
                parsed[k] = v
        return {
            "citing_id": citing_id, "ref_index": 0, "raw_text": raw or url or doi or title,
            "parsed": parsed, "target_id": tid, "target_url": turl,
            "relation": relation, "extractor": "citation_cff", "evidence_url": evidence_url,
        }

    out: list[dict[str, Any]] = []
    if isinstance(doc.get("preferred-citation"), dict):
        if built := build_ref(doc["preferred-citation"], "preferred-citation"):
            out.append(built)
    for ref in doc.get("references") or []:
        if isinstance(ref, dict):
            if built := build_ref(ref, "reference"):
                out.append(built)
    return out


def parse_pyproject_deps(text: str, citing_id: str, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts git URL dependencies and named scientific packages from pyproject.toml."""
    import citations as C

    try:
        doc = tomllib.loads(text)
    except Exception:
        return []
    if not isinstance(doc, dict):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_url(url: str, pkg: str = "") -> None:
        clean_u = url.strip().removeprefix("git+").split("@", 1)[0].split("#", 1)[0].rstrip("/").removesuffix(".git")
        gh = _gh_repo(clean_u)
        if not gh or gh == self_repo.lower() or gh in seen:
            return
        seen.add(gh)
        tid, turl, _ = C.canonical_target(url=clean_u, raw_text=clean_u)
        if tid == citing_id:
            return
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"pyproject.toml dependency {pkg or gh}: {clean_u}"[:1200],
            "parsed": {"package_name": pkg.lower(), "url": clean_u, "manifest": "pyproject.toml", **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": tid, "target_url": turl or clean_u,
            "relation": "uses", "extractor": "manifest_dep", "evidence_url": evidence_url,
        })

    proj = doc.get("project") or {}
    self_names = {
        n.strip().lower().replace("_", "-")
        for n in (
            str(proj.get("name") or "") if isinstance(proj, dict) else "",
            self_repo.split("/", 1)[-1] if self_repo else "",
        )
        if n.strip()
    }

    def add_pkg(spec: str, *, urls_only: bool = False) -> None:
        if "github.com/" in spec:
            if gm := re.search(r"(?:git\+)?(https?://github\.com/[^\s;,\"']+)", spec):
                add_url(gm[1], re.split(r"[\s@\[<>=!~;]", spec, maxsplit=1)[0].strip())
                return
        if urls_only:
            return
        name = re.split(r"[\s\[<>=!~;@]", spec.strip(), maxsplit=1)[0].strip().lower().replace("_", "-")
        if not name or len(name) < 4 or name in self_names or name in GENERIC_REPO_NAMES or name in PYTHON_STD_ECOSYSTEM_PKGS or f"pkg:{name}" in seen:
            return
        seen.add(f"pkg:{name}")
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"pyproject.toml dependency: {spec.strip()}"[:400],
            "parsed": {"package_name": name, "manifest": "pyproject.toml", **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": None, "target_url": None,
            "relation": "uses", "extractor": "manifest_dep", "evidence_url": evidence_url,
        })

    if isinstance(proj, dict):
        for s in proj.get("dependencies") or []:
            if isinstance(s, str):
                add_pkg(s)
        opt = proj.get("optional-dependencies") or {}
        if isinstance(opt, dict):
            for grp, vals in opt.items():
                if isinstance(vals, list):
                    is_dev = str(grp).lower() in DEV_OPTIONAL_GROUPS
                    for s in vals:
                        if isinstance(s, str):
                            add_pkg(s, urls_only=is_dev)
    tool = doc.get("tool") or {}
    if isinstance(tool, dict):
        for k, v in ((tool.get("poetry") or {}).get("dependencies") or {}).items():
            if isinstance(v, dict) and isinstance(v.get("git"), str):
                add_url(v["git"], str(k))
            elif str(k).lower() != "python":
                add_pkg(str(k))
        for k, v in ((tool.get("uv") or {}).get("sources") or {}).items():
            if isinstance(v, dict) and isinstance(v.get("git"), str):
                add_url(v["git"], str(k))
    return out


def parse_git_manifest_urls(manifest_name: str, text: str, citing_id: str, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts explicit GitHub repository URLs from .gitmodules, requirements.txt, Cargo.toml, Project.toml, or package.json."""
    import citations as C

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in GH_REPO_RE.finditer(text):
        gh = m[1].lower()
        if gh == self_repo.lower() or gh in seen:
            continue
        seen.add(gh)
        u = f"https://github.com/{m[1]}"
        tid, turl, _ = C.canonical_target(url=u, raw_text=u)
        if tid == citing_id:
            continue
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"{manifest_name} dependency: {u}"[:400],
            "parsed": {"url": u, "manifest": manifest_name, **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": tid, "target_url": turl or u,
            "relation": "uses", "extractor": "manifest_dep", "evidence_url": evidence_url,
        })
    return out


def parse_reproduction_manifest(text: str, citing_id: str, manifest_url: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parses reproduction.yaml / mission.yaml into (record_references[], structured reproduction rows[])."""
    import citations as C

    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return [], []
    if not isinstance(doc, dict):
        return [], []
    library_id = str(doc.get("library") or citing_id).strip()
    entries = doc.get("reproductions") or doc.get("benchmarks") or []
    if not isinstance(entries, list):
        return [], []
    refs: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        paper = str(item.get("paper") or item.get("target") or item.get("arxiv") or item.get("doi") or item.get("id") or "").strip()
        if not paper:
            continue
        tid, turl, doi = C.canonical_target(url=paper if paper.startswith("http") else None, raw_text=paper)
        if not tid and "/" in paper:
            tid = paper
        if not tid or tid == citing_id:
            continue
        artifact = C.clean_url(str(item.get("artifact") or item.get("pr") or item.get("url") or "")) or manifest_url
        coverage = S.clean(str(item.get("coverage") or item.get("figures") or ""))[:240]
        outcome = str(item.get("outcome") or item.get("status") or "partial").strip().lower()
        if outcome not in VALID_OUTCOMES:
            outcome = "partial"
        discrepancy = S.clean(str(item.get("discrepancy") or item.get("errata") or item.get("notes") or ""))[:500]
        compute = S.clean(str(item.get("compute") or item.get("hardware") or ""))[:160]
        runtime = S.clean(str(item.get("runtime") or ""))[:80]
        metrics = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
        refs.append({
            "citing_id": citing_id, "ref_index": len(refs),
            "raw_text": f"Reproduces {paper} ({coverage or outcome}) {artifact}".strip()[:1200],
            "parsed": {
                "paper": paper, "coverage": coverage, "outcome": outcome,
                **({"discrepancy": discrepancy} if discrepancy else {}),
                **({"doi": doi} if doi else {}),
                **({"evidence_url": artifact} if artifact else {}),
            },
            "target_id": tid, "target_url": turl,
            "relation": "reproduces", "extractor": "reproduction_manifest", "evidence_url": artifact,
        })
        reports.append({
            "target_id": tid, "source_record_id": citing_id, "library_id": library_id,
            "artifact_url": artifact, "coverage": coverage, "outcome": outcome,
            "discrepancy": discrepancy, "compute": compute, "runtime": runtime,
            "metrics": metrics, "source_kind": "manifest", "verified": bool(item.get("verified", False)),
        })
    return refs, reports


# ---- Repository-level extractors ----


def extract_lean_deps_from_repo(
    citing_id: str,
    owner_repo: str,
    ref: str,
    *,
    subpath: str = "",
    blobs: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetches Lake files (lakefile.toml, lakefile.lean, lake-manifest.json) and emits direct `uses` references."""
    import citations as C

    prefixes = [f"{subpath.strip('/')}/"] if subpath.strip("/") else []
    prefixes.append("")
    blob_set = set(blobs) if blobs is not None else None
    self_repo = owner_repo.lower()

    def fetch_rel(rel_path: str) -> tuple[str | None, str]:
        if blob_set is not None and rel_path not in blob_set:
            return None, ""
        raw_url = f"https://raw.githubusercontent.com/{owner_repo}/{ref}/{urllib.parse.quote(rel_path)}"
        return C.cached_text(raw_url, "github-files"), f"https://github.com/{owner_repo}/blob/{ref}/{rel_path}"

    deps_by_url: dict[str, tuple[dict[str, str], str]] = {}
    for pref in prefixes:
        direct_names: set[str] = set()
        found_any = False
        for fname, fn in (("lakefile.toml", parse_lakefile_toml), ("lakefile.lean", parse_lakefile_lean)):
            txt, ev = fetch_rel(f"{pref}{fname}")
            if txt:
                found_any = True
                for dep in fn(txt):
                    direct_names.add(dep["name"].lower())
                    deps_by_url.setdefault(dep["url"].lower(), (dep, ev))
        m_txt, m_ev = fetch_rel(f"{pref}lake-manifest.json")
        if m_txt:
            found_any = True
            for dep in parse_lake_manifest(m_txt, direct_names=direct_names or None):
                deps_by_url.setdefault(dep["url"].lower(), (dep, m_ev))
        if found_any:
            break

    out: list[dict[str, Any]] = []
    for dep, ev_url in deps_by_url.values():
        if _gh_repo(dep["url"]) == self_repo:
            continue
        tid, turl, doi = C.canonical_target(url=dep["url"], raw_text=dep["url"])
        if tid == citing_id:
            continue
        parsed: dict[str, Any] = {"lean_dep": dep["name"], "url": dep["url"], "manifest": dep["source"]}
        for k, v in (("rev", dep.get("rev")), ("evidence_url", ev_url), ("doi", doi)):
            if v:
                parsed[k] = v
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"Lean dependency {dep['name']}: {dep['url']}"[:1200],
            "parsed": parsed, "target_id": tid, "target_url": turl or dep["url"],
            "relation": "uses", "extractor": "lean_deps", "evidence_url": ev_url,
        })
    return out


def _dedupe_refs(citing_id: str, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in refs:
        key_target = (r.get("target_id") or r.get("target_url") or (r.get("parsed") or {}).get("package_name") or r.get("raw_text", "")[:120]).lower()
        dedupe_key = (key_target, r.get("relation") or "cites")
        if not key_target or dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        item = dict(r)
        item["citing_id"] = citing_id
        item["ref_index"] = len(out)
        out.append(item)
    return out


def _extract_fork_ref(citing_id: str, owner_repo: str, info: dict[str, Any] | None) -> list[dict[str, Any]]:
    import citations as C

    if not isinstance(info, dict):
        return []
    parent_obj = info.get("parent") or info.get("template_repository")
    parent_full = (parent_obj or {}).get("full_name") if isinstance(parent_obj, dict) else ""
    if not parent_full or parent_full.lower() == owner_repo.lower():
        return []
    parent_url = f"https://github.com/{parent_full}"
    tid, turl, _ = C.canonical_target(url=parent_url, raw_text=parent_url)
    if not tid or tid == citing_id:
        return []
    diverged = is_diverged_fork(info)
    return [{
        "citing_id": citing_id, "ref_index": 0,
        "raw_text": f"Forked from {parent_full}: {parent_url}",
        "parsed": {"fork_of": parent_full, "diverged": diverged, "url": parent_url},
        "target_id": tid, "target_url": turl,
        "relation": "adapts", "extractor": "github_fork", "eligible": diverged,
        "evidence_url": f"https://github.com/{owner_repo}",
    }]


def _extract_repo_bibliographies(
    citing_id: str,
    owner_repo: str,
    subpath: str,
    blobs: list[str],
    raw_and_blob: Any,
) -> list[dict[str, Any]]:
    import citations as C

    collected: list[dict[str, Any]] = []
    bibs = sorted(
        (p for p in blobs if p.endswith(".bib") and (not subpath or p.startswith(f"{subpath}/") or "/" not in p)),
        key=lambda p: (0 if "/" not in p else 1 if any(k in p.lower() for k in ("benchmark", "reproduc")) else 2, len(p)),
    )
    bib_dirs: set[str] = set()
    for bp in bibs[:25]:
        text, ev = raw_and_blob(bp)
        if not text:
            continue
        entries = C.parse_bibtex(text)
        # Skip raw personal Zotero/JabRef library dumps (e.g. a 4,000+ entry library.bib).
        if len(entries) > MAX_BIB_ENTRIES:
            continue
        bib_dirs.add(bp.rsplit("/", 1)[0] if "/" in bp else "")
        rel = "reproduces" if any(k in bp.lower() for k in ("benchmark", "reproduc")) else "cites"
        for item in entries:
            pf = dict(item["parsed"])
            ep = pf.get("eprint", "")
            is_arxiv = "arxiv" in (pf.get("archiveprefix", "") + ep + pf.get("note", "")).lower() or bool(re.match(r"^\d{4}\.\d{4,5}", ep))
            tid, turl, doi = C.canonical_target(arxiv_id=ep if is_arxiv and ep else None, doi=pf.get("doi"), url=pf.get("url"), raw_text=item["raw_text"])
            if doi and "doi" not in pf:
                pf["doi"] = doi
            pf["evidence_url"] = ev
            collected.append({
                "citing_id": citing_id, "ref_index": 0, "raw_text": item["raw_text"], "parsed": pf,
                "target_id": tid, "target_url": turl, "relation": rel, "extractor": "bibtex", "evidence_url": ev,
            })

    texs = sorted((p for p in blobs if p.endswith(".tex")), key=lambda x: (0 if "ref" in x.lower() else 1, len(x)))
    for tp in texs[:5]:
        if (tp.rsplit("/", 1)[0] if "/" in tp else "") in bib_dirs:
            continue
        text, ev = raw_and_blob(tp)
        if text and (found := C.parse_tex_bibitems(text)):
            for item in found:
                tid, turl, doi = C.canonical_target(raw_text=item["raw_text"])
                pf = {**item["parsed"], "evidence_url": ev, **({"doi": doi} if doi else {})}
                collected.append({
                    "citing_id": citing_id, "ref_index": 0, "raw_text": item["raw_text"], "parsed": pf,
                    "target_id": tid, "target_url": turl, "relation": "cites", "extractor": "tex_bibitem", "evidence_url": ev,
                })

    root_readmes = [p for p in blobs if p.lower() == "readme.md" or (subpath and p.lower() == f"{subpath.lower()}/readme.md")]
    bench_readmes = sorted(
        p for p in blobs
        if p.lower().endswith("readme.md") and p not in root_readmes
        and any(seg in p.lower().split("/") for seg in ("benchmarks", "benchmark", "reproductions", "reproduction"))
    )[:MAX_BENCH_READMES]
    for rp in [*root_readmes, *bench_readmes]:
        text, ev = raw_and_blob(rp)
        if not text:
            continue
        is_bench = rp in bench_readmes
        urls = [C.clean_url(u) for u in C.URL_RE.findall(text)]
        inline_arxiv = [f"https://arxiv.org/abs/{C.strip_ver(am[1])}" for am in C.ARXIV_RE.finditer(text)] if is_bench else []
        for u in dict.fromkeys(u for u in (*urls, *inline_arxiv) if u):
            if _gh_repo(u) == owner_repo.lower():
                continue
            tid, turl, doi = C.canonical_target(url=u, raw_text=u)
            if tid and tid != citing_id:
                collected.append({
                    "citing_id": citing_id, "ref_index": 0, "raw_text": u,
                    "parsed": {"url": u, "evidence_url": ev, **({"doi": doi} if doi else {})},
                    "target_id": tid, "target_url": turl,
                    "relation": "reproduces" if is_bench and tid.startswith(("arxiv/", "doi/", "app/", "hexagon/")) else "cites",
                    "extractor": "benchmark_readme" if is_bench else "readme_url", "evidence_url": ev,
                })
    return collected


def extract_github_repo_refs(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Extracts fork lineage, CITATION.cff, Lean/software deps, reproduction manifests, bibliographies, and benchmark READMEs."""
    import citations as C

    repo = (rec["record"] or {}).get("repo") or rec["url"] or ""
    m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git|/|$)", repo)
    if not m:
        return []
    owner_repo = m[1]
    subpath = ""
    if rec["source"] == "lean" and (sm := C.GH_SUBPATH_RE.search(rec.get("url") or "")):
        subpath = sm[3]
    info = C.cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta")
    branch = (info or {}).get("default_branch") or "main"
    tree = C.cached_json(f"https://api.github.com/repos/{owner_repo}/git/trees/{branch}?recursive=1", "github-tree", timeout=20)
    blobs = [x["path"] for x in (tree or {}).get("tree") or [] if x.get("type") == "blob"]
    blob_set = set(blobs)

    def raw_and_blob(rel_path: str) -> tuple[str | None, str]:
        txt = C.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(rel_path)}", "github-files")
        return txt, f"https://github.com/{owner_repo}/blob/{branch}/{rel_path}"

    collected: list[dict[str, Any]] = []
    collected.extend(_extract_fork_ref(rec["id"], owner_repo, info))
    if "CITATION.cff" in blob_set:
        cff_txt, cff_ev = raw_and_blob("CITATION.cff")
        if cff_txt:
            collected.extend(parse_citation_cff_refs(cff_txt, rec["id"], evidence_url=cff_ev))
    if any(p.endswith(("lakefile.toml", "lakefile.lean", "lake-manifest.json")) for p in blobs):
        collected.extend(extract_lean_deps_from_repo(rec["id"], owner_repo, branch, subpath=subpath, blobs=blobs))
    if "pyproject.toml" in blob_set:
        py_txt, py_ev = raw_and_blob("pyproject.toml")
        if py_txt:
            collected.extend(parse_pyproject_deps(py_txt, rec["id"], self_repo=owner_repo, evidence_url=py_ev))
    for mf in (".gitmodules", "requirements.txt", "Cargo.toml", "Project.toml", "package.json"):
        if mf in blob_set:
            mf_txt, mf_ev = raw_and_blob(mf)
            if mf_txt:
                collected.extend(parse_git_manifest_urls(mf, mf_txt, rec["id"], self_repo=owner_repo, evidence_url=mf_ev))
    for rmf in ("reproduction.yaml", "mission.yaml"):
        if rmf in blob_set:
            rmf_txt, rmf_ev = raw_and_blob(rmf)
            if rmf_txt:
                r_refs, _ = parse_reproduction_manifest(rmf_txt, rec["id"], manifest_url=rmf_ev)
                collected.extend(r_refs)
    collected.extend(_extract_repo_bibliographies(rec["id"], owner_repo, subpath, blobs, raw_and_blob))
    return _dedupe_refs(rec["id"], collected)


def cmd_sync_reproductions(args: argparse.Namespace) -> int:
    """Harvests reproduction.yaml / mission.yaml manifests from indexed repos into open_index.reproductions and open_index.citations."""
    import citations as C

    C.GH_TOKEN = C.github_token()
    resolver = C.load_resolver()
    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, url, record
        FROM open_index.records
        WHERE NOT gone AND source IN ('github', 'app')
          AND (coalesce(record->>'reproduction_manifest', '') <> '' OR agent_ready)
        ORDER BY published DESC NULLS LAST, id
        LIMIT %s
        """,
        [args.limit],
    ).fetchall()
    total_reports = total_edges = 0
    for rid, _src, url, rec_json in rows:
        gh = _gh_repo((rec_json or {}).get("repo") or url or "")
        if not gh:
            continue
        info = C.cached_json(f"https://api.github.com/repos/{gh}", "github-meta")
        branch = (info or {}).get("default_branch") or "main"
        candidates = [rec_json["reproduction_manifest"]] if (rec_json or {}).get("reproduction_manifest") else ["reproduction.yaml", "mission.yaml"]
        for fname in candidates:
            txt = C.cached_text(f"https://raw.githubusercontent.com/{gh}/{branch}/{fname}", "github-files")
            if not txt:
                continue
            ev_url = f"https://github.com/{gh}/blob/{branch}/{fname}"
            refs, reports = parse_reproduction_manifest(txt, rid, manifest_url=ev_url)
            valid_reports = [rp for rp in reports if rp["target_id"] in resolver.by_id]
            total_reports += len(valid_reports)
            if not args.dry_run and valid_reports:
                with c.cursor() as cur:
                    for rp in valid_reports:
                        lib_id = rp["library_id"] if rp["library_id"] in resolver.by_id else rid
                        cur.execute(
                            """
                            INSERT INTO open_index.reproductions
                              (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy,
                               compute, runtime, metrics, source_kind, verified)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'manifest', %s)
                            ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url) DO UPDATE SET
                              library_id = excluded.library_id, coverage = excluded.coverage, outcome = excluded.outcome,
                              discrepancy = excluded.discrepancy, compute = excluded.compute, runtime = excluded.runtime,
                              metrics = excluded.metrics, verified = excluded.verified, updated_at = now()
                            """,
                            [
                                rp["target_id"], rid, lib_id, rp["artifact_url"], rp["coverage"], rp["outcome"],
                                rp["discrepancy"], rp["compute"], rp["runtime"], Jsonb(rp["metrics"]), rp["verified"],
                            ],
                        )
            _, nc = C.upsert_batch(refs, resolver, args.dry_run)
            total_edges += nc
            break
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Synced {total_reports} structured reproduction reports and {total_edges} reproduction citation edges.")
    return 0
