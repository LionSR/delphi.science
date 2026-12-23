"""Unified `delphi-discrepancies/v1` proof-gap & errata manifest loader and report attachment.

Implements the calibrated `(target, severity S1–S5, confidence C1–C5)` protocol documented in
`docs/discrepancy-protocol.md`, matching `gaussianx`'s numerical discrepancy scoring so formal
proof-gap notes, numerical reproductions, and autonomous AI formalization notes share one schema.
"""

from __future__ import annotations

import json
import urllib.parse
from collections import defaultdict
from pathlib import Path
from typing import Any

import delphi.core as CC
from delphi.manifests.yaml_util import safe_yaml_dict

DISCREPANCY_SCHEMA = "delphi-discrepancies/v1"
CURATED_DISCREPANCIES_MANIFEST = CC.HERE / "curated_discrepancies.json"
MIN_SURFACE_SEVERITY = 2

VALID_TARGETS = frozenset({"source", "formalization"})
VALID_KINDS = frozenset({
    "clarification",
    "local-correction",
    "scope-restriction",
    "unfaithful",
    "false-source",
    "open-gap",
})
VALID_STATUSES = frozenset({"open", "wip", "resolved", "historical"})
VALID_CONFIRMED_BY = frozenset({"none", "formalizer", "auditor", "author", "erratum"})


