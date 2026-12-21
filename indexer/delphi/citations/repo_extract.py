"""Single-pass forward reference extraction for GitHub, Lean, and Lean-bearing app repositories."""

from __future__ import annotations

import re
import sys
import urllib.parse
from typing import Any, Callable

import delphi.citations.software as SW
import delphi.common as CC
import delphi.manifests as RP

NOTICE_FILE_RE = re.compile(
    r"^([A-Za-z0-9._-]+[_-])?(notice|notices|third[_-]?party([_-]?(notice|notices|license|licenses|attribution|attributions))?|attribution|attributions)(\.(md|txt|rst|adoc))?$",
    re.I,
)


def is_notice_path(path: str) -> bool:
    """True when a repository file path is genuinely a NOTICE / THIRD_PARTY / ATTRIBUTION file."""
    base = (path or "").rsplit("/", 1)[-1]
    if not base or " " in base:
        return False
    return bool(NOTICE_FILE_RE.search(base))


def _extract_fork_ref(citing_id: str, owner_repo: str, info: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(info, dict):
        return []
    parent_obj = info.get("parent") or info.get("template_repository")
    parent_full = (parent_obj or {}).get("full_name") if isinstance(parent_obj, dict) else ""
    if not parent_full or parent_full.lower() == owner_repo.lower():
        return []
    parent_url = f"https://github.com/{parent_full}"
    tid, turl, _ = CC.canonical_target(url=parent_url, raw_text=parent_url)
    if not tid or tid == citing_id:
        return []
    diverged = SW.is_diverged_fork(info)
    return [{
        "raw_text": f"Forked from {parent_full}: {parent_url}",
        "parsed": {"fork_of": parent_full, "diverged": diverged, "url": parent_url},
        "target_id": tid,
        "target_url": turl,
        "relation": "adapts",
        "extractor": "github_fork",
        "eligible": diverged,
        "evidence_url": f"https://github.com/{owner_repo}",
    }]


def _attach_evidence(items: list[dict[str, Any]], ev_url: str) -> list[dict[str, Any]]:
    for item in items:
        item.setdefault("evidence_url", ev_url)
        if isinstance(item.get("parsed"), dict):
            item["parsed"].setdefault("evidence_url", ev_url)
    return items


def _repo_subdir(rec: dict[str, Any]) -> str:
    """Optional subdirectory for `lean/<owner>__<repo>__<subpath>` records."""
    if rec["source"] != "lean":
        return ""
    parts = rec["id"].split("/", 1)[1].split("__")
    if len(parts) > 2:
        return "/".join(parts[2:])
    if sm := CC.GH_SUBPATH_RE.search(rec.get("url") or ""):
        return sm[3]
    return ""


def _discover_repo_blobs(owner_repo: str, subdir: str) -> tuple[list[str], list[str]]:
    """Lists shallow top-level, blueprint/paper/docs/tex, and recursive benchmark/reproduction files."""
    # Shallow directory listings avoid 15-20MB full-repo ?recursive=1 payloads on giant Lean repos,
    # while subtree-scoped recursive fetches capture nested benchmark/reproduction READMEs in 1 request.
    def list_dir(rel: str) -> tuple[list[str], list[tuple[str, str]]]:
        suffix = f"/{urllib.parse.quote(rel)}" if rel else ""
        items = CC.facade_attr("citations", "cached_json", CC.cached_json)(f"https://api.github.com/repos/{owner_repo}/contents{suffix}", "github-dir", timeout=15)
        if not isinstance(items, list):
            return [], []
        files = [x["path"] for x in items if isinstance(x, dict) and x.get("type") == "file" and x.get("path")]
        dirs = [(x["path"], str(x.get("sha") or "")) for x in items if isinstance(x, dict) and x.get("type") == "dir" and x.get("path")]
        return files, dirs

    blobs, top_dirs = list_dir(subdir)
    if subdir:
        # Preserve shallow repo-root metadata (CITATION.cff, fallback Lakefiles, manifests) for Lean subprojects.
        root_files, _ = list_dir("")
        blobs = list(dict.fromkeys([*blobs, *root_files]))
    top_dir_map = {d.rsplit("/", 1)[-1].lower(): (d, sha) for d, sha in top_dirs}
    for interesting in ("blueprint", "paper", "papers", "docs", "tex", "lean"):
        if entry := top_dir_map.get(interesting):
            dpath, _ = entry
            sub_files, sub_dirs = list_dir(dpath)
            blobs.extend(sub_files)
            for sd, _ in sub_dirs:
                if sd.rsplit("/", 1)[-1].lower() in ("src", "bib", "tex"):
                    more_files, _ = list_dir(sd)
                    blobs.extend(more_files)

    bench_blobs: list[str] = []
    for bench_dir in ("benchmarks", "benchmark", "reproductions", "reproduction"):
        if entry := top_dir_map.get(bench_dir):
            dpath, sha = entry
            sub_files = []
            if sha:
                sub_tree = CC.facade_attr("citations", "cached_json", CC.cached_json)(f"https://api.github.com/repos/{owner_repo}/git/trees/{sha}?recursive=1", "github-subtree", timeout=15)
                sub_files = [f"{dpath}/{x['path']}" for x in (sub_tree or {}).get("tree") or [] if x.get("type") == "blob" and x.get("path")]
            if not sub_files:
                direct_files, sub_dirs = list_dir(dpath)
                sub_files.extend(direct_files)
                for sd, _ in sub_dirs[:25]:
                    more_files, _ = list_dir(sd)
                    sub_files.extend(more_files)
            bench_blobs.extend(sub_files)
            blobs.extend(sub_files)
    return blobs, bench_blobs


def _extract_bib_and_tex_refs(
    blobs: list[str],
    fetch_blob: Callable[[str], str],
    blob_url: Callable[[str], str],
) -> list[dict[str, Any]]:
    """Extracts references from `.bib` files (skipping huge Zotero dumps) and fallback `.tex` bibitems."""
    out: list[dict[str, Any]] = []
    bibs = sorted(
        dict.fromkeys(p for p in blobs if p.endswith(".bib")),
        key=lambda x: (0 if any(k in x.lower() for k in ("blueprint", "paper", "benchmark", "reproduc")) else 1, x.count("/"), len(x)),
    )
    bib_dirs: set[str] = set()
    for bp in bibs[:25]:
        text = fetch_blob(bp)
        if not text:
            continue
        entries = CC.parse_bibtex(text)
        if len(entries) > SW.MAX_BIB_ENTRIES:
            continue
        bib_dirs.add(bp.rsplit("/", 1)[0] if "/" in bp else "")
        ev = blob_url(bp)
        rel = "reproduces" if any(k in bp.lower() for k in ("benchmark", "reproduc")) else "cites"
        for item in entries:
            pf = dict(item["parsed"])
            ep = pf.get("eprint", "")
            is_arxiv = "arxiv" in (pf.get("archiveprefix", "") + ep + pf.get("note", "")).lower() or bool(re.match(r"^\d{4}\.\d{4,5}", ep))
            tid, turl, doi = CC.canonical_target(
                arxiv_id=ep if is_arxiv and ep else None,
                doi=pf.get("doi"),
                url=pf.get("url"),
                raw_text=item["raw_text"],
            )
            if doi and "doi" not in pf:
                pf["doi"] = doi
            pf["evidence_url"] = ev
            out.append({
                "raw_text": item["raw_text"],
                "parsed": pf,
                "target_id": tid,
                "target_url": turl,
                "relation": rel,
                "extractor": "bibtex",
                "evidence_url": ev,
            })

    texs = sorted(
        dict.fromkeys(p for p in blobs if p.endswith(".tex")),
        key=lambda x: (0 if "ref" in x.lower() or "blueprint" in x.lower() else 1, x.count("/"), len(x)),
    )
    for tp in texs[:5]:
        if (tp.rsplit("/", 1)[0] if "/" in tp else "") in bib_dirs:
            continue
        found = CC.parse_tex_bibitems(fetch_blob(tp))
        if not found:
            continue
        ev = blob_url(tp)
        for item in found:
            tid, turl, doi = CC.canonical_target(raw_text=item["raw_text"])
            pf = {**item["parsed"], "evidence_url": ev, **({"doi": doi} if doi else {})}
            out.append({
                "raw_text": item["raw_text"],
                "parsed": pf,
                "target_id": tid,
                "target_url": turl,
                "relation": "cites",
                "extractor": "tex_bibitem",
                "evidence_url": ev,
            })
    return out


def _extract_readme_refs(
    rec_id: str,
    owner_repo: str,
    blobs: list[str],
    bench_blobs: list[str],
    fetch_blob: Callable[[str], str],
    blob_url: Callable[[str], str],
    *,
    subdir: str = "",
    is_lean_repo: bool = False,
    has_formalization_yaml: bool = False,
) -> list[dict[str, Any]]:
    """Extracts URL, inline arXiv/Hexagon, and single-paper Lean formalization references from READMEs."""
    out: list[dict[str, Any]] = []
    bench_set = set(bench_blobs)
    root_readmes = sorted(
        dict.fromkeys(p for p in blobs if p not in bench_set and p.rsplit("/", 1)[-1].lower() == "readme.md"),
        key=lambda x: (0 if subdir and x.startswith(f"{subdir}/") else 1, x.count("/")),
    )[:1]
    bench_readmes = sorted(
        dict.fromkeys(p for p in bench_blobs if p.rsplit("/", 1)[-1].lower() == "readme.md"),
    )[:SW.MAX_BENCH_READMES]
    for rp in [*root_readmes, *bench_readmes]:
        text = fetch_blob(rp)
        if not text:
            continue
        is_bench = rp in bench_set
        ev = blob_url(rp)
        if not is_bench and is_lean_repo and not has_formalization_yaml:
            out.extend(RP.extract_readme_formalizes(text, is_lean_repo=True, evidence_url=ev))
        urls = [CC.clean_url(u) for u in CC.URL_RE.findall(text)]
        inline_arxiv = [f"https://arxiv.org/abs/{CC.strip_ver(am[1])}" for am in CC.ARXIV_RE.finditer(text)]
        inline_hex = [f"https://hexagonmath.org/abs/{hm[1]}" for hm in RP._INLINE_HEXAGON_RE.finditer(text)]
        for u in dict.fromkeys(u for u in (*urls, *inline_arxiv, *inline_hex) if u):
            if any(h in u.lower() for h in CC.SKIP_README_HOSTS):
                continue
            gh = CC.norm_gh_repo(u)
            if gh and (gh.lower() == owner_repo.lower() or CC.is_non_research_infra(gh)):
                continue
            tid, turl, doi = CC.canonical_target(url=u, raw_text=u)
            if tid and tid != rec_id:
                out.append({
                    "raw_text": u,
                    "parsed": {"url": u, "evidence_url": ev, **({"doi": doi} if doi else {})},
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "reproduces" if is_bench and tid.startswith(("arxiv/", "doi/", "app/", "hexagon/")) else "cites",
                    "extractor": "benchmark_readme" if is_bench else "readme_url",
                    "evidence_url": ev,
                })
    return out


def _dedupe_repo_refs(
    rec_id: str,
    owner_repo: str,
    collected: list[dict[str, Any]],
    repo_eligible: bool,
) -> list[dict[str, Any]]:
    """Deduplicates by (target_id or target_url or package_name or raw_text, relation), keeping highest-priority extractor first."""
    out: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in collected:
        tid = item.get("target_id")
        if tid == rec_id:
            continue
        if tid and tid.startswith("github/"):
            gh = tid[7:].replace("__", "/", 1)
            if gh.lower() == owner_repo.lower() or CC.is_non_research_infra(gh):
                continue
        pkg_name = (item.get("parsed") or {}).get("package_name") or ""
        dk_target = tid or item.get("target_url") or (f"pkg:{pkg_name}" if pkg_name else "") or item["raw_text"][:160]
        dk = (dk_target.lower(), item["relation"])
        if not dk_target or dk in seen_keys:
            continue
        seen_keys.add(dk)
        row = {
            **item,
            "citing_id": rec_id,
            "ref_index": len(out),
        }
        if not repo_eligible:
            row["eligible"] = False
        out.append(row)
    return out


def extract_repo_references(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Single-pass extractor for fork lineage, Lake/software deps, NOTICE, formalization/reproduction YAML, CITATION.cff, .bib/.tex, and READMEs."""
    if not (CC.facade_attr("citations", "GH_TOKEN", None) or CC.GH_TOKEN):
        tok = CC.facade_attr("citations", "github_token", CC.github_token)()
        CC.GH_TOKEN = tok
        if (c_mod := sys.modules.get("citations")) is not None:
            c_mod.GH_TOKEN = tok
    repo_url = (rec["record"] or {}).get("repo") or rec["url"] or ""
    owner_repo = CC.norm_gh_repo(repo_url)
    if not owner_repo:
        return []

    subdir = _repo_subdir(rec)
    info = CC.facade_attr("citations", "cached_json", CC.cached_json)(f"https://api.github.com/repos/{owner_repo}", "github-meta")
    branch = (info or {}).get("default_branch") or "main"
    repo_eligible = SW.is_diverged_fork(info) if isinstance(info, dict) else True

    blobs, bench_blobs = _discover_repo_blobs(owner_repo, subdir)

    def blob_url(path: str) -> str:
        return f"https://github.com/{owner_repo}/blob/{branch}/{path}"

    def fetch_blob(path: str) -> str:
        return CC.facade_attr("citations", "cached_text", CC.cached_text)(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""

    def _sub_prio(path: str) -> tuple[int, int]:
        return (0 if subdir and path.startswith(f"{subdir}/") else 1, path.count("/"))

    collected: list[dict[str, Any]] = []

    # 0. GitHub fork / template lineage (unmodified mirror forks propagate eligible=False)
    collected.extend(_extract_fork_ref(rec["id"], owner_repo, info))

    # 1. Direct Lakefiles (subproject first, then repo-root fallback)
    lakefiles = sorted((p for p in blobs if p.rsplit("/", 1)[-1] in ("lakefile.toml", "lakefile.lean")), key=_sub_prio)
    for lf in lakefiles[:3]:
        collected.extend(_attach_evidence(RP.parse_lakefile_refs(fetch_blob(lf), self_repo=owner_repo), blob_url(lf)))

    # 2. Pinned Lake manifests (direct + transitive research Lean deps)
    manifests = sorted((p for p in blobs if p.rsplit("/", 1)[-1] == "lake-manifest.json"), key=_sub_prio)
    for mf in manifests[:3]:
        collected.extend(_attach_evidence(RP.parse_lake_manifest_refs(fetch_blob(mf), self_repo=owner_repo), blob_url(mf)))

    # 3. formalization.yaml
    fyamls = sorted((p for p in blobs if p.rsplit("/", 1)[-1] == "formalization.yaml"), key=_sub_prio)
    for fy in fyamls[:2]:
        collected.extend(_attach_evidence(RP.parse_formalization_yaml_refs(fetch_blob(fy)), blob_url(fy)))

    # 4. NOTICE / THIRD_PARTY*.md license attributions
    notices = sorted(
        (p for p in blobs if p.rsplit("/", 1)[-1].upper() in ("NOTICE", "NOTICE.MD", "NOTICE.TXT", "THIRD_PARTY.MD", "THIRD_PARTY_NOTICE.MD", "ATTRIBUTION.MD")),
        key=_sub_prio,
    )
    for nf in notices[:3]:
        collected.extend(_attach_evidence(RP.parse_notice_attributions(fetch_blob(nf), nf, self_repo=owner_repo), blob_url(nf)))

    # 5. CITATION.cff
    cffs = sorted((p for p in blobs if p.rsplit("/", 1)[-1] == "CITATION.cff"), key=_sub_prio)
    for cf in cffs[:1]:
        _, cff_refs = RP.parse_citation_cff_companion_and_refs(fetch_blob(cf), self_repo=owner_repo, evidence_url=blob_url(cf))
        collected.extend(cff_refs)

    # 6. Python & software dependency manifests (root / subdir root)
    root_prefix = f"{subdir}/" if subdir else ""
    pyprojects = [p for p in blobs if p in (f"{root_prefix}pyproject.toml", "pyproject.toml")]
    for pf in dict.fromkeys(pyprojects):
        if txt := fetch_blob(pf):
            collected.extend(SW.parse_pyproject_deps(txt, rec["id"], self_repo=owner_repo, evidence_url=blob_url(pf)))
    for mf_name in (".gitmodules", "requirements.txt", "Cargo.toml", "Project.toml", "package.json"):
        matches = [p for p in blobs if p in (f"{root_prefix}{mf_name}", mf_name)]
        for mf in dict.fromkeys(matches):
            if txt := fetch_blob(mf):
                collected.extend(SW.parse_git_manifest_urls(mf_name, txt, rec["id"], self_repo=owner_repo, evidence_url=blob_url(mf)))

    # 7. reproduction.yaml / mission.yaml manifests
    for rmf_name in ("reproduction.yaml", "mission.yaml"):
        matches = [p for p in blobs if p in (f"{root_prefix}{rmf_name}", rmf_name)]
        for rmf in dict.fromkeys(matches):
            if txt := fetch_blob(rmf):
                r_refs, _ = SW.parse_reproduction_manifest(txt, rec["id"], manifest_url=blob_url(rmf))
                collected.extend(r_refs)

    # 8. BibTeX & TeX bibliographies
    collected.extend(_extract_bib_and_tex_refs(blobs, fetch_blob, blob_url))

    # 9. Root/subproject README + benchmark/reproduction READMEs
    is_lean_repo = bool(lakefiles or manifests) or rec["source"] == "lean" or bool((rec.get("record") or {}).get("formalized"))
    collected.extend(_extract_readme_refs(
        rec["id"],
        owner_repo,
        blobs,
        bench_blobs,
        fetch_blob,
        blob_url,
        subdir=subdir,
        is_lean_repo=is_lean_repo,
        has_formalization_yaml=bool(fyamls),
    ))

    return _dedupe_repo_refs(rec["id"], owner_repo, collected, repo_eligible)
