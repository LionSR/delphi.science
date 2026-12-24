"""Record projection (`to_item`), `items()` assembly, and static `dist/index.json` build."""

from __future__ import annotations

import datetime as dt
import json
import sys
from collections import Counter
from typing import Any

import delphi.core.schema as schema
import delphi.core.taxonomy as TX
import delphi.sources as S
import delphi.sources.base as SB
from delphi.core.constants import site_file
from delphi.index.common import (
    APP_INDEX,
    CATEGORIES,
    DIST,
    SITE,
    _drop_empty,
    load,
    pick,
    rid,
)
from delphi.index.consolidate import (
    REVIEWED_DUPLICATES,
    consolidate_papers,
    consolidate_repos,
    crosslink,
    one_per_problem,
)
from delphi.index.discuss import disputed, published_reception, reception_state

# Entry fields served as they are; to_item adds id, tags, published, category, subject and problem status.
PASSTHROUGH = (
    "source", "url", "title", "authors", "summary", "domain", "origin", "agent_ready", "citation_cff", "doi", "journal_ref", "published_at",
    "fork_of", "repo_owner", "reproduction_manifest", "mission", "task_report", "gone", "stars", "same_as", "pdf",
    "family", "family_title", "formalized", "withdrawn", "withdrawn_on", "verified", "trust", "ai_models",
    "ai_providers", "ai_model_ids", "ai_disclosure", "ai_acknowledgement", "languages", "code_tools", "languages_by", "repositories",
    "formalizes", "formalizations", "authorship", "human_understanding", "repo", "json",
)
PREFIXES: dict[str, str] = json.loads(site_file("lib/records/prefixes.json").read_text())["prefixes"]
# An X post's text is shown by X's own embed, so it is never served.
X_FIELDS = ("kind", "type", "url", "author", "handle", "date", "added", "stance")


def load_entries() -> list[dict[str, Any]]:
    """APP papers, as the registry publishes them."""
    return SB.get_json(APP_INDEX, max_age=3600)


def repo_key(url: str) -> str:
    return url.lower().rstrip("/")


def app_repos() -> dict[str, str]:
    return {repo_key(e["repo_url"]): e["id"] for e in load_entries()}


def app_entry(p: dict[str, Any]) -> dict[str, Any]:
    """Converts an APP registry paper to an ordinary entry, so to_item handles every source the same way."""
    v = p["versions"][-1]
    return {
        "key": p["id"], "source": "app", "url": f"{SITE}/papers/{p['id']}/", "repo": p["repo_url"],
        "title": v["title"], "authors": [a["name"] for a in v.get("authors", [])], "summary": SB.trim(v.get("paper_summary")),
        "tags": v.get("tags", []), "domain": v.get("domain"), "published": p["versions"][0]["listed_at"],
        "agent_ready": True, "json": f"{SITE}/papers/{p['id']}.json",
    }


def listed_as(entry: dict[str, Any], known: set[str], repos: dict[str, str]) -> str | None:
    """Why this record is already in the index (its own entry, or the APP paper for its repo), or None."""
    if rid(entry) in known:
        return rid(entry)
    app = repos.get(repo_key(entry["url"]))
    return f"APP paper {app}: {SITE}/papers/{app}/" if app else None


def served_link(d: dict[str, Any]) -> dict[str, Any]:
    return pick(d, X_FIELDS) if d.get("kind") == "x" else dict(d)