def _valid_level(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 5 else None


def _clean(value: Any, limit: int = 0) -> str:
    return CC.clean_text(value, limit)


def _arxiv_versioned_id(target_id: str, source_version: str) -> str:
    """Returns `2009.12982v1` (or `2009.12982`) when `target_id` is an `arxiv/...` record."""
    if not target_id.startswith("arxiv/"):
        return ""
    base = target_id.split("/", 1)[1].strip()
    if not base:
        return ""
    ver = source_version.strip()
    if ver.lower().startswith("arxiv:"):
        ver = ver.split(":", 1)[1].strip()
    if ver.startswith(base) and len(ver) > len(base) and ver[len(base)] == "v":
        return ver
    if ver.startswith("v") and ver[1:].isdigit():
        return f"{base}{ver}"
    return base


def resolve_source_url(
    raw: dict[str, Any],
    *,
    target_id: str,
    source_version: str = "",
) -> str:
    """Resolves a direct jump URL to the cited passage (explicit `source_url`, or arXiv HTML anchor/quote / PDF page)."""
    explicit = _clean(raw.get("source_url"), 400)
    if explicit:
        if not explicit.startswith(("https://", "http://")):
            raise ValueError(f"finding {raw.get('id')!r} has invalid source_url {explicit!r}")
        return explicit
    aid = _arxiv_versioned_id(target_id, source_version)
    if not aid:
        return ""
    anchor = _clean(raw.get("source_anchor"), 120).lstrip("#")
    if anchor:
        return f"https://arxiv.org/html/{aid}#{anchor}"
    quote = _clean(raw.get("source_quote"), 180)
    if quote:
        return f"https://arxiv.org/html/{aid}#:~:text={urllib.parse.quote(quote, safe='')}"
    page = raw.get("source_page")
    if isinstance(page, int) and not isinstance(page, bool) and page > 0:
        return f"https://arxiv.org/pdf/{aid}#page={page}"
    return ""


def normalize_finding(
    raw: dict[str, Any],
    *,
    repo_defaults: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validates and normalizes one `delphi-discrepancies/v1` finding entry."""
    if not isinstance(raw, dict):
        raise ValueError("finding must be a mapping")
    rdef = repo_defaults or {}
    repo = _clean(raw.get("repo") or rdef.get("repo"), 160)
    target_id = _clean(raw.get("target_id") or rdef.get("target_id"), 200)
    fid = _clean(raw.get("id"), 140)
    title = _clean(raw.get("title"), 240)
    if not fid or not title:
        raise ValueError(f"finding missing required id or title: {raw!r}")

    target = _clean(raw.get("target") or "source").lower()
    if target not in VALID_TARGETS:
        raise ValueError(f"finding {fid!r} has invalid target {target!r}")

    kind = _clean(raw.get("kind")).lower()
    if kind and kind not in VALID_KINDS:
        raise ValueError(f"finding {fid!r} has invalid kind {kind!r}")

    status = _clean(raw.get("status")).lower()
    if status and status not in VALID_STATUSES:
        raise ValueError(f"finding {fid!r} has invalid status {status!r}")

    confirmed_by = _clean(raw.get("confirmed_by")).lower()
    if confirmed_by and confirmed_by not in VALID_CONFIRMED_BY:
        raise ValueError(f"finding {fid!r} has invalid confirmed_by {confirmed_by!r}")

    severity = _valid_level(raw.get("severity"))
    confidence = _valid_level(raw.get("confidence"))
    url = _clean(raw.get("url") or rdef.get("audit_url"), 400)
    if url and not url.startswith(("https://", "http://")):
        raise ValueError(f"finding {fid!r} has invalid url {url!r}")

    out: dict[str, Any] = {
        "id": fid,
        "repo": repo,
        "target_id": target_id,
        "target": target,
        "title": title,
    }
    if url:
        out["url"] = url
    if severity is not None:
        out["severity"] = severity
    if confidence is not None:
        out["confidence"] = confidence
    if kind:
        out["kind"] = kind
    if status:
        out["status"] = status
    if confirmed_by:
        out["confirmed_by"] = confirmed_by
    if loc := _clean(raw.get("location"), 160):
        out["location"] = loc
    ver = _clean(raw.get("source_version"), 120)
    if ver:
        out["source_version"] = ver
    if src_url := resolve_source_url(raw, target_id=target_id, source_version=ver):
        out["source_url"] = src_url
    return out


def parse_discrepancy_manifest(
    raw: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], list[dict[str, Any]]]]:
    """Parses a `delphi-discrepancies/v1` dict into `(repos, findings_by_(repo, target_id))`."""
    if not isinstance(raw, dict):
        raise ValueError("discrepancy manifest must be a JSON/YAML object")
    schema = str(raw.get("schema") or DISCREPANCY_SCHEMA).strip()
    if schema != DISCREPANCY_SCHEMA:
        raise ValueError(f"unsupported discrepancy schema {schema!r}")

    repos_raw = raw.get("repos") or {}
    repos: dict[str, dict[str, Any]] = {
        str(k): dict(v) for k, v in repos_raw.items() if isinstance(v, dict)
    }
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[str, str, str]] = set()

    for item in raw.get("findings") or []:
        if not isinstance(item, dict):
            continue
        rkey = str(item.get("repo") or "").strip()
        rdef = repos.get(rkey) or {}
        norm = normalize_finding(item, repo_defaults={**rdef, "repo": rkey})
        key = (norm["repo"], norm["target_id"])
        if not key[0] or not key[1]:
            raise ValueError(f"finding {norm['id']!r} must specify both repo and target_id")
        dedup = (key[0], key[1], norm["id"])
        if dedup in seen:
            raise ValueError(f"duplicate finding id {norm['id']!r} for {key!r}")
        seen.add(dedup)
        grouped[key].append(norm)

    return repos, dict(grouped)


def load_discrepancy_manifest(
    manifest_path: Path | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], list[dict[str, Any]]]]:
    """Loads a JSON or YAML `delphi-discrepancies/v1` manifest from disk."""
    path = manifest_path or CURATED_DISCREPANCIES_MANIFEST
    text = path.read_text(encoding="utf-8")
    raw = json.loads(text) if path.suffix.lower() == ".json" else safe_yaml_dict(text)
    return parse_discrepancy_manifest(raw)


def format_discrepancy_summary(findings: list[dict[str, Any]], *, limit: int = 3) -> str:
    """Formats concise `[S3/C5] title; ...` summary text matching `benchmark_yaml.py`."""
    parts: list[str] = []
    for f in findings[:limit]:
        s_val, c_val = f.get("severity"), f.get("confidence")
        if s_val and c_val:
            parts.append(f"[S{s_val}/C{c_val}] {f['title']}")
        elif s_val:
            parts.append(f"[S{s_val}] {f['title']}")
        elif c_val:
            parts.append(f"[C{c_val}] {f['title']}")
        else:
            parts.append(str(f["title"]))
    return "; ".join(parts)[:480]


def _score_sort_key(item: dict[str, Any]) -> tuple[int, int, int, str]:
    return (
        int(item.get("severity") or 0),
        int(item.get("confidence") or 0),
        1 if item.get("status") == "open" else 0,
        str(item.get("id") or ""),
    )


def _compact_metric_entry(f: dict[str, Any]) -> dict[str, Any]:
    """Builds one `metrics.discrepancies[]` item for `open_index.reproductions`."""
    entry: dict[str, Any] = {
        "id": f["id"],
        "title": f["title"],
        "target": f["target"],
    }
    for k in ("url", "source_url", "severity", "confidence", "kind", "status", "confirmed_by", "location", "source_version"):
        if f.get(k) is not None and f.get(k) != "":
            entry[k] = f[k]
    return entry


def attach_discrepancies_to_report(
    report: dict[str, Any],
    findings: list[dict[str, Any]],
    *,
    min_severity: int = MIN_SURFACE_SEVERITY,
) -> dict[str, Any]:
    """Attaches calibrated `source` findings to a reproduction report with consistent outcome gating.

    - Findings with `target == "formalization"` are excluded from paper-facing `discrepancies[]`
      (counted only in `metrics.formalization_note_count`).
    - Minor `S1` nitpicks (`severity < min_severity`) stay in the repository's own audit index and
      are counted in `metrics.minor_note_count` rather than cluttering Delphi paper pages.
    - Source findings with `severity >= 4` and `confidence >= 3` promote `outcome` to `"discrepancy"`.
    - Substantive local repairs (`S2–S3`) and unaudited AI notes (`C1–C2`) preserve `outcome`
      (e.g. `"reproduced"` for a completed Lean proof) while attaching full scored entries.
    """
    if not findings:
        return dict(report)

    all_source = [f for f in findings if f.get("target", "source") == "source"]
    formal_note_count = len(findings) - len(all_source)
    source_findings = [
        f for f in all_source
        if f.get("severity") is None or int(f["severity"]) >= min_severity
    ]
    minor_note_count = len(all_source) - len(source_findings)

    out = dict(report)
    metrics = dict(report.get("metrics") or {})

    if formal_note_count > 0:
        metrics["formalization_note_count"] = formal_note_count
    if minor_note_count > 0:
        metrics["minor_note_count"] = minor_note_count

    if not source_findings:
        out["metrics"] = metrics
        return out

    ordered = sorted(source_findings, key=_score_sort_key, reverse=True)
    # Qualifying confirmed major findings (S4–S5, C3+) promote outcome to "discrepancy" and
    # must govern the report-level badge score so an unaudited S5/C1 note cannot mute an S4/C5 warning.
    major_confirmed = [
        f for f in ordered
        if int(f.get("severity") or 0) >= 4 and int(f.get("confidence") or 0) >= 3
    ]
    if major_confirmed:
        major_ids = {f["id"] for f in major_confirmed}
        ordered = major_confirmed + [f for f in ordered if f["id"] not in major_ids]
        top = major_confirmed[0]
        metrics["max_severity"] = int(top["severity"])
        metrics["max_confidence"] = int(top["confidence"])
        out["outcome"] = "discrepancy"
    else:
        scored = [f for f in ordered if f.get("severity") is not None or f.get("confidence") is not None]
        if scored:
            top = scored[0]
            if top.get("severity") is not None:
                metrics["max_severity"] = int(top["severity"])
            if top.get("confidence") is not None:
                metrics["max_confidence"] = int(top["confidence"])

    metrics["discrepancies"] = [_compact_metric_entry(f) for f in ordered[:25]]
    metrics["source_finding_count"] = len(ordered)

    out["discrepancy"] = format_discrepancy_summary(ordered)
    out["metrics"] = metrics
    return out
