"""Software manifest parsers: `NOTICE`, `pyproject.toml`, generic git manifests, and `reproduction.yaml`."""

from __future__ import annotations

import re
import tomllib
from typing import Any

import delphi.core as CC
import delphi.sources as S
from delphi.manifests.yaml_util import safe_yaml_dict

_PYPROJECT_GH_URL_RE = re.compile(r"(?:git\+)?(https?://github\.com/[^\s;,\"']+)")
_PYPROJECT_NAME_SPLIT_RE = re.compile(r"[\s\[<>=!~;@]")
_PYPROJECT_URL_PKG_SPLIT_RE = re.compile(r"[\s@\[<>=!~;]")


def parse_notice_attributions(
    text: str,
    filename: str = "NOTICE",
    *,
    self_repo: str = "",
    evidence_url: str = "",
) -> list[dict[str, Any]]:
    """Extracts upstream repository attributions from `NOTICE` / `THIRD_PARTY*.md` files."""
    self_low = self_repo.lower()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in CC.GH_URL_RE.finditer(text):
        repo = CC.norm_gh_repo(m[0])
        if not repo or CC.is_non_research_infra(repo) or repo.lower() == self_low or repo.lower() in seen:
            continue
        seen.add(repo.lower())
        parsed: dict[str, Any] = {"repo": repo, "file": filename, "url": f"https://github.com/{repo}"}
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": f"Attributed in {filename}: https://github.com/{repo}",
            "parsed": parsed,
            "target_id": f"github/{repo.replace('/', '__')}",
            "target_url": f"https://github.com/{repo}",
            "relation": "adapts",
            "extractor": "notice_file",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


def _pyproject_url_ref(
    url: str,
    pkg: str,
    *,
    citing_id: str,
    self_repo: str,
    evidence_url: str,
    seen: set[str],
    ref_index: int,
) -> dict[str, Any] | None:
    clean_u = url.strip().removeprefix("git+").split("@", 1)[0].split("#", 1)[0].rstrip("/").removesuffix(".git")
    gh = CC.github_repo(clean_u)
    if not gh or gh == self_repo.lower() or gh in seen:
        return None
    seen.add(gh)
    tid, turl, _ = CC.canonical_target(url=clean_u, raw_text=clean_u)
    if tid == citing_id:
        return None
    return {
        "citing_id": citing_id,
        "ref_index": ref_index,
        "raw_text": f"pyproject.toml dependency {pkg or gh}: {clean_u}"[:1200],
        "parsed": {
            "package_name": pkg.lower(),
            "url": clean_u,
            "manifest": "pyproject.toml",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        },
        "target_id": tid,
        "target_url": turl or clean_u,
        "relation": "uses",
        "extractor": "manifest_dep",
        "evidence_url": evidence_url,
    }


def _pyproject_pkg_ref(
    spec: str,
    *,
    citing_id: str,
    self_repo: str,
    self_names: set[str],
    evidence_url: str,
    seen: set[str],
    ref_index: int,
    allow_named: bool = True,
) -> dict[str, Any] | None:
    if "github.com/" in spec:
        if gm := _PYPROJECT_GH_URL_RE.search(spec):
            pkg = _PYPROJECT_URL_PKG_SPLIT_RE.split(spec, maxsplit=1)[0].strip()
            return _pyproject_url_ref(
                gm[1],
                pkg,
                citing_id=citing_id,
                self_repo=self_repo,
                evidence_url=evidence_url,
                seen=seen,
                ref_index=ref_index,
            )
    if not allow_named:
        return None
    name = _PYPROJECT_NAME_SPLIT_RE.split(spec.strip(), maxsplit=1)[0].strip().lower().replace("_", "-")
    if (
        not name
        or len(name) < 4
        or name in CC.GENERIC_REPO_NAMES
        or name in CC.PYTHON_STD_ECOSYSTEM_PKGS
        or name in self_names
        or f"pkg:{name}" in seen
    ):
        return None
    seen.add(f"pkg:{name}")
    return {
        "citing_id": citing_id,
        "ref_index": ref_index,
        "raw_text": f"pyproject.toml dependency: {spec.strip()}"[:400],
        "parsed": {
            "package_name": name,
            "manifest": "pyproject.toml",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        },
        "target_id": None,
        "target_url": None,
        "relation": "uses",
        "extractor": "manifest_dep",
        "evidence_url": evidence_url,
    }


