"""Evidence that a paper has a Lean formalization, from arXiv text, indexed companion records and repositories."""

from __future__ import annotations

import http.client
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterable

from delphi.core.identity import clean_text
import delphi.core as CC
import delphi.manifests as RP
from delphi.sources.arxiv_search import ArxivHit
from delphi.formal.artifacts import (
    REPO_URL_RE,
    SKIP_OWNERS,
    SKIP_TARGET_IDS,
    STRONG_LEAN_RE,
    _github_raw_url,
    _github_subpath,
    _is_skipped_repo,
    _palomar_entry_url,
    _repo_key,
    _repo_slug,
    extract_artifacts,
)


LANGUAGES_BUCKET = "lean-links-languages"
GRAPHQL_BATCH = 50

# Whether each repository holds Lean code; None when GitHub does not say.
LeanCheck = Callable[[Iterable[str]], dict[str, bool | None]]


def _languages_url(repo: str) -> str:
    return f"https://api.github.com/repos/{repo}/languages"


def _github_is_lean(repo: str) -> bool | None:
    langs = CC.cached_json(_languages_url(repo), LANGUAGES_BUCKET)
    if langs is None:
        return None
    return isinstance(langs, dict) and "Lean" in langs


def _cache_languages(repos: list[str], token: str) -> None:
    """Caches the languages of these repositories from one GraphQL query, as their REST replies would be cached."""
    fields = []
    for i, repo in enumerate(repos):
        owner, name = repo.split("/", 1)
        fields.append(
            f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
            "{ languages(first: 100) { edges { size node { name } } } }"
        )
    payload = CC.github_graphql("query { " + " ".join(fields) + " }", token)
    data = payload.get("data") or {}
    not_found = {err["path"][0] for err in payload.get("errors") or [] if err.get("type") == "NOT_FOUND" and err.get("path")}
    for i, repo in enumerate(repos):
        if f"r{i}" in not_found:
            reply = CC.NOT_FOUND
        elif node := data.get(f"r{i}"):
            reply = json.dumps({e["node"]["name"]: e["size"] for e in node["languages"]["edges"]}).encode()
        else:
            continue
        path = CC.cache_path(_languages_url(repo), LANGUAGES_BUCKET)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(reply)


def github_are_lean(repos: Iterable[str]) -> dict[str, bool | None]:
    """Answers from the cache, filled 50 repositories at a time by GraphQL; REST answers what that leaves out."""
    repos = list(dict.fromkeys(repos))
    if token := CC.active_github_token():
        missing = [r for r in repos if not CC.cache_path(_languages_url(r), LANGUAGES_BUCKET).exists()]
        for start in range(0, len(missing), GRAPHQL_BATCH):
            try:
                _cache_languages(missing[start : start + GRAPHQL_BATCH], token)
            except (OSError, http.client.HTTPException, ValueError) as err:
                print(f"lean-links: GraphQL language lookup failed ({err}); using REST", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(repos, pool.map(_github_is_lean, repos)))


def _lean_by_repo(artifacts: Iterable[dict[str, Any]], lean_check: LeanCheck) -> dict[str, bool | None]:
    """The check's answers for the GitHub repositories among these artifacts, by lowercase name."""
    repos = {a["repo"].lower(): a["repo"] for a in artifacts if a["platform"] == "github" and a["repo"]}
    checked = lean_check(sorted(repos.values())) if repos else {}
    return {key: checked[repo] for key, repo in repos.items()}


def fetch_formalization_yaml(repo: str, evidence_url: str = "") -> str:
    """Fetches cached formalization.yaml from an evidence blob URL, subproject path, repo root, or lean/ folder."""
    urls: list[str] = []
    if evidence_url and evidence_url.rstrip("/").endswith("formalization.yaml"):
        raw = _github_raw_url(evidence_url)
        if raw:
            urls.append(raw)
    elif repo:
        bm = re.match(r"https?://github\.com/[^/]+/[^/]+/(?:tree|blob)/([^/]+)/", (evidence_url or "").strip())
        branch_hint = bm.group(1) if bm else ""
        branches = list(dict.fromkeys(([branch_hint] if branch_hint else []) + ["main", "master"]))
        subpath = _github_subpath(evidence_url)
        if subpath:
            sub_branches = [branch_hint] if branch_hint else ["main", "master"]
            for br in sub_branches:
                urls.append(f"https://raw.githubusercontent.com/{repo}/{br}/{subpath}/formalization.yaml")
            top = subpath.split("/", 1)[0]
            if top != subpath:
                for br in sub_branches:
                    urls.append(f"https://raw.githubusercontent.com/{repo}/{br}/{top}/formalization.yaml")
        # Always retain repo-root and lean/ fallbacks so source-file URLs (e.g. /blob/main/Solution/Basic.lean)
        # still resolve a root formalization.yaml idempotently on subsequent syncs.
        for br in branches:
            urls.append(f"https://raw.githubusercontent.com/{repo}/{br}/formalization.yaml")
        urls.append(f"https://raw.githubusercontent.com/{repo}/{branches[0]}/lean/formalization.yaml")
        if branches[0] != "main":
            urls.append(f"https://raw.githubusercontent.com/{repo}/main/lean/formalization.yaml")
    for u in dict.fromkeys(urls):
        txt = CC.cached_text(u, "lean-links-yaml", timeout=8)
        if txt and ("sources:" in txt or "project:" in txt):
            return txt
    return ""


