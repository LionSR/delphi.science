"""Canonical schemas, frozen dataclasses, and normalized manifest parser for experimental realizations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from delphi.core.constants import DATA, ROOT, VALID_OUTCOMES
from delphi.core.identity import clean_text

CACHE = ROOT / ".cache" / "experiment-links"
CURATED_SYNC_TAG = "curated-experiment"
AUTO_SYNC_TAG = "experiment-links"
CURATED_MANIFEST = DATA / "curated_experiments.json"

EXPERIMENTAL_PLATFORMS: dict[str, str] = {
    "trapped-ion": "Trapped-ion",
    "superconducting": "Superconducting",
    "neutral-atom": "Neutral-atom (Rydberg)",
    "optical-lattice": "Optical lattice",
    "photonic": "Photonic",
    "nv-center": "Diamond NV center",
    "nmr": "NMR",
    "spin-qubit": "Spin qubit",
    "other": "Experimental",
}
EXPERIMENTAL_SCOPES: frozenset[str] = frozenset({"full", "subroutine", "proof-of-principle", "benchmark"})

EXPERIMENTAL_SUBJECTS: tuple[str, ...] = (
    "quant-ph",
    "cond-mat.quant-gas",
    "cond-mat.str-el",
    "cond-mat.mes-hall",
    "cond-mat.supr-con",
    "physics.atom-ph",
    "physics.optics",
)


@dataclass(frozen=True)
class ScaleSpec:
    count: int
    unit: str

    def to_dict(self) -> dict[str, Any]:
        return {"count": self.count, "unit": self.unit}


@dataclass(frozen=True)
class HardwareSpec:
    platform: str
    platform_label: str
    device: str = ""
    scale: ScaleSpec | None = None
    summary: str = ""


@dataclass(frozen=True)
class BibEntry:
    bib_id: str
    raw: str
    title: str
    arxiv_id: str
    doi: str
    target_id: str
    skip: bool


@dataclass(frozen=True)
class ImplementationMatch:
    target_id: str
    target_doi: str
    target_title: str
    bib_raw: str
    hardware: HardwareSpec
    quote: str
    section: str
    score: int
    mentions: int
    strong_hits: int


@dataclass(frozen=True)
class ExperimentSpec:
    record_id: str
    artifact_url: str
    venue: str
    platform: str
    platform_label: str
    label: str
    hardware: str
    device: str = ""
    scale: ScaleSpec | None = None


def _parse_scale(raw: Any) -> ScaleSpec | None:
    if not isinstance(raw, dict):
        return None
    cnt = raw.get("count")
    unit = str(raw.get("unit") or "").strip()
    if isinstance(cnt, int) and cnt > 0 and unit:
        return ScaleSpec(count=cnt, unit=unit)
    return None


def _default_artifact_url(record_id: str) -> str:
    if record_id.startswith("arxiv/"):
        return f"https://arxiv.org/abs/{record_id[6:]}"
    if record_id.startswith("doi/"):
        return f"https://doi.org/{record_id[4:].replace('__', '/')}"
    return ""


def _parse_experiment_spec(record_id: str, raw: dict[str, Any]) -> ExperimentSpec:
    platform = str(raw.get("platform") or "other").strip().lower()
    if platform not in EXPERIMENTAL_PLATFORMS:
        raise ValueError(f"unknown experimental platform {platform!r} for {record_id}")
    platform_label = str(raw.get("platform_label") or EXPERIMENTAL_PLATFORMS[platform]).strip()
    artifact_url = str(raw.get("artifact_url") or _default_artifact_url(record_id)).strip()
    if not artifact_url.startswith("https://"):
        raise ValueError(f"curated experiment {record_id} lacks a valid https artifact_url")
    return ExperimentSpec(
        record_id=record_id,
        artifact_url=artifact_url,
        venue=str(raw.get("venue") or "").strip(),
        platform=platform,
        platform_label=platform_label,
        label=str(raw.get("label") or raw.get("experiment_label") or platform_label).strip(),
        hardware=str(raw.get("hardware") or platform_label).strip(),
        device=str(raw.get("device") or "").strip(),
        scale=_parse_scale(raw.get("scale")),
    )


def expand_curated_manifest(raw: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalizes `{experiments, links}` (or a legacy flat list) into reproduction report dicts."""
    experiments: dict[str, ExperimentSpec] = {}
    if isinstance(raw, dict):
        for exp_id, edef in (raw.get("experiments") or {}).items():
            experiments[str(exp_id).strip()] = _parse_experiment_spec(str(exp_id).strip(), edef)
        links = raw.get("links") or []
    elif isinstance(raw, list):
        links = raw
    else:
        raise ValueError("curated experiments manifest must be a JSON object or list")

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for link in links:
        target_id = str(link["target_id"]).strip()
        exp_key = str(link.get("experiment") or link.get("source_record_id") or "").strip()
        if "experiment" in link:
            if exp_key not in experiments:
                raise ValueError(f"curated link for {target_id} references unknown experiment {exp_key!r}")
            exp = experiments[exp_key]
        else:
            exp = _parse_experiment_spec(exp_key, link)

        source_record_id = exp.record_id or None
        if source_record_id == target_id:
            raise ValueError(f"curated experiment cannot target itself: {target_id}")
        artifact_url = str(link.get("artifact_url") or exp.artifact_url).strip()
        key = (target_id, source_record_id or "", artifact_url)
        if key in seen:
            raise ValueError(f"duplicate curated experiment link for {key!r}")
        seen.add(key)

        outcome = str(link.get("outcome") or "reproduced")
        if outcome not in VALID_OUTCOMES:
            raise ValueError(f"invalid outcome {outcome!r} for {target_id}")
        scope = str(link.get("scope") or "").strip().lower()
        if scope and scope not in EXPERIMENTAL_SCOPES:
            raise ValueError(f"invalid experimental scope {scope!r} for {target_id}")

        verified = bool(link.get("verified", True))
        venue = str(link.get("venue") or exp.venue).strip()
        hardware = str(link.get("hardware") or exp.hardware).strip()
        artifact_label = str(link.get("artifact_label") or venue or "Experiment paper").strip()

        metrics: dict[str, Any] = {
            "kind": "experimental",
            "sync": CURATED_SYNC_TAG,
            "status": str(link.get("status") or ("verified" if verified else "linked")),
            "platform": exp.platform,
            "platform_label": exp.platform_label,
            "experiment_label": str(link.get("experiment_label") or exp.label).strip(),
            "hardware": hardware,
            "artifact_label": artifact_label,
            "evidence": list(link.get("evidence") or ["primary-source"]),
        }
        if exp.device:
            metrics["device"] = exp.device
        if exp.scale:
            metrics["scale"] = exp.scale.to_dict()
        if link.get("system"):
            metrics["system"] = clean_text(link["system"], 120)
        if scope:
            metrics["scope"] = scope
        if venue:
            metrics["venue"] = venue
        if link.get("section"):
            metrics["section"] = str(link["section"]).strip()
        if link.get("quote"):
            metrics["quote"] = clean_text(link["quote"], 280)

        out.append({
            "target_id": target_id,
            "source_record_id": source_record_id,
            "library_id": None,
            "artifact_url": artifact_url,
            "coverage": clean_text(link["coverage"], 240),
            "outcome": outcome,
            "compute": clean_text(hardware, 140),
            "verified": verified,
            "metrics": metrics,
            "_same_group": link.get("same_group"),
        })
    return out


def load_curated_reports(manifest_path: Path | None = None) -> list[dict[str, Any]]:
    path = manifest_path or CURATED_MANIFEST
    raw = json.loads(path.read_text(encoding="utf-8"))
    return expand_curated_manifest(raw)
