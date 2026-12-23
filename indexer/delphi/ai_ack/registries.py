"""Per-registry AI acknowledgement extractors across all non-arXiv sources."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from collections import Counter
from typing import Any

import delphi.core as CC
import delphi.sources as S
from delphi.manifests.formalization import parse_formalization_yaml_meta

from .cache import ai_cache, cache_root, today as today_iso
from .catalog import (
    MODEL_BY_ID,
    ids_to_providers_and_labels,
    match_free_text_models,
    normalize_declared_models,
    prune_subsumed_model_ids,
)
from .extract import (
    extract_disclosure_from_sections,
    extract_from_plain_text,
    extract_pdf_ack,
    markdown_to_sections,
)

ML_DOMAINS = frozenset({"cs.CL", "cs.AI", "cs.LG", "cs.IR", "cs.CV", "cs.MA", "cs.SE", "cs.HC", "stat.ML"})
GH_CASE_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/|$)", re.I)
GITHUB_AI_BOT_MODELS = {
    "claude[bot]": "claude-code",
    "claude-code[bot]": "claude-code",
    "anthropic-claude[bot]": "claude-code",
    "codex[bot]": "codex",
    "chatgpt-codex[bot]": "codex",
    "chatgpt-codex-connector[bot]": "codex",
    "copilot[bot]": "github-copilot",
    "copilot-swe-agent[bot]": "github-copilot",
    "github-copilot[bot]": "github-copilot",
    "cursor[bot]": "cursor",
    "cursor-agent[bot]": "cursor",
    "aristotle-harmonic[bot]": "aristotle",
    "aristotle[bot]": "aristotle",
    "gemini-code-assist[bot]": "gemini",
}

_FORMALIZATION_AI_METHODS = frozenset({
    "autonomous",
    "ai-assisted",
    "ai-generated",
    "semi-automated",
    "automated",
    "agentic",
})
_COMMIT_COAUTHOR_RE = re.compile(r"^co-authored-by:\s*(.+)$", re.I)
_COMMIT_AI_TRAILER_RE = re.compile(r"^(?:generated-by|assisted-by|authored-by|ai-model|model|harness|agent):\s*(.+)$", re.I)
_COMMIT_PROVENANCE_LINE_RE = re.compile(
    r"^(?:[-*]\s*)?(?:"
    r"🤖|"
    r"(?:prepared|generated|completed|authored|written|assisted|created|built|proved|formalized|verified)\s+(?:with|by|using|via|from)\b|"
    r"review\s+revisions\s+used\b"
    r")",
    re.I,
)
_COMMIT_INLINE_PROVENANCE_RE = re.compile(
    r"\b(?:prepared|generated|completed|proved|formalized)\s+(?:with|by)\s+"
    r"(?:assistance\s+from\s+)?"
    r"(?:claude|codex|antigravity|gemini|gpt[- ]?[456]|chatgpt|deepseek|aristotle|cursor|copilot|grok|kimi|qwen|muse\s+spark)\b",
    re.I,
)
_AI_COAUTHOR_EMAIL_RE = re.compile(
    r"(?:^(?:noreply|claude|codex|copilot|cursor|aristotle|gemini|antigravity|deepseek)@(?:anthropic\.com|openai\.com|harmonic\.fun|deepseek\.com|cursor\.sh|cursor\.com)|"
    r"(?:claude|codex|copilot|cursor|aristotle|harmonic|gemini|antigravity|deepseek)[^@]*\[bot\]@)",
    re.I,
)
_HUMAN_AMBIGUOUS_COAUTHOR_IDS = frozenset({"claude", "gemini"})

_NONE_FOUND: dict[str, Any] = {
    "ai_disclosure": "none_found",
    "ai_providers": [],
    "ai_model_ids": [],
    "ai_models": [],
}


def _make_payload(
    *,
    disclosure: str,
    providers: list[str] | None = None,
    model_ids: list[str] | None = None,
    models: list[str] | None = None,
    source: str = "",
    section: str = "",
    quote: str = "",
    url: str = "",
    extracted_at: str = "",
    max_models: int = 16,
) -> dict[str, Any]:
    ack = {k: v for k, v in {
        "source": source,
        "section": section,
        "quote": quote,
        "url": url,
        "extracted_at": extracted_at,
    }.items() if v}
    payload: dict[str, Any] = {
        "ai_disclosure": disclosure,
        "ai_providers": list(providers or []),
        "ai_model_ids": list(model_ids or [])[:max_models],
        "ai_models": list(models or [])[:max_models],
    }
    if ack:
        payload["ai_acknowledgement"] = ack
    return payload


def github_repo_exact_case(url: str) -> str:
    """Preserves original owner/repo case so sha256 cache lookups hit .cache/citations/github-files."""
    m = GH_CASE_RE.search(url or "")
    return m.group(1) if m else ""


def hexagon_tool_strings(work: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for t in work.get("tools") or []:
        if not isinstance(t, dict):
            continue
        name = S.clean(t.get("name") or "")
        version = S.clean(t.get("version") or "")
        provider = S.clean(t.get("provider") or "")
        if not name or name.lower() == "lean":
            continue
        label = " ".join(p for p in (name, version) if p)
        if provider and provider.lower() not in label.lower() and provider.lower() not in ("lean", "python", "other", "unknown"):
            label = f"{provider} {label}"
        out.append(label)
    return out


def _read_json_cache_dir(bucket: str) -> list[dict[str, Any]]:
    cache_dir = cache_root() / bucket
    if not cache_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for p in cache_dir.iterdir():
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_bytes())
        except Exception:
            continue
        if isinstance(data, dict):
            items.append(data)
    return items


def extract_hexagon_cached_map() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for data in _read_json_cache_dir("hexagon"):
        work = data.get("work")
        if isinstance(work, dict) and work.get("identifier"):
            out[str(work["identifier"])] = work
    return out


def extract_palomar_cached_map() -> dict[str, dict[str, Any]]:
    return {str(data["id"]): data for data in _read_json_cache_dir("palomar") if data.get("id")}


def cached_github_texts(
    repo_slugs: list[str],
    *,
    branches: tuple[str, ...] = ("main", "master"),
    subdir: str = "",
    allow_fetch: bool = False,
) -> list[tuple[str, str]]:
    """Returns (content, raw_url) pairs from .cache/citations/github-files (exact & lowercase case, branches, subdirs)."""
    found: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    fnames = ("README.md", "readme.md", "formalization.yaml", "AGENTS.md", "CLAUDE.md")
    paths = [f"{subdir.strip('/')}/{f}" for f in fnames] + list(fnames) if subdir.strip("/") else list(fnames)

    for slug in dict.fromkeys(s for s in repo_slugs if s and "/" in s):
        for branch in dict.fromkeys(b for b in branches if b):
            for path in paths:
                url = f"https://raw.githubusercontent.com/{slug}/{branch}/{urllib.parse.quote(path)}"
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
                for bucket_dir in (cache_root() / "github-files", ai_cache() / "gh-readme"):
                    cached = bucket_dir / key
                    if cached.exists():
                        raw = cached.read_bytes()
                        if raw == b"__404__":
                            continue
                        txt = raw.decode("utf-8", "replace")
                        if txt.strip():
                            found.append((txt, url))
                            break
    if not found and allow_fetch and repo_slugs:
        slug = repo_slugs[0]
        for branch in ("main", "master"):
            for fname in ("README.md", "AGENTS.md", "formalization.yaml"):
                url = f"https://raw.githubusercontent.com/{slug}/{branch}/{fname}"
                raw = CC.cached_bytes(url, "gh-readme", timeout=15, retries=1, cache_root=ai_cache(), user_agent=S.USER_AGENT)
                if raw:
                    txt = raw.decode("utf-8", "replace")
                    if txt.strip():
                        found.append((txt, url))
            if found:
                break
    return found


def _cached_github_api_json(api_url: str, bucket: str, *, allow_network: bool) -> Any:
    if allow_network:
        return CC.cached_json(
            api_url,
            bucket,
            timeout=15,
            cache_root=ai_cache(),
            user_agent=S.USER_AGENT,
        )
    key = hashlib.sha256(api_url.encode("utf-8")).hexdigest()[:24]
    cached = ai_cache() / bucket / key
    try:
        return json.loads(cached.read_bytes()) if cached.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def extract_formalization_yaml_ai(text: str, *, url: str = "") -> dict[str, Any] | None:
    """Extracts structured AI model/authorship declarations from a repository's `formalization.yaml`."""
    meta = parse_formalization_yaml_meta(text)
    if not meta:
        return None
    provs, mids, labels = normalize_declared_models(meta.get("models") or [])
    notes = str(meta.get("automation_notes") or "").strip()
    if notes:
        note_hit = extract_from_plain_text(notes, section="formalization.yaml", require_usage=False)
        if note_hit:
            provs, mids, labels = ids_to_providers_and_labels([*mids, *note_hit["ai_model_ids"]])
    method = str(meta.get("automation_method") or "").strip().lower()
    review_status = str(meta.get("review_status") or "").strip().lower()
    decl_ai = bool(provs or method in _FORMALIZATION_AI_METHODS or review_status == "agent-reviewed")
    if not decl_ai:
        return None
    if not provs:
        provs = ["other"]

    quote_parts: list[str] = []
    if method:
        quote_parts.append(f"automation.method={method}")
    if review_status == "agent-reviewed":
        quote_parts.append("review.status=agent-reviewed")
    if labels:
        quote_parts.append("models: " + ", ".join(labels))
    quote = "; ".join(quote_parts)
    if notes:
        quote = f"{quote}. {notes}" if quote else notes
    return {
        "ai_providers": provs,
        "ai_model_ids": mids,
        "ai_models": labels,
        "ai_acknowledgement": {
            "source": "formalization_yaml",
            "section": "formalization.yaml",
            "quote": quote[:520],
            "url": url,
            "extracted_at": today_iso(),
        },
    }