def comment_evidence(entries: Iterable[ArxivHit], *, lean_check: LeanCheck = github_are_lean) -> list[dict[str, Any]]:
    """Turns arXiv comment/abstract hits into confirmed (target_id, artifact) link candidates.

    A paper that declares its formalization is believed, so only the other repositories are looked up.
    """
    pending: list[tuple[ArxivHit, dict[str, Any], str]] = []
    for e in entries:
        tid = f"arxiv/{e['id']}"
        if tid in SKIP_TARGET_IDS:
            continue
        context = "\n".join(e.get(field) or "" for field in ("title", "comment", "summary"))
        for field in ("comment", "summary"):
            for art in extract_artifacts(e.get(field) or "", e["id"], context=context):
                pending.append((e, art, field))
    lean_by_repo = _lean_by_repo((a for _, a, _ in pending if not a["declared"]), lean_check)
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for e, art, field in pending:
        confirmed = lean_by_repo.get(art["repo"].lower()) if art["platform"] == "github" else None
        if not art["declared"] and (confirmed is False or (confirmed is None and not art["strong"])):
            continue
        tid = f"arxiv/{e['id']}"
        if (tid, art["key"]) in seen:
            continue
        seen.add((tid, art["key"]))
        out.append({
            **art,
            "target_id": tid,
            "evidence": f"arxiv-{field}",
            "evidence_text": clean_text(e.get(field) or "", 300),
            "lean_confirmed": bool(confirmed),
        })
    return out


def companion_formalizes_target(formalizes: Any, target_id: str) -> bool:
    """False only when the companion lists the target with a weaker relation (e.g. Palomar `adapts`)."""
    if not isinstance(formalizes, list):
        return True
    rels = [str(f.get("relationship") or "formalizes") for f in formalizes if isinstance(f, dict) and f.get("record") == target_id]
    return not rels or "formalizes" in rels


def _yaml_hint_url(ev: dict[str, Any]) -> str:
    if ev.get("yaml_url"):
        return str(ev["yaml_url"])
    url = str(ev.get("url") or "")
    return url if _github_subpath(url) else ""


