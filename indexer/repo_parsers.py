"""Pure offline parsers for repository manifests and citation metadata files.

Single canonical implementation of:
  - CITATION.cff (metadata, companion paper info, and preferred-citation/references extraction)
  - Lean 4 lakefile.toml (tomllib), lakefile.lean, and lake-manifest.json (direct + transitive)
  - NOTICE / THIRD_PARTY*.md license attributions
  - formalization.yaml source paper references
  - pyproject.toml & generic git manifests (.gitmodules, requirements.txt, Cargo.toml, Project.toml, package.json)
  - reproduction.yaml / mission.yaml manifests
"""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

import citation_common as CC
import sources as S


# ---- Lean 4 Lake parsers ----


def parse_lakefile_toml(text: str) -> list[dict[str, str]]:
    """Parses direct [[require]] dependencies from a Lean 4 lakefile.toml using tomllib."""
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
        if not git_url or CC.is_lean_stdlib_dep(name, git_url):
            continue
        out.append({
            "name": name or (CC.github_repo(git_url) or git_url),
            "url": git_url.rstrip("/").removesuffix(".git"),
            "rev": rev,
            "source": "lakefile.toml",
        })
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
        if not git_url or CC.is_lean_stdlib_dep(name, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": name, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    for m in re.finditer(r"""(?m)^\s*require\s+"([A-Za-z0-9_.-]+)"\s*/\s*"([A-Za-z0-9_.-]+)"(?:\s*@\s*(?:git\s+)?"([^"]+)")?""", text):
        scope, pkg, rev = m[1].strip(), m[2].strip(), (m[3] or "").strip()
        git_url = f"https://github.com/{scope}/{pkg}"
        if CC.is_lean_stdlib_dep(pkg, git_url) or git_url.lower() in seen:
            continue
        seen.add(git_url.lower())
        out.append({"name": pkg, "url": git_url, "rev": rev, "source": "lakefile.lean"})
    return out


