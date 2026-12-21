"""Reverse dependent and citation discovery for repository-backed records (GitHub Code Search, OpenAlex, Zenodo)."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import delphi.common as CC
import delphi.db.store as store
import delphi.manifests as RP
import delphi.sources as S
from delphi.citations.repo_extract import is_notice_path
from delphi.citations.resolver import Resolver, load_resolver

_GH_SEARCH_LAST = 0.0

_openalex_citing_key = CC.openalex_citing_key
_openalex_authors = CC.openalex_authors
_openalex_abstract = CC.openalex_abstract


def _facade() -> Any:
    mod = sys.modules.get("repo_citations")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    if main_file and Path(str(main_file)).name == "repo_citations.py":
        return main_mod
    return None


def gh_code_search(query: str, *, per_page: int = 30, refresh: bool = False) -> list[dict[str, Any]]:
    """Cached, rate-limited GitHub Code Search API query (requires GITHUB_TOKEN / GH_TOKEN / gh auth)."""
    global _GH_SEARCH_LAST
    key = hashlib.sha256(f"{query}|{per_page}".encode()).hexdigest()[:24]
    path = CC.facade_attr("citations", "CACHE", CC.CACHE) / "gh-code-search" / f"{key}.json"
    if not refresh and path.exists() and (time.time() - path.stat().st_mtime < 86400):
        try:
            return json.loads(path.read_text()).get("items") or []
        except json.JSONDecodeError:
            pass
    tok = CC.facade_attr("citations", "GH_TOKEN", None) or CC.GH_TOKEN
    if not tok:
        return []
    # GitHub Code Search allows ~10 requests/minute for authenticated users: pace safely at 6.5s.
    wait = 6.5 - (time.time() - _GH_SEARCH_LAST)
    if wait > 0:
        time.sleep(wait)
    url = "https://api.github.com/search/code?" + urllib.parse.urlencode({"q": query, "per_page": per_page})
    headers = {
        "User-Agent": "delphi-citations/1.0",
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {tok}",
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


def _call_gh_code_search(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    fac = _facade()
    fn = getattr(fac, "gh_code_search", None) if fac is not None else None
    if fn is not None and fn is not gh_code_search:
        return fn(*args, **kwargs)
    return gh_code_search(*args, **kwargs)


def _repo_metadata(owner_repo: str) -> dict[str, Any]:
    return CC.facade_attr("citations", "cached_json", CC.cached_json)(f"https://api.github.com/repos/{owner_repo}", "github-meta") or {}


def _owner_display(login: str) -> str:
    if not login:
        return ""
    u = CC.facade_attr("citations", "cached_json", CC.cached_json)(f"https://api.github.com/users/{login}", "github-users") or {}
    return S.clean(str(u.get("name") or login))


def _resolve_citing_repo(
    citing_repo: str,
    resolver: Resolver,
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
    resolver: Resolver,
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
        items = _call_gh_code_search(f'"{target_repo}" {qualifier}', refresh=refresh)
        for it in items:
            repo_obj = it.get("repository") or {}
            crepo = repo_obj.get("full_name") or ""
            path = it.get("path") or ""
            if not crepo or crepo.lower() == target_low or repo_obj.get("fork") or CC.is_catalog_repo(crepo, path):
                continue
            meta = _repo_metadata(crepo)
            if meta.get("fork"):
                continue
            branch = meta.get("default_branch") or "main"
            content = CC.facade_attr("citations", "cached_text", CC.cached_text)(f"https://raw.githubusercontent.com/{crepo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""
            if not content:
                continue
            if path.endswith("lake-manifest.json"):
                parsed = RP.parse_lake_manifest_refs(content, self_repo=crepo)
                matched = [p for p in parsed if (p["parsed"].get("repo") or "").lower() == target_low]
                if not matched:
                    continue
                is_trans = bool(matched[0]["parsed"].get("inherited"))
                ctx = f"{'Transitive' if is_trans else 'Pinned'} Lake dependency in {path}"
                _record_edge(crepo, "uses", "gh_lake_manifest", ctx, path, branch, 1.0)
            else:
                parsed = RP.parse_lakefile_refs(content, self_repo=crepo)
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
        items = _call_gh_code_search(f'"{target_repo}" {qualifier}', refresh=refresh)
        for it in items:
            repo_obj = it.get("repository") or {}
            crepo = repo_obj.get("full_name") or ""
            path = it.get("path") or ""
            if not crepo or crepo.lower() == target_low or repo_obj.get("fork") or CC.is_catalog_repo(crepo, path):
                continue
            if extractor == "gh_notice" and not is_notice_path(path):
                continue
            meta = _repo_metadata(crepo)
            if meta.get("fork"):
                continue
            branch = meta.get("default_branch") or "main"
            content = CC.facade_attr("citations", "cached_text", CC.cached_text)(f"https://raw.githubusercontent.com/{crepo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""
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
            items = _call_gh_code_search(f'"{target_repo}" {qualifier}', refresh=refresh)
            seen_in_tier: set[str] = set()
            for it in items:
                repo_obj = it.get("repository") or {}
                crepo = repo_obj.get("full_name") or ""
                path = it.get("path") or ""
                if (not crepo or crepo.lower() == target_low or crepo.lower() in seen_in_tier
                        or repo_obj.get("fork") or CC.is_catalog_repo(crepo, path)):
                    continue
                # Skip if already captured with stronger Tier 1/2 evidence for this repo.
                if any(r == crepo.lower() for r, _ in edges):
                    continue
                meta = _repo_metadata(crepo)
                if meta.get("fork"):
                    continue
                branch = meta.get("default_branch") or "main"
                content = CC.facade_attr("citations", "cached_text", CC.cached_text)(f"https://raw.githubusercontent.com/{crepo}/{branch}/{urllib.parse.quote(path)}", "github-files") or ""
                if f"github.com/{target_low}" not in content.lower() and target_low not in content.lower():
                    continue
                seen_in_tier.add(crepo.lower())
                _record_edge(crepo, rel, extractor, f"{verb} {path}", path, branch, 0.92)

    return list(edges.values())


def _date_before_repo(pub_date: str | None, repo_created: str | None) -> bool:
    """True if a citing work's publication date precedes repo creation by > 30 days (impossible citation)."""
    p = S.iso_date(pub_date)
    r = S.iso_date(repo_created)
    if not p or not r:
        return False
    try:
        return dt.date.fromisoformat(p) < dt.date.fromisoformat(r) - dt.timedelta(days=30)
    except ValueError:
        return False