def enrich_yaml_citation_evidence(
    evidence: list[dict[str, Any]],
    *,
    yaml_fetch=fetch_formalization_yaml,
    workers: int = 8,
) -> list[dict[str, Any]]:
    """Validates GitHub/Lean formalization evidence against live formalization.yaml in parallel and upgrades verified ones."""
    keys_to_fetch: list[tuple[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()
    for ev in evidence:
        if ev.get("platform") not in ("github", "lean"):
            continue
        repo = ev.get("repo") or ""
        ev_url = _yaml_hint_url(ev)
        ck = (repo.lower(), ev_url)
        if (repo or ev_url) and ck not in seen_keys:
            seen_keys.add(ck)
            keys_to_fetch.append((repo, ev_url))

    def _load(pair: tuple[str, str]) -> tuple[tuple[str, str], tuple[dict[str, Any], list[dict[str, Any]]]]:
        repo, ev_url = pair
        txt = yaml_fetch(repo, ev_url)
        meta = RP.parse_formalization_yaml_meta(txt) if txt else {}
        refs = RP.parse_formalization_yaml_refs(txt, evidence_url=ev_url) if txt else []
        return (repo.lower(), ev_url), (meta, refs)

    cache: dict[tuple[str, str], tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    if keys_to_fetch:
        if workers <= 1 or len(keys_to_fetch) == 1:
            for pair in keys_to_fetch:
                ck, val = _load(pair)
                cache[ck] = val
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for ck, val in pool.map(_load, keys_to_fetch):
                    cache[ck] = val

    out: list[dict[str, Any]] = []
    for ev in evidence:
        if ev.get("platform") not in ("github", "lean"):
            out.append(ev)
            continue
        repo = ev.get("repo") or ""
        ev_url = _yaml_hint_url(ev)
        ck = (repo.lower(), ev_url)
        meta, refs = cache.get(ck, ({}, []))
        if meta:
            if meta.get("role") in RP.STATEMENT_ONLY_ROLES:
                continue
            tid = ev["target_id"]
            matching_rels = [r["relation"] for r in refs if r.get("target_id") == tid]
            if matching_rels and "formalizes" not in matching_rels:
                continue
            formalizes_tids = {r["target_id"] for r in refs if r.get("relation") == "formalizes" and r.get("target_id")}
            target_confirmed = (
                tid in formalizes_tids
                or (not formalizes_tids and ev.get("evidence") in ("formalizes-citation", "companion-record"))
            )
            ev = dict(ev)
            if meta.get("verified_by_yaml") and target_confirmed:
                ev["checked"] = True
                ev["yaml_verified"] = True
            if meta.get("review_status"):
                ev["review_status"] = meta["review_status"]
            if meta.get("models"):
                ev["models"] = meta["models"]
            if meta.get("extra_axioms"):
                ev["extra_axioms"] = meta["extra_axioms"]
            per_t = (meta.get("per_target") or {}).get(tid) or {}
            if per_t.get("location"):
                ev["location"] = per_t["location"]
            if per_t.get("audit_url") or meta.get("audit_url"):
                ev["audit_url"] = per_t.get("audit_url") or meta.get("audit_url")
            if per_t.get("file") and repo:
                bm = re.search(r"github\.com/[^/]+/[^/]+/(?:tree|blob)/([^/]+)/", str(ev_url or ev.get("url") or ""))
                branch = bm.group(1) if bm else "main"
                ev["url"] = f"https://github.com/{repo}/blob/{branch}/{per_t['file']}"
                ev["artifact_label"] = per_t["file"].rsplit("/", 1)[-1]
            goals = list(per_t.get("declarations") or []) or [
                mr["declaration"] for mr in (meta.get("main_results") or []) if mr.get("declaration")
            ]
            if goals:
                ev["goal_titles"] = goals[:5]
        out.append(ev)
    return out


def _companion_ev(
    tid: str,
    cid: str,
    csrc: str,
    curl: str,
    crepo: str,
    cverified: bool,
    ctitle: str,
    commit: str,
    *,
    evidence: str,
    yaml_url: str = "",
) -> dict[str, Any] | None:
    slug = _repo_slug(crepo or curl).lower()
    if _is_skipped_repo(slug):
        return None
    if csrc == "palomar":
        return {
            "target_id": tid, "platform": "palomar", "repo": _repo_slug(crepo or curl),
            "url": _palomar_entry_url(cid), "key": _repo_key(crepo or curl) or f"palomar:{cid}",
            "source_record_id": cid, "title": clean_text(ctitle, 140), "checked": bool(cverified),
            "evidence": "palomar", "commit": commit, "lean_confirmed": True,
        }
    url = curl if (csrc == "lean" and curl) else (crepo or curl)
    if not url:
        return None
    owner = slug.split("/", 1)[0] if "/" in slug else ""
    if evidence == "formalizes-citation" and owner in SKIP_OWNERS:
        return None
    sub = _github_subpath(url)
    base_key = _repo_key(url) or f"record:{cid}"
    key = f"{base_key}/{sub.lower()}" if (csrc == "lean" and sub) else base_key
    return {
        "target_id": tid,
        "platform": "github" if "github.com" in url else "lean",
        "repo": _repo_slug(url),
        "url": url,
        "key": key,
        "source_record_id": cid,
        "title": clean_text(ctitle, 140),
        "evidence": evidence,
        **({"yaml_url": yaml_url} if yaml_url else {}),
        "lean_confirmed": True,
    }


def non_arxiv_paper_evidence(
    c: Any,
    *,
    lean_check: LeanCheck = github_are_lean,
) -> list[dict[str, Any]]:
    """Scans indexed non-arXiv papers (Hexagon, aiXiv.online, OpenAI Math) for unlinked Lean GitHub repositories."""
    rows = c.execute(
        """
        SELECT id, source, coalesce(title, ''), coalesce(url, ''),
               coalesce(record->>'repo', ''), coalesce(record->>'summary', '')
        FROM open_index.records
        WHERE NOT gone AND NOT formalized
          AND source IN ('hexagon', 'aixiv-online', 'openai-math')
          AND id <> ALL(%s)
          AND (
            coalesce(record->>'repo', '') ILIKE '%%github.com/%%'
            OR (coalesce(record->>'summary', '') ~* '\\yLean\\s*4?\\y' AND coalesce(record->>'summary', '') ILIKE '%%github.com/%%')
            OR coalesce(title, '') ~* '\\yLean\\s*4?\\s+formali[sz]ation\\y'
          )
        """,
        [list(SKIP_TARGET_IDS)],
    ).fetchall()

    pending: list[tuple[str, dict[str, Any], str]] = []
    seen_pending: set[tuple[str, str]] = set()
    for tid, psrc, title, purl, repo_url, summary in rows:
        own_slug = _repo_slug(purl).lower()
        context = f"{title}\n{summary}"
        if repo_url and REPO_URL_RE.search(repo_url):
            m = REPO_URL_RE.search(repo_url)
            slug = _repo_slug(repo_url).lower()
            if m and m.group(2).lower() not in SKIP_OWNERS and not _is_skipped_repo(slug) and slug != own_slug:
                k = (tid, _repo_key(repo_url))
                if k not in seen_pending:
                    seen_pending.add(k)
                    pending.append((
                        tid,
                        {
                            "platform": m.group(1).lower().split(".", 1)[0],
                            "repo": _repo_slug(repo_url),
                            "url": repo_url,
                            "key": _repo_key(repo_url),
                            "strong": bool(STRONG_LEAN_RE.search(context)),
                            "declared": False,
                        },
                        f"{psrc}-repo",
                    ))
        for art in extract_artifacts(summary, "", context=context):
            if own_slug and art["repo"].lower() == own_slug:
                continue
            k = (tid, art["key"])
            if k not in seen_pending:
                seen_pending.add(k)
                pending.append((tid, art, f"{psrc}-summary"))

    lean_by_repo = _lean_by_repo((a for _, a, _ in pending), lean_check)

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for tid, art, ev_kind in pending:
        confirmed = lean_by_repo.get(art["repo"].lower()) if art["platform"] == "github" else None
        # For bare repo fields without Lean mention in text, strictly require GitHub language stats to confirm Lean.
        if ev_kind.endswith("-repo"):
            if confirmed is not True:
                continue
        elif not art.get("declared") and (confirmed is False or (confirmed is None and not art.get("strong"))):
            continue
        if (tid, art["key"]) in seen:
            continue
        seen.add((tid, art["key"]))
        out.append({
            **art,
            "target_id": tid,
            "evidence": ev_kind,
            "lean_confirmed": bool(confirmed),
        })
    return out


def db_evidence(c: Any, *, check_yaml: bool = True) -> list[dict[str, Any]]:
    """Existing companion links: `formalized_by`, `palomar`/`lean` `formalizes[]`, `citations WHERE relation = 'formalizes'`, and `formalizations[]`."""
    out: list[dict[str, Any]] = []

    # 1. Palomar / GitHub / Lean records referenced in `p.record->'formalized_by'`
    rows = c.execute(
        """
        SELECT p.id, comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''), comp.verified,
               comp.title, comp.record->'formalizes', coalesce(comp.record->>'commit', '')
        FROM open_index.records p
        CROSS JOIN LATERAL jsonb_array_elements(
          CASE WHEN jsonb_typeof(p.record->'formalized_by') = 'array' THEN p.record->'formalized_by' ELSE '[]'::jsonb END
        ) b
        JOIN open_index.records comp ON comp.id = b->>'id'
        WHERE p.source = ANY(%s) AND NOT p.gone AND p.id <> ALL(%s) AND p.record ? 'formalized_by'
          AND NOT comp.gone AND comp.source IN ('palomar', 'github', 'lean')
        """,
        [list(CC.PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, cid, csrc, curl, crepo, cverified, ctitle, cforms, commit in rows:
        if not companion_formalizes_target(cforms, tid):
            continue
        ev = _companion_ev(tid, cid, csrc, curl, crepo, cverified, ctitle, commit, evidence="companion-record")
        if ev:
            out.append(ev)

    # 1b. Direct `record->'formalizes'` declarations on Palomar, Lean, and GitHub records (catches entries before `index.py build` populates `formalized_by`).
    rows = c.execute(
        """
        SELECT comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''), comp.verified,
               comp.title, comp.record->'formalizes', coalesce(comp.record->>'commit', '')
        FROM open_index.records comp
        WHERE NOT comp.gone AND comp.source IN ('palomar', 'lean', 'github')
          AND jsonb_typeof(comp.record->'formalizes') = 'array'
          AND jsonb_array_length(comp.record->'formalizes') > 0
        """
    ).fetchall()
    for cid, csrc, curl, crepo, cverified, ctitle, cforms, commit in rows:
        for item in cforms or []:
            if not isinstance(item, dict):
                continue
            rel = str(item.get("relationship") or "formalizes").strip().lower()
            if rel and rel != "formalizes":
                continue
            tid = str(item.get("record") or "").strip()
            if not tid:
                ident = str(item.get("identifier") or item.get("url") or "").strip()
                if ident:
                    resolved, _, _ = CC.canonical_target(url=ident if ident.startswith("http") else None, raw_text=ident)
                    tid = resolved or ""
            if not tid or tid in SKIP_TARGET_IDS or tid.split("/", 1)[0] not in CC.PAPER_SOURCES:
                continue
            ev = _companion_ev(tid, cid, csrc, curl, crepo, cverified, ctitle, commit, evidence="companion-record")
            if ev:
                out.append(ev)

    # 2. `open_index.citations WHERE relation = 'formalizes'` from Palomar, GitHub, and Lean repositories
    rows = c.execute(
        """
        SELECT DISTINCT ON (c.cited_id, c.citing_id)
               c.cited_id, comp.id, comp.source, comp.url, coalesce(comp.record->>'repo', ''),
               comp.verified, comp.title, comp.record->'formalizes',
               coalesce(comp.record->>'commit', ''), coalesce(c.evidence_url, ''), coalesce(c.extractor, '')
        FROM open_index.citations c
        JOIN open_index.records comp ON comp.id = c.citing_id AND NOT comp.gone
        JOIN open_index.records p ON p.id = c.cited_id AND NOT p.gone
        WHERE c.relation = 'formalizes'
          AND comp.source IN ('palomar', 'github', 'lean')
          AND p.source = ANY(%s)
          AND p.id <> ALL(%s)
        ORDER BY c.cited_id, c.citing_id, (c.evidence_url IS NULL), c.extractor
        """,
        [list(CC.PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, cid, csrc, curl, crepo, cverified, ctitle, cforms, commit, ev_url, extractor in rows:
        if not companion_formalizes_target(cforms, tid):
            continue
        ev = _companion_ev(
            tid, cid, csrc, curl, crepo, cverified, ctitle, commit,
            evidence="formalizes-citation",
            yaml_url=ev_url if extractor == "formalization_yaml" else "",
        )
        if ev:
            out.append(ev)

    # 3. Lean repositories attached directly to formalized papers (`repo`, non-Prove2me `formalizations[]`).
    rows = c.execute(
        """
        SELECT p.id, p.source, coalesce(p.url, ''), coalesce(p.record->>'repo', ''),
               CASE WHEN jsonb_typeof(p.record->'formalizations') = 'array' THEN p.record->'formalizations' ELSE '[]'::jsonb END
        FROM open_index.records p
        WHERE p.source = ANY(%s) AND NOT p.gone AND p.formalized AND p.id <> ALL(%s)
        """,
        [list(CC.PAPER_SOURCES), list(SKIP_TARGET_IDS)],
    ).fetchall()
    for tid, psrc, purl, repo, forms in rows:
        own_slug = _repo_slug(purl).lower()
        for url in [repo, *[str(u) for u in forms or []]]:
            if not url or "prove2.me/" in url or "palomar-registry.org" in url or not REPO_URL_RE.search(url):
                continue
            m = REPO_URL_RE.search(url)
            slug = _repo_slug(url).lower()
            if m.group(2).lower() in SKIP_OWNERS or _is_skipped_repo(slug):
                continue
            if own_slug and slug == own_slug and psrc != "arxiv":
                continue
            out.append({
                "target_id": tid, "platform": m.group(1).lower().split(".", 1)[0], "repo": f"{m.group(2)}/{m.group(3)}",
                "url": url, "key": _repo_key(url), "evidence": "record-link", "lean_confirmed": True,
            })

    return enrich_yaml_citation_evidence(out) if check_yaml else out