def parse_lakefile_refs(text: str, *, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Parses lakefile.toml or lakefile.lean into normalized reference dicts (for repo_citations / forward extraction)."""
    deps = parse_lakefile_toml(text)
    if not deps:
        deps = parse_lakefile_lean(text)
    self_low = self_repo.lower()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in deps:
        repo = CC.norm_gh_repo(d["url"])
        if not repo or CC.is_non_research_infra(repo) or repo.lower() == self_low or repo.lower() in seen:
            continue
        seen.add(repo.lower())
        parsed: dict[str, Any] = {"repo": repo, "url": f"https://github.com/{repo}", "lean_dep": d["name"], "manifest": d["source"]}
        if d.get("rev"):
            parsed["rev"] = d["rev"]
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": f"Direct Lake dependency: https://github.com/{repo}",
            "parsed": parsed,
            "target_id": f"github/{repo.replace('/', '__')}",
            "target_url": f"https://github.com/{repo}",
            "relation": "uses",
            "extractor": "lakefile",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


def parse_lake_manifest_entries(
    text: str,
    *,
    direct_names: set[str] | None = None,
    include_transitive: bool = False,
    self_repo: str = "",
) -> list[dict[str, Any]]:
    """Core Lean 4 lake-manifest.json parser shared by direct-only and direct+transitive callers."""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return []
    pkgs = doc.get("packages") if isinstance(doc, dict) else None
    if not isinstance(pkgs, list):
        return []
    self_low = self_repo.lower()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in pkgs:
        if not isinstance(p, dict) or p.get("type") not in ("git", None):
            continue
        name = str(p.get("name") or "").strip()
        url = str(p.get("url") or "").strip().rstrip("/").removesuffix(".git")
        rev = str(p.get("rev") or "").strip()
        inherited = bool(p.get("inherited") is True)
        if not include_transitive and inherited and (not direct_names or name.lower() not in direct_names):
            continue
        if not url or CC.is_lean_stdlib_dep(name, url):
            continue
        repo = CC.norm_gh_repo(url)
        if repo and (CC.is_non_research_infra(repo) or repo.lower() == self_low):
            continue
        dedup_key = (repo or url).lower()
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        out.append({
            "name": name or (repo.split("/", 1)[1] if repo else url),
            "url": f"https://github.com/{repo}" if repo else url,
            "repo": repo or "",
            "rev": rev,
            "inherited": inherited,
            "source": "lake-manifest.json",
        })
    return out


def parse_lake_manifest(text: str, direct_names: set[str] | None = None) -> list[dict[str, str]]:
    """Direct (non-inherited) git dependencies from lake-manifest.json."""
    return [
        {"name": e["name"], "url": e["url"], "rev": e["rev"], "source": e["source"]}
        for e in parse_lake_manifest_entries(text, direct_names=direct_names, include_transitive=False)
    ]


def parse_lake_manifest_refs(text: str, *, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Direct + transitive non-infrastructure GitHub dependencies from lake-manifest.json as reference dicts."""
    out: list[dict[str, Any]] = []
    for e in parse_lake_manifest_entries(text, include_transitive=True, self_repo=self_repo):
        repo = e["repo"]
        if not repo:
            continue
        rev_short = e["rev"][:12]
        inherited = bool(e["inherited"])
        kind = "Transitive Lake dependency" if inherited else "Pinned Lake dependency"
        raw = f"{kind}: {e['name']} ({repo}" + (f" @ {rev_short})" if rev_short else ")")
        parsed: dict[str, Any] = {"repo": repo, "package": e["name"], "rev": rev_short, "inherited": inherited}
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": raw,
            "parsed": parsed,
            "target_id": f"github/{repo.replace('/', '__')}",
            "target_url": f"https://github.com/{repo}",
            "relation": "uses",
            "extractor": "lake_manifest_transitive" if inherited else "lake_manifest",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


# ---- CITATION.cff parser (single YAML pass for metadata + companion + references) ----


def _cff_authors(items: Any) -> list[str]:
    authors: list[str] = []
    for a in items or []:
        if not isinstance(a, dict):
            continue
        if a.get("name"):
            full = S.clean(str(a["name"]))
        else:
            parts = [str(a.get(k) or "").strip() for k in ("given-names", "name-particle", "family-names", "name-suffix")]
            full = S.clean(" ".join(p for p in parts if p))
        if full:
            authors.append(full)
    return authors


def parse_citation_cff_metadata(text: str) -> dict[str, Any]:
    """Parses a CITATION.cff (YAML) file into clean title, authors, summary, doi, license, and keywords."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return {}
    if not isinstance(doc, dict):
        return {}
    doi = str(doc.get("doi") or "").strip()
    if not doi:
        for ident in doc.get("identifiers") or []:
            if isinstance(ident, dict) and str(ident.get("type") or "").lower() == "doi" and ident.get("value"):
                doi = str(ident["value"]).strip()
                break
    if not doi and isinstance(doc.get("preferred-citation"), dict):
        doi = str(doc["preferred-citation"].get("doi") or "").strip()
    if doi.lower().startswith("https://doi.org/"):
        doi = doi.split("doi.org/", 1)[1]
    keywords = [S.clean(str(k)) for k in (doc.get("keywords") or []) if S.clean(str(k))]
    return {
        "title": S.clean(str(doc.get("title") or "")),
        "authors": _cff_authors(doc.get("authors")),
        "summary": S.trim(str(doc.get("abstract") or "")),
        "doi": doi,
        "license": S.clean(str(doc.get("license") or "")),
        "keywords": keywords,
    }


def parse_citation_cff_companion_and_refs(
    text: str,
    *,
    citing_id: str = "",
    self_repo: str = "",
    evidence_url: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parses CITATION.cff once and returns (companion_info, reference_items)."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return {}, []
    if not isinstance(doc, dict):
        return {}, []

    companion: dict[str, Any] = {}
    if doc.get("doi"):
        companion["doi"] = str(doc["doi"]).strip()
    for ident in doc.get("identifiers") or []:
        if isinstance(ident, dict) and str(ident.get("type") or "").lower() == "doi" and ident.get("value"):
            companion.setdefault("doi", str(ident["value"]).strip())

    self_tid = f"github/{self_repo.replace('/', '__').lower()}" if self_repo else ""

    def _build(item: dict[str, Any], role: str) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        is_preferred = role == "preferred-citation"
        title = S.clean(str(item.get("title") or ""))
        doi = str(item.get("doi") or "").strip()
        url = str(item.get("repository-code") or item.get("url") or "").strip()
        arxiv_id = ""
        for ident in item.get("identifiers") or []:
            if not isinstance(ident, dict):
                continue
            it, val = str(ident.get("type") or "").lower(), str(ident.get("value") or "").strip()
            if it == "doi" and val and not doi:
                doi = val
            elif it == "url" and val and not url:
                url = val
            elif not arxiv_id:
                if m := CC.ARXIV_RE.search(val):
                    arxiv_id = m[1]
                elif re.match(r"^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$", val, re.I):
                    arxiv_id = re.sub(r"^arXiv:", "", val, flags=re.I)
        if not arxiv_id and url:
            if m := CC.ARXIV_RE.search(url):
                arxiv_id = m[1]
        if is_preferred:
            if arxiv_id:
                companion["paper_arxiv"] = CC.strip_ver(arxiv_id)
            if doi:
                companion["paper_doi"] = doi
            if title:
                companion["paper_title"] = title
        if not any((title, doi, url, arxiv_id)):
            return None
        authors = _cff_authors(item.get("authors"))
        year = str(item.get("year") or "")
        raw = " ".join(p for p in (", ".join(authors[:4]), title, f"({year})" if year else "", f"arXiv:{arxiv_id}" if arxiv_id else "", doi, url) if p).strip()[:1200]
        tid, turl, norm_doi = CC.canonical_target(arxiv_id=arxiv_id or None, doi=doi or None, url=url or None, raw_text=raw)
        if tid and ((citing_id and tid == citing_id) or (self_tid and tid.lower() == self_tid)):
            return None
        ref_type = str(item.get("type") or "").lower()
        relation = "uses" if ref_type == "software" and not is_preferred else "cites"
        parsed: dict[str, Any] = {"cff_role": role}
        if is_preferred:
            parsed["preferred_citation"] = True
        for k, v in (
            ("title", title),
            ("doi", norm_doi),
            ("arxivId", CC.strip_ver(arxiv_id) if arxiv_id else ""),
            ("url", url),
            ("type", ref_type),
            ("evidence_url", evidence_url),
        ):
            if v:
                parsed[k] = v
        out: dict[str, Any] = {
            "raw_text": raw or url or doi or title,
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": relation,
            "extractor": "citation_cff",
        }
        if citing_id:
            out["citing_id"] = citing_id
            out["ref_index"] = 0
        if evidence_url:
            out["evidence_url"] = evidence_url
        return out

    refs: list[dict[str, Any]] = []
    if isinstance(doc.get("preferred-citation"), dict):
        if built := _build(doc["preferred-citation"], "preferred-citation"):
            refs.append(built)
    for ref in doc.get("references") or []:
        if isinstance(ref, dict):
            if built := _build(ref, "reference"):
                refs.append(built)
    return companion, refs


def parse_citation_cff_refs(text: str, citing_id: str, evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts `preferred-citation` and `references:` entries from CITATION.cff as reference dicts."""
    _, refs = parse_citation_cff_companion_and_refs(text, citing_id=citing_id, evidence_url=evidence_url)
    return refs


# ---- NOTICE, formalization.yaml, pyproject.toml, git manifests, reproduction.yaml ----


def parse_notice_attributions(text: str, filename: str = "NOTICE", *, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts upstream repository attributions from NOTICE / THIRD_PARTY*.md files."""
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


STANDARD_LEAN_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
STATEMENT_ONLY_ROLES = frozenset({
    "statement-only",
    "conjecture-collection",
    "problem-collection",
    "benchmark",
})
# Foundational theorem-prover / library papers often mislisted under `sources:` instead of `related_formalizations:`.
SKIP_FORMALIZE_TARGETS = frozenset({
    "arxiv/1910.09336",  # The Lean Mathematical Library (Mathlib)
    "arxiv/2102.06205",  # The Lean 4 Theorem Prover and Programming Language
})
HUMAN_REVIEW_STATUSES = frozenset({
    "author-verified",
    "human-reviewed",
    "peer-reviewed",
    "community-reviewed",
})


def _yaml_source_relation(raw_rel: str, role: str, target_id: str | None) -> str:
    """Maps formalization.yaml source relationship + repository role to a Delphi citation relation."""
    if role in STATEMENT_ONLY_ROLES:
        return "cites"
    rel = (raw_rel or "").strip().lower()
    if rel in ("adapts", "extends"):
        return "adapts"
    if rel and rel != "formalizes":
        return "cites"
    if target_id and target_id in SKIP_FORMALIZE_TARGETS:
        return "cites"
    return "formalizes"


def _safe_yaml_load(text: str) -> Any:
    import yaml

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(text, Loader=loader)


def parse_formalization_yaml_meta(text: str) -> dict[str, Any]:
    """Extracts structured verification & epistemic metadata from mathlib-initiative formalization.yaml v0.4."""
    try:
        doc = _safe_yaml_load(text) or {}
    except Exception:
        return {}
    if not isinstance(doc, dict):
        return {}
    proj = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    repo = doc.get("repository") if isinstance(doc.get("repository"), dict) else {}
    status = doc.get("status") if isinstance(doc.get("status"), dict) else {}
    review = doc.get("review") if isinstance(doc.get("review"), dict) else {}
    automation = doc.get("automation") if isinstance(doc.get("automation"), dict) else {}

    role = S.clean(str(repo.get("role") or "")).lower()
    review_status = S.clean(str(review.get("status") or ""))

    def _opt_int(val: Any) -> int | None:
        if val is None or isinstance(val, bool):
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    sorry_count = _opt_int(status.get("sorry_count"))
    sorry_in_defs = _opt_int(status.get("sorry_in_definitions"))
    raw_axioms = status.get("axioms") if isinstance(status.get("axioms"), list) else []
    top_axioms = [S.clean(str(a)) for a in raw_axioms if str(a).strip()]

    main_results: list[dict[str, Any]] = []
    has_comparator = False
    for mr in status.get("main_results") or []:
        if not isinstance(mr, dict):
            continue
        decl = S.clean(str(mr.get("declaration") or ""))
        fpath = S.clean(str(mr.get("file") or ""))
        comp = S.clean(str(mr.get("comparator_config") or ""))
        if comp:
            has_comparator = True
        mr_ax = [S.clean(str(a)) for a in (mr.get("axioms") or []) if str(a).strip()] if isinstance(mr.get("axioms"), list) else []
        if decl or fpath:
            main_results.append({
                "declaration": decl,
                "file": fpath,
                "comparator_config": comp,
                "sorry_count": _opt_int(mr.get("sorry_count")),
                "axioms": mr_ax,
            })

    all_mr_ax = list(dict.fromkeys(a for mr in main_results for a in mr["axioms"]))
    axioms = list(dict.fromkeys([*top_axioms, *all_mr_ax]))
    extra_axioms = [a for a in axioms if a not in STANDARD_LEAN_AXIOMS]

    models: list[str] = []
    seen_models: set[str] = set()
    for meth in automation.get("methods") or []:
        if not isinstance(meth, dict):
            continue
        for mod in meth.get("models") or []:
            ms = S.clean(str(mod))
            if ms and ms not in seen_models:
                seen_models.add(ms)
                models.append(ms)

    per_target: dict[str, dict[str, Any]] = {}
    for src in doc.get("sources") or []:
        if not isinstance(src, dict):
            continue
        title = S.clean(str(src.get("title") or ""))
        ident = S.clean(str(src.get("id") or src.get("url") or ""))
        raw = f"{title} ({ident})".strip() if title and ident else (title or ident)
        tid, _, _ = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=raw)
        rel = _yaml_source_relation(S.clean(str(src.get("relationship") or "")), role, tid)
        if not tid or rel != "formalizes":
            continue
        entry_meta: dict[str, Any] = {}
        if loc := S.clean(str(src.get("location") or src.get("coverage") or "")):
            entry_meta["location"] = loc
        if sfile := S.clean(str(src.get("file") or "")).lstrip("/"):
            entry_meta["file"] = sfile
        raw_decls = src.get("declarations") or src.get("goal_titles")
        if isinstance(raw_decls, list):
            decls = [S.clean(str(d)) for d in raw_decls if S.clean(str(d))]
            if decls:
                entry_meta["declarations"] = decls[:8]
        if sa := S.clean(str(src.get("audit_url") or "")):
            if sa.startswith(("https://", "http://")):
                entry_meta["audit_url"] = sa
        if endorse := S.clean(str(src.get("author_endorsement") or "")):
            entry_meta["author_endorsement"] = endorse
        if entry_meta:
            per_target[tid] = entry_meta

    audit_url = S.clean(str(review.get("audit_url") or status.get("audit_url") or proj.get("audit_url") or ""))
    if not audit_url.startswith(("https://", "http://")):
        audit_url = ""

    # Strictly verified only when: not statement-only, 0 sorries (repo-level or every main_result),
    # standard axioms only (across both repo-level and main_results), AND backed by comparator or
    # explicit human/author review (never agent-reviewed alone).
    axioms_clean = bool(axioms) and not extra_axioms
    mr_sorries_ok = all(mr["sorry_count"] in (0, None) for mr in main_results)
    mr_explicit_zero = bool(main_results) and all(mr["sorry_count"] == 0 for mr in main_results)
    sorries_ok = (sorry_count == 0 or (sorry_count is None and mr_explicit_zero)) and sorry_in_defs in (0, None) and mr_sorries_ok
    effective_sorry_count = 0 if (sorry_count is None and mr_explicit_zero) else sorry_count
    reviewed_or_comp = has_comparator or (review_status.lower() in HUMAN_REVIEW_STATUSES)
    verified_by_yaml = (role not in STATEMENT_ONLY_ROLES) and sorries_ok and axioms_clean and reviewed_or_comp

    return {
        "project_name": S.clean(str(proj.get("name") or "")),
        "role": role,
        "sorry_count": effective_sorry_count,
        "sorry_in_definitions": sorry_in_defs,
        "axioms": axioms,
        "extra_axioms": extra_axioms,
        "has_comparator": has_comparator,
        "main_results": main_results,
        "review_status": review_status,
        "models": models,
        "audit_url": audit_url,
        "per_target": per_target,
        "verified_by_yaml": verified_by_yaml,
    }


def parse_formalization_yaml_refs(text: str, *, evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts source papers from mathlib-initiative formalization.yaml."""
    try:
        doc = _safe_yaml_load(text) or {}
    except Exception:
        return []
    if not isinstance(doc, dict):
        return []
    repo = doc.get("repository") if isinstance(doc.get("repository"), dict) else {}
    role = S.clean(str(repo.get("role") or "")).lower()
    out: list[dict[str, Any]] = []
    for src in doc.get("sources") or []:
        if not isinstance(src, dict):
            continue
        title = S.clean(str(src.get("title") or ""))
        ident = S.clean(str(src.get("id") or src.get("url") or ""))
        if not title and not ident:
            continue
        raw = f"{title} ({ident})".strip() if title and ident else (title or ident)
        tid, turl, doi = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=raw)
        doi = doi or CC.normalize_doi(ident) or CC.normalize_doi(turl)
        raw_rel = S.clean(str(src.get("relationship") or ""))
        relation = _yaml_source_relation(raw_rel, role, tid)
        parsed = {k: str(src[k]) for k in ("title", "id", "type", "url", "relationship", "location", "file", "audit_url", "author_endorsement") if src.get(k)}
        if doi:
            parsed["doi"] = doi
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": raw[:1200],
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": relation,
            "extractor": "formalization_yaml",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


_README_STOP_SECTION_RE = re.compile(
    r"(?im)^#{1,3}\s+(?:references|bibliography|related\s+work|prior\s+work|citations(?:\s+&\s+downstream)?|"
    r"downstream\s+use|acknowledg(?:e)?ments?|license|building|installation|how\s+to\s+build)\b"
)
_README_FORMALIZES_RE = re.compile(
    r"\b(?:lean\s*4?\s+(?:formali[sz]ation|proof|verification)\s+(?:of|for)|"
    r"(?:this|the)\s+(?:formali[sz]ation|repository|project)\s+(?:accompanies|formali[sz]es|proves|verifies)|"
    r"formali[sz]es\s+(?:the\s+)?(?:main\s+)?(?:results?|theorems?|proofs?|paper|conjecture|construction)|"
    r"proves\s+(?:the\s+)?(?:main\s+)?(?:results?|theorems?)\s+of|"
    r"machine[- ]checked\s+(?:lean\s*4?\s+)?(?:formali[sz]ation|proof)\s+of)\b",
    re.I,
)
_INLINE_HEXAGON_RE = re.compile(r"\b(?:hexagon[:\s]+|hexagon\s+preprint\s+)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
_PAPER_TARGET_PREFIXES = ("arxiv/", "hexagon/", "openai-math/", "anthropic-science/", "aixiv-online/", "doi/")


def extract_readme_formalizes(
    text: str,
    *,
    is_lean_repo: bool,
    evidence_url: str = "",
    max_targets: int = 4,
) -> list[dict[str, Any]]:
    """Extracts primary formalized paper target(s) from a single-paper Lean repo/subproject README lead."""
    if not is_lean_repo or not text:
        return []
    m_stop = _README_STOP_SECTION_RE.search(text)
    lead = (text[: m_stop.start()] if m_stop else text)[:3500]
    if not _README_FORMALIZES_RE.search(lead):
        return []

    raw_urls = [CC.clean_url(u) for u in CC.URL_RE.findall(lead)]
    inline_arxiv = [f"https://arxiv.org/abs/{CC.strip_ver(am[1])}" for am in CC.ARXIV_RE.finditer(lead)]
    inline_hex = [f"https://hexagonmath.org/abs/{hm[1]}" for hm in _INLINE_HEXAGON_RE.finditer(lead)]

    found: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()
    for u in dict.fromkeys(x for x in (*raw_urls, *inline_arxiv, *inline_hex) if x):
        tid, turl, doi = CC.canonical_target(url=u, raw_text=u)
        if not tid or not tid.startswith(_PAPER_TARGET_PREFIXES):
            continue
        if tid in SKIP_FORMALIZE_TARGETS or tid in seen:
            continue
        seen.add(tid)
        found.append((tid, turl or u, doi))

    if not found or len(found) > max_targets:
        return []

    out: list[dict[str, Any]] = []
    for tid, turl, doi in found:
        parsed: dict[str, Any] = {"url": turl, "relationship": "formalizes"}
        if doi:
            parsed["doi"] = doi
        if evidence_url:
            parsed["evidence_url"] = evidence_url
        out.append({
            "raw_text": turl,
            "parsed": parsed,
            "target_id": tid,
            "target_url": turl,
            "relation": "formalizes",
            "extractor": "readme_formalization",
            **({"evidence_url": evidence_url} if evidence_url else {}),
        })
    return out


def parse_pyproject_deps(text: str, citing_id: str, self_repo: str = "", evidence_url: str = "") -> list[dict[str, Any]]:
    """Extracts git URL dependencies and named scientific packages from pyproject.toml."""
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

    def add_url(url: str, pkg: str = "") -> None:
        clean_u = url.strip().removeprefix("git+").split("@", 1)[0].split("#", 1)[0].rstrip("/").removesuffix(".git")
        gh = CC.github_repo(clean_u)
        if not gh or gh == self_repo.lower() or gh in seen:
            return
        seen.add(gh)
        tid, turl, _ = CC.canonical_target(url=clean_u, raw_text=clean_u)
        if tid == citing_id:
            return
        out.append({
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"pyproject.toml dependency {pkg or gh}: {clean_u}"[:1200],
            "parsed": {"package_name": pkg.lower(), "url": clean_u, "manifest": "pyproject.toml", **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": tid, "target_url": turl or clean_u,
            "relation": "uses", "extractor": "manifest_dep", "evidence_url": evidence_url,
        })

    def add_pkg(spec: str, *, allow_named: bool = True) -> None:
        if "github.com/" in spec:
            if gm := re.search(r"(?:git\+)?(https?://github\.com/[^\s;,\"']+)", spec):
                add_url(gm[1], re.split(r"[\s@\[<>=!~;]", spec, maxsplit=1)[0].strip())
                return
        if not allow_named:
            return
        name = re.split(r"[\s\[<>=!~;@]", spec.strip(), maxsplit=1)[0].strip().lower().replace("_", "-")
        if (
            not name or len(name) < 4
            or name in CC.GENERIC_REPO_NAMES
            or name in CC.PYTHON_STD_ECOSYSTEM_PKGS
            or name in self_names
            or f"pkg:{name}" in seen
        ):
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
                allow_named = str(grp).strip().lower() not in CC.DEV_OPTIONAL_GROUPS
                if isinstance(vals, list):
                    for s in vals:
                        if isinstance(s, str):
                            add_pkg(s, allow_named=allow_named)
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
            "citing_id": citing_id, "ref_index": len(out),
            "raw_text": f"{manifest_name} dependency: {u}"[:400],
            "parsed": {"url": u, "manifest": manifest_name, **({"evidence_url": evidence_url} if evidence_url else {})},
            "target_id": tid, "target_url": turl or u,
            "relation": "uses", "extractor": "manifest_dep", "evidence_url": evidence_url,
        })
    return out


def parse_reproduction_manifest(text: str, citing_id: str, manifest_url: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parses reproduction.yaml / mission.yaml into (record_references[], structured reproduction rows[])."""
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
