#!/usr/bin/env python3
"""Extract evidence-level AI collaboration history from linked GitHub repositories.

    python3 indexer/ai_collaborations.py LionSR/CertifiedGaps --dry-run --json
    python3 indexer/ai_collaborations.py LionSR/CertifiedGaps --record-id app/APP-261217-0000
    python3 indexer/ai_collaborations.py --all-linked --max-repos 5 --refresh
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import time
import urllib.parse
from typing import Any

import citation_common as CC
import store
from delphi.ai_ack.cache import ai_cache
from delphi.ai_ack.catalog import MODEL_BY_ID, match_free_text_models
from delphi.ai_ack.registries import GITHUB_AI_BOT_MODELS
from delphi.core.identity import norm_gh_repo

EXTRACTOR = "github-ai-collaboration-v1"
AI_ATTRIBUTION_RE = re.compile(
    r"\b(?:ai\s+(?:disclosure|usage|attribution)|work\s+by|generated\s+(?:by|with)|"
    r"(?:prepared|implemented|written|developed|coded|reviewed|verified|checked|integrated|merged)\s+[^.;\n]{0,100}\b(?:by|with|using|via)|"
    r"by\s+(?:an?\s+)?[\w .-]{0,50}\bagent|co-authored-by|ai-assisted-by)\b",
    re.I,
)
ROLE_REVIEW_RE = re.compile(r"\b(?:re-?checked|reviewed|verification|verified|audited|audit)\b", re.I)
ROLE_INTEGRATION_RE = re.compile(r"\b(?:integrat\w*|merged|merge)\b", re.I)
ROLE_PREPARED_RE = re.compile(r"\b(?:prepared|work\s+by|generated|implemented|written|developed|coded|authored)\b", re.I)
TRAILER_RE = re.compile(r"^\s*(?:co-authored-by|ai-assisted-by|generated-by)\s*:\s*(.+?)\s*$", re.I | re.M)
BRANCH_TOOLS = {
    "codex": "codex",
    "claude-code": "claude-code",
    "cursor": "cursor",
    "antigravity": "antigravity",
    "copilot": "github-copilot",
    "github-copilot": "github-copilot",
}


def clean_excerpt(text: str, limit: int = 900) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip().strip("*_ ")
    return cleaned[:limit].rstrip() + ("…" if len(cleaned) > limit else "")


def contribution_role(text: str, default: str = "contributed") -> str:
    if ROLE_REVIEW_RE.search(text):
        return "reviewed"
    if ROLE_INTEGRATION_RE.search(text):
        return "integrated"
    if ROLE_PREPARED_RE.search(text):
        return "prepared"
    return default


def event_key(event: dict[str, Any]) -> str:
    identity = "\0".join([
        event["repository"].lower(), event["evidence_kind"], event["source_ref"], event["role"],
        event["model_id"], ",".join(event["tool_ids"]), event["agent_label"],
    ])
    return hashlib.sha256(identity.encode()).hexdigest()[:32]


def make_event(
    repo: str,
    *,
    evidence_kind: str,
    source_ref: str,
    evidence_url: str,
    role: str,
    contributor: str = "",
    disclosed_at: str | None = None,
    raw_evidence: str,
    model_id: str = "",
    tool_ids: list[str] | None = None,
    agent_label: str = "",
) -> dict[str, Any]:
    tools = tool_ids or []
    if not agent_label:
        agent_label = MODEL_BY_ID[model_id]["label"] if model_id else MODEL_BY_ID[tools[0]]["label"]
    level = "exact_model" if model_id and MODEL_BY_ID[model_id].get("version") else "model_family" if model_id else "tool_only"
    event = {
        "repository": repo,
        "model_id": model_id,
        "tool_ids": tools,
        "agent_label": agent_label,
        "role": role,
        "contributor": contributor,
        "evidence_url": evidence_url,
        "evidence_kind": evidence_kind,
        "evidence_level": level,
        "source_ref": source_ref,
        "disclosed_at": disclosed_at or None,
        "raw_evidence": clean_excerpt(raw_evidence),
        "extractor": EXTRACTOR,
    }
    event["evidence_key"] = event_key(event)
    return event


def events_from_disclosure(
    text: str,
    repo: str,
    *,
    evidence_kind: str,
    source_ref: str,
    evidence_url: str,
    contributor: str = "",
    disclosed_at: str | None = None,
    default_role: str = "contributed",
) -> list[dict[str, Any]]:
    _, model_ids, _ = match_free_text_models(text, force_ai_ctx=True)
    models = [mid for mid in model_ids if MODEL_BY_ID[mid]["kind"] == "model"]
    tools = [mid for mid in model_ids if MODEL_BY_ID[mid]["kind"] == "harness"]
    role = contribution_role(text, default_role)
    if models:
        return [make_event(
            repo, evidence_kind=evidence_kind, source_ref=source_ref, evidence_url=evidence_url,
            role=role, contributor=contributor, disclosed_at=disclosed_at, raw_evidence=text,
            model_id=model_id, tool_ids=tools,
        ) for model_id in models]
    if tools:
        return [make_event(
            repo, evidence_kind=evidence_kind, source_ref=source_ref, evidence_url=evidence_url,
            role=role, contributor=contributor, disclosed_at=disclosed_at, raw_evidence=text,
            tool_ids=[tool_id],
        ) for tool_id in tools]
    return []


def parse_pull_request(pr: dict[str, Any], repo: str) -> list[dict[str, Any]]:
    number = int(pr["number"])
    url = str(pr.get("html_url") or f"https://github.com/{repo}/pull/{number}")
    contributor = str((pr.get("user") or {}).get("login") or "")
    disclosed_at = pr.get("merged_at") or pr.get("created_at") or pr.get("updated_at")
    body = str(pr.get("body") or "").replace("\r\n", "\n")
    events: list[dict[str, Any]] = []
    for index, paragraph in enumerate(re.split(r"\n\s*\n", body)):
        excerpt = clean_excerpt(paragraph, 1600)
        if not excerpt or not AI_ATTRIBUTION_RE.search(excerpt):
            continue
        events.extend(events_from_disclosure(
            excerpt, repo, evidence_kind="pr_body", source_ref=f"{number}:{index}", evidence_url=url,
            contributor=contributor, disclosed_at=disclosed_at,
        ))

    events = [
        event for event in events
        if event["model_id"] or not any(
            other["model_id"] and other["role"] == event["role"]
            and set(event["tool_ids"]) & set(other["tool_ids"])
            for other in events
        )
    ]

    head = str((pr.get("head") or {}).get("ref") or "")
    first_segment = head.split("/", 1)[0].lower()
    if tool_id := BRANCH_TOOLS.get(first_segment):
        branch_text = f"Head branch: {head}"
        branch_role = contribution_role(str(pr.get("title") or ""), "contributed")
        already_present = any(tool_id in e["tool_ids"] and e["role"] == branch_role for e in events)
        if not already_present:
            events.append(make_event(
                repo, evidence_kind="branch", source_ref=f"{number}:branch", evidence_url=url,
                role=branch_role, contributor=contributor, disclosed_at=disclosed_at,
                raw_evidence=branch_text, tool_ids=[tool_id],
            ))
    return events


def parse_commit(commit: dict[str, Any], repo: str) -> list[dict[str, Any]]:
    sha = str(commit.get("sha") or "")
    message = str((commit.get("commit") or {}).get("message") or "")
    url = str(commit.get("html_url") or f"https://github.com/{repo}/commit/{sha}")
    author = (commit.get("commit") or {}).get("author") or {}
    disclosed_at = author.get("date") or ((commit.get("commit") or {}).get("committer") or {}).get("date")
    contributor = str((commit.get("author") or {}).get("login") or author.get("name") or "")
    events: list[dict[str, Any]] = []
    for index, match in enumerate(TRAILER_RE.finditer(message)):
        trailer = match.group(0).strip()
        value = match.group(1).strip()
        identity = value
        if email := re.search(r"<([^>]+)>", value):
            identity = email.group(1).split("@", 1)[0]
        identity = re.sub(r"^\d+\+", "", identity.strip().lower())
        if tool_id := GITHUB_AI_BOT_MODELS.get(identity):
            events.append(make_event(
                repo, evidence_kind="commit_trailer", source_ref=f"{sha}:{index}", evidence_url=url,
                role="contributed", contributor=contributor, disclosed_at=disclosed_at,
                raw_evidence=trailer, tool_ids=[tool_id],
            ))
            continue
        events.extend(events_from_disclosure(
            trailer, repo, evidence_kind="commit_trailer", source_ref=f"{sha}:{index}", evidence_url=url,
            contributor=contributor, disclosed_at=disclosed_at,
        ))
    return events


def parse_history(document: str, repo: str, evidence_url: str) -> list[dict[str, Any]]:
    match = re.search(r"(?im)^##\s+History\s*$([\s\S]*?)(?=^##\s+|\Z)", document)
    if not match:
        return []
    history = match.group(1).strip()
    if not history:
        return []
    subsections = list(re.finditer(r"(?im)^###\s+(.+?)\s*$", history))
    chunks: list[tuple[str, str]] = []
    if subsections:
        for index, heading in enumerate(subsections):
            end = subsections[index + 1].start() if index + 1 < len(subsections) else len(history)
            chunks.append((heading.group(1), history[heading.start():end].strip()))
    else:
        chunks = [("History", history)]
    events: list[dict[str, Any]] = []
    for index, (name, text) in enumerate(chunks):
        disclosed = re.search(r"\b20\d{2}-\d{2}-\d{2}\b", text)
        events.extend(events_from_disclosure(
            text, repo, evidence_kind="history", source_ref=f"{index}:{name}", evidence_url=evidence_url,
            disclosed_at=disclosed.group(0) if disclosed else None,
        ))
    return events


def record_repositories(row: dict[str, Any]) -> set[str]:
    urls = [row.get("url"), row.get("repo")]
    repositories = row.get("repositories") or []
    if isinstance(repositories, list):
        for link in repositories:
            if isinstance(link, dict):
                urls.append(link.get("url"))
            elif isinstance(link, str):
                urls.append(link)
    found = set()
    for url in urls:
        if slug := norm_gh_repo(str(url or "")):
            found.add(slug.lower())
    return found


def linked_repositories(repo_filter: str = "") -> dict[str, list[str]]:
    rows = store.conn().execute(
        """SELECT id, url, coalesce(record->>'repo', '') AS repo,
                  coalesce(record->'repositories', '[]'::jsonb) AS repositories
           FROM open_index.records
           WHERE NOT gone AND (url LIKE '%github.com/%' OR record->>'repo' LIKE '%github.com/%'
                               OR (record->'repositories')::text LIKE '%github.com/%')"""
    ).fetchall()
    wanted = repo_filter.lower()
    linked: dict[str, list[str]] = {}
    for record_id, url, repo, repositories in rows:
        slugs = record_repositories({"url": url, "repo": repo, "repositories": repositories})
        for slug in slugs:
            if not wanted or slug == wanted:
                linked.setdefault(slug, []).append(record_id)
    return {repo: sorted(set(ids)) for repo, ids in linked.items()}


def github_json(path: str, bucket: str, refresh: bool) -> Any:
    return CC.cached_json(
        f"https://api.github.com{path}", bucket, timeout=20, refresh=refresh,
        cache_root=ai_cache(), user_agent="delphi-ai-collaborations/1.0",
    )


def scan_repository(
    repo: str,
    *,
    max_prs: int = 100,
    max_commits: int = 100,
    include_history: bool = True,
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], list[str], dict[str, int]]:
    quoted_repo = "/".join(urllib.parse.quote(part, safe="") for part in repo.split("/"))
    pr_count = min(max(max_prs, 1), 100)
    pulls = github_json(
        f"/repos/{quoted_repo}/pulls?state=all&sort=updated&direction=desc&per_page={pr_count}",
        "ai-collaboration-pulls", refresh,
    )
    if not isinstance(pulls, list):
        raise RuntimeError(f"GitHub returned no pull-request list for {repo}")
    events = [event for pr in pulls if isinstance(pr, dict) for event in parse_pull_request(pr, repo)]
    refreshed_kinds = ["pr_body", "branch"]
    counts = {"prs": len(pulls), "commits": 0}

    if max_commits > 0:
        commit_count = min(max_commits, 100)
        commits = github_json(
            f"/repos/{quoted_repo}/commits?per_page={commit_count}", "ai-collaboration-commits", refresh,
        )
        if isinstance(commits, list):
            events.extend(event for commit in commits if isinstance(commit, dict) for event in parse_commit(commit, repo))
            refreshed_kinds.append("commit_trailer")
            counts["commits"] = len(commits)

    if include_history:
        document = github_json(f"/repos/{quoted_repo}/contents/AGENTS.md", "ai-collaboration-history", refresh)
        if isinstance(document, dict) and document.get("content"):
            try:
                markdown = base64.b64decode(str(document["content"])).decode("utf-8", "replace")
            except (ValueError, TypeError):
                markdown = ""
            url = str(document.get("html_url") or f"https://github.com/{repo}/blob/HEAD/AGENTS.md")
            events.extend(parse_history(markdown, repo, url))
            refreshed_kinds.append("history")

    unique = {event["evidence_key"]: event for event in events}
    return sorted(unique.values(), key=lambda e: (e["disclosed_at"] or "", e["evidence_key"]), reverse=True), refreshed_kinds, counts


def persist_events(repo: str, record_ids: list[str], events: list[dict[str, Any]], refreshed_kinds: list[str], counts: dict[str, int]) -> int:
    if not record_ids:
        raise ValueError(f"no Delphi records link to {repo}")
    connection = store.conn()
    written = 0
    with connection.transaction():
        with connection.cursor() as cur:
            cur.execute(
                """DELETE FROM open_index.record_ai_collaborators
                   WHERE record_id = ANY(%s) AND repository = %s AND extractor = %s AND evidence_kind = ANY(%s)""",
                [record_ids, repo, EXTRACTOR, refreshed_kinds],
            )
            for record_id in record_ids:
                for event in events:
                    cur.execute(
                        """INSERT INTO open_index.record_ai_collaborators
                             (record_id, evidence_key, repository, model_id, tool_ids, agent_label, role, contributor,
                              evidence_url, evidence_kind, evidence_level, source_ref, disclosed_at, raw_evidence, extractor, synced_at)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                           ON CONFLICT (record_id, evidence_key) DO UPDATE SET
                             model_id = excluded.model_id, tool_ids = excluded.tool_ids, agent_label = excluded.agent_label,
                             role = excluded.role, contributor = excluded.contributor, evidence_url = excluded.evidence_url,
                             evidence_kind = excluded.evidence_kind, evidence_level = excluded.evidence_level,
                             source_ref = excluded.source_ref, disclosed_at = excluded.disclosed_at,
                             raw_evidence = excluded.raw_evidence, extractor = excluded.extractor, synced_at = now()""",
                        [record_id, event["evidence_key"], repo, event["model_id"], event["tool_ids"], event["agent_label"],
                         event["role"], event["contributor"], event["evidence_url"], event["evidence_kind"],
                         event["evidence_level"], event["source_ref"], event["disclosed_at"], event["raw_evidence"], EXTRACTOR],
                    )
                    written += 1
            cur.execute(
                """INSERT INTO open_index.ai_repository_scans (repository, last_scanned_at, prs_scanned, commits_scanned)
                   VALUES (%s, now(), %s, %s) ON CONFLICT (repository) DO UPDATE SET
                     last_scanned_at = now(), prs_scanned = excluded.prs_scanned, commits_scanned = excluded.commits_scanned""",
                [repo, counts["prs"], counts["commits"]],
            )
    return written


def candidate_repositories(linked: dict[str, list[str]], limit: int) -> list[str]:
    if len(linked) <= limit:
        return sorted(linked)
    placeholders = ",".join(["%s"] * len(linked))
    rows = store.conn().execute(
        f"SELECT repository, last_scanned_at FROM open_index.ai_repository_scans WHERE repository IN ({placeholders})",
        list(linked),
    ).fetchall()
    scanned = {repository.lower(): scanned_at for repository, scanned_at in rows}
    return sorted(linked, key=lambda repo: (scanned.get(repo) is not None, scanned.get(repo), repo))[:limit]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", nargs="?", help="GitHub owner/repository; omit with --all-linked")
    parser.add_argument("--record-id", action="append", default=[], help="record to mark; repeatable, otherwise discovered from repository links")
    parser.add_argument("--all-linked", action="store_true", help="scan repositories linked from any live Delphi record")
    parser.add_argument("--max-repos", type=int, default=5)
    parser.add_argument("--max-prs", type=int, default=100)
    parser.add_argument("--max-commits", type=int, default=100)
    parser.add_argument("--skip-history", action="store_true")
    parser.add_argument("--refresh", action="store_true", help="refresh GitHub responses instead of using the persistent cache")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.repo and not args.all_linked:
        parser.error("give owner/repository or --all-linked")
    if args.repo and args.all_linked:
        parser.error("owner/repository and --all-linked are mutually exclusive")
    repo = norm_gh_repo(args.repo or "") if args.repo else ""
    if args.repo and not repo:
        parser.error("invalid GitHub owner/repository")
    repo = (repo or "").lower()
    CC.GH_TOKEN = CC.github_token()

    linked = linked_repositories(repo) if not args.dry_run or args.record_id else {}
    if repo:
        targets = {repo: sorted(set(args.record_id or linked.get(repo) or []))}
    else:
        targets = {slug: linked[slug] for slug in candidate_repositories(linked, max(args.max_repos, 1))}
    if not targets:
        raise SystemExit("no linked GitHub repositories found")

    total = 0
    for index, (slug, record_ids) in enumerate(targets.items()):
        if index:
            time.sleep(0.25)
        events, refreshed_kinds, counts = scan_repository(
            slug, max_prs=args.max_prs, max_commits=args.max_commits,
            include_history=not args.skip_history, refresh=args.refresh,
        )
        print(f"{slug}: {counts['prs']} PRs, {counts['commits']} commits, {len(events)} evidence events"
              + (f", {len(record_ids)} linked records" if record_ids else ""))
        if args.json:
            print(json.dumps({"repository": slug, "records": record_ids, "events": events}, indent=2, ensure_ascii=False))
        else:
            for event in events:
                tools = f" via {', '.join(MODEL_BY_ID[t]['label'] for t in event['tool_ids'])}" if event["tool_ids"] else ""
                print(f"  {event['agent_label']}{tools} — {event['role']} — {event['evidence_level']} — {event['evidence_url']}")
        if not args.dry_run:
            total += persist_events(slug, record_ids, events, refreshed_kinds, counts)
    if not args.dry_run:
        print(f"Stored {total} record-level evidence rows.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError) as err:
        raise SystemExit(str(err))
