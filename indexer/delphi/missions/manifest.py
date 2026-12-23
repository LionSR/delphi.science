"""Core mission manifest parsing, shared text/ref normalization, task cleaning, and OpenAPI schema finalization."""

from __future__ import annotations

import re
from typing import Any

import delphi.core as CC
from delphi.manifests.yaml_util import safe_yaml_dict

VALID_MISSION_KINDS = frozenset({"reproduction", "certification", "formalization", "benchmark", "research"})
_ARXIV_ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})$", re.I)


def _clean(text: Any, limit: int = 0) -> str:
    return CC.clean_text(text, limit)


def _dedup_refs(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicates extracted reference rows by `(target, relation)` and assigns sequential `ref_index` values."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in refs:
        rk = (
            (r.get("target_id") or r.get("target_url") or r.get("raw_text", "")[:120]).lower(),
            r.get("relation") or "reproduces",
        )
        if not rk[0] or rk in seen:
            continue
        seen.add(rk)
        out.append({**r, "ref_index": len(out)})
    return out


def _paper_arxiv_id(raw_arxiv: Any) -> str:
    s = str(raw_arxiv or "").strip()
    if not s:
        return ""
    s = re.sub(r"^arXiv:", "", s, flags=re.I)
    s = re.sub(r"v\d+$", "", s)
    if _ARXIV_ID_RE.match(s):
        return s
    return ""


def _resolve_repo_url(link: str, owner_repo: str, branch: str) -> str:
    s = (link or "").strip()
    if not s:
        return ""
    if re.match(r"^https?://", s, re.I):
        return s
    return f"https://github.com/{owner_repo}/blob/{branch}/{s.lstrip('/')}"


def _paper_id(val: str) -> str:
    """The record id of a paper given as an arXiv number or `doi:...`; anything else as it is."""
    if aid := _paper_arxiv_id(val):
        return f"arxiv/{aid}"
    if val.lower().startswith("doi:"):
        cand, _, _ = CC.canonical_target(doi=val[4:].strip(), raw_text=val)
        return cand or val
    return val


def _clean_reading(raw: Any) -> list[dict[str, str]]:
    """Lecture notes and reviews to read first: a paper, its title and what it covers."""
    out: list[dict[str, str]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not (paper := _paper_id(_clean(item.get("paper"), 160))):
            continue
        entry = {"paper": paper, "title": _clean(item.get("title"), 200), "covers": _clean(item.get("covers"), 240)}
        if all(entry["paper"] != other["paper"] for other in out):
            out.append({k: v for k, v in entry.items() if v})
    return out[:20]


def _clean_task(raw: dict[str, Any]) -> dict[str, Any] | None:
    tid = _clean(raw.get("id") or raw.get("slug") or raw.get("paper") or raw.get("target"), 120)
    if not tid:
        return None
    out: dict[str, Any] = {"id": tid}
    for k, src_keys, lim in (
        ("title", ("title", "name"), 180),
        ("paper", ("paper", "target_id", "arxiv", "doi"), 160),
        ("kind", ("kind", "needs", "type"), 40),
        ("group", ("group", "family", "category"), 80),
        ("url", ("url", "link"), 400),
        ("summary", ("summary", "compare", "need", "description", "notes"), 360),
        ("adds", ("adds",), 240),
        ("why", ("why",), 240),
    ):
        val = ""
        for sk in src_keys:
            if raw.get(sk):
                val = _clean(raw[sk], lim)
                break
        if val:
            out[k] = _paper_id(val) if k == "paper" else val
    raw_uses = raw.get("uses")
    if isinstance(raw_uses, list) and (uses := [u for u in (_clean(x, 120) for x in raw_uses) if u and u != tid]):
        out["uses"] = list(dict.fromkeys(uses))[:20]
    return out


def _clean_stats(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for k in ("open_tasks", "completed", "discrepancies", "families"):
        v = raw.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            out[k] = v
    return out


def _finalize_mission(m: dict[str, Any]) -> dict[str, Any]:
    """Drops undocumented or empty keys so output always passes OpenAPI `Mission` schema validation."""
    out: dict[str, Any] = {}
    for k, lim in (
        ("id", 60),
        ("title", 200),
        ("summary", 600),
        ("queue_url", 400),
        ("contribute_url", 400),
        ("protocol_url", 400),
        ("prompt", 1600),
        ("skill", 240),
    ):
        if v := _clean(m.get(k), lim):
            out[k] = v
    kind = _clean(m.get("kind")).lower()
    if kind in VALID_MISSION_KINDS:
        out["kind"] = kind
    ft = m.get("forum_topic")
    if isinstance(ft, int) and not isinstance(ft, bool) and ft > 0:
        out["forum_topic"] = ft
    queue = [q for q in (_clean(x, 160) for x in (m.get("queue") or [])) if q]
    if queue:
        out["queue"] = list(dict.fromkeys(queue))[:50]
    if reading := _clean_reading(m.get("reading")):
        out["reading"] = reading
    raw_tasks = m.get("tasks") or []
    tasks: list[dict[str, Any]] = []
    seen_t: set[str] = set()
    for t in raw_tasks:
        if isinstance(t, dict) and (ct := _clean_task(t)) and ct["id"] not in seen_t:
            seen_t.add(ct["id"])
            tasks.append(ct)
            if len(tasks) >= 60:
                break
    if tasks:
        out["tasks"] = tasks
    if stats := _clean_stats(m.get("stats")):
        out["stats"] = stats
    return out


def parse_mission_manifest_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Normalizes a pre-parsed `reproduction.yaml` / `mission.yaml` mapping into an OpenAPI-compliant Mission dict."""
    if not isinstance(doc, dict) or not doc:
        return {}

    raw_queue = doc.get("queue") or doc.get("targets") or doc.get("open_papers") or []
    queue: list[str] = []
    tasks: list[dict[str, Any]] = []
    if isinstance(raw_queue, list):
        for item in raw_queue[:60]:
            if isinstance(item, str) and item.strip():
                queue.append(item.strip())
            elif isinstance(item, dict):
                ident = str(item.get("id") or item.get("paper") or item.get("target") or item.get("arxiv") or "").strip()
                if ident:
                    queue.append(ident)
                if ct := _clean_task(item):
                    tasks.append(ct)

    for item in doc.get("tasks") or []:
        if isinstance(item, dict) and (ct := _clean_task(item)):
            tasks.append(ct)

    mission: dict[str, Any] = {
        "id": doc.get("id"),
        "title": doc.get("title"),
        "summary": doc.get("summary") or doc.get("description"),
        "kind": doc.get("kind"),
        "queue_url": doc.get("queue_url"),
        "contribute_url": doc.get("contribute_url"),
        "protocol_url": doc.get("protocol_url"),
        "forum_topic": doc.get("forum_topic"),
        "prompt": doc.get("prompt"),
        "skill": doc.get("skill"),
        "queue": queue,
        "reading": doc.get("reading"),
        "tasks": tasks,
        "stats": doc.get("stats"),
    }
    return _finalize_mission(mission)


def parse_mission_manifest(text: str) -> dict[str, Any]:
    """Parses a standard `reproduction.yaml` / `mission.yaml` into an OpenAPI-compliant Mission dict."""
    return parse_mission_manifest_doc(safe_yaml_dict(text))