def discover_openalex_and_zenodo(
    target_id: str,
    target_repo: str,
    resolver: Resolver,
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

    def _is_self_archive(title: str, _authors: str, ckey: str, dest_id: str) -> bool:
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
        if not ckey or _is_self_archive(title, authors, ckey, dest_id) or CC.SPAM_TITLE_RE.search(title):
            return
        if check_date and _date_before_repo(pub_date, repo_created):
            return
        if (dest_id, ckey) in edges:
            return
        nt = CC.norm_title(title)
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
            meta = CC.facade_attr("citations", "cached_json", CC.cached_json)(CC.openalex_work_url(doi), "openalex-work", timeout=12)
            if not isinstance(meta, dict) or not meta.get("id"):
                continue
            wid = str(meta["id"]).rsplit("/", 1)[-1]
            if not meta.get("cited_by_count"):
                continue
            cdata = CC.facade_attr("citations", "cached_json", CC.cached_json)(CC.openalex_works_url({"filter": f"cites:{wid}", "per-page": 50}), "openalex-cites", timeout=15) or {}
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
        distinctive = CC.is_distinctive_repo_name(repo_name)
        name_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(repo_name)}(?![A-Za-z0-9_-])") if distinctive else None
        oa_queries: list[tuple[str, str, bool]] = [(f'"{target_repo}"', f"Mentions {target_repo} (OpenAlex)", True)]
        if distinctive:
            oa_queries.append((f'"{repo_name}"', f"Cites {repo_name} (OpenAlex)", False))
        for q, ctx, require_slug in oa_queries:
            data = CC.facade_attr("citations", "cached_json", CC.cached_json)(CC.openalex_works_url({"search": q, "per-page": 15}), "openalex", timeout=15) or {}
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
        distinctive = CC.is_distinctive_repo_name(repo_name)
        name_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(repo_name)}(?![A-Za-z0-9_-])") if distinctive else None
        z_queries: list[tuple[str, str, bool]] = [(f'"{target_repo}"', f"References {target_repo} (Zenodo)", True)]
        if distinctive:
            z_queries.append((f'"{repo_name}"', f"Cites {repo_name} (Zenodo)", False))
        for q, ctx, require_slug in z_queries:
            url = "https://zenodo.org/api/records?" + urllib.parse.urlencode({"q": q, "size": 15, "sort": "mostrecent"})
            raw = CC.facade_attr("citations", "cached_bytes", CC.cached_bytes)(url, "zenodo-search", timeout=10, retries=1)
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


def upsert_external_citations(rows: list[dict[str, Any]], dry_run: bool) -> int:
    """Upserts discovered citation edges (including external citing metadata) into open_index.citations."""
    return CC.upsert_citations(rows, mode="external", dry_run=dry_run)


def _build_repo_to_record(resolver: Resolver) -> dict[str, str]:
    """Maps lowercase GitHub 'owner/repo' -> unique indexed Delphi record ID (preferring github/ then palomar/ then app/)."""
    counts: dict[str, list[str]] = {}
    for rid, info in resolver.by_id.items():
        if rid.startswith("formal-conjectures/"):
            continue
        for u in (info.get("url"), (info.get("repo") if "repo" in info else None)):
            if g := CC.norm_gh_repo(u):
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
        if g not in CC.DEDICATED_MONOREPOS and len(uniq) == 1:
            out[g] = uniq[0]
        elif g not in CC.DEDICATED_MONOREPOS and uniq and uniq[0].startswith("github/"):
            out[g] = uniq[0]
    return out


def _enrich_indexed_citing_ids(rows: list[dict[str, Any]], resolver: Resolver) -> None:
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
    tok = CC.facade_attr("citations", "github_token", CC.github_token)()
    CC.GH_TOKEN = tok
    if (c_mod := sys.modules.get("citations")) is not None:
        c_mod.GH_TOKEN = tok
    if not args.skip_github and not tok:
        print("Warning: no GITHUB_TOKEN/gh auth token; skipping GitHub Code Search.", file=sys.stderr)
        args.skip_github = True

    resolver = CC.facade_attr("citations", "load_resolver", load_resolver)(sources=(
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
    for rid, _src, url, rec_json in rows:
        repo = CC.norm_gh_repo((rec_json or {}).get("repo") or url)
        if not repo or CC.is_non_research_infra(repo) or repo.lower() in CC.DEDICATED_MONOREPOS:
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
        cff_text = CC.facade_attr("citations", "cached_text", CC.cached_text)(f"https://raw.githubusercontent.com/{repo}/{branch}/CITATION.cff", "github-files") or ""
        companion, _ = RP.parse_citation_cff_companion_and_refs(cff_text, self_repo=repo) if cff_text else ({}, [])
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
