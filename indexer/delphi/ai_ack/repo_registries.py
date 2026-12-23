"""Repository and archive AI acknowledgement extractors (Palomar, GitHub/Lean/APP, Zenodo)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import delphi.core as CC
import delphi.sources as S

from .registry_common import _NONE_FOUND, _make_payload, ai_cache, cache_root, reg_attr
from .catalog import (
    MODEL_BY_ID,
    ids_to_providers_and_labels,
    normalize_declared_models,
)
from .extract import (
    extract_disclosure_from_sections,
    extract_pdf_ack,
    markdown_to_sections,
)
from .github_signals import (
    cached_github_texts as _default_cached_github_texts,
    extract_formalization_yaml_ai,
    github_ai_coauthors as _default_github_ai_coauthors,
    github_ai_commit_models as _default_github_ai_commit_models,
    github_repo_exact_case,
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
    for md, rurl in reg_attr("cached_github_texts", _default_cached_github_texts)(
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
    coauthors = reg_attr("github_ai_coauthors", _default_github_ai_coauthors)(slugs, allow_network=allow_network)
    commit_hit = reg_attr("github_ai_commit_models", _default_github_ai_commit_models)(slugs, allow_network=allow_network, sha=commit_sha, path=subdir)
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


def _extract_repo_record(
    rec: dict[str, Any], src: str, *, allow_network: bool, fetch_readmes: bool, today: str
) -> dict[str, Any] | None:
    slugs: list[str] = []
    for field in ("repo", "url"):
        if exact := github_repo_exact_case(str(rec.get(field) or "")):
            slugs.extend([exact, exact.lower()])
    low_slug = slugs[-1] if slugs else ""

    if low_slug in CURATED_REPO_AI_DISCLOSURES:
        spec = CURATED_REPO_AI_DISCLOSURES[low_slug]
        provs, cmids, labels = ids_to_providers_and_labels(spec["model_ids"])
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

    texts: list[tuple[str, str]] = []
    if rec.get("summary"):
        texts.append(("Description", f"{rec.get('title') or ''}. {rec['summary']}"))
    readme_url = ""
    yaml_hit: dict[str, Any] | None = None
    for md, rurl in reg_attr("cached_github_texts", _default_cached_github_texts)(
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
    commit_hit = reg_attr("github_ai_commit_models", _default_github_ai_commit_models)(slugs, allow_network=allow_network)
    coauthors = reg_attr("github_ai_coauthors", _default_github_ai_coauthors)(slugs, allow_network=allow_network)

    mids: list[str] = []
    if declared_hit:
        mids.extend(hit["ai_model_ids"])
    if yaml_hit:
        mids.extend(yaml_hit["ai_model_ids"])
    if commit_hit:
        mids.extend(commit_hit["ai_model_ids"])
    if coauthors:
        mids.extend(coauthors["ai_model_ids"])
    # Fall back to stored ai_models only when no repository files/commits yielded models.
    if not mids and not (readme_url or yaml_hit or commit_hit or coauthors):
        _, mids, _ = normalize_declared_models(rec.get("ai_models") or [])

    if src in ("lean", "github"):
        if low_slug.startswith("anthropics/") and not any(MODEL_BY_ID[m]["provider"] == "anthropic" for m in mids):
            mids.append("claude")
        elif low_slug.startswith("google-deepmind/formal-quantum") and not any(MODEL_BY_ID[m]["provider"] == "google" for m in mids):
            mids.append("gemini")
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
