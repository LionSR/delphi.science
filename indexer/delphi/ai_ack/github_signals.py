"""GitHub repository signals for AI acknowledgement extraction (READMEs, formalization.yaml, commits, bots)."""

from __future__ import annotations

import re
import urllib.parse
from collections import Counter
from typing import Any

import delphi.core as CC
import delphi.sources as S
from delphi.manifests.formalization import parse_formalization_yaml_meta
from delphi.sources.base import today as today_iso

from .cache import ai_cache, cache_root
from .catalog import (
    MODEL_BY_ID,
    ids_to_providers_and_labels,
    match_free_text_models,
    normalize_declared_models,
    prune_subsumed_model_ids,
)
from .extract import extract_from_plain_text, markdown_to_sections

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


def github_repo_exact_case(url: str) -> str:
    """Preserves original owner/repo case so sha256 cache lookups hit .cache/citations/github-files."""
    m = GH_CASE_RE.search(url or "")
    return m.group(1) if m else ""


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
                for bucket, root in (("github-files", cache_root()), ("gh-readme", ai_cache())):
                    txt = CC.cached_text(url, bucket, cache_root=root, offline=True) or ""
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


def github_slugs(*urls: str) -> list[str]:
    """The owner/repo each URL names, as written and in lower case: the cache may hold either."""
    return [slug for url in urls if (exact := github_repo_exact_case(url)) for slug in (exact, exact.lower())]


def read_repository(
    slugs: list[str], *, branches: tuple[str, ...] = ("main", "master"), subdir: str = "", allow_fetch: bool
) -> tuple[list[tuple[str, str]], str, dict[str, Any] | None]:
    """The sections of a repository's documents, the URL of the first one, and what its formalization.yaml declares."""
    sections: list[tuple[str, str]] = []
    readme_url = ""
    declared: dict[str, Any] | None = None
    for text, url in cached_github_texts(slugs, branches=branches, subdir=subdir, allow_fetch=allow_fetch):
        if url.lower().endswith("/formalization.yaml"):
            declared = declared or extract_formalization_yaml_ai(text, url=url)
            continue
        readme_url = readme_url or url
        sections.extend(markdown_to_sections(text))
    return sections, readme_url, declared


def _cached_github_api_json(api_url: str, bucket: str, *, allow_network: bool) -> Any:
    return CC.cached_json(api_url, bucket, timeout=15, cache_root=ai_cache(), user_agent=S.USER_AGENT, offline=not allow_network)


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
