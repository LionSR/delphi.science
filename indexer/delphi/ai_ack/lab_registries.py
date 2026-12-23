"""Lab-published and AI-native preprint venue extractors (Hexagon, aiXiv, OpenAI Math, Anthropic, Cogentic)."""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from typing import Any

import delphi.core as CC
import delphi.sources as S

from .registry_common import _NONE_FOUND, _make_payload, ai_cache, cache_root, reg_attr
from .catalog import (
    MODEL_BY_ID,
    ids_to_providers_and_labels,
    match_free_text_models,
    normalize_declared_models,
)
from .extract import (
    extract_disclosure_from_sections,
    extract_from_plain_text,
    markdown_to_sections,
)
from .github_signals import (
    cached_github_texts as _default_cached_github_texts,
    extract_formalization_yaml_ai,
    github_ai_commit_models as _default_github_ai_commit_models,
    github_repo_exact_case,
)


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
    # Use authoritative Hexagon work.tools when available; only fall back to stored rec.ai_models when uncached,
    # so previously mis-parsed labels never persist across re-extraction.
    raw_tools = hexagon_tool_strings(work) if work is not None else [str(m) for m in (rec.get("ai_models") or [])]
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
    raw_models: list[str] = []
    proc_notes: list[tuple[str, str]] = []
    slugs: list[str] = []
    contribution_level = ""
    statement = ""
    fetched_api = False
    if allow_network:
        adata = CC.cached_json(
            f"https://aixiv.online/api/v1/papers/{urllib.parse.quote(key)}",
            "aixiv-api",
            timeout=15,
            cache_root=ai_cache(),
            user_agent=S.USER_AGENT,
        )
        if isinstance(adata, dict):
            fetched_api = True
            proc = adata.get("ai_process") if isinstance(adata.get("ai_process"), dict) else {}
            contribution_level = str(proc.get("contribution_level") or "").strip().lower()
            statement = str(proc.get("statement") or "").strip()
            if proc.get("models"):
                raw_models.extend(x.strip() for x in str(proc["models"]).split(",") if x.strip())
            for k_note in ("statement", "summary", "description", "notes", "workflow", "harness"):
                if proc.get(k_note):
                    proc_notes.append(("aiXiv AI process", str(proc[k_note])))
            repo_obj = adata.get("repository") if isinstance(adata.get("repository"), dict) else {}
            if exact := github_repo_exact_case(str(repo_obj.get("url") or "")):
                slugs.extend([exact, exact.lower()])
    if not fetched_api:
        raw_models.extend(str(m) for m in (rec.get("ai_models") or []))
    if exact := github_repo_exact_case(str(rec.get("repo") or "")):
        slugs.extend([exact, exact.lower()])

    provs, mids, labels = normalize_declared_models(raw_models)
    readme_url = ""
    yaml_hit: dict[str, Any] | None = None
    for md, rurl in reg_attr("cached_github_texts", _default_cached_github_texts)(
        slugs, allow_fetch=(allow_network and fetch_readmes)
    ):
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
    commit_hit = reg_attr("github_ai_commit_models", _default_github_ai_commit_models)(slugs, allow_network=allow_network) if slugs else None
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
    if rec.get("origin") == "ai-generated" or contribution_level.startswith("ai-") or contribution_level in {"ai", "mixed"}:
        from_proc = bool(contribution_level or statement)
        return _make_payload(
            disclosure="declared",
            providers=["other"],
            source="aixiv_process" if from_proc else "venue",
            section="aiXiv.online AI process" if from_proc else "aiXiv.online submission",
            quote=statement or f"Declared as {contribution_level or 'AI-assisted or AI-authored'} on aiXiv.online.",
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
