#!/usr/bin/env python3
"""Forward reference extraction and reverse citation/dependent discovery for Lean libraries and research GitHub repos.

Built to make standalone GitHub repositories and Lean 4 libraries (e.g. TNLean, QICLean, MIPStarRE,
NPTEnt, RigorousNN, PrimeNumberTheoremAnd, TauCeti, PhysLib, AreaLaw2D) first-class nodes in
Delphi's citation graph (`open_index.record_references` and `open_index.citations`).

Forward extraction (called from `citations.py extract` for `github` and `lean` records):
  - `lakefile.toml` / `lakefile.lean` / `lake-manifest.json` -> `uses` edges to upstream Lean libraries
    (excluding standard Lean/Mathlib base infrastructure so boilerplate imports never flood the graph)
  - `formalization.yaml` -> `formalizes` edges to source papers
  - `NOTICE` / `THIRD_PARTY*.md` -> `adapts` edges for ported/vendored modules with license attribution
  - `CITATION.cff` -> companion paper & declared references
  - `.bib` / `blueprint/src/*.tex` / `.tex` / `README.md` -> paper and repository citations

Reverse dependent & citation discovery (CLI `discover`):
  1. GitHub Code Search (`lakefile.toml`, `lakefile.lean`, `lake-manifest.json`) -> verified Lake dependents (`uses`)
  2. GitHub Code Search (`NOTICE`, `THIRD_PARTY.md`, `THIRD_PARTY_NOTICE.md`, `formalization.yaml`) -> verified ports/vendoring (`adapts` / `uses`)
  3. GitHub Code Search (`.lean`, `.tex`) -> verified code/paper citations with strict awesome-list/catalog filtering
  4. OpenAlex & Zenodo API -> citing arXiv preprints, journal papers, and Zenodo studies (via repo URL, distinctive library name, and `CITATION.cff` companion paper)

Usage:
    python3 indexer/repo_citations.py discover [--ids github/LionSR__TNLean,github/LionSR__QICLean] [--owner LionSR] [--dry-run]
    python3 indexer/repo_citations.py discover --all-repos [--skip-github] [--skip-openalex] [--skip-zenodo] [--dry-run]
    python3 indexer/repo_citations.py suggest-repos [--min-cites 5]
    python3 indexer/repo_citations.py zenodo-citers [--since 2026-01-01] [--ids arxiv/2611.11049] [--limit N] [--no-upstream] [--dry-run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from typing import Any, Callable, Iterable

import citation_common as CC
import citations as C
import repo_parsers as RP
import software_citations as SW
import sources as S
import store

# Re-export canonical constants, identity helpers, and forward parsers for backward-compatible callers and tests.
CATALOG_PATH_RE = CC.CATALOG_PATH_RE
CATALOG_REPO_RE = CC.CATALOG_REPO_RE
DEDICATED_MONOREPOS = CC.DEDICATED_MONOREPOS
GENERIC_REPO_NAMES = CC.GENERIC_REPO_NAMES
GH_URL_RE = CC.GH_URL_RE
LEAN_INFRA_REPOS = CC.LEAN_INFRA_REPOS
SKIP_README_HOSTS = CC.SKIP_README_HOSTS
SPAM_TITLE_RE = CC.SPAM_TITLE_RE

is_catalog_repo = CC.is_catalog_repo
is_distinctive_repo_name = CC.is_distinctive_repo_name
is_lean_infra = CC.is_lean_infra
is_non_research_infra = CC.is_non_research_infra
is_non_research_github_repo = CC.is_non_research_github_repo
norm_gh_repo = CC.norm_gh_repo

parse_citation_cff_refs = RP.parse_citation_cff_companion_and_refs
parse_formalization_yaml_refs = RP.parse_formalization_yaml_refs
parse_lake_manifest = RP.parse_lake_manifest_refs
parse_lakefile = RP.parse_lakefile_refs
parse_notice_attributions = RP.parse_notice_attributions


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


# ---- Unified forward extractor for github / lean / Lean-bearing app records ----


def _extract_fork_ref(citing_id: str, owner_repo: str, info: dict[str, Any] | None) -> list[dict[str, Any]]:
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


def extract_repo_references(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Single-pass extractor for fork lineage, Lake/software deps, NOTICE, formalization/reproduction YAML, CITATION.cff, .bib/.tex, and READMEs."""
    if not C.GH_TOKEN:
        C.GH_TOKEN = C.github_token()
    repo_url = (rec["record"] or {}).get("repo") or rec["url"] or ""
    owner_repo = norm_gh_repo(repo_url)
    if not owner_repo:
        return []

    # Optional subdirectory for `lean/<owner>__<repo>__<subpath>` records
    subdir = ""
    if rec["source"] == "lean":
        parts = rec["id"].split("/", 1)[1].split("__")
        if len(parts) > 2:
            subdir = "/".join(parts[2:])
        elif sm := C.GH_SUBPATH_RE.search(rec.get("url") or ""):
            subdir = sm[3]

    info = C.cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta")
    branch = (info or {}).get("default_branch") or "main"
    repo_eligible = SW.is_diverged_fork(info) if isinstance(info, dict) else True

    # Shallow directory listings avoid 15-20MB full-repo ?recursive=1 payloads on giant Lean repos,
    # while subtree-scoped recursive fetches capture nested benchmark/reproduction READMEs in 1 request.
    def list_dir(rel: str) -> tuple[list[str], list[tuple[str, str]]]:
        suffix = f"/{urllib.parse.quote(rel)}" if rel else ""
        items = C.cached_json(f"https://api.github.com/repos/{owner_repo}/contents{suffix}", "github-dir", timeout=15)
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
    for interesting in ("blueprint", "paper", "papers", "docs", "tex"):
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
            sub_files: list[str] = []
            if sha:
                sub_tree = C.cached_json(f"https://api.github.com/repos/{owner_repo}/git/trees/{sha}?recursive=1", "github-subtree", timeout=15)
                sub_files = [f"{dpath}/{x['path']}" for x in (sub_tree or {}).get("tree") or [] if x.get("type") == "blob" and x.get("path")]
            if not sub_files:
                direct_files, sub_dirs = list_dir(dpath)
                sub_files.extend(direct_files)
                for sd, _ in sub_dirs[:25]:
                    more_files, _ = list_dir(sd)
                    sub_files.extend(more_files)
            bench_blobs.extend(sub_files)
            blobs.extend(sub_files)

    def blob_url(path: str) -> str:
        return f"https://github.com/{owner_repo}/blob/{branch}/{path}"

    def fetch_blob(path: str) -> str:
        return C.cached_text(f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""

    collected: list[dict[str, Any]] = []

    # 0. GitHub fork / template lineage (unmodified mirror forks propagate eligible=False)
    collected.extend(_extract_fork_ref(rec["id"], owner_repo, info))

    def _sub_prio(path: str) -> tuple[int, int]:
        return (0 if subdir and path.startswith(f"{subdir}/") else 1, path.count("/"))

    # 1. Direct Lakefiles (subproject first, then repo-root fallback)
    lakefiles = sorted((p for p in blobs if p.rsplit("/", 1)[-1] in ("lakefile.toml", "lakefile.lean")), key=_sub_prio)
    for lf in lakefiles[:3]:
        collected.extend(_attach_evidence(parse_lakefile(fetch_blob(lf), self_repo=owner_repo), blob_url(lf)))

    # 2. Pinned Lake manifests (direct + transitive research Lean deps)
    manifests = sorted((p for p in blobs if p.rsplit("/", 1)[-1] == "lake-manifest.json"), key=_sub_prio)
    for mf in manifests[:3]:
        collected.extend(_attach_evidence(parse_lake_manifest(fetch_blob(mf), self_repo=owner_repo), blob_url(mf)))

    # 3. formalization.yaml
    fyamls = sorted((p for p in blobs if p.rsplit("/", 1)[-1] == "formalization.yaml"), key=_sub_prio)
    for fy in fyamls[:2]:
        collected.extend(_attach_evidence(parse_formalization_yaml_refs(fetch_blob(fy)), blob_url(fy)))

    # 4. NOTICE / THIRD_PARTY*.md license attributions
    notices = sorted(
        (p for p in blobs if p.rsplit("/", 1)[-1].upper() in ("NOTICE", "NOTICE.MD", "NOTICE.TXT", "THIRD_PARTY.MD", "THIRD_PARTY_NOTICE.MD", "ATTRIBUTION.MD")),
        key=_sub_prio,
    )
    for nf in notices[:3]:
        collected.extend(_attach_evidence(parse_notice_attributions(fetch_blob(nf), nf, self_repo=owner_repo), blob_url(nf)))

    # 5. CITATION.cff
    cffs = sorted((p for p in blobs if p.rsplit("/", 1)[-1] == "CITATION.cff"), key=_sub_prio)
    for cf in cffs[:1]:
        _, cff_refs = parse_citation_cff_refs(fetch_blob(cf), self_repo=owner_repo, evidence_url=blob_url(cf))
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

    # 8. BibTeX & TeX bibliographies (skip huge Zotero library dumps > MAX_BIB_ENTRIES)
    bibs = sorted(
        dict.fromkeys(p for p in blobs if p.endswith(".bib")),
        key=lambda x: (0 if any(k in x.lower() for k in ("blueprint", "paper", "benchmark", "reproduc")) else 1, x.count("/"), len(x)),
    )
    bib_dirs: set[str] = set()
    for bp in bibs[:25]:
        text = fetch_blob(bp)
        if not text:
            continue
        entries = C.parse_bibtex(text)
        if len(entries) > SW.MAX_BIB_ENTRIES:
            continue
        bib_dirs.add(bp.rsplit("/", 1)[0] if "/" in bp else "")
        ev = blob_url(bp)
        rel = "reproduces" if any(k in bp.lower() for k in ("benchmark", "reproduc")) else "cites"
        for item in entries:
            pf = dict(item["parsed"])
            ep = pf.get("eprint", "")
            is_arxiv = "arxiv" in (pf.get("archiveprefix", "") + ep + pf.get("note", "")).lower() or bool(re.match(r"^\d{4}\.\d{4,5}", ep))
            tid, turl, doi = C.canonical_target(
                arxiv_id=ep if is_arxiv and ep else None,
                doi=pf.get("doi"),
                url=pf.get("url"),
                raw_text=item["raw_text"],
            )
            if doi and "doi" not in pf:
                pf["doi"] = doi
            pf["evidence_url"] = ev
            collected.append({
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
        found = C.parse_tex_bibitems(fetch_blob(tp))
        if not found:
            continue
        ev = blob_url(tp)
        for item in found:
            tid, turl, doi = C.canonical_target(raw_text=item["raw_text"])
            pf = {**item["parsed"], "evidence_url": ev, **({"doi": doi} if doi else {})}
            collected.append({
                "raw_text": item["raw_text"],
                "parsed": pf,
                "target_id": tid,
                "target_url": turl,
                "relation": "cites",
                "extractor": "tex_bibitem",
                "evidence_url": ev,
            })

    # 9. Root README + benchmark/reproduction READMEs (capped at MAX_BENCH_READMES)
    bench_set = set(bench_blobs)
    root_readmes = sorted(
        dict.fromkeys(p for p in blobs if p not in bench_set and p.rsplit("/", 1)[-1].lower() == "readme.md"),
        key=lambda x: x.count("/"),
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
        urls = [C.clean_url(u) for u in C.URL_RE.findall(text)]
        inline_arxiv = [f"https://arxiv.org/abs/{C.strip_ver(am[1])}" for am in C.ARXIV_RE.finditer(text)] if is_bench else []
        for u in dict.fromkeys(u for u in (*urls, *inline_arxiv) if u):
            if any(h in u.lower() for h in SKIP_README_HOSTS):
                continue
            gh = norm_gh_repo(u)
            if gh and (gh.lower() == owner_repo.lower() or is_non_research_infra(gh)):
                continue
            tid, turl, doi = C.canonical_target(url=u, raw_text=u)
            if tid and tid != rec["id"]:
                collected.append({
                    "raw_text": u,
                    "parsed": {"url": u, "evidence_url": ev, **({"doi": doi} if doi else {})},
                    "target_id": tid,
                    "target_url": turl,
                    "relation": "reproduces" if is_bench and tid.startswith(("arxiv/", "doi/", "app/", "hexagon/")) else "cites",
                    "extractor": "benchmark_readme" if is_bench else "readme_url",
                    "evidence_url": ev,
                })

    # Deduplicate by (target_id or target_url or package_name or raw_text, relation), keeping highest-priority extractor first.
    out: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in collected:
        tid = item.get("target_id")
        if tid == rec["id"]:
            continue
        if tid and tid.startswith("github/"):
            gh = tid[7:].replace("__", "/", 1)
            if gh.lower() == owner_repo.lower() or is_non_research_infra(gh):
                continue
        pkg_name = (item.get("parsed") or {}).get("package_name") or ""
        dk_target = tid or item.get("target_url") or (f"pkg:{pkg_name}" if pkg_name else "") or item["raw_text"][:160]
        dk = (dk_target.lower(), item["relation"])
        if not dk_target or dk in seen_keys:
            continue
        seen_keys.add(dk)
        row = {
            **item,
            "citing_id": rec["id"],
            "ref_index": len(out),
        }
        if not repo_eligible:
            row["eligible"] = False
        out.append(row)
    return out


# ---- Reverse dependent & citation discovery (GitHub Code Search, OpenAlex, Zenodo) ----


_GH_SEARCH_LAST = 0.0


def gh_code_search(query: str, *, per_page: int = 30, refresh: bool = False) -> list[dict[str, Any]]:
    """Cached, rate-limited GitHub Code Search API query (requires GITHUB_TOKEN / GH_TOKEN / gh auth)."""
    global _GH_SEARCH_LAST
    key = hashlib.sha256(f"{query}|{per_page}".encode()).hexdigest()[:24]
    path = C.CACHE / "gh-code-search" / f"{key}.json"
    if not refresh and path.exists() and (time.time() - path.stat().st_mtime < 86400):
        try:
            return json.loads(path.read_text()).get("items") or []
        except json.JSONDecodeError:
            pass
    if not C.GH_TOKEN:
        return []
    # GitHub Code Search allows ~10 requests/minute for authenticated users: pace safely at 6.5s.
    wait = 6.5 - (time.time() - _GH_SEARCH_LAST)
    if wait > 0:
        time.sleep(wait)
    url = "https://api.github.com/search/code?" + urllib.parse.urlencode({"q": query, "per_page": per_page})
    headers = {
        "User-Agent": "delphi-citations/1.0",
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {C.GH_TOKEN}",
    }
    for attempt in range(3):
        _GH_SEARCH_LAST = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
            return data.get("items") or []
        except urllib.error.HTTPError as err:
            if err.code in (403, 429) and attempt < 2:
                retry = err.headers.get("Retry-After") if err.headers else None
                delay = float(retry) if retry and retry.isdigit() else 25.0 * (attempt + 1)
                print(f"  [rate-limit] GitHub code search sleeping {delay:.0f}s...", file=sys.stderr, flush=True)
                time.sleep(delay)
                continue
            return []
        except (OSError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return []
    return []


def _repo_metadata(owner_repo: str) -> dict[str, Any]:
    return C.cached_json(f"https://api.github.com/repos/{owner_repo}", "github-meta") or {}


def _owner_display(login: str) -> str:
    if not login:
        return ""
    u = C.cached_json(f"https://api.github.com/users/{login}", "github-users") or {}
    return S.clean(str(u.get("name") or login))


def _resolve_citing_repo(
    citing_repo: str,
    resolver: C.Resolver,
    repo_to_record: dict[str, str],
) -> tuple[str, str | None, str, str, str, str | None]:
    """Maps a citing GitHub owner/repo to (citing_key, citing_id, citing_source, citing_title, citing_authors, cited_at)."""
    low = citing_repo.lower()
    if rid := repo_to_record.get(low):
        info = resolver.by_id[rid]
        pub = info.get("published")
        return (
            rid,
            rid,
            info["source"],
            info["title"],
            info["authors"],
            pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else None),
        )
    meta = _repo_metadata(citing_repo)
    desc = S.trim(meta.get("description"), 120) if meta.get("description") else ""
    title = f"{citing_repo} — {desc}" if desc else citing_repo
    owner = citing_repo.split("/", 1)[0]
    authors = _owner_display(owner)
    cited_at = S.iso_date(meta.get("pushed_at")) or S.iso_date(meta.get("created_at")) or None
    return (
        f"github/{citing_repo.replace('/', '__')}",
        None,
        "github",
        title,
        authors,
        cited_at,
    )


def _is_same_group_repo(
    citing_repo: str,
    target_repo: str,
    citing_authors: str,
    target_surnames: set[str],
    target_full_names: set[str],
) -> bool:
    c_owner = citing_repo.split("/", 1)[0].lower()
    t_owner = target_repo.split("/", 1)[0].lower()
    if c_owner == t_owner and c_owner not in CC.COMMUNITY_GH_ORGS:
        return True
    return CC.authors_overlap(citing_authors, b_surnames=target_surnames, b_full=target_full_names)


def discover_github_dependents(
    target_id: str,
    target_repo: str,
    resolver: C.Resolver,
    repo_to_record: dict[str, str],
    *,
    include_code_refs: bool = True,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Discovers verified downstream GitHub repositories depending on, attributing, or citing `target_repo`."""
    target_low = target_repo.lower()
    target_info = resolver.by_id.get(target_id) or {}
    target_surnames = target_info.get("surnames") or set()
    target_full_names = target_info.get("full_names") or set()

    # Track best verified hit per (citing_repo_low, relation)
    edges: dict[tuple[str, str], dict[str, Any]] = {}

    def _record_edge(
        citing_repo: str,
        relation: str,
        extractor: str,
        context: str,
        blob_path: str,
        default_branch: str,
        confidence: float = 1.0,
    ) -> None:
        key = (citing_repo.lower(), relation)
        if key in edges:
            return
        ckey, cid, csrc, ctitle, cauthors, cdate = _resolve_citing_repo(citing_repo, resolver, repo_to_record)
        if ckey == target_id:
            return
        same = _is_same_group_repo(citing_repo, target_repo, cauthors, target_surnames, target_full_names)
        if cid and resolver.same_group(cid, target_id):
            same = True
        subdir = blob_path.rsplit("/", 1)[0] if "/" in blob_path else ""
        if blob_path.rsplit("/", 1)[-1].upper().startswith(("NOTICE", "THIRD_PARTY")):
            curl = f"https://github.com/{citing_repo}/blob/{default_branch}/{blob_path}"
        elif subdir:
            curl = f"https://github.com/{citing_repo}/tree/{default_branch}/{subdir}"
        else:
            curl = f"https://github.com/{citing_repo}"
        edges[key] = {
            "citing_key": ckey,
            "citing_id": cid,
            "citing_source": csrc,
            "cited_id": target_id,
            "relation": relation,
            "same_group": same,
            "extractor": extractor,
            "confidence": confidence,
            "context": context[:280],
            "citing_title": ctitle[:240],
            "citing_authors": cauthors[:240],
            "citing_url": curl,
            "cited_at": cdate,
        }

    # Tier 1: Lake dependencies (lake-manifest.json covers both direct & transitive pins; lakefile.toml catches un-locked repos)
    tier1_specs = [
        ("filename:lake-manifest.json", "gh_lake_manifest", "Lake dependency"),
        ("filename:lakefile.toml", "gh_lakefile", "Direct Lake dependency"),
        ("filename:lakefile.lean", "gh_lakefile", "Direct Lake dependency"),
    ]
    for qualifier, extractor, label in tier1_specs:
        items = gh_code_search(f'"{target_repo}" {qualifier}', refresh=refresh)
        for it in items:
            repo_obj = it.get("repository") or {}
            crepo = repo_obj.get("full_name") or ""
            path = it.get("path") or ""
            if not crepo or crepo.lower() == target_low or repo_obj.get("fork") or is_catalog_repo(crepo, path):
                continue
            meta = _repo_metadata(crepo)
            if meta.get("fork"):
                continue
            branch = meta.get("default_branch") or "main"
            content = C.cached_text(f"https://raw.githubusercontent.com/{crepo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""
            if not content:
                continue
            if path.endswith("lake-manifest.json"):
                parsed = parse_lake_manifest(content, self_repo=crepo)
                matched = [p for p in parsed if (p["parsed"].get("repo") or "").lower() == target_low]
                if not matched:
                    continue
                is_trans = bool(matched[0]["parsed"].get("inherited"))
                ctx = f"{'Transitive' if is_trans else 'Pinned'} Lake dependency in {path}"
                _record_edge(crepo, "uses", "gh_lake_manifest", ctx, path, branch, 1.0)
            else:
                parsed = parse_lakefile(content, self_repo=crepo)
                if not any((p["parsed"].get("repo") or "").lower() == target_low for p in parsed):
                    continue
                _record_edge(crepo, "uses", extractor, f"{label} in {path}", path, branch, 1.0)

    # Tier 2: License attribution & vendoring (filename:NOTICE matches NOTICE/NOTICE.md/THIRD_PARTY_NOTICE.md; filename:THIRD_PARTY matches THIRD_PARTY.md)
    tier2_specs = [
        ("filename:NOTICE", "adapts", "gh_notice", "Attributed in"),
        ("filename:THIRD_PARTY", "adapts", "gh_notice", "Attributed in"),
        ("filename:formalization.yaml", "uses", "gh_formalization_yaml", "Referenced in"),
    ]
    for qualifier, rel, extractor, verb in tier2_specs:
        items = gh_code_search(f'"{target_repo}" {qualifier}', refresh=refresh)
        for it in items:
            repo_obj = it.get("repository") or {}
            crepo = repo_obj.get("full_name") or ""
            path = it.get("path") or ""
            if not crepo or crepo.lower() == target_low or repo_obj.get("fork") or is_catalog_repo(crepo, path):
                continue
            if extractor == "gh_notice" and not is_notice_path(path):
                continue
            meta = _repo_metadata(crepo)
            if meta.get("fork"):
                continue
            branch = meta.get("default_branch") or "main"
            content = C.cached_text(f"https://raw.githubusercontent.com/{crepo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""
            if target_low not in content.lower():
                continue
            _record_edge(crepo, rel, extractor, f"{verb} {path}", path, branch, 0.98)

    # Tier 3: Direct Lean source or LaTeX paper references on GitHub (strictly filtered against catalogs/forks)
    if include_code_refs:
        tier3_specs = [
            ("extension:lean", "uses", "gh_lean_ref", "Referenced in Lean module"),
            ("extension:tex", "cites", "gh_tex_ref", "Cited in TeX manuscript"),
        ]
        for qualifier, rel, extractor, verb in tier3_specs:
            items = gh_code_search(f'"{target_repo}" {qualifier}', refresh=refresh)
            seen_in_tier: set[str] = set()
            for it in items:
                repo_obj = it.get("repository") or {}
                crepo = repo_obj.get("full_name") or ""
                path = it.get("path") or ""
                if (not crepo or crepo.lower() == target_low or crepo.lower() in seen_in_tier
                        or repo_obj.get("fork") or is_catalog_repo(crepo, path)):
                    continue
                # Skip if already captured with stronger Tier 1/2 evidence for this repo.
                if any(r == crepo.lower() for r, _ in edges):
                    continue
                meta = _repo_metadata(crepo)
                if meta.get("fork"):
                    continue
                branch = meta.get("default_branch") or "main"
                content = C.cached_text(f"https://raw.githubusercontent.com/{crepo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""
                if f"github.com/{target_low}" not in content.lower() and target_low not in content.lower():
                    continue
                seen_in_tier.add(crepo.lower())
                _record_edge(crepo, rel, extractor, f"{verb} {path}", path, branch, 0.92)

    return list(edges.values())


# ---- Tier 4: OpenAlex & Zenodo reverse citations ----

_openalex_citing_key = CC.openalex_citing_key
_openalex_authors = CC.openalex_authors
_openalex_abstract = CC.openalex_abstract


def _date_before_repo(pub_date: str | None, repo_created: str | None) -> bool:
    """True if a citing work's publication date precedes repo creation by > 30 days (impossible citation)."""
    p = S.iso_date(pub_date)
    r = S.iso_date(repo_created)
    if not p or not r:
        return False
    import datetime as dt
    try:
        return dt.date.fromisoformat(p) < dt.date.fromisoformat(r) - dt.timedelta(days=30)
    except ValueError:
        return False


def discover_openalex_and_zenodo(
    target_id: str,
    target_repo: str,
    resolver: C.Resolver,
    *,
    companion: dict[str, Any] | None = None,
    repo_created: str | None = None,
    use_openalex: bool = True,
    use_zenodo: bool = True,
) -> list[dict[str, Any]]:
    """Discovers citing arXiv, journal, and Zenodo preprints via OpenAlex (structured cites: + verified search) and Zenodo APIs."""
    repo_name = target_repo.split("/", 1)[1]
    target_info = resolver.by_id.get(target_id) or {}
    target_surnames = target_info.get("surnames") or set()
    target_full_names = target_info.get("full_names") or set()
    if not repo_created and target_info.get("published"):
        pub = target_info["published"]
        repo_created = pub.isoformat() if hasattr(pub, "isoformat") else str(pub)
    comp = companion or {}
    edges: dict[tuple[str, str], dict[str, Any]] = {}
    seen_norm_titles: set[tuple[str, str]] = set()

    def _is_self_archive(title: str, authors: str, ckey: str, dest_id: str) -> bool:
        if ckey == target_id or ckey == dest_id:
            return True
        tl = title.lower().strip()
        rl = repo_name.lower()
        if dest_id == target_id and (tl.startswith(f"{rl}:") or tl.startswith(f"{rl} —") or tl == rl):
            return True
        if dest_id == target_id and comp.get("paper_arxiv") and ckey == f"arxiv/{comp['paper_arxiv']}":
            return True
        if comp.get("doi") and ckey == f"doi/{comp['doi'].replace('/', '__')}":
            return True
        if comp.get("doi") and comp["doi"].lower().startswith("10.5281/zenodo."):
            zid = comp["doi"].split("zenodo.", 1)[1]
            if ckey == f"zenodo/{zid}":
                return True
        return False

    def _add_work(
        ckey: str,
        csrc: str,
        curl: str,
        title: str,
        authors: str,
        pub_date: str | None,
        extractor: str,
        context: str,
        confidence: float = 0.92,
        check_date: bool = True,
        cited_id: str | None = None,
    ) -> None:
        dest_id = cited_id or target_id
        if not ckey or _is_self_archive(title, authors, ckey, dest_id) or SPAM_TITLE_RE.search(title):
            return
        if check_date and _date_before_repo(pub_date, repo_created):
            return
        if (dest_id, ckey) in edges:
            return
        nt = C.norm_title(title)
        if len(nt) >= 18 and (dest_id, nt) in seen_norm_titles:
            return
        if len(nt) >= 18:
            seen_norm_titles.add((dest_id, nt))
        in_index = ckey in resolver.by_id
        cid = ckey if in_index else None
        if in_index:
            info = resolver.by_id[ckey]
            csrc = info["source"]
            title = info["title"]
            authors = info["authors"]
            pub = info.get("published")
            pub_date = pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else pub_date)
        dest_info = resolver.by_id.get(dest_id) or target_info
        dest_surnames = dest_info.get("surnames") or target_surnames
        dest_full_names = dest_info.get("full_names") or target_full_names
        same = CC.authors_overlap(authors, b_surnames=dest_surnames, b_full=dest_full_names)
        if cid and resolver.same_group(cid, dest_id):
            same = True
        edges[(dest_id, ckey)] = {
            "citing_key": ckey,
            "citing_id": cid,
            "citing_source": csrc,
            "cited_id": dest_id,
            "relation": "cites",
            "same_group": same,
            "extractor": extractor,
            "confidence": confidence,
            "context": context[:280],
            "citing_title": S.clean(title)[:240],
            "citing_authors": S.clean(authors)[:240],
            "citing_url": curl,
            "cited_at": S.iso_date(pub_date) or None,
        }

    # 1a. OpenAlex structured citation graph (`filter=cites:<openalex_id>`) via companion paper/DOI from CITATION.cff.
    # When the companion arXiv paper is already indexed as its own separate record, route its OpenAlex citations
    # directly onto that paper record so multiple repos sharing one CITATION.cff never duplicate paper citations.
    if use_openalex:
        comp_dois: list[tuple[str, str, str]] = []
        if comp.get("paper_arxiv"):
            raw_pid = f"arxiv/{comp['paper_arxiv']}"
            canon_pid = resolver.canonical_id(raw_pid)
            dest_id = canon_pid if (canon_pid and canon_pid in resolver.by_id) else target_id
            comp_dois.append((f"10.48550/arxiv.{comp['paper_arxiv']}", f"arXiv:{comp['paper_arxiv']}", dest_id))
        if comp.get("paper_doi"):
            comp_dois.append((comp["paper_doi"], f"DOI {comp['paper_doi']}", target_id))
        if comp.get("doi"):
            comp_dois.append((comp["doi"], f"DOI {comp['doi']}", target_id))
        for doi, label, dest_id in comp_dois:
            meta = C.cached_json(CC.openalex_work_url(doi), "openalex-work", timeout=12)
            if not isinstance(meta, dict) or not meta.get("id"):
                continue
            wid = str(meta["id"]).rsplit("/", 1)[-1]
            if not meta.get("cited_by_count"):
                continue
            cdata = C.cached_json(CC.openalex_works_url({"filter": f"cites:{wid}", "per-page": 50}), "openalex-cites", timeout=15) or {}
            ctx_label = f"Cites {label} (OpenAlex)" if dest_id != target_id else f"Cites companion paper {label} (OpenAlex)"
            for w in cdata.get("results") or []:
                ckey, csrc, curl = _openalex_citing_key(w)
                title = str(w.get("title") or "")
                authors = _openalex_authors(w)
                if not ckey or not title:
                    continue
                _add_work(
                    ckey, csrc, curl, title, authors, w.get("publication_date"),
                    "openalex_cites", ctx_label,
                    confidence=0.98, check_date=False, cited_id=dest_id,
                )

        # 1b. OpenAlex search by GitHub repo slug or distinctive library name (strict title/abstract token verification)
        distinctive = is_distinctive_repo_name(repo_name)
        name_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(repo_name)}(?![A-Za-z0-9_-])") if distinctive else None
        oa_queries: list[tuple[str, str, bool]] = [(f'"{target_repo}"', f"Mentions {target_repo} (OpenAlex)", True)]
        if distinctive:
            oa_queries.append((f'"{repo_name}"', f"Cites {repo_name} (OpenAlex)", False))
        for q, ctx, require_slug in oa_queries:
            data = C.cached_json(CC.openalex_works_url({"search": q, "per-page": 15}), "openalex", timeout=15) or {}
            for w in data.get("results") or []:
                ckey, csrc, curl = _openalex_citing_key(w)
                title = str(w.get("title") or "")
                abstract = _openalex_abstract(w)
                haystack = f"{title} {abstract}"
                slug_hit = target_repo.lower() in haystack.lower()
                name_hit = bool(name_re and name_re.search(haystack))
                if not slug_hit and (require_slug or not name_hit):
                    continue
                authors = _openalex_authors(w)
                if not ckey or not title:
                    continue
                _add_work(ckey, csrc, curl, title, authors, w.get("publication_date"), "openalex", ctx)

    # 2. Zenodo API search by repo slug or distinctive library name
    if use_zenodo:
        distinctive = is_distinctive_repo_name(repo_name)
        name_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(repo_name)}(?![A-Za-z0-9_-])") if distinctive else None
        z_queries: list[tuple[str, str, bool]] = [(f'"{target_repo}"', f"References {target_repo} (Zenodo)", True)]
        if distinctive:
            z_queries.append((f'"{repo_name}"', f"Cites {repo_name} (Zenodo)", False))
        for q, ctx, require_slug in z_queries:
            url = "https://zenodo.org/api/records?" + urllib.parse.urlencode({"q": q, "size": 15, "sort": "mostrecent"})
            raw = C.cached_bytes(url, "zenodo-search", timeout=10, retries=1)
            try:
                data = json.loads(raw.decode("utf-8", "replace")) if raw else {}
            except json.JSONDecodeError:
                data = {}
            for hit in (data.get("hits") or {}).get("hits") or []:
                zid = str(hit.get("id") or "")
                meta = hit.get("metadata") or {}
                title = S.clean(str(meta.get("title") or ""))
                desc = S.clean(str(meta.get("description") or ""))
                rel_ids = " ".join(str(r.get("identifier") or "") for r in (meta.get("related_identifiers") or []) if isinstance(r, dict))
                haystack = f"{title} {desc} {rel_ids}"
                slug_hit = target_repo.lower() in haystack.lower()
                name_hit = bool(name_re and name_re.search(haystack))
                if not slug_hit and (require_slug or not name_hit):
                    continue
                authors = "; ".join(S.clean(str(c.get("name") or "")) for c in (meta.get("creators") or [])[:10] if c.get("name"))
                if CC.is_suspicious_zenodo_record(
                    title,
                    authors=authors,
                    summary=desc,
                    language=str(meta.get("language") or ""),
                    published=S.iso_date(meta.get("publication_date")),
                ):
                    continue
                ckey = f"zenodo/{zid}"
                curl = (hit.get("links") or {}).get("self_html") or f"https://zenodo.org/records/{zid}"
                _add_work(ckey, "zenodo", curl, title, authors, meta.get("publication_date"), "zenodo_search", ctx)

    return list(edges.values())


# ---- Database persistence & CLI ----


def upsert_external_citations(rows: list[dict[str, Any]], dry_run: bool) -> int:
    """Upserts discovered citation edges (including external citing metadata) into open_index.citations."""
    return CC.upsert_citations(rows, mode="external", dry_run=dry_run)


# ---- Zenodo works that cite indexed arXiv papers in the formalization / gap class ----

# OpenAlex source for Zenodo deposits. Filter on the primary location, which is how the
# 2026-12-20 backfill was collected (https://openalex.org/S4306400562).
OPENALEX_ZENODO_SOURCE = "s4306400562"
OPENALEX_WORKS = CC.OPENALEX_WORKS
ZENODO_CITER_SINCE = "2026-01-01"
ZENODO_CITER_DOMAINS = frozenset({"quant-ph", "hep-th", "hep-lat", "math-ph"})
# Bare "formal" and "formalism" are not this class. British spelling, a double hyphen
# in Yang--Mills, a hyphen in spectral-gap, and "formally verified" / "formal verification" are.
ZENODO_CITER_TITLE = re.compile(
    r"haldane|yang\W{1,3}mills|mass[-\s]?gap|auto-?formal|formaliz|formalis(?!m)|formal proof|"
    r"(?<![A-Za-z])formal(?:ly)?[-\s]verif|\bLean\b|proof assistant|"
    r"spectral[-\s]?gap|transfer[-\s]?gap|\bAKLT\b",
    re.I,
)
ZENODO_CITER_JOB = "harvest:zenodo-citers"
_OPENALEX_SELECT = "id,doi,title,publication_date,authorships,ids,referenced_works"

oa_short = CC.oa_short
_openalex_works_url = CC.openalex_works_url
_arxiv_id_from_work = CC.openalex_arxiv_id


def in_zenodo_citer_class(paper: dict[str, Any], *, since: str = ZENODO_CITER_SINCE) -> bool:
    """2026 arXiv in the harvest subjects whose title names a formalization or a gap result."""
    domain = str(paper.get("domain") or "")
    published = str(paper.get("published") or "")
    if published < since:
        return False
    if domain not in ZENODO_CITER_DOMAINS and not domain.startswith("math."):
        return False
    return bool(ZENODO_CITER_TITLE.search(str(paper.get("title") or "")))


def paper_from_entry(rid: str, entry: dict[str, Any]) -> dict[str, Any]:
    authors = entry.get("authors") or []
    if isinstance(authors, list):
        text = "; ".join(str(a) for a in authors if a)
    else:
        text = str(authors)
    return {
        "id": rid,
        "title": entry.get("title") or "",
        "domain": entry.get("domain") or "",
        "published": entry.get("published") or "",
        "authors": text,
    }


def openalex_ids_for_arxiv(aids: list[str], get_json: Callable[[str], Any], *, batch_size: int = 40) -> dict[str, str]:
    """Maps an arXiv id to its OpenAlex work id when that work has been cited."""
    best: dict[str, tuple[str, int]] = {}
    for start in range(0, len(aids), batch_size):
        chunk = [a for a in aids[start:start + batch_size] if a]
        if not chunk:
            continue
        params = {
            "filter": "doi:" + "|".join(f"10.48550/arxiv.{a}" for a in chunk),
            "per-page": min(200, max(len(chunk), 25)),
            "select": "id,doi,cited_by_count",
        }
        data = get_json(_openalex_works_url(params)) or {}
        for w in data.get("results") or []:
            if not isinstance(w, dict):
                continue
            aid = _arxiv_id_from_work(w)
            count = int(w.get("cited_by_count") or 0)
            oid = oa_short(w.get("id"))
            if not aid or not oid or count <= 0:
                continue
            prev = best.get(aid)
            if prev and prev[1] >= count:
                continue
            best[aid] = (oid, count)
    return {aid: oid for aid, (oid, _) in best.items()}


def collect_zenodo_citing_works(
    oa_ids: list[str],
    get_json: Callable[[str], Any],
    *,
    batch_size: int = 10,
    page_size: int = 100,
    max_pages: int = 20,
) -> list[dict[str, Any]]:
    """Zenodo-hosted works citing these OpenAlex ids.

    Pages with `cursor`. A page that is shorter than `page_size` but short of `meta.count`
    is followed when OpenAlex sends `next_cursor` (a 50-result page once hid five works).
    """
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for start in range(0, len(oa_ids), batch_size):
        batch = [i for i in oa_ids[start:start + batch_size] if i]
        if not batch:
            continue
        cursor = "*"
        collected = 0
        for _ in range(max_pages):
            params = {
                "filter": f"cites:{'|'.join(batch)},primary_location.source.id:{OPENALEX_ZENODO_SOURCE}",
                "per-page": page_size,
                "cursor": cursor,
                "select": _OPENALEX_SELECT,
            }
            data = get_json(_openalex_works_url(params)) or {}
            results = [w for w in (data.get("results") or []) if isinstance(w, dict)]
            for w in results:
                wid = oa_short(w.get("id"))
                if not wid or wid in seen:
                    continue
                seen.add(wid)
                found.append(w)
            collected += len(results)
            meta = data.get("meta") or {}
            nxt = str(meta.get("next_cursor") or "")
            count = int(meta.get("count") or 0)
            if not results or not nxt or nxt == cursor:
                break
            if len(results) < page_size and collected >= count:
                break
            cursor = nxt
    return found


def zenodo_citer_rows(
    works: list[dict[str, Any]],
    targets_by_oa: dict[str, dict[str, Any]],
    *,
    indexed: set[str],
) -> list[dict[str, Any]]:
    """Citation edges from Zenodo works to the indexed papers their OpenAlex references name.

    arXiv citers are dropped. `citing_id` is set only when that Zenodo id is already a record.
    """
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for w in works:
        ckey, csrc, curl = _openalex_citing_key(w)
        title = S.clean(str(w.get("title") or ""))
        authors = _openalex_authors(w)
        if csrc != "zenodo" or not ckey or not title or CC.is_suspicious_zenodo_record(
            title,
            authors=authors,
            language=str(w.get("language") or ""),
            published=S.iso_date(w.get("publication_date")),
        ):
            continue
        refs = {oa_short(r) for r in (w.get("referenced_works") or [])}
        for oa_id, target in targets_by_oa.items():
            cited_id = str(target.get("id") or "")
            if oa_id not in refs or not cited_id.startswith("arxiv/"):
                continue
            target_authors = str(target.get("authors") or "")
            same = CC.authors_overlap(authors, target_authors)
            key = (ckey, cited_id, "cites")
            if key in rows:
                continue
            aid = cited_id.split("/", 1)[1]
            rows[key] = {
                "citing_key": ckey,
                "citing_id": ckey if ckey in indexed else None,
                "citing_source": "zenodo",
                "cited_id": cited_id,
                "relation": "cites",
                "same_group": same,
                "extractor": "openalex_cites",
                "confidence": 0.98,
                "context": f"Cites arXiv:{aid} (OpenAlex)",
                "citing_title": title[:240],
                "citing_authors": S.clean(authors)[:240],
                "citing_url": curl,
                "cited_at": S.iso_date(w.get("publication_date")) or None,
            }
    return list(rows.values())


def fetch_zenodo_record(key: str, *, attempts: int = 4, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Fetches one Zenodo record. A missing deposit is not retried; HTTP 429 and transport errors are."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return S.BY_NAME["zenodo"].fetch(key)
        except S.NotFound:
            raise
        except S.SourceError as err:
            last = err
            if attempt + 1 == attempts:
                break
            sleep(min(30.0, 4.0 * (attempt + 1)))
    assert last is not None
    raise last


def collect_zenodo_entries(
    keys: list[str],
    *,
    known: set[str],
    fetch: Callable[[str], dict[str, Any]],
    today: str | None = None,
) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """Entries for Zenodo citing keys that are not indexed yet, pinned to the cited id.

    Returns `(new entries, citing keys Zenodo does not serve)`.
    """
    day = today or S.today()
    new: list[tuple[str, dict[str, Any]]] = []
    missing: list[str] = []
    for ckey in keys:
        if not ckey.startswith("zenodo/") or ckey in known:
            continue
        num = ckey.split("/", 1)[1]
        try:
            entry = fetch(num)
        except S.NotFound:
            missing.append(ckey)
            continue
        # The cited id wins even if a later change to fetch() follows Zenodo's version redirect.
        entry = {
            **entry,
            "key": num,
            "source": "zenodo",
            "url": f"https://zenodo.org/records/{num}",
            "doi": f"10.5281/zenodo.{num}",
        }
        entry = {k: v for k, v in entry.items() if v not in (None, "", [], {})}
        entry.update(added=day, added_by=ZENODO_CITER_JOB, refreshed=day)
        new.append((ckey, entry))
    return new, missing


def _openalex_json(url: str) -> dict[str, Any]:
    """OpenAlex JSON, cached for a day. HTTP 429 propagates; sources.get already waits out one Retry-After."""
    try:
        data = S.get_json(url, max_age=86400)
    except S.NotFound:
        return {}
    except S.SourceError as err:
        if "429" in str(err):
            raise
        print(f"OpenAlex failed ({err})", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def load_zenodo_citer_targets(since: str, only: list[str] | None, limit: int | None) -> list[dict[str, Any]]:
    """Indexed arXiv papers to scan. `--ids` names papers directly; otherwise the title class."""
    if only:
        rows = store.conn().execute(
            "SELECT id, entry FROM open_index.entries WHERE id = ANY(%s)",
            [only],
        ).fetchall()
        found = {i: e for i, e in rows}
        for i in only:
            if i not in found:
                print(f"no entry {i}", file=sys.stderr)
        papers = [paper_from_entry(i, found[i]) for i in only if i in found and i.startswith("arxiv/")]
        for i in only:
            if i in found and not i.startswith("arxiv/"):
                print(f"skipped {i}: Zenodo citer scan reads arXiv ids", file=sys.stderr)
    else:
        rows = store.conn().execute(
            """
            SELECT id, entry FROM open_index.entries
            WHERE source = 'arxiv'
              AND coalesce(entry->>'published', '') >= %s
              AND (entry->>'domain' = ANY(%s) OR entry->>'domain' LIKE 'math.%%')
            """,
            [since, list(ZENODO_CITER_DOMAINS)],
        ).fetchall()
        papers = []
        for i, e in rows:
            paper = paper_from_entry(i, e)
            if in_zenodo_citer_class(paper, since=since):
                papers.append(paper)
    papers.sort(key=lambda p: p["id"])
    return papers[:limit] if limit else papers


def cmd_zenodo_citers(args: argparse.Namespace) -> int:
    """Finds Zenodo citers of the class, stores the edges, and adds the deposits as records."""
    only = [p.strip() for p in args.ids.split(",") if p.strip()] if args.ids else None
    targets = load_zenodo_citer_targets(args.since, only, args.limit)
    print(f"{len(targets)} papers to scan", flush=True)
    if not targets:
        return 0
    try:
        oa = openalex_ids_for_arxiv([t["id"].split("/", 1)[1] for t in targets], _openalex_json)
        print(f"{len(oa)} have OpenAlex citations", flush=True)
        by_oa = {oa[t["id"].split("/", 1)[1]]: t for t in targets if t["id"].split("/", 1)[1] in oa}
        if by_oa:
            print(f"asking OpenAlex for Zenodo citers of {len(by_oa)} works", flush=True)
        works = collect_zenodo_citing_works(list(by_oa), _openalex_json) if by_oa else []
    except S.SourceError as err:
        print(f"OpenAlex stopped: {err}", file=sys.stderr)
        print("No citation edges were written.", file=sys.stderr)
        return 2
    known = store.ids()
    missing: list[str] = []
    added = 0
    preview = zenodo_citer_rows(works, by_oa, indexed=set()) if by_oa else []
    keys = sorted({r["citing_key"] for r in preview})
    if keys and not args.no_upstream and not args.dry_run:
        new, missing = collect_zenodo_entries(keys, known=known, fetch=fetch_zenodo_record)
        for rid, entry in new:
            try:
                added += store.add_all([(rid, entry)])
                known.add(rid)
            except Exception as err:  # one deposit must not drop the rest of the batch
                store.reset()
                print(f"  skip {rid}: {err}", file=sys.stderr)
    # citing_id references open_index.records. A deposit added above is linked once it is served.
    in_records: set[str] = set()
    if keys and not args.dry_run:
        in_records = {
            i for (i,) in store.conn().execute(
                "SELECT id FROM open_index.records WHERE id = ANY(%s)",
                [keys],
            ).fetchall()
        }
    rows = zenodo_citer_rows(works, by_oa, indexed=in_records) if by_oa else []
    upsert_external_citations(rows, dry_run=args.dry_run)
    same = sum(1 for r in rows if r["same_group"])
    mode = "[dry-run] " if args.dry_run else ""
    print(
        f"{mode}{len(rows)} Zenodo citation edges from {len({r['citing_key'] for r in rows})} works "
        f"onto {len({r['cited_id'] for r in rows})} papers ({same} same-group)",
        flush=True,
    )
    for rid, n in Counter(r["cited_id"] for r in rows).most_common(8):
        title = next((t["title"] for t in targets if t["id"] == rid), "")
        print(f"  {n:4d}  {rid}  {title[:70]}", flush=True)
    if args.dry_run:
        return 0
    if args.no_upstream:
        print("edges only; citing deposits were not fetched", flush=True)
        return 0
    print(f"upstream: {added} new records, {len(missing)} not on Zenodo", flush=True)
    for ckey in missing:
        print(f"  {ckey}", flush=True)
    return 0


def _build_repo_to_record(resolver: C.Resolver) -> dict[str, str]:
    """Maps lowercase GitHub 'owner/repo' -> unique indexed Delphi record ID (preferring github/ then palomar/ then app/)."""
    counts: dict[str, list[str]] = {}
    for rid, info in resolver.by_id.items():
        if rid.startswith("formal-conjectures/"):
            continue
        for u in (info.get("url"), (info.get("repo") if "repo" in info else None)):
            if g := norm_gh_repo(u):
                counts.setdefault(g.lower(), []).append(rid)
    # Also scan DB `record->>'repo'` directly via resolver.by_url
    for ident, rid in resolver.by_url.items():
        if ident.startswith("github/"):
            g = ident[7:].replace("__", "/", 1).lower()
            counts.setdefault(g, []).append(rid)
    priority = {"github": 0, "lean": 1, "app": 2, "palomar": 3}
    out: dict[str, str] = {}
    for g, rids in counts.items():
        uniq = sorted(set(rids), key=lambda r: (priority.get(r.split("/", 1)[0], 9), r))
        if g not in DEDICATED_MONOREPOS and len(uniq) == 1:
            out[g] = uniq[0]
        elif g not in DEDICATED_MONOREPOS and uniq and uniq[0].startswith("github/"):
            out[g] = uniq[0]
    return out


def _enrich_indexed_citing_ids(rows: list[dict[str, Any]], resolver: C.Resolver) -> None:
    """Links discovered citing_keys (e.g. arxiv/* not preloaded in lightweight resolver) to indexed open_index.records."""
    missing = sorted({
        r["citing_key"]
        for r in rows
        if not r.get("citing_id") and (r.get("citing_key") or "").startswith(("arxiv/", "doi/", "zenodo/"))
    })
    if not missing:
        return
    try:
        found = store.conn().execute(
            "SELECT id, authors, published FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
            [missing],
        ).fetchall()
    except Exception:
        return
    by_id = {rid: (authors or "", pub) for rid, authors, pub in found}
    if not by_id:
        return
    for r in rows:
        ckey = r.get("citing_key") or ""
        if ckey not in by_id:
            continue
        authors, pub = by_id[ckey]
        r["citing_id"] = ckey
        if not r.get("cited_at") and pub:
            r["cited_at"] = pub.isoformat() if hasattr(pub, "isoformat") else str(pub)
        tinfo = resolver.by_id.get(r.get("cited_id") or "")
        if tinfo and not r.get("same_group"):
            if CC.authors_overlap(authors, b_surnames=tinfo["surnames"], b_full=tinfo["full_names"]):
                r["same_group"] = True


def cmd_discover(args: argparse.Namespace) -> int:
    C.GH_TOKEN = C.github_token()
    if not args.skip_github and not C.GH_TOKEN:
        print("Warning: no GITHUB_TOKEN/gh auth token; skipping GitHub Code Search.", file=sys.stderr)
        args.skip_github = True

    resolver = C.load_resolver(sources=(
        "github", "lean", "app", "palomar", "zenodo", "doi",
        "openai-math", "hexagon", "aixiv-online", "cogentic", "yang-mills-group", "anthropic-science", "web",
    ))
    repo_to_record = _build_repo_to_record(resolver)

    c = store.conn()
    if args.ids:
        want_ids = [x.strip() for x in args.ids.split(",") if x.strip()]
        rows = c.execute(
            "SELECT id, source, url, record FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
            [want_ids],
        ).fetchall()
    else:
        sources = [s.strip() for s in args.sources.split(",") if s.strip()]
        rows = c.execute(
            """
            SELECT id, source, url, record
            FROM open_index.records
            WHERE source = ANY(%s) AND NOT gone
            ORDER BY published DESC NULLS LAST, id
            """,
            [sources],
        ).fetchall()

    targets: list[tuple[str, str, dict[str, Any]]] = []
    for rid, src, url, rec_json in rows:
        repo = norm_gh_repo((rec_json or {}).get("repo") or url)
        if not repo or is_non_research_infra(repo) or repo.lower() in DEDICATED_MONOREPOS:
            continue
        if args.owner and repo.split("/", 1)[0].lower() != args.owner.lower():
            continue
        targets.append((rid, repo, rec_json or {}))
        if args.limit and len(targets) >= args.limit:
            break

    print(f"Discovering reverse dependents/citations for {len(targets)} repo-backed records...", flush=True)
    all_edges: list[dict[str, Any]] = []

    def _discover_one(item: tuple[str, str, dict[str, Any]]) -> tuple[str, str, list[dict[str, Any]]]:
        rid, repo, rec_json = item
        info = _repo_metadata(repo)
        branch = info.get("default_branch") or "main"
        cff_text = C.cached_text(f"https://raw.githubusercontent.com/{repo}/{branch}/CITATION.cff", "github-files") or ""
        companion, _ = parse_citation_cff_refs(cff_text, self_repo=repo) if cff_text else ({}, [])
        if rec_json.get("doi"):
            companion.setdefault("doi", rec_json["doi"])
        found: list[dict[str, Any]] = []
        if not args.skip_github:
            found.extend(discover_github_dependents(
                rid, repo, resolver, repo_to_record,
                include_code_refs=not args.no_code_refs,
                refresh=args.refresh,
            ))
        if not args.skip_openalex or not args.skip_zenodo:
            found.extend(discover_openalex_and_zenodo(
                rid, repo, resolver,
                companion=companion,
                repo_created=S.iso_date(info.get("created_at")) or None,
                use_openalex=not args.skip_openalex,
                use_zenodo=not args.skip_zenodo,
            ))
        return rid, repo, found

    from concurrent.futures import ThreadPoolExecutor
    workers = 1 if not args.skip_github else max(1, args.workers)
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = pool.map(_discover_one, targets)
            pending: list[dict[str, Any]] = []
            for idx, (rid, repo, found) in enumerate(results, 1):
                if found:
                    indep = [e for e in found if not e["same_group"]]
                    same = [e for e in found if e["same_group"]]
                    print(f"  [{idx}/{len(targets)}] {rid} ({repo}): {len(indep)} indep + {len(same)} same-group", flush=True)
                    pending.extend(found)
                    all_edges.extend(found)
                if len(pending) >= 50 or idx == len(targets):
                    if pending:
                        _enrich_indexed_citing_ids(pending, resolver)
                        upsert_external_citations(pending, dry_run=args.dry_run)
                        pending.clear()
    else:
        for rid, repo, found in (_discover_one(t) for t in targets):
            if found:
                _enrich_indexed_citing_ids(found, resolver)
            indep = [e for e in found if not e["same_group"]]
            same = [e for e in found if e["same_group"]]
            print(f"  {rid} ({repo}): {len(indep)} independent + {len(same)} same-group edges", flush=True)
            for e in found:
                flag = " [same-group]" if e["same_group"] else ""
                print(f"    + {e['citing_key']} ({e['relation']}, {e['extractor']}){flag}: {e['context']}", flush=True)
            if found:
                upsert_external_citations(found, dry_run=args.dry_run)
            all_edges.extend(found)

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Stored {len(all_edges)} reverse citation edges across {len(targets)} records.")
    return 0


def cmd_suggest_repos(args: argparse.Namespace) -> int:
    """Lists top unresolved github/* targets already cited in open_index.record_references (excluding Lean infra & dedicated monorepos)."""
    kept = CC.unresolved_cited_github_repos(args.min_cites, args.limit)
    print(f"Top unresolved research GitHub repos cited by >= {args.min_cites} indexed works ({len(kept)} found):")
    for repo, n_cit, n_ref in kept:
        print(f"  {n_cit:4d} citing ({n_ref:4d} refs)  {repo}")
    return 0


def _gh_graphql(query: str, token: str) -> dict[str, Any]:
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "delphi-citations/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def cmd_sync_stars(args: argparse.Namespace) -> int:
    """Batch-syncs GitHub star counts via GraphQL for github, standalone lean, app, and single-repo palomar records."""
    token = C.github_token()
    if not token:
        print("Error: GITHUB_TOKEN / GH_TOKEN / gh auth required for GraphQL star sync.", file=sys.stderr)
        return 1
    c = store.conn()
    has_col = store.has_column(c, "records", "stars")
    if has_col:
        rows = c.execute(
            """
            SELECT id, source, url, coalesce(record->>'repo', ''), coalesce((record->>'stars')::int, 0), stars
            FROM open_index.records
            WHERE NOT gone AND source IN ('github', 'lean', 'app', 'palomar')
            """
        ).fetchall()
    else:
        rows = [
            (*r, r[4]) for r in c.execute(
                """
                SELECT id, source, url, coalesce(record->>'repo', ''), coalesce((record->>'stars')::int, 0)
                FROM open_index.records
                WHERE NOT gone AND source IN ('github', 'lean', 'app', 'palomar')
                """
            ).fetchall()
        ]

    pal_counts: Counter[str] = Counter()
    parsed_rows: list[tuple[str, str, str, str, int, int, bool]] = []
    clear_ids: list[str] = []
    for rid, src, url, repo, cur_stars, col_stars in rows:
        slug = norm_gh_repo(repo) or norm_gh_repo(url)
        if not slug:
            continue
        is_subpath = bool(src == "lean" and C.GH_SUBPATH_RE.search(url or ""))
        if src == "palomar":
            pal_counts[slug.lower()] += 1
        parsed_rows.append((rid, src, slug, url, cur_stars, col_stars, is_subpath))

    targets: list[tuple[str, str, int, int]] = []
    for rid, src, slug, _url, cur_stars, col_stars, is_subpath in parsed_rows:
        low = slug.lower()
        # Never stamp a monorepo's star count onto individual Palomar theorems or subpath Lean entries.
        if src == "palomar" and (low in DEDICATED_MONOREPOS or pal_counts[low] > 1):
            if cur_stars > 0 or col_stars > 0:
                clear_ids.append(rid)
            continue
        if is_subpath:
            if cur_stars > 0 or col_stars > 0:
                clear_ids.append(rid)
            continue
        targets.append((rid, slug, cur_stars, col_stars))

    print(f"Syncing GitHub stars via GraphQL for {len(targets):,} repo-backed records ({len(clear_ids)} monorepo clears)...", flush=True)
    updates: list[tuple[str, int]] = []
    for start in range(0, len(targets), 50):
        chunk = targets[start:start + 50]
        fields = []
        for i, (_rid, slug, _cur, _col) in enumerate(chunk):
            owner, name = slug.split("/", 1)
            fields.append(f'r{i}: repository(owner: "{owner.replace(chr(34), "")}", name: "{name.replace(chr(34), "")}") {{ stargazerCount }}')
        try:
            payload = _gh_graphql("query { " + " ".join(fields) + " }", token)
        except Exception as err:
            print(f"  batch {start}: GraphQL error ({err})", file=sys.stderr)
            continue
        data = payload.get("data") or {}
        for i, (rid, _slug, cur_stars, col_stars) in enumerate(chunk):
            node = data.get(f"r{i}")
            if isinstance(node, dict) and isinstance(node.get("stargazerCount"), int):
                st = max(0, int(node["stargazerCount"]))
                if st != cur_stars or st != col_stars:
                    updates.append((rid, st))

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}Star changes: {len(updates):,} updated, {len(clear_ids):,} monorepo stars cleared.", flush=True)
    if args.dry_run:
        return 0
    if clear_ids:
        if has_col:
            c.execute("UPDATE open_index.records SET stars = 0, record = record - 'stars' WHERE id = ANY(%s)", [clear_ids])
        else:
            c.execute("UPDATE open_index.records SET record = record - 'stars' WHERE id = ANY(%s)", [clear_ids])
        c.execute("UPDATE open_index.entries SET entry = entry - 'stars', version = version + 1, updated_at = now() WHERE id = ANY(%s) AND entry ? 'stars'", [clear_ids])
    for i in range(0, len(updates), 200):
        chunk = updates[i:i + 200]
        ids = [x[0] for x in chunk]
        st_arr = [x[1] for x in chunk]
        if has_col:
            c.execute(
                """
                WITH u AS (SELECT * FROM unnest(%s::text[], %s::integer[]) AS x(id, stars))
                UPDATE open_index.records r
                SET stars = u.stars, record = r.record || jsonb_build_object('stars', u.stars)
                FROM u WHERE r.id = u.id
                """,
                [ids, st_arr],
            )
        else:
            c.execute(
                """
                WITH u AS (SELECT * FROM unnest(%s::text[], %s::integer[]) AS x(id, stars))
                UPDATE open_index.records r
                SET record = r.record || jsonb_build_object('stars', u.stars)
                FROM u WHERE r.id = u.id
                """,
                [ids, st_arr],
            )
        c.execute(
            """
            WITH u AS (SELECT * FROM unnest(%s::text[], %s::integer[]) AS x(id, stars))
            UPDATE open_index.entries e
            SET entry = e.entry || jsonb_build_object('stars', u.stars), version = e.version + 1, updated_at = now()
            FROM u WHERE e.id = u.id
            """,
            [ids, st_arr],
        )
    return 0


def _migrate_record_edges(conn: Any, src_id: str, dst_id: str, dst_source: str) -> None:
    """Migrates citations, references, reproductions, proposals, votes, comments, mentions, and submissions onto dst_id."""
    conn.execute(
        """
        INSERT INTO open_index.citations
          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
           extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at)
        SELECT citing_key, citing_id, citing_source, %s, relation, same_group, eligible, evidence_url,
               extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at
        FROM open_index.citations
        WHERE cited_id = %s AND citing_key <> %s
        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
        """,
        [dst_id, src_id, dst_id],
    )
    conn.execute(
        """
        INSERT INTO open_index.citations
          (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
           extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at)
        SELECT %s, %s, %s, cited_id, relation, same_group, eligible, evidence_url,
               extractor, confidence, context, '', '', '', cited_at
        FROM open_index.citations
        WHERE citing_id = %s AND cited_id <> %s
        ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
        """,
        [dst_id, dst_id, dst_source, src_id, dst_id],
    )
    # Remove old outgoing rows before deleting src_id (citing_id FK is ON DELETE SET NULL, which would leave ghosts).
    conn.execute("DELETE FROM open_index.citations WHERE citing_id = %s OR citing_key = %s", [src_id, src_id])
    conn.execute("DELETE FROM open_index.citations WHERE citing_id = %s AND cited_id = %s", [dst_id, dst_id])
    conn.execute("UPDATE open_index.record_references SET resolved_id = %s WHERE resolved_id = %s", [dst_id, src_id])
    conn.execute(
        "UPDATE open_index.reproductions SET target_id = %s WHERE target_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.reproductions r2 WHERE r2.target_id = %s AND coalesce(r2.source_record_id, '') = coalesce(open_index.reproductions.source_record_id, '') AND r2.artifact_url = open_index.reproductions.artifact_url)",
        [dst_id, src_id, dst_id],
    )
    conn.execute(
        "UPDATE open_index.reproductions SET source_record_id = %s WHERE source_record_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.reproductions r2 WHERE r2.target_id = open_index.reproductions.target_id AND r2.source_record_id = %s AND r2.artifact_url = open_index.reproductions.artifact_url)",
        [dst_id, src_id, dst_id],
    )
    conn.execute("UPDATE open_index.reproductions SET library_id = %s WHERE library_id = %s", [dst_id, src_id])
    conn.execute("UPDATE open_index.citation_proposals SET cited_id = %s WHERE cited_id = %s", [dst_id, src_id])
    conn.execute("UPDATE open_index.citation_proposals SET citing_id = %s WHERE citing_id = %s", [dst_id, src_id])
    conn.execute(
        "UPDATE open_index.votes SET record_id = %s WHERE record_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.votes v2 WHERE v2.record_id = %s AND v2.voter = open_index.votes.voter)",
        [dst_id, src_id, dst_id],
    )
    conn.execute("UPDATE open_index.comments SET record_id = %s WHERE record_id = %s", [dst_id, src_id])
    conn.execute(
        "UPDATE open_index.mentions SET record_id = %s WHERE record_id = %s AND NOT EXISTS (SELECT 1 FROM open_index.mentions m2 WHERE m2.record_id = %s AND m2.comment_id = open_index.mentions.comment_id)",
        [dst_id, src_id, dst_id],
    )
    conn.execute("UPDATE open_index.submissions SET record_id = %s WHERE record_id = %s", [dst_id, src_id])
    conn.execute("DELETE FROM open_index.records WHERE id = %s", [src_id])


_DERIVED_RECORD_FIELDS = frozenset({
    "score", "reactions", "comments", "reviews", "citations", "mentions", "discussed", "disputed", "external_citations",
    # Legacy deprecated record fields from earlier builds that are no longer in the Record schema.
    "ai_model_ids", "ai_providers", "ai_acknowledgement",
})


def _patch_entry(c: Any, record_id: str, patch: dict[str, Any]) -> None:
    """Patches top-level keys on an open_index.entries row without crashing on legacy extra fields."""
    import schema
    from psycopg.types.json import Jsonb

    if not patch:
        return
    probe = {"key": "k", "source": "s", "url": "https://example.org", "title": "t", **patch}
    if schema.problems(probe, {"$ref": "#/components/schemas/Entry"}, record_id):
        return
    if hit := store.get(record_id):
        ref, old = hit
        merged = {**old, **patch}
        if merged == old:
            return
        if not schema.problems(merged, {"$ref": "#/components/schemas/Entry"}, record_id):
            store.save(ref, merged)
            return
    payload = Jsonb(patch)
    c.execute(
        """
        UPDATE open_index.entries
        SET entry = entry || %s::jsonb, version = version + 1, updated_at = now()
        WHERE id = %s AND NOT (entry @> %s::jsonb)
        """,
        [payload, record_id, payload],
    )


def cmd_consolidate(args: argparse.Namespace) -> int:
    """Idempotently consolidates 1-to-1 GitHub+Palomar pairs, duplicate Palomar revisions, multi-theorem links, and bogus NOTICE edges."""
    import index as IDX
    import schema
    from psycopg.types.json import Jsonb

    c = store.conn()
    rows = c.execute(
        """
        SELECT id, source, record
        FROM open_index.records
        WHERE NOT gone AND source IN ('github', 'palomar', 'lean')
        ORDER BY id
        """
    ).fetchall()
    all_items = [{**rec, "id": rid, "source": src} for rid, src, rec in rows if isinstance(rec, dict)]
    plan = IDX.plan_repo_consolidation(all_items)

    merged_gh_pal = merged_pal_dups = crosslinked = 0
    for host_i, child_is in plan["crosslinks"]:
        host = dict(all_items[host_i])
        host_id = host["id"]
        by = list(host.get("formalized_by") or [])
        seen = {b.get("id") for b in by}
        added = 0
        for ci in child_is:
            child = all_items[ci]
            if child["id"] not in seen:
                by.append({"id": child["id"], "title": child.get("title") or child["id"]})
                seen.add(child["id"])
                added += 1
        if added:
            crosslinked += 1
            host["formalized_by"] = by
            all_items[host_i] = host
            if not args.dry_run:
                c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(host), host_id])

    for gh_i, pal_is in plan["gh_pal_merges"]:
        gh_rec = all_items[gh_i]
        gh_id = gh_rec["id"]
        pal_recs = [all_items[i] for i in pal_is]
        merged_rec = IDX.merge_palomar_into_github(gh_rec, pal_recs)
        rec_clean = {k: v for k, v in merged_rec.items() if k not in _DERIVED_RECORD_FIELDS}
        if schema.problems(rec_clean, {"$ref": "#/components/schemas/Record"}, gh_id):
            continue
        merged_gh_pal += len(pal_is)
        if not args.dry_run:
            patch = {
                k: rec_clean[k]
                for k in ("title", "authors", "summary", "tags", "formalized", "verified", "trust",
                          "ai_models", "ai_providers", "ai_model_ids", "ai_acknowledgement", "formalizes", "formalizations", "authorship", "human_understanding", "same_as")
                if k in rec_clean and rec_clean[k]
            }
            if rec_clean.get("discussion"):
                disc = [{k: v for k, v in d.items() if k != "record"} for d in rec_clean["discussion"] if isinstance(d, dict) and d.get("kind")]
                if disc:
                    patch["discussion"] = disc
            _patch_entry(c, gh_id, patch)
            for prec in pal_recs:
                pid = prec["id"]
                _patch_entry(c, pid, {"merged_into": gh_id})
                _migrate_record_edges(c, pid, gh_id, "github")
            store.upsert_record(c, rec_clean, update=True)
            c.execute("SELECT open_index.refresh_citation_counts(%s)", [gh_id])

    for keep_i, dup_is in plan["pal_dedups"]:
        keep_rec = all_items[keep_i]
        keep_id = keep_rec["id"]
        dups = [all_items[i] for i in dup_is]
        merged_pal_dups += len(dups)
        if not args.dry_run:
            same_as = list(dict.fromkeys([*(keep_rec.get("same_as") or []), *(d["id"] for d in dups)]))
            keep_clean = {k: v for k, v in {**keep_rec, "same_as": same_as}.items() if k not in _DERIVED_RECORD_FIELDS}
            _patch_entry(c, keep_id, {"same_as": same_as})
            for d in dups:
                dup_id = d["id"]
                _patch_entry(c, dup_id, {"merged_into": keep_id})
                _migrate_record_edges(c, dup_id, keep_id, "palomar")
            c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(keep_clean), keep_id])
            c.execute("SELECT open_index.refresh_citation_counts(%s)", [keep_id])

    # 4. Cross-source exact-same-paper consolidation (app > arxiv > hexagon > palomar > zenodo)
    # Pre-filter candidate duplicate titles in Postgres so we only fetch full JSONB records for ~1k candidates instead of 100k+ arXiv rows.
    paper_rows = c.execute(
        """
        WITH cand AS (
          SELECT id, source, lower(regexp_replace(trim(title), '[^[:alnum:]]+', ' ', 'g')) AS nt
          FROM open_index.records
          WHERE NOT gone AND NOT (record ? 'problem')
            AND source IN ('app', 'arxiv', 'hexagon', 'aixiv-online', 'palomar', 'zenodo')
            AND char_length(trim(title)) >= 15
        ),
        dup_titles AS (
          SELECT nt FROM cand GROUP BY nt HAVING count(DISTINCT source) > 1
        )
        SELECT r.id, r.source, r.record
        FROM open_index.records r
        JOIN cand ca ON ca.id = r.id
        JOIN dup_titles dt ON dt.nt = ca.nt
        ORDER BY r.id
        """
    ).fetchall()
    paper_items = [{**rec, "id": rid, "source": src} for rid, src, rec in paper_rows if isinstance(rec, dict)]
    paper_plan = IDX.plan_paper_consolidation(paper_items)
    merged_papers = 0
    for keep_i, dup_is in paper_plan:
        keep_rec = paper_items[keep_i]
        keep_id = keep_rec["id"]
        keep_src = keep_rec["source"]
        dup_recs = [paper_items[i] for i in dup_is]
        merged_rec = IDX.merge_paper_duplicates(keep_rec, dup_recs)
        rec_clean = {k: v for k, v in merged_rec.items() if k not in _DERIVED_RECORD_FIELDS}
        if schema.problems(rec_clean, {"$ref": "#/components/schemas/Record"}, keep_id):
            continue
        merged_papers += len(dup_is)
        if not args.dry_run:
            patch = {
                k: rec_clean[k]
                for k in ("domain", "pdf", "doi", "journal_ref", "repo", "origin",
                          "formalized", "verified", "agent_ready", "trust", "authorship", "human_understanding",
                          "mission", "tags", "ai_models", "ai_providers", "ai_model_ids", "ai_acknowledgement", "formalizes", "formalizations", "same_as", "summary")
                if k in rec_clean and rec_clean[k]
            }
            if rec_clean.get("discussion"):
                disc = [{k: v for k, v in d.items() if k != "record"} for d in rec_clean["discussion"] if isinstance(d, dict) and d.get("kind")]
                if disc:
                    patch["discussion"] = disc
            _patch_entry(c, keep_id, patch)
            for drec in dup_recs:
                did = drec["id"]
                _patch_entry(c, did, {"merged_into": keep_id})
                _migrate_record_edges(c, did, keep_id, keep_src)
            store.upsert_record(c, rec_clean, update=True)
            c.execute("SELECT open_index.refresh_citation_counts(%s)", [keep_id])

    # 5. Bidirectional companion repo <-> paper cross-linking (github/* <-> arxiv/* or app/*)
    comp_pairs: set[tuple[str, str]] = set()
    # (a) Explicit same_group formalizes edges between a GitHub repo and an indexed paper
    for gh_id, paper_id in c.execute(
        """
        SELECT c.citing_id, c.cited_id
        FROM open_index.citations c
        JOIN open_index.records g ON g.id = c.citing_id AND NOT g.gone AND g.source = 'github'
        JOIN open_index.records p ON p.id = c.cited_id AND NOT p.gone AND p.source IN ('arxiv', 'app')
        WHERE c.eligible AND c.same_group AND c.relation = 'formalizes'
        """
    ).fetchall():
        comp_pairs.add((gh_id, paper_id))
    # (b) Companion paper arXiv IDs declared in CITATION.cff (recorded as OpenAlex companion citations).
    # Also relocate copied OpenAlex companion-paper citations from github/* onto the separate live paper record
    # so multiple repos sharing one CITATION.cff never duplicate the paper's citations.
    alias_map: dict[str, str] = {}
    for old_id, tgt_id in c.execute(
        "SELECT id, entry->>'merged_into' FROM open_index.entries WHERE entry ? 'merged_into'"
    ).fetchall():
        if tgt_id:
            alias_map[old_id] = tgt_id
    relocated_comp_cites: list[tuple[str, str, str]] = []
    for gh_id, ctx in c.execute(
        """
        SELECT DISTINCT c.cited_id, c.context
        FROM open_index.citations c
        JOIN open_index.records g ON g.id = c.cited_id AND NOT g.gone AND g.source = 'github'
        WHERE c.context LIKE 'Cites companion paper arXiv:%'
        """
    ).fetchall():
        m = re.search(r"arXiv:(\d{4}\.\d{4,5})", ctx or "")
        if m:
            raw_pid = f"arxiv/{m.group(1)}"
            pid = alias_map.get(raw_pid, raw_pid)
            comp_pairs.add((gh_id, pid))
            if pid != gh_id:
                relocated_comp_cites.append((gh_id, pid, f"arXiv:{m.group(1)}"))
    if relocated_comp_cites and not args.dry_run:
        live_targets = {
            r[0]
            for r in c.execute(
                "SELECT id FROM open_index.records WHERE id = ANY(%s) AND NOT gone",
                [sorted({pid for _, pid, _ in relocated_comp_cites})],
            ).fetchall()
        }
        for gh_id, pid, label in relocated_comp_cites:
            if pid not in live_targets:
                continue
            src_ctx = f"Cites companion paper {label} (OpenAlex)"
            dst_ctx = f"Cites {label} (OpenAlex)"
            c.execute(
                """
                INSERT INTO open_index.citations
                  (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url,
                   extractor, confidence, context, citing_title, citing_authors, citing_url, cited_at)
                SELECT citing_key, citing_id, citing_source, %s, relation, same_group, eligible, evidence_url,
                       extractor, confidence, %s, citing_title, citing_authors, citing_url, cited_at
                FROM open_index.citations
                WHERE cited_id = %s AND context = %s AND citing_key <> %s
                ON CONFLICT (citing_key, cited_id, relation) DO NOTHING
                """,
                [pid, dst_ctx, gh_id, src_ctx, pid],
            )
            c.execute("DELETE FROM open_index.citations WHERE cited_id = %s AND context = %s", [gh_id, src_ctx])
    # (c) Bidirectional same_group citation between a GitHub repo and an indexed paper
    for gh_id, paper_id in c.execute(
        """
        SELECT DISTINCT c1.citing_id, c1.cited_id
        FROM open_index.citations c1
        JOIN open_index.citations c2 ON c2.citing_id = c1.cited_id AND c2.cited_id = c1.citing_id
        JOIN open_index.records g ON g.id = c1.citing_id AND NOT g.gone AND g.source = 'github'
        JOIN open_index.records p ON p.id = c1.cited_id AND NOT p.gone AND p.source IN ('arxiv', 'app')
        WHERE c1.eligible AND c1.same_group AND c2.eligible AND c2.same_group
        """
    ).fetchall():
        comp_pairs.add((gh_id, paper_id))

    linked_companions = 0
    if comp_pairs:
        all_ids = sorted({x for pair in comp_pairs for x in pair})
        rec_map: dict[str, dict[str, Any]] = {}
        for rid, rec in c.execute("SELECT id, record FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [all_ids]).fetchall():
            if isinstance(rec, dict):
                rec_map[rid] = dict(rec)
        by_paper: dict[str, list[str]] = {}
        by_gh: dict[str, list[str]] = {}
        for gh_id, pid in sorted(comp_pairs):
            if gh_id in rec_map and pid in rec_map:
                by_paper.setdefault(pid, []).append(gh_id)
                by_gh.setdefault(gh_id, []).append(pid)
        for pid, gh_ids in by_paper.items():
            prec = rec_map[pid]
            fb = list(prec.get("formalized_by") or [])
            seen_fb = {b.get("id") for b in fb}
            changed = False
            for gid in gh_ids:
                if gid not in seen_fb:
                    fb.append({"id": gid, "title": str(rec_map[gid].get("title") or gid)})
                    seen_fb.add(gid)
                    changed = True
            if not prec.get("repo") and len(gh_ids) == 1 and (rurl := rec_map[gh_ids[0]].get("repo") or rec_map[gh_ids[0]].get("url")):
                prec["repo"] = rurl
                changed = True
            if changed:
                prec["formalized_by"] = fb
                linked_companions += 1
                if not args.dry_run:
                    pclean = {k: v for k, v in prec.items() if k not in _DERIVED_RECORD_FIELDS}
                    c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(pclean), pid])
                    if prec.get("repo"):
                        _patch_entry(c, pid, {"repo": prec["repo"]})
        for gid, pids in by_gh.items():
            grec = rec_map[gid]
            fms = list(grec.get("formalizes") or [])
            seen_fm = {str(f.get("record") or f.get("identifier") or "") for f in fms}
            changed = False
            for pid in pids:
                if pid not in seen_fm:
                    ident = f"arXiv:{pid[6:]}" if pid.startswith("arxiv/") else pid
                    fms.append({"identifier": ident, "record": pid, "title": str(rec_map[pid].get("title") or pid), "relationship": "formalizes"})
                    seen_fm.add(pid)
                    changed = True
            if changed:
                grec["formalizes"] = fms
                linked_companions += 1
                if not args.dry_run:
                    gclean = {k: v for k, v in grec.items() if k not in _DERIVED_RECORD_FIELDS}
                    c.execute("UPDATE open_index.records SET record = %s WHERE id = %s", [Jsonb(gclean), gid])
                    _patch_entry(c, gid, {"formalizes": fms})

    # 6. Prune non-NOTICE gh_notice edges and non-exact gh_formalization_yaml edges
    bad_notices = [
        (ck, cid, rel)
        for ck, cid, rel, ctx in c.execute(
            "SELECT citing_key, cited_id, relation, context FROM open_index.citations WHERE extractor = 'gh_notice'"
        ).fetchall()
        if not is_notice_path((ctx or "").removeprefix("Attributed in ").strip())
    ]
    bad_fyaml = [
        (ck, cid, rel)
        for ck, cid, rel, ctx in c.execute(
            "SELECT citing_key, cited_id, relation, context FROM open_index.citations WHERE extractor = 'gh_formalization_yaml'"
        ).fetchall()
        if (ctx or "").removeprefix("Referenced in ").strip().rsplit("/", 1)[-1].lower() != "formalization.yaml"
    ]
    pruned = bad_notices + bad_fyaml
    if pruned and not args.dry_run:
        for ck, cid, rel in pruned:
            c.execute("DELETE FROM open_index.citations WHERE citing_key=%s AND cited_id=%s AND relation=%s", [ck, cid, rel])

    # 5. Prune non-research developer-tool / Lean-infra GitHub repos (never drops voted/commented or cited non-infra repos)
    pruned_dev_repos = 0
    for rid, rec_json, cites in c.execute(
        """
        SELECT r.id, r.record, r.citations_count
        FROM open_index.records r
        WHERE NOT r.gone AND r.source = 'github'
          AND r.comments_count = 0 AND r.reviews_count = 0
          AND NOT EXISTS (SELECT 1 FROM open_index.votes v WHERE v.record_id = r.id)
          AND NOT EXISTS (SELECT 1 FROM open_index.comments cm WHERE cm.record_id = r.id)
        """
    ).fetchall():
        if not isinstance(rec_json, dict) or not rid.startswith("github/"):
            continue
        slug = rid[7:].replace("__", "/", 1)
        if not is_non_research_github_repo(
            slug,
            title=str(rec_json.get("title") or ""),
            description=str(rec_json.get("summary") or ""),
            topics=rec_json.get("tags") or (),
            has_citation_cff=bool(rec_json.get("citation_cff")),
        ):
            continue
        if int(cites or 0) > 0 and not is_non_research_infra(slug):
            continue
        pruned_dev_repos += 1
        if not args.dry_run:
            c.execute("DELETE FROM open_index.citations WHERE citing_id = %s OR citing_key = %s", [rid, rid])
            c.execute("DELETE FROM open_index.record_references WHERE citing_id = %s OR target_id = %s OR resolved_id = %s", [rid, rid, rid])
            c.execute("DELETE FROM open_index.entries WHERE id = %s", [rid])
            c.execute("DELETE FROM open_index.records WHERE id = %s", [rid])

    # 6. Prune suspicious / Russian / Cyrillic uncited Zenodo records (preserving any record with votes, comments, or citations)
    pruned_zenodo = 0
    for rid, rec_json in c.execute(
        """
        SELECT r.id, r.record
        FROM open_index.records r
        WHERE NOT r.gone AND r.source = 'zenodo'
          AND r.citations_count = 0 AND r.total_citations_count = 0
          AND r.discussed = 0 AND r.comments_count = 0 AND r.reviews_count = 0
          AND NOT EXISTS (SELECT 1 FROM open_index.votes v WHERE v.record_id = r.id)
          AND NOT EXISTS (SELECT 1 FROM open_index.comments cm WHERE cm.record_id = r.id)
        """
    ).fetchall():
        if not isinstance(rec_json, dict):
            continue
        if not CC.is_suspicious_zenodo_record(
            str(rec_json.get("title") or ""),
            authors=rec_json.get("authors") or (),
            summary=str(rec_json.get("summary") or ""),
            published=str(rec_json.get("published") or ""),
        ):
            continue
        pruned_zenodo += 1
        if not args.dry_run:
            c.execute("DELETE FROM open_index.citations WHERE citing_id = %s OR citing_key = %s", [rid, rid])
            c.execute("DELETE FROM open_index.record_references WHERE citing_id = %s OR target_id = %s OR resolved_id = %s", [rid, rid, rid])
            c.execute("DELETE FROM open_index.entries WHERE id = %s", [rid])
            c.execute("DELETE FROM open_index.records WHERE id = %s", [rid])

    mode = "[dry-run] " if args.dry_run else ""
    print(
        f"{mode}Consolidated {merged_gh_pal} GitHub+Palomar duplicates, {merged_pal_dups} Palomar revisions, "
        f"{merged_papers} cross-source paper duplicates, cross-linked {crosslinked} host repos + {linked_companions} companion records, "
        f"pruned {len(pruned)} noisy provenance edges, {pruned_dev_repos} non-research dev-tool repos, and {pruned_zenodo} suspicious Zenodo records.",
        flush=True,
    )
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    dc = sub.add_parser("discover", help="discover reverse GitHub Lake/NOTICE/code dependents and OpenAlex/Zenodo citations")
    dc.add_argument("--ids", help="comma-separated record IDs (e.g. github/LionSR__TNLean,github/LionSR__QICLean)")
    dc.add_argument("--sources", default="github,lean,app", help="record sources to scan when --ids is omitted")
    dc.add_argument("--owner", help="filter targets to a GitHub owner")
    dc.add_argument("--limit", type=int, help="max target records to scan")
    dc.add_argument("--workers", type=int, default=6, help="concurrent workers when --skip-github is set")
    dc.add_argument("--skip-github", action="store_true")
    dc.add_argument("--skip-openalex", action="store_true")
    dc.add_argument("--skip-zenodo", action="store_true")
    dc.add_argument("--no-code-refs", action="store_true", help="only Lakefiles and NOTICE/THIRD_PARTY (skip .lean/.tex search)")
    dc.add_argument("--refresh", action="store_true", help="bypass 24h GitHub code search cache")
    dc.add_argument("--dry-run", action="store_true")

    ss = sub.add_parser("sync-stars", help="batch-sync GitHub stars via GraphQL for github, standalone lean, app, and single-repo palomar records")
    ss.add_argument("--dry-run", action="store_true")

    co = sub.add_parser("consolidate", help="consolidate 1-to-1 GitHub+Palomar duplicates, duplicate Palomar revisions, and cross-link multi-theorem repos")
    co.add_argument("--dry-run", action="store_true")

    sg = sub.add_parser("suggest-repos", help="list top unresolved GitHub repos already cited in record_references")
    sg.add_argument("--min-cites", type=int, default=5)
    sg.add_argument("--limit", type=int, default=40)

    zc = sub.add_parser("zenodo-citers", help="record Zenodo works that cite indexed arXiv papers in the formalization and gap class")
    zc.add_argument("--since", default=ZENODO_CITER_SINCE, help="publication date lower bound (YYYY-MM-DD)")
    zc.add_argument("--ids", help="comma-separated arxiv/<id> papers; skips the title class")
    zc.add_argument("--limit", type=int, help="max target papers")
    zc.add_argument("--no-upstream", action="store_true", help="write citation edges only")
    zc.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    if args.cmd == "discover":
        return cmd_discover(args)
    if args.cmd == "sync-stars":
        return cmd_sync_stars(args)
    if args.cmd == "consolidate":
        return cmd_consolidate(args)
    if args.cmd == "zenodo-citers":
        return cmd_zenodo_citers(args)
    return cmd_suggest_repos(args)


if __name__ == "__main__":
    sys.exit(main())