def extract_commit_message_ai_models(message: str) -> list[str]:
    """Extracts canonical AI model/harness IDs from provenance trailers and attribution footers in one commit message."""
    if not message:
        return []
    found: list[str] = []
    for raw_line in message.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if m_co := _COMMIT_COAUTHOR_RE.match(line):
            body = m_co.group(1).strip()
            email_m = re.search(r"<([^>]+)>", body)
            email = email_m.group(1).strip() if email_m else ""
            name = (body[: email_m.start()] if email_m else body).strip()
            bot_mid = GITHUB_AI_BOT_MODELS.get(name.lower())
            if bot_mid:
                found.append(bot_mid)
                continue
            has_ai_email = bool(email and _AI_COAUTHOR_EMAIL_RE.search(email))
            if has_ai_email:
                _, mids, _ = match_free_text_models(name, force_ai_ctx=True)
                if not mids and "[bot]@" in email.lower():
                    _, mids, _ = match_free_text_models(email.split("@", 1)[0], force_ai_ctx=True)
                found.extend(mids)
            else:
                _, mids, _ = match_free_text_models(name, force_ai_ctx=True)
                found.extend(mid for mid in mids if mid not in _HUMAN_AMBIGUOUS_COAUTHOR_IDS)
            continue

        if m_tr := _COMMIT_AI_TRAILER_RE.match(line):
            val = m_tr.group(1).strip()
            _, mids, _ = normalize_declared_models([val])
            if not mids:
                _, mids, _ = match_free_text_models(val, force_ai_ctx=True)
            found.extend(mids)
            continue

        if _COMMIT_PROVENANCE_LINE_RE.match(line) or _COMMIT_INLINE_PROVENANCE_RE.search(line):
            _, mids, _ = match_free_text_models(line, force_ai_ctx=True)
            found.extend(mids)

    return prune_subsumed_model_ids(found)