def to_item(e: dict[str, Any]) -> dict[str, Any] | None:
    """What the site and API serve for one entry; None for entries labelled harmful or merged into another record."""
    r = e.get("review", {})
    if r.get("category") == "harmful" or e.get("merged_into"):
        return None
    if e.get("source") == S.IqoqiOqp.name and e.get("url") and e.get("problem"):
        # Existing catalogue rows are not reinserted by harvest. Backfill on ordinary builds.
        e = S.IqoqiOqp.with_synopsis(e)
    subject = TX.subject_of(e.get("domain"), r.get("subject"))
    if not subject and e.get("problem"):
        from delphi.hygiene.records import _resolve_problem_subject

        subject = _resolve_problem_subject(
            str(e.get("source") or ""),
            str(e.get("domain") or ""),
            title=str(e.get("title") or ""),
            tags=[str(t) for t in (e.get("tags") or [])],
        )
    links = e.get("discussion") or []
    problem = e.get("problem")
    if problem:
        problem = dict(problem)
        if any(d.get("stance") == "solves" for d in links):
            problem["status"] = "solved"
        if isinstance(problem.get("statement"), str) and problem["statement"]:
            problem["statement"] = S.normalize_paragraphs(problem["statement"])
    is_repo = e.get("source") in ("github", "lean") or (e.get("source") == "zenodo" and e.get("domain") == "software")
    is_dataset = e.get("source") == "zenodo" and e.get("domain") == "dataset"
    cat = r.get("category")
    if cat is None or (cat in ("research", "dataset") and is_repo) or (cat in ("research", "library") and is_dataset):
        cat = "library" if is_repo else "dataset" if is_dataset else "research"
    passthrough = {k: e.get(k) for k in PASSTHROUGH}
    if isinstance(passthrough.get("title"), str):
        passthrough["title"] = S.normalize_title(passthrough["title"])
    if isinstance(passthrough.get("summary"), str) and passthrough["summary"]:
        passthrough["summary"] = S.normalize_summary(passthrough["summary"])
    return _drop_empty(
        {
            # Backfills can arrive years after publication. Leave missing publication dates unknown.
            "id": rid(e),
            **passthrough,
            "problem": problem,
            "discussion": [served_link(d) for d in links],
            "disputed": disputed(links) or (problem or {}).get("disputed") or None,
            "reception": published_reception(e),
            "tags": list(dict.fromkeys([*(e.get("tags") or []), *(r.get("tags") or [])]))[:10],
            "published": e.get("published"),
            "category": cat,
            "subject": subject,
            "division": TX.division_of(subject) if subject else None,
        }
    )


def build_listing(e: dict[str, Any]) -> dict[str, Any] | None:
    """A stored listing for the build; reviewed problem aliases still contribute metadata to their canonical record."""
    if e.get("merged_into") and e.get("problem") and any(rid(e) in group for group in REVIEWED_DUPLICATES):
        e = {k: v for k, v in e.items() if k != "merged_into"}
    return to_item(e)


def items(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """APP papers (oldest first), then every other entry, newest first."""
    kept = one_per_problem([it for e in [*map(app_entry, load_entries()), *entries] if (it := build_listing(e))])
    kept = consolidate_repos(kept)
    kept = consolidate_papers(kept)
    crosslink(kept)
    apps = sorted((it for it in kept if it["source"] == "app"), key=lambda it: it.get("published", ""))
    rest = sorted((it for it in kept if it["source"] != "app"), key=lambda it: it.get("published", ""), reverse=True)
    return apps + rest


def dumps(obj: Any) -> str:
    """JSON for the build's files, with any U+FFFD from a source escaped."""
    return json.dumps(obj, ensure_ascii=False).replace("\ufffd", "\\ufffd")


def build() -> int:
    entries = [e for _, e in load()]
    all_items = items(entries)
    if unknown := {it["source"] for it in all_items} - PREFIXES.keys():
        raise SystemExit(f"no prefix for {', '.join(sorted(unknown))}: add it to site/lib/records/prefixes.json (prefixes are never renamed)")
    if bad := [p for it in all_items for p in schema.problems(it, {"$ref": "#/components/schemas/Record"}, it["id"])]:
        raise SystemExit(f"{len(bad)} problems with the Record schema (site/lib/api/openapi.ts; then npm run openapi in site/):\n  " + "\n  ".join(bad[:20]))
    counts = Counter(it["source"] for it in all_items)
    names = {"app": "agenticpapers.app", **{s.name: s.label for s in S.SOURCES}}
    index_obj = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "labels": names,
        "categories": CATEGORIES,
        "taxonomy": TX.as_json(),
        "counts": dict(counts),
        "items": all_items,
    }
    DIST.mkdir(exist_ok=True)
    (DIST / "index.json").write_text(dumps(index_obj))
    TX.write_json()
    print(f"built dist/index.json: {len(all_items)} items " + ", ".join(f"{names.get(k, k)} {v}" for k, v in counts.most_common()))
    if stale := [rid(e) for e in entries if reception_state(e) == "stale"]:
        print(f"{len(stale)} receptions not published, their links changed after they were written: {', '.join(stale)}."
              " Review each again: python3 indexer/index.py reception <id> --reviewed-by <login> (or --text, or --draft)", file=sys.stderr)
    return 0
