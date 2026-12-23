"""Adaptive LLM verification triage, constrained verdict parsing, and learned-alias promotion.

Stage 1 (extract.py + catalog.py) resolves ~97-99% of records deterministically at zero cost.
Stage 2 (this module) selects only ambiguous records via `review_reasons()`, verifies them with
a schema-constrained LLM pass (DeepSeek or any offline/agent JSONL producer), persists sticky
`models_by` + `source_hash` verdicts so rule re-crawls never clobber them, and feeds repeated
spelling variants and newly seen models back into `learned-aliases.json` / `sync-llm-zoo.mjs`.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from delphi.core.constants import ROOT

from .cache import ai_cache, effective_disclosure, today as today_iso
from .catalog import (
    EXACT_MODEL_LOOKUP,
    MODEL_BY_ID,
    MODELS,
    ids_to_providers_and_labels,
    is_prerelease_model,
    model_release_date,
    norm_key,
    norm_loose,
)
from .extract import ACK_HEADING_RE, AI_HEADING_RE
from .persist import ack_source_hash, persist_updates

LEARNED_ALIASES_PATH = ROOT / "site" / "lib" / "records" / "learned-aliases.json"

REVIEW_REASONS: tuple[str, ...] = (
    "tier3_body",
    "other_provider",
    "prerelease",
    "generic_with_version",
)

GENERIC_VERSIONLESS_IDS: frozenset[str] = frozenset(
    m["id"] for m in MODELS if m["kind"] == "model" and not m.get("version")
)

_FULLTEXT_ACK_SOURCES = frozenset({"arxiv_html", "arxiv_tex", "pdf"})
_BOILERPLATE_QUOTE_RE = re.compile(
    r"^(?:Declared\s+as\s+AI-assisted|Text\s+declaration:|AI\s+coding\s+assistants\s+with\s+GitHub\s+Bot|"
    r"Prepared\s+with\s+AI\s+assistance\.|models:)",
    re.I,
)
_VERSION_HINT_RE = re.compile(
    r"\b(?:"
    r"(?:gpt|chatgpt|claude|opus|sonnet|haiku|fable|mythos|gemini|deepseek|qwen|kimi|glm|grok|llama|minimax|mistral|muse)"
    r"(?:[-/\s]+(?:pro|flash|mini|nano|max|ultra|thinking|turbo|preview|reasoner|chat|coder|v|k|r|m))?[-/\s]*v?\d+(?:\.\d+)?|"
    r"astra|sol|terra|luna|neon|carbon|helium|hydrogen"
    r")\b",
    re.I,
)
_UNSAFE_ALIAS_RE = re.compile(
    r"^\d(?:\.\d)?(?:\s+|-)(?:pro|mini|nano|max|flash|turbo|codex|thinking|plus|lite)$",
    re.I,
)
_VERDICT_MAP = {
    "declared": "declared",
    "explicit_none": "explicit_none",
    "none_found": "none_found",
    "benchmark_only": "none_found",
    "citation_only": "none_found",
    "not_ai_use": "none_found",
}


def review_reasons(rec: dict[str, Any], *, grace_days: int = 3) -> list[str]:
    """Returns triage reason tags when a record merits Stage-2 LLM verification, else []."""
    if effective_disclosure(rec) != "declared":
        return []
    ack = rec.get("ai_acknowledgement") if isinstance(rec.get("ai_acknowledgement"), dict) else {}
    section = str(ack.get("section") or "").strip()
    quote = str(ack.get("quote") or "").strip()
    ack_src = str(ack.get("source") or "").strip()

    models_by = str(ack.get("models_by") or "").strip().lower()
    if models_by and models_by != "rules":
        stored_hash = str(ack.get("source_hash") or "")
        cur_hash = ack_source_hash(section, quote)
        if stored_hash and (not cur_hash or stored_hash == cur_hash):
            return []

    provs = [str(p) for p in (rec.get("ai_providers") or []) if p]
    mids = [str(m) for m in (rec.get("ai_model_ids") or []) if m in MODEL_BY_ID]
    published = str(rec.get("published") or "")

    reasons: list[str] = []
    if (
        ack_src in _FULLTEXT_ACK_SOURCES
        and section
        and section not in ("Abstract", "arXiv comment")
        and not AI_HEADING_RE.match(section)
        and not ACK_HEADING_RE.match(section)
    ):
        reasons.append("tier3_body")

    if (not mids or provs == ["other"]) and len(quote) >= 15 and not _BOILERPLATE_QUOTE_RE.match(quote):
        reasons.append("other_provider")

    if published and any(is_prerelease_model(mid, published, grace_days=grace_days) for mid in mids):
        reasons.append("prerelease")

    if quote and any(mid in GENERIC_VERSIONLESS_IDS for mid in mids) and _VERSION_HINT_RE.search(quote):
        reasons.append("generic_with_version")

    return reasons


def build_review_item(rec: dict[str, Any], reasons: list[str]) -> dict[str, Any]:
    """Compact record slice passed to the Stage-2 LLM verifier or exported to JSONL."""
    ack = rec.get("ai_acknowledgement") if isinstance(rec.get("ai_acknowledgement"), dict) else {}
    section = str(ack.get("section") or "")
    quote = str(ack.get("quote") or "")
    mids = [str(m) for m in (rec.get("ai_model_ids") or []) if m in MODEL_BY_ID]
    return {
        "id": str(rec.get("id") or ""),
        "source": str(rec.get("source") or ""),
        "published": str(rec.get("published") or "")[:10],
        "ack_source": str(ack.get("source") or ""),
        "section": section,
        "quote": quote,
        "current_model_ids": mids,
        "current_providers": list(rec.get("ai_providers") or []),
        "reasons": list(reasons),
        "source_hash": ack_source_hash(section, quote),
    }


def catalog_prompt_table() -> str:
    """Compact canonical catalog reference (`id | label | released`) for LLM prompts."""
    lines = []
    for m in MODELS:
        rel = model_release_date(m["id"]) or "unknown"
        lines.append(f"{m['id']} | {m['label']} | {m['kind']} | {rel}")
    return "\n".join(lines)


def _system_prompt() -> str:
    return (
        "You audit AI-usage disclosures extracted from scientific papers and repositories.\n"
        "For each input item, determine:\n"
        "1. verdict: one of 'declared' (authors actually used AI/LLM tools in this work), "
        "'explicit_none' (authors explicitly state no AI was used), or 'none_found' "
        "(false positive: benchmark evaluation, baseline comparison, citation of another paper's AI system, "
        "or non-AI term like minimax theorem / code identifier).\n"
        "2. model_ids: list of canonical IDs from the CATALOG below that the authors actually used "
        "(empty if verdict != 'declared', or empty if AI was used without naming a cataloged model). "
        "NEVER invent IDs not in CATALOG. Note: an arXiv or Hexagon paper may have a later revision using "
        "a model released after its v1 `published` date—judge from the quote itself, not the date alone.\n"
        "3. alias_mappings: optional list of {\"raw\": \"exact spelling in quote\", \"model_id\": \"catalog_id\"} "
        "for non-standard spellings you resolved (e.g. 'GPT-o1' -> 'o1', 'DeepSeek 4' -> 'deepseek-v4').\n"
        "4. unlisted_models: optional list of genuine AI model/agent names mentioned as used by the authors "
        "that are missing from CATALOG.\n\n"
        "Return strict JSON: {\"items\": [{\"id\": ..., \"verdict\": ..., \"model_ids\": [...], "
        "\"alias_mappings\": [...], \"unlisted_models\": [...]}]}.\n\n"
        "CATALOG (id | label | kind | released):\n"
        + catalog_prompt_table()
    )


def _is_known_alias(raw: str) -> bool:
    return bool(EXACT_MODEL_LOOKUP.get(norm_key(raw)) or EXACT_MODEL_LOOKUP.get(norm_loose(raw)))


def parse_verification_items(
    raw_items: Iterable[dict[str, Any]],
    *,
    verifier: str = "deepseek",
) -> list[dict[str, Any]]:
    """Validates and normalizes raw LLM verification objects against the live catalog."""
    out: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        rid = str(raw.get("id") or "").strip()
        verdict = _VERDICT_MAP.get(str(raw.get("verdict") or "").strip().lower())
        if not rid or not verdict:
            continue

        valid_ids = [str(m).strip() for m in (raw.get("model_ids") or []) if str(m).strip() in MODEL_BY_ID]
        if verdict == "declared":
            provs, mids, labels = ids_to_providers_and_labels(valid_ids)
            if not provs:
                provs = ["other"]
        else:
            provs, mids, labels = [], [], []

        aliases: list[dict[str, str]] = []
        for entry in raw.get("alias_mappings") or []:
            if not isinstance(entry, dict):
                continue
            rtxt = " ".join(str(entry.get("raw") or "").split()).strip()
            mid = str(entry.get("model_id") or "").strip()
            if (
                len(rtxt) >= 3
                and mid in MODEL_BY_ID
                and not _UNSAFE_ALIAS_RE.match(rtxt)
                and not _is_known_alias(rtxt)
            ):
                aliases.append({"raw": rtxt, "model_id": mid})

        unlisted: list[str] = []
        for name in raw.get("unlisted_models") or []:
            ntxt = " ".join(str(name or "").split()).strip()
            if len(ntxt) >= 3 and not _is_known_alias(ntxt):
                unlisted.append(ntxt)

        out.append({
            "id": rid,
            "verdict": verdict,
            "ai_providers": provs,
            "ai_model_ids": mids,
            "ai_models": labels,
            "alias_mappings": aliases,
            "unlisted_models": list(dict.fromkeys(unlisted)),
            "verifier": verifier,
        })
    return out


def verify_batch_deepseek(items: list[dict[str, Any]], *, verifier: str = "deepseek") -> list[dict[str, Any]]:
    """Runs one bounded DeepSeek JSON verification call over a batch of review items."""
    from delphi.index import deepseek

    if not items:
        return []
    user_payload = json.dumps({"items": items}, ensure_ascii=False)
    reply = deepseek.chat(_system_prompt(), user_payload)
    parsed = json.loads(reply)
    raw_items = parsed.get("items") if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    by_id = {it["id"]: it for it in items}
    validated = parse_verification_items(raw_items, verifier=verifier)
    return [v for v in validated if v["id"] in by_id]


def verdict_to_payload(
    verdict_item: dict[str, Any],
    existing: dict[str, Any],
    *,
    today: str = "",
) -> dict[str, Any]:
    """Converts a validated verification item into a `merge_ai_payload`-ready dict."""
    verdict = verdict_item["verdict"]
    verifier = str(verdict_item.get("verifier") or "deepseek")
    old_ack = existing.get("ai_acknowledgement") if isinstance(existing.get("ai_acknowledgement"), dict) else {}
    section = str(old_ack.get("section") or "")
    quote = str(old_ack.get("quote") or "")
    source = str(old_ack.get("source") or "verified")
    sh = str(verdict_item.get("source_hash") or "") or ack_source_hash(section, quote)
    stamped = today or today_iso()

    if verdict == "none_found":
        return {
            "ai_disclosure": "none_found",
            "ai_providers": [],
            "ai_model_ids": [],
            "ai_models": [],
            "ai_acknowledgement": {
                k: v
                for k, v in {
                    "source": source,
                    "models_by": verifier,
                    "source_hash": sh,
                    "extracted_at": stamped,
                }.items()
                if v
            },
        }

    ack_out = dict(old_ack)
    ack_out["source"] = source
    ack_out["models_by"] = verifier
    if sh:
        ack_out["source_hash"] = sh
    if not ack_out.get("extracted_at"):
        ack_out["extracted_at"] = stamped

    if verdict == "explicit_none":
        return {
            "ai_disclosure": "explicit_none",
            "ai_providers": [],
            "ai_model_ids": [],
            "ai_models": [],
            "ai_acknowledgement": ack_out,
        }

    return {
        "ai_disclosure": "declared",
        "ai_providers": list(verdict_item.get("ai_providers") or ["other"]),
        "ai_model_ids": list(verdict_item.get("ai_model_ids") or []),
        "ai_models": list(verdict_item.get("ai_models") or []),
        "ai_acknowledgement": ack_out,
    }


def candidates_log_path() -> Path:
    return ai_cache() / "learned-candidates.jsonl"


def record_candidates(verdicts: Iterable[dict[str, Any]], *, path: Path | None = None) -> int:
    """Appends verified alias mappings and unlisted model mentions to the candidate log."""
    target = path or candidates_log_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    stamped = today_iso()
    written = 0
    with target.open("a", encoding="utf-8") as fh:
        for v in verdicts:
            rid = str(v.get("id") or "")
            verifier = str(v.get("verifier") or "")
            for m in v.get("alias_mappings") or []:
                row = {
                    "kind": "alias",
                    "record_id": rid,
                    "raw": m["raw"],
                    "model_id": m["model_id"],
                    "verifier": verifier,
                    "recorded_at": stamped,
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                written += 1
            for name in v.get("unlisted_models") or []:
                row = {
                    "kind": "unlisted",
                    "record_id": rid,
                    "name": name,
                    "verifier": verifier,
                    "recorded_at": stamped,
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                written += 1
    return written


def summarize_candidates(*, path: Path | None = None, min_records: int = 2) -> dict[str, Any]:
    """Aggregates learned alias mappings and unlisted models by distinct record count."""
    target = path or candidates_log_path()
    alias_recs: dict[tuple[str, str], set[str]] = defaultdict(set)
    alias_display: dict[tuple[str, str], str] = {}
    unlisted_recs: dict[str, set[str]] = defaultdict(set)
    unlisted_display: dict[str, str] = {}

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = str(row.get("record_id") or "")
            if not rid:
                continue
            if row.get("kind") == "alias":
                raw = " ".join(str(row.get("raw") or "").split()).strip()
                mid = str(row.get("model_id") or "").strip()
                if not raw or mid not in MODEL_BY_ID or _UNSAFE_ALIAS_RE.match(raw) or _is_known_alias(raw):
                    continue
                key = (norm_key(raw), mid)
                alias_recs[key].add(rid)
                alias_display.setdefault(key, raw)
            elif row.get("kind") == "unlisted":
                name = " ".join(str(row.get("name") or "").split()).strip()
                if not name or _is_known_alias(name):
                    continue
                nk = norm_key(name)
                unlisted_recs[nk].add(rid)
                unlisted_display.setdefault(nk, name)

    # Reject ambiguous raw strings that map to multiple distinct model_ids.
    by_raw: dict[str, set[str]] = defaultdict(set)
    for (rk, mid), rids in alias_recs.items():
        if len(rids) >= min_records:
            by_raw[rk].add(mid)

    promotable: dict[str, list[str]] = defaultdict(list)
    alias_summary: list[dict[str, Any]] = []
    for (rk, mid), rids in sorted(alias_recs.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        raw = alias_display[(rk, mid)]
        ambiguous = len(by_raw.get(rk, ())) > 1
        alias_summary.append({
            "raw": raw,
            "model_id": mid,
            "count": len(rids),
            "ambiguous": ambiguous,
            "records": sorted(rids)[:5],
        })
        if len(rids) >= min_records and not ambiguous:
            promotable[mid].append(raw)

    unlisted_summary = [
        {"name": unlisted_display[nk], "count": len(rids), "records": sorted(rids)[:5]}
        for nk, rids in sorted(unlisted_recs.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    return {
        "promotable_aliases": {mid: sorted(set(vals)) for mid, vals in sorted(promotable.items())},
        "alias_counts": alias_summary,
        "unlisted_models": unlisted_summary,
    }


def promote_learned_aliases(
    promotable: dict[str, list[str]],
    *,
    target_path: Path | None = None,
) -> tuple[int, Path]:
    """Merges promoted alias candidates into `site/lib/records/learned-aliases.json`."""
    path = target_path or LEARNED_ALIASES_PATH
    existing: dict[str, list[str]] = {}
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = {str(k): [str(v) for v in vals] for k, vals in loaded.items() if isinstance(vals, list)}

    added = 0
    for mid, aliases in promotable.items():
        if mid not in MODEL_BY_ID:
            continue
        cur = existing.get(mid, [])
        seen = {norm_key(a) for a in cur}
        for a in aliases:
            nk = norm_key(a)
            if nk and nk not in seen and not _UNSAFE_ALIAS_RE.match(a):
                cur.append(a)
                seen.add(nk)
                added += 1
        if cur:
            existing[mid] = sorted(cur, key=lambda s: s.lower())

    ordered = {k: existing[k] for k in sorted(existing)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return added, path


def apply_verifications(
    verdicts: list[dict[str, Any]],
    existing_by_id: dict[str, dict[str, Any]],
    *,
    dry_run: bool = False,
    log_path: Path | None = None,
) -> dict[str, int]:
    """Persists validated Stage-2 verdicts into Postgres and logs alias/unlisted candidates."""
    updates: dict[str, dict[str, Any]] = {}
    counts = {"declared": 0, "explicit_none": 0, "none_found": 0, "candidates_logged": 0}
    today = today_iso()
    for v in verdicts:
        rid = v["id"]
        existing = existing_by_id.get(rid)
        if not existing:
            continue
        updates[rid] = verdict_to_payload(v, existing, today=today)
        counts[v["verdict"]] += 1

    if dry_run or not updates:
        counts["entries"] = counts["records"] = counts["model_rows"] = 0
        return counts

    ew, rw, mw = persist_updates(updates, prefer_new_ack=True, replace_models=True, allow_downgrade=True)
    counts["entries"] = ew
    counts["records"] = rw
    counts["model_rows"] = mw
    counts["candidates_logged"] = record_candidates(verdicts, path=log_path)
    return counts