def github_ai_commit_models(
    repo_slugs: list[str],
    *,
    allow_network: bool,
    sha: str = "",
    path: str = "",
) -> dict[str, Any] | None:
    """Scans recent GitHub commits for AI bot authors, Co-Authored-By trailers, and attribution footers."""
    seen: set[str] = set()
    clean_sha = sha.strip()
    clean_path = path.strip("/")
    params: list[tuple[str, str]] = [("per_page", "100")]
    if clean_sha:
        params.append(("sha", clean_sha))
    if clean_path:
        params.append(("path", clean_path))
    query = urllib.parse.urlencode(params)

    for slug in repo_slugs:
        if not slug or slug.lower() in seen:
            continue
        seen.add(slug.lower())
        api_url = f"https://api.github.com/repos/{slug}/commits?{query}"
        data = _cached_github_api_json(api_url, "gh-commits", allow_network=allow_network)
        if not isinstance(data, list) or not data:
            continue

        counts: Counter[str] = Counter()
        attributed = 0
        total = 0
        for item in data:
            if not isinstance(item, dict):
                continue
            commit_obj = item.get("commit")
            if not isinstance(commit_obj, dict):
                continue
            total += 1
            commit_mids: list[str] = []
            for acct_key in ("author", "committer"):
                acct = item.get(acct_key)
                if isinstance(acct, dict):
                    login = str(acct.get("login") or "").lower()
                    if bot_mid := GITHUB_AI_BOT_MODELS.get(login):
                        commit_mids.append(bot_mid)
            commit_mids.extend(extract_commit_message_ai_models(str(commit_obj.get("message") or "")))
            unique_mids = prune_subsumed_model_ids(commit_mids)
            if unique_mids:
                attributed += 1
                for mid in unique_mids:
                    counts[mid] += 1

        if not counts:
            continue
        ordered_mids = [mid for mid, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        pruned_mids = prune_subsumed_model_ids(ordered_mids)
        # Preserve frequency order in the summary quote using only pruned canonical IDs.
        quote_parts = [
            f"{MODEL_BY_ID[mid]['label']} ({counts[mid]})"
            for mid in sorted(pruned_mids, key=lambda m: (-counts[m], m))[:10]
        ]
        if clean_sha and clean_path:
            commits_url = f"https://github.com/{slug}/commits/{urllib.parse.quote(clean_sha)}/{urllib.parse.quote(clean_path)}"
        elif clean_sha:
            commits_url = f"https://github.com/{slug}/commits/{urllib.parse.quote(clean_sha)}"
        else:
            commits_url = f"https://github.com/{slug}/commits"
        return {
            "ai_model_ids": pruned_mids,
            "ai_acknowledgement": {
                "source": "github_commits",
                "section": "GitHub commits",
                "quote": f"AI models and harnesses attributed in recent commits ({attributed} of {total}): " + ", ".join(quote_parts) + ".",
                "url": commits_url,
                "extracted_at": today_iso(),
            },
        }
    return None


def github_ai_coauthors(
    repo_slugs: list[str],
    *,
    allow_network: bool,
) -> dict[str, Any] | None:
    """Finds recognized AI coding assistants among a repository's GitHub Bot contributors."""
    seen: set[str] = set()
    for slug in repo_slugs:
        if not slug or slug.lower() in seen:
            continue
        seen.add(slug.lower())
        api_url = f"https://api.github.com/repos/{slug}/contributors?per_page=100"
        data = _cached_github_api_json(api_url, "gh-contributors", allow_network=allow_network)
        if not isinstance(data, list):
            continue

        found: list[tuple[str, str, int]] = []
        for contributor in data:
            if not isinstance(contributor, dict) or contributor.get("type") != "Bot":
                continue
            login = str(contributor.get("login") or "")
            model_id = GITHUB_AI_BOT_MODELS.get(login.lower())
            if not model_id:
                continue
            contributions = contributor.get("contributions")
            found.append((login, model_id, contributions if isinstance(contributions, int) else 0))
        if not found:
            continue

        details = []
        for login, model_id, contributions in found:
            label = MODEL_BY_ID[model_id]["label"]
            noun = "contribution" if contributions == 1 else "contributions"
            count = f", {contributions} {noun}" if contributions else ""
            details.append(f"{login} ({label}{count})")
        return {
            "ai_model_ids": [model_id for _, model_id, _ in found],
            "ai_acknowledgement": {
                "source": "github_contributors",
                "section": "GitHub contributors",
                "quote": "AI coding assistants with GitHub Bot contributor accounts: " + "; ".join(details) + ".",
                "url": f"https://github.com/{slug}/graphs/contributors",
                "extracted_at": today_iso(),
            },
        }
    return None


def _extract_hexagon(
    rec: dict[str, Any],
    key: str,
    *,
    hex_cache: dict[str, dict[str, Any]],
    allow_network: bool,
    today: str,
) -> dict[str, Any] | None:
    work = hex_cache.get(key)
    if work is None and allow_network:
        data = CC.cached_json(
            f"https://hexagonmath.org/api/v1/works/{urllib.parse.quote(key)}",
            "hexagon-api",
            timeout=15,
            cache_root=ai_cache(),
            user_agent=S.USER_AGENT,
        )
        if isinstance(data, dict) and isinstance(data.get("work"), dict):
            work = data["work"]
    raw_tools = [*(hexagon_tool_strings(work) if work else []), *(str(m) for m in (rec.get("ai_models") or []))]
    provs, mids, labels = normalize_declared_models(raw_tools)

    quote = ""
    ack_src = "hexagon_tools" if provs else ""
    section = "Hexagon declared tools" if provs else ""
    if work and work.get("provenance"):
        prov_text = str(work["provenance"])
        add_m = re.search(r"Additional\s+provenance:\s*(.*)", prov_text, re.S | re.I)
        focus = add_m.group(1).strip() if add_m else prov_text
        ext = extract_from_plain_text(focus, section="Hexagon provenance", require_usage=False)
        if ext:
            provs, mids, labels = ids_to_providers_and_labels([*mids, *ext["ai_model_ids"]])
            quote = ext["quote"]
            section = "Hexagon provenance"
            ack_src = "hexagon_provenance"
        elif provs and add_m and len(add_m.group(1).strip()) >= 20:
            quote = add_m.group(1).strip()[:520]
            section = "Hexagon provenance"
    if not provs and rec.get("summary"):
        ext = extract_from_plain_text(str(rec["summary"]), section="Abstract", require_usage=True)
        if ext:
            provs, mids, labels = ext["ai_providers"], ext["ai_model_ids"], ext["ai_models"]
            quote = ext["quote"]
            section = "Abstract"
            ack_src = "metadata"

    if provs:
        return _make_payload(
            disclosure="declared",
            providers=provs,
            model_ids=mids,
            models=labels,
            source=ack_src or "hexagon_tools",
            section=section or "Hexagon tools",
            quote=quote,
            url=str(rec.get("url") or ""),
            extracted_at=today,
        )

    if not (work and work.get("provenance")):
        if rec.get("origin") == "ai-generated":
            return _make_payload(
                disclosure="declared",
                providers=["other"],
                source="hexagon_provenance",
                section="Hexagon authorship declaration",
                quote="Declared as AI-assisted or AI-generated on Hexagon.",
                url=str(rec.get("url") or ""),
                extracted_at=today,
            )
        return None
    prov_raw = str(work["provenance"])
    add_m = re.search(r"Additional\s+provenance:\s*(.*)", prov_raw, re.S | re.I)
    focus = add_m.group(1).strip() if add_m else prov_raw
    decl_ai = bool(
        rec.get("origin") == "ai-generated"
        or re.search(
            r"Text\s+declaration:\s*(?:Primarily\s+AI-generated|A\s+mix\s+of\s+human-written\s+and\s+AI-generated)",
            prov_raw,
            re.I,
        )
    )
    discl = extract_disclosure_from_sections(
        [("AI Disclosure" if decl_ai else "Hexagon provenance", focus)],
        allow_body_fallback=True,
    )
    if decl_ai:
        quote_text = (discl.get("quote") if discl and discl.get("ai_disclosure") == "declared" else "") or focus[:520]
        return _make_payload(
            disclosure="declared",
            providers=["other"],
            source="hexagon_provenance",
            section="Hexagon provenance",
            quote=quote_text,
            url=str(rec.get("url") or ""),
            extracted_at=today,
        )
    if discl and discl["ai_disclosure"] in ("explicit_none", "declared"):
        return _make_payload(
            disclosure=discl["ai_disclosure"],
            providers=discl["ai_providers"],
            source="hexagon_provenance",
            section="Hexagon provenance",
            quote=discl["quote"],
            url=str(rec.get("url") or ""),
            extracted_at=today,
        )
    return dict(_NONE_FOUND)


def _extract_aixiv_online(
    rec: dict[str, Any],
    key: str,
    *,
    allow_network: bool,
    fetch_readmes: bool,
    today: str,
) -> dict[str, Any] | None:
    raw_models = [str(m) for m in (rec.get("ai_models") or [])]
    proc_notes: list[tuple[str, str]] = []
    slugs: list[str] = []
    if allow_network:
        adata = CC.cached_json(
            f"https://aixiv.online/api/v1/papers/{urllib.parse.quote(key)}",
            "aixiv-api",
            timeout=15,
            cache_root=ai_cache(),
            user_agent=S.USER_AGENT,
        )
        if isinstance(adata, dict):
            proc = adata.get("ai_process") if isinstance(adata.get("ai_process"), dict) else {}
            if proc.get("models"):
                raw_models.extend(x.strip() for x in str(proc["models"]).split(",") if x.strip())
            for k_note in ("summary", "description", "notes", "workflow", "harness"):
                if proc.get(k_note):
                    proc_notes.append(("aiXiv AI process", str(proc[k_note])))
            repo_obj = adata.get("repository") if isinstance(adata.get("repository"), dict) else {}
            if exact := github_repo_exact_case(str(repo_obj.get("url") or "")):
                slugs.extend([exact, exact.lower()])
    if exact := github_repo_exact_case(str(rec.get("repo") or "")):
        slugs.extend([exact, exact.lower()])

    provs, mids, labels = normalize_declared_models(raw_models)
    readme_url = ""
    yaml_hit: dict[str, Any] | None = None
    for md, rurl in cached_github_texts(slugs, allow_fetch=(allow_network and fetch_readmes)):
        if rurl.lower().endswith("/formalization.yaml"):
            if yaml_hit is None:
                yaml_hit = extract_formalization_yaml_ai(md, url=rurl)
            continue
        if not readme_url:
            readme_url = rurl
        proc_notes.extend(markdown_to_sections(md))
    if rec.get("summary"):
        proc_notes.append(("Abstract", str(rec["summary"])))

    hit = extract_disclosure_from_sections(proc_notes, is_ml_paper=False, allow_body_fallback=True) if proc_notes else None
    declared_hit = hit is not None and hit["ai_disclosure"] == "declared"
    commit_hit = github_ai_commit_models(slugs, allow_network=allow_network) if slugs else None
    combined_mids = [
        *mids,
        *(hit["ai_model_ids"] if declared_hit else []),
        *((yaml_hit or {}).get("ai_model_ids") or []),
        *((commit_hit or {}).get("ai_model_ids") or []),
    ]
    provs, mids, labels = ids_to_providers_and_labels(combined_mids)
    if not provs and declared_hit:
        provs = hit["ai_providers"]
    elif not provs and yaml_hit:
        provs = yaml_hit["ai_providers"]

    url = str(rec.get("url") or f"https://aixiv.online/abs/{key}")
    if provs:
        if not declared_hit:
            chosen = commit_hit or yaml_hit
            if chosen:
                ack = chosen["ai_acknowledgement"]
                return _make_payload(
                    disclosure="declared",
                    providers=provs,
                    model_ids=mids,
                    models=labels,
                    source=ack["source"],
                    section=ack["section"],
                    quote=ack["quote"],
                    url=ack["url"],
                    extracted_at=ack["extracted_at"],
                )
        return _make_payload(
            disclosure="declared",
            providers=provs,
            model_ids=mids,
            models=labels,
            source="aixiv_process" if not readme_url else "readme",
            section=hit["section"] if declared_hit else "aiXiv.online AI process",
            quote=str(hit.get("quote") or "") if declared_hit else "",
            url=url,
            extracted_at=today,
        )
    if rec.get("origin") == "ai-generated":
        return _make_payload(
            disclosure="declared",
            providers=["other"],
            source="venue",
            section="aiXiv.online submission",
            quote="Declared as AI-assisted or AI-authored on aiXiv.online.",
            url=url,
            extracted_at=today,
        )
    return None


def _extract_openai_math(rec: dict[str, Any], *, today: str) -> dict[str, Any]:
    return _make_payload(
        disclosure="declared",
        providers=["openai"],
        model_ids=["openai-internal"],
        models=["OpenAI (unnamed)"],
        source="venue",
        section="OpenAI Math repository",
        quote="Mathematical manuscript produced by an unnamed internal OpenAI model (github.com/openai/math).",
        url=str(rec.get("url") or "https://github.com/openai/math"),
        extracted_at=today,
    )


def _extract_yang_mills(rec: dict[str, Any], key: str, *, today: str) -> dict[str, Any] | None:
    authors_low = " ".join(str(a) for a in (rec.get("authors") or [])).lower()
    if "openai" not in authors_low and not key.lower().startswith("openai"):
        return None
    return _make_payload(
        disclosure="declared",
        providers=["openai"],
        model_ids=["openai-internal"],
        models=["OpenAI (unnamed)"],
        source="venue",
        section="Yang–Mills group submission",
        quote="Submitted by OpenAI to the KITP Yang–Mills group repository.",
        url=str(rec.get("url") or ""),
        extracted_at=today,
    )


def _extract_anthropic_science(
    rec: dict[str, Any], key: str, *, allow_network: bool, today: str
) -> dict[str, Any]:
    url = str(rec.get("url") or f"https://www.anthropic.com/research/{key}")
    page_html = ""
    hkey = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    cached_web = cache_root() / "web" / hkey
    if cached_web.exists():
        raw_web = cached_web.read_bytes()
        if raw_web != b"__404__":
            page_html = raw_web.decode("utf-8", "replace")
    elif allow_network:
        raw = CC.cached_bytes(url, "anthropic-web", timeout=20, retries=2, cache_root=ai_cache(), user_agent=S.USER_AGENT)
        if raw:
            page_html = raw.decode("utf-8", "replace")
    text_probe = f"{rec.get('title') or ''}. {rec.get('summary') or ''} "
    if page_html:
        body = re.sub(r"<(script|style|nav|header|footer|noscript)\b[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)
        focused = re.search(r"<article\b[^>]*>(.*?)</article>", body, flags=re.S | re.I) or re.search(
            r"<main\b[^>]*>(.*?)</main>", body, flags=re.S | re.I
        )
        text_probe += S.clean(focused.group(1) if focused else body)[:60000]
    # Scan per sentence so an unrelated phrase like "without AI" elsewhere in a long essay
    # does not trigger NEGATION_SENTENCE_RE across the whole article.
    found_mids: list[str] = []
    for sent in re.split(r"(?<=[.!?])\s+", text_probe):
        _, mids, _ = match_free_text_models(sent, force_ai_ctx=True)
        found_mids.extend(mid for mid in mids if MODEL_BY_ID[mid]["provider"] == "anthropic")
    anthropic_mids = found_mids or ["claude"]
    provs, mids, labels = ids_to_providers_and_labels(anthropic_mids)
    return _make_payload(
        disclosure="declared",
        providers=provs,
        model_ids=mids,
        models=labels,
        source="venue",
        section="Anthropic Science",
        quote=S.clean(rec.get("summary") or rec.get("title") or "")[:400],
        url=url,
        extracted_at=today,
        max_models=8,
    )


def _extract_anthropic_crypto_notes(rec: dict[str, Any], *, today: str) -> dict[str, Any]:
    formalized = bool(rec.get("formalized"))
    quote = (
        "Mathematical and cryptographic proof note drafted and formalized in Lean 4 by Claude in anthropics/crypto-notes."
        if formalized
        else "Mathematical and cryptographic proof note drafted by Claude in anthropics/crypto-notes."
    )
    return _make_payload(
        disclosure="declared",
        providers=["anthropic"],
        model_ids=["claude"],
        models=["Claude"],
        source="venue",
        section="Anthropic Crypto Notes",
        quote=quote,
        url=str(rec.get("url") or "https://github.com/anthropics/crypto-notes"),
        extracted_at=today,
    )


def _extract_cogentic(rec: dict[str, Any], *, today: str) -> dict[str, Any]:
    _, mids, _ = normalize_declared_models(rec.get("ai_models") or [])
    mids = [*mids, "cogentic"]
    if not any(MODEL_BY_ID[m]["kind"] == "model" and MODEL_BY_ID[m]["provider"] == "google" for m in mids):
        mids.append("gemini")
    provs, mids, labels = ids_to_providers_and_labels(mids)
    return _make_payload(
        disclosure="declared",
        providers=provs,
        model_ids=mids,
        models=labels,
        source="venue",
        section="Cogentic repository",
        quote=f"Produced by Google's Cogentic proof-discovery harness ({', '.join(labels)}).",
        url=str(rec.get("url") or ""),
        extracted_at=today,
        max_models=8,
    )


def _extract_palomar(
    rec: dict[str, Any],
    key: str,
    *,
    pal_cache: dict[str, dict[str, Any]],
    allow_network: bool,
    fetch_readmes: bool,
    today: str,
) -> dict[str, Any] | None:
    pal = pal_cache.get(key)
    texts: list[tuple[str, str]] = []
    slugs: list[str] = []
    branches: list[str] = ["main", "master"]
    commit_sha = ""
    subdir = ""
    if pal:
        if pal.get("abstract"):
            texts.append(("Palomar abstract", str(pal["abstract"])))
        prov = pal.get("provenance")
        if isinstance(prov, dict):
            for note_key in ("note", "notes", "ai_note", "method", "description"):
                if prov.get(note_key):
                    texts.append(("Palomar provenance", str(prov[note_key])))
        psrc = pal.get("source")
        if isinstance(psrc, dict):
            if repo_val := str(psrc.get("repository") or "").strip():
                exact = github_repo_exact_case(repo_val) or (
                    repo_val.strip("/") if "/" in repo_val and "://" not in repo_val else ""
                )
                if exact:
                    slugs.extend([exact, exact.lower()])
            if psrc.get("commit"):
                commit_sha = str(psrc["commit"]).strip()
                if commit_sha:
                    branches.insert(0, commit_sha)
            if psrc.get("project_path"):
                subdir = str(psrc["project_path"]).strip()
    elif rec.get("summary"):
        texts.append(("Palomar abstract", str(rec["summary"])))

    for field in ("repo", "url"):
        if exact := github_repo_exact_case(str(rec.get(field) or "")):
            slugs.extend([exact, exact.lower()])

    readme_url = ""
    yaml_hit: dict[str, Any] | None = None
    for md, rurl in cached_github_texts(
        slugs, branches=tuple(branches), subdir=subdir, allow_fetch=(allow_network and fetch_readmes)
    ):
        if rurl.lower().endswith("/formalization.yaml"):
            if yaml_hit is None:
                yaml_hit = extract_formalization_yaml_ai(md, url=rurl)
            continue
        if not readme_url:
            readme_url = rurl
        texts.extend((h or "README", b) for h, b in markdown_to_sections(md))

    hit = extract_disclosure_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
    coauthors = github_ai_coauthors(slugs, allow_network=allow_network)
    commit_hit = github_ai_commit_models(slugs, allow_network=allow_network, sha=commit_sha, path=subdir)
    if hit and hit["ai_disclosure"] == "declared":
        provs, mids, labels = ids_to_providers_and_labels([
            *hit["ai_model_ids"],
            *((yaml_hit or {}).get("ai_model_ids") or []),
            *((commit_hit or {}).get("ai_model_ids") or []),
            *((coauthors or {}).get("ai_model_ids") or []),
        ])
        if not provs:
            provs = hit["ai_providers"]
        from_palomar = not readme_url or hit["section"].startswith("Palomar")
        return _make_payload(
            disclosure="declared",
            providers=provs,
            model_ids=mids,
            models=labels,
            source="palomar" if from_palomar else "readme",
            section=hit["section"],
            quote=hit["quote"],
            url=str(rec.get("url") or "") if from_palomar else readme_url,
            extracted_at=today,
        )
    if commit_hit or yaml_hit or coauthors:
        provs, mids, labels = ids_to_providers_and_labels([
            *((yaml_hit or {}).get("ai_model_ids") or []),
            *((commit_hit or {}).get("ai_model_ids") or []),
            *((coauthors or {}).get("ai_model_ids") or []),
        ])
        if not provs and yaml_hit:
            provs = yaml_hit["ai_providers"]
        chosen = commit_hit or yaml_hit or coauthors
        assert chosen is not None
        ack = chosen["ai_acknowledgement"]
        return _make_payload(
            disclosure="declared",
            providers=provs,
            model_ids=mids,
            models=labels,
            source=ack["source"],
            section=ack["section"],
            quote=ack["quote"],
            url=ack["url"],
            extracted_at=ack["extracted_at"],
        )
    if not hit:
        return None
    if hit["ai_disclosure"] == "none_found":
        return dict(_NONE_FOUND) if readme_url else None
    from_palomar = not readme_url or hit["section"].startswith("Palomar")
    return _make_payload(
        disclosure=hit["ai_disclosure"],
        providers=hit["ai_providers"],
        model_ids=hit["ai_model_ids"],
        models=hit["ai_models"],
        source="palomar" if from_palomar else "readme",
        section=hit["section"],
        quote=hit["quote"],
        url=str(rec.get("url") or "") if from_palomar else readme_url,
        extracted_at=today,
    )


CURATED_REPO_AI_DISCLOSURES: dict[str, dict[str, Any]] = {
    "gbdl/ds-frontier": {
        "model_ids": ["gpt-ada"],
        "source": "venue",
        "section": "OpenAI Voyager announcement",
        "quote": "Companion numerical verification and Lean 4 formalization repository for De Luca, Silverstein, and Torroba (arXiv:2612.30255), developed with GPT-Ada.",
        "url": "https://openai.com/index/gpt-ada-physics/",
    },
    "bsafdi/axionmultiphysics": {
        "model_ids": ["claude-opus-5.5", "claude-fable-5.1", "claude-code"],
        "source": "venue",
        "section": "Anthropic Science",
        "quote": "Finite-element simulation and optimization solver for the Cal Axion LC (CAL) dark matter detector, built with Claude Code, Claude Opus 5.5, and Claude Fable 5.1.",
        "url": "https://www.anthropic.com/research/will-claude-discover-dark-matter",
    },
}


def _extract_repo_record(
    rec: dict[str, Any], src: str, *, allow_network: bool, fetch_readmes: bool, today: str
) -> dict[str, Any] | None:
    _, mids, _ = normalize_declared_models(rec.get("ai_models") or [])
    slugs: list[str] = []
    for field in ("repo", "url"):
        if exact := github_repo_exact_case(str(rec.get(field) or "")):
            slugs.extend([exact, exact.lower()])
    low_slug = slugs[-1] if slugs else ""

    if low_slug in CURATED_REPO_AI_DISCLOSURES:
        spec = CURATED_REPO_AI_DISCLOSURES[low_slug]
        provs, cmids, labels = ids_to_providers_and_labels([*mids, *spec["model_ids"]])
        return _make_payload(
            disclosure="declared",
            providers=provs,
            model_ids=cmids,
            models=labels,
            source=spec["source"],
            section=spec["section"],
            quote=spec["quote"],
            url=spec["url"],
            extracted_at=today,
        )

    if src in ("lean", "github"):
        if low_slug.startswith("anthropics/") and not any(MODEL_BY_ID[m]["provider"] == "anthropic" for m in mids):
            mids.append("claude")
        elif low_slug.startswith("google-deepmind/formal-quantum") and not any(MODEL_BY_ID[m]["provider"] == "google" for m in mids):
            mids.append("gemini")

    texts: list[tuple[str, str]] = []
    if rec.get("summary"):
        texts.append(("Description", f"{rec.get('title') or ''}. {rec['summary']}"))
    readme_url = ""
    yaml_hit: dict[str, Any] | None = None
    for md, rurl in cached_github_texts(
        slugs, allow_fetch=(allow_network and (fetch_readmes or src in ("app", "lean")))
    ):
        if rurl.lower().endswith("/formalization.yaml"):
            if yaml_hit is None:
                yaml_hit = extract_formalization_yaml_ai(md, url=rurl)
            continue
        if not readme_url:
            readme_url = rurl
        texts.extend(markdown_to_sections(md))

    hit = extract_disclosure_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
    declared_hit = hit is not None and hit["ai_disclosure"] == "declared"
    if declared_hit:
        mids.extend(hit["ai_model_ids"])
    if yaml_hit:
        mids.extend(yaml_hit["ai_model_ids"])
    commit_hit = github_ai_commit_models(slugs, allow_network=allow_network)
    if commit_hit:
        mids.extend(commit_hit["ai_model_ids"])
    coauthors = github_ai_coauthors(slugs, allow_network=allow_network)
    if coauthors:
        mids.extend(coauthors["ai_model_ids"])
    provs, mids, labels = ids_to_providers_and_labels(mids)
    fallback_url = readme_url or str(rec.get("repo") or rec.get("url") or "")

    if not provs:
        if declared_hit:
            provs = hit["ai_providers"]
        elif yaml_hit:
            provs = yaml_hit["ai_providers"]
        elif hit and hit["ai_disclosure"] == "explicit_none":
            return _make_payload(
                disclosure="explicit_none",
                source="readme" if readme_url else "metadata",
                section=hit["section"],
                quote=hit["quote"],
                url=fallback_url,
                extracted_at=today,
            )
        elif readme_url:
            return dict(_NONE_FOUND)
        else:
            return None

    if not declared_hit:
        chosen = commit_hit or yaml_hit or coauthors
        if chosen:
            ack = chosen["ai_acknowledgement"]
            return _make_payload(
                disclosure="declared",
                providers=provs,
                model_ids=mids,
                models=labels,
                source=ack["source"],
                section=ack["section"],
                quote=ack["quote"],
                url=ack["url"],
                extracted_at=ack["extracted_at"],
            )

    return _make_payload(
        disclosure="declared",
        providers=provs,
        model_ids=mids,
        models=labels,
        source="readme" if (readme_url and declared_hit) else ("venue" if src == "lean" else "metadata"),
        section=hit["section"] if declared_hit else "Repository metadata",
        quote=str(hit.get("quote") or "") if declared_hit else "",
        url=fallback_url,
        extracted_at=today,
    )


def _extract_zenodo(rec: dict[str, Any], key: str, *, allow_network: bool, today: str) -> dict[str, Any] | None:
    texts: list[tuple[str, str]] = []
    if rec.get("summary"):
        texts.append(("Description", str(rec["summary"])))
    zurl = f"https://zenodo.org/api/records/{key}"
    zcached = cache_root() / "zenodo" / hashlib.sha256(zurl.encode("utf-8")).hexdigest()[:24]
    zdata: dict[str, Any] | None = None
    if zcached.exists():
        try:
            raw_z = zcached.read_bytes()
            if raw_z != b"__404__":
                zdata = json.loads(raw_z)
        except Exception:
            zdata = None
    elif allow_network:
        fetched = CC.cached_json(zurl, "zenodo-api", timeout=15, cache_root=ai_cache(), user_agent=S.USER_AGENT)
        if isinstance(fetched, dict):
            zdata = fetched
    pdf_urls: list[str] = []
    if isinstance(zdata, dict):
        meta = zdata.get("metadata") or {}
        if meta.get("description"):
            texts.append(("Zenodo description", S.clean(meta["description"])))
        if meta.get("notes"):
            texts.append(("Acknowledgements", S.clean(meta["notes"])))
        for f in zdata.get("files") or []:
            link = (f.get("links") or {}).get("self") or ""
            if link and str(f.get("key") or "").lower().endswith(".pdf"):
                pdf_urls.append(link)

    hit = extract_disclosure_from_sections(texts, is_ml_paper=False, allow_body_fallback=True)
    src_kind = "metadata"
    inspected_pdf = False
    if not hit or hit["ai_disclosure"] == "none_found":
        for purl in pdf_urls[:2]:
            pcached = cache_root() / "pdf" / hashlib.sha256(purl.encode("utf-8")).hexdigest()[:24]
            if not pcached.exists():
                continue
            praw = pcached.read_bytes()
            if praw == b"__404__":
                continue
            pdf_hit = extract_pdf_ack(praw)
            if pdf_hit is not None:
                inspected_pdf = True
                if pdf_hit["ai_disclosure"] in ("declared", "explicit_none"):
                    hit = pdf_hit
                    src_kind = "pdf"
                    break

    if not hit:
        return None
    if hit["ai_disclosure"] == "none_found":
        return dict(_NONE_FOUND) if inspected_pdf else None
    return _make_payload(
        disclosure=hit["ai_disclosure"],
        providers=hit["ai_providers"],
        model_ids=hit["ai_model_ids"],
        models=hit["ai_models"],
        source=src_kind,
        section=hit["section"],
        quote=hit["quote"],
        url=str(rec.get("url") or ""),
        extracted_at=today,
    )


def extract_for_non_arxiv_record(
    rec: dict[str, Any],
    *,
    hex_cache: dict[str, dict[str, Any]],
    pal_cache: dict[str, dict[str, Any]],
    allow_network: bool = True,
    fetch_readmes: bool = False,
) -> dict[str, Any] | None:
    """Computes {ai_disclosure, ai_providers, ai_model_ids, ai_models, ai_acknowledgement} for any non-arXiv registry."""
    rid = str(rec["id"])
    src = str(rec["source"])
    key = rid.split("/", 1)[1] if "/" in rid else rid
    today = today_iso()

    if src == "hexagon":
        return _extract_hexagon(rec, key, hex_cache=hex_cache, allow_network=allow_network, today=today)
    if src == "aixiv-online":
        return _extract_aixiv_online(rec, key, allow_network=allow_network, fetch_readmes=fetch_readmes, today=today)
    if src == "openai-math":
        return _extract_openai_math(rec, today=today)
    if src == "yang-mills-group":
        return _extract_yang_mills(rec, key, today=today)
    if src == "anthropic-science":
        return _extract_anthropic_science(rec, key, allow_network=allow_network, today=today)
    if src == "anthropic-crypto-notes":
        return _extract_anthropic_crypto_notes(rec, today=today)
    if src == "cogentic":
        return _extract_cogentic(rec, today=today)
    if src == "palomar":
        return _extract_palomar(
            rec, key, pal_cache=pal_cache, allow_network=allow_network, fetch_readmes=fetch_readmes, today=today
        )
    if src in ("lean", "github", "app"):
        return _extract_repo_record(rec, src, allow_network=allow_network, fetch_readmes=fetch_readmes, today=today)
    if src == "zenodo":
        return _extract_zenodo(rec, key, allow_network=allow_network, today=today)
    return None