def parse_pyproject_deps(
    text: str,
    citing_id: str,
    self_repo: str = "",
    evidence_url: str = "",
) -> list[dict[str, Any]]:
    """Extracts git URL dependencies and named scientific packages from `pyproject.toml`."""
    try:
        doc = tomllib.loads(text)
    except Exception:
        return []
    if not isinstance(doc, dict):
        return []

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    proj = doc.get("project") or {}
    self_names: set[str] = set()
    if self_repo:
        self_names.add(self_repo.rsplit("/", 1)[-1].strip().lower().replace("_", "-"))
    if isinstance(proj, dict) and isinstance(proj.get("name"), str) and proj["name"].strip():
        self_names.add(proj["name"].strip().lower().replace("_", "-"))

    if isinstance(proj, dict):
        for s in proj.get("dependencies") or []:
            if isinstance(s, str) and (ref := _pyproject_pkg_ref(
                s, citing_id=citing_id, self_repo=self_repo, self_names=self_names,
                evidence_url=evidence_url, seen=seen, ref_index=len(out),
            )):
                out.append(ref)
        opt = proj.get("optional-dependencies") or {}
        if isinstance(opt, dict):
            for grp, vals in opt.items():
                allow_named = str(grp).strip().lower() not in CC.DEV_OPTIONAL_GROUPS
                if isinstance(vals, list):
                    for s in vals:
                        if isinstance(s, str) and (ref := _pyproject_pkg_ref(
                            s, citing_id=citing_id, self_repo=self_repo, self_names=self_names,
                            evidence_url=evidence_url, seen=seen, ref_index=len(out), allow_named=allow_named,
                        )):
                            out.append(ref)
    tool = doc.get("tool") or {}
    if isinstance(tool, dict):
        for k, v in ((tool.get("poetry") or {}).get("dependencies") or {}).items():
            if isinstance(v, dict) and isinstance(v.get("git"), str):
                if ref := _pyproject_url_ref(
                    v["git"], str(k), citing_id=citing_id, self_repo=self_repo,
                    evidence_url=evidence_url, seen=seen, ref_index=len(out),
                ):
                    out.append(ref)
            elif str(k).lower() != "python":
                if ref := _pyproject_pkg_ref(
                    str(k), citing_id=citing_id, self_repo=self_repo, self_names=self_names,
                    evidence_url=evidence_url, seen=seen, ref_index=len(out),
                ):
                    out.append(ref)
        for k, v in ((tool.get("uv") or {}).get("sources") or {}).items():
            if isinstance(v, dict) and isinstance(v.get("git"), str):
                if ref := _pyproject_url_ref(
                    v["git"], str(k), citing_id=citing_id, self_repo=self_repo,
                    evidence_url=evidence_url, seen=seen, ref_index=len(out),
                ):
                    out.append(ref)
    return out


def parse_git_manifest_urls(
    manifest_name: str,
    text: str,
    citing_id: str,
    self_repo: str = "",
    evidence_url: str = "",
) -> list[dict[str, Any]]:
    """Extracts explicit GitHub repository URLs from `.gitmodules`, `requirements.txt`, `Cargo.toml`, `Project.toml`, or `package.json`."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in CC.GH_REPO_RE.finditer(text):
        gh = m[1].lower()
        if gh == self_repo.lower() or gh in seen:
            continue
        seen.add(gh)
        u = f"https://github.com/{m[1]}"
        tid, turl, _ = CC.canonical_target(url=u, raw_text=u)
        if tid == citing_id:
            continue
        out.append({
            "citing_id": citing_id,
            "ref_index": len(out),
            "raw_text": f"{manifest_name} dependency: {u}"[:400],
            "parsed": {
                "url": u,
                "manifest": manifest_name,
                **({"evidence_url": evidence_url} if evidence_url else {}),
            },
            "target_id": tid,
            "target_url": turl or u,
            "relation": "uses",
            "extractor": "manifest_dep",
            "evidence_url": evidence_url,
        })
    return out


def parse_reproduction_manifest(
    text: str,
    citing_id: str,
    manifest_url: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parses `reproduction.yaml` / `mission.yaml` into `(record_references[], structured reproduction rows[])`."""
    doc = safe_yaml_dict(text)
    if not doc:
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
        tid, turl, doi = CC.canonical_target(url=paper if paper.startswith("http") else None, raw_text=paper)
        if not tid and "/" in paper:
            tid = paper
        if not tid or tid == citing_id:
            continue
        artifact = CC.clean_url(str(item.get("artifact") or item.get("pr") or item.get("url") or "")) or manifest_url
        coverage = S.clean(str(item.get("coverage") or item.get("figures") or ""))[:240]
        outcome = str(item.get("outcome") or item.get("status") or "partial").strip().lower()
        if outcome not in CC.VALID_OUTCOMES:
            outcome = "partial"
        discrepancy = S.clean(str(item.get("discrepancy") or item.get("errata") or item.get("notes") or ""))[:500]
        compute = S.clean(str(item.get("compute") or item.get("hardware") or ""))[:160]
        runtime = S.clean(str(item.get("runtime") or ""))[:80]
        metrics = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
        refs.append({
            "citing_id": citing_id,
            "ref_index": len(refs),
            "raw_text": f"Reproduces {paper} ({coverage or outcome}) {artifact}".strip()[:1200],
            "parsed": {
                "paper": paper,
                "coverage": coverage,
                "outcome": outcome,
                **({"discrepancy": discrepancy} if discrepancy else {}),
                **({"doi": doi} if doi else {}),
                **({"evidence_url": artifact} if artifact else {}),
            },
            "target_id": tid,
            "target_url": turl,
            "relation": "reproduces",
            "extractor": "reproduction_manifest",
            "evidence_url": artifact,
        })
        reports.append({
            "target_id": tid,
            "source_record_id": citing_id,
            "library_id": library_id,
            "artifact_url": artifact,
            "coverage": coverage,
            "outcome": outcome,
            "discrepancy": discrepancy,
            "compute": compute,
            "runtime": runtime,
            "metrics": metrics,
            "source_kind": "manifest",
            "verified": bool(item.get("verified", False)),
        })
    return refs, reports
