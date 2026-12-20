"""Declarative mission manifests and native open-queue/reproduction adapters (gaussianx, CertifiedGaps, and general repos).

Keeps mission & structured reproduction extraction modular and strictly compliant with the OpenAPI
`Mission` / `MissionTask` schema in `site/lib/api/openapi.ts`.
"""

from __future__ import annotations

import re
from typing import Any, Callable

import citation_common as CC
import repo_parsers as RP

VALID_MISSION_KINDS = frozenset({"reproduction", "certification", "formalization", "benchmark", "research"})
DISCREPANCY_REASON_TAGS = frozenset({"convention", "formula", "labels", "convergence", "parameters"})
SEVERITY_TAG_RE = re.compile(r"^s([1-5])$", re.I)
CONFIDENCE_TAG_RE = re.compile(r"^c([1-5])$", re.I)
ARXIV_HINT_RE = re.compile(r"(?:arxiv[_:-]?|/)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
ARXIV_PREFIX_RE = re.compile(r"\b(\d{4})-")
MEASUREMENT_PLACEHOLDER_RE = re.compile(r"\{measurement:([A-Za-z0-9_-]+)(?:\.(local|paper))?\}")


def _expand_measurements(text: str, measurements: Any) -> str:
    """Replaces gaussianx Astro `{measurement:key(.side)}` placeholders with readable values."""
    if "{measurement:" not in text:
        return text
    mmap = measurements if isinstance(measurements, dict) else {}

    def _sub(m: re.Match[str]) -> str:
        key, side = m[1], m[2]
        entry = mmap.get(key) if isinstance(mmap.get(key), dict) else {}
        metric = str(entry.get("metric") or key).replace("-", " ")
        if side:
            val = entry.get(side)
            if isinstance(val, (int, float, str)) and str(val).strip():
                return str(val).strip()
            return "published" if side == "paper" else "computed"
        loc, pap = entry.get("local"), entry.get("paper")
        loc_s = str(loc).strip() if isinstance(loc, (int, float, str)) and str(loc).strip() else ""
        pap_s = str(pap).strip() if isinstance(pap, (int, float, str)) and str(pap).strip() else ""
        if loc_s and pap_s:
            return f"{loc_s} vs {pap_s} {metric}"
        if pap_s:
            return f"{pap_s} {metric}"
        if loc_s:
            return f"{loc_s} {metric}"
        return metric

    return MEASUREMENT_PLACEHOLDER_RE.sub(_sub, text)


def _clean(text: Any, limit: int = 0) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if limit and len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return s


def _clean_markdown(text: Any, measurements: Any = None, limit: int = 0) -> str:
    """Strips markdown links, emphasis, and backticks after expanding gaussianx measurement placeholders."""
    s = _expand_measurements(str(text or ""), measurements)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\[[^\]]+\]", r"\1", s)
    s = s.replace("`", "").replace("**", "")
    return _clean(s, limit)


def _first_sentence(text: str, limit: int = 90) -> str:
    """Returns the concise leading hardware/summary clause without breaking on Fig./Eq. abbreviations."""
    s = _clean(text)
    if not s:
        return ""
    if " · " in s:
        head = s.split(" · ", 1)[0].strip()
        if head:
            return _clean(head, limit)
    m = re.match(r"^(.+?(?<!\bFig)(?<!\bFigs)(?<!\bEq)(?<!\bEqs)(?<!\bSec)(?<!\bRef)(?<!\bvs)[.!?])(?:\s+|$)", s)
    first = m[1] if m else s
    return _clean(first, limit)


def _extract_scores(tags: set[str]) -> tuple[int | None, int | None]:
    sevs = [int(m[1]) for t in tags if (m := SEVERITY_TAG_RE.match(t))]
    confs = [int(m[1]) for t in tags if (m := CONFIDENCE_TAG_RE.match(t))]
    return (max(sevs) if sevs else None, max(confs) if confs else None)


def _merge_score(a: tuple[int | None, int | None], b: tuple[int | None, int | None]) -> tuple[int | None, int | None]:
    sa, ca = a
    sb, cb = b
    if sb is None:
        if sa is None and cb is not None and (ca is None or cb > ca):
            return (None, cb)
        return (sa, ca)
    if sa is None or sb > sa:
        return (sb, cb)
    if sb == sa and cb is not None and (ca is None or cb > ca):
        return (sa, cb)
    return (sa, ca)


def _resolve_repo_url(link: str, owner_repo: str, branch: str) -> str:
    s = (link or "").strip()
    if not s:
        return ""
    if re.match(r"^https?://", s, re.I):
        return s
    return f"https://github.com/{owner_repo}/blob/{branch}/{s.lstrip('/')}"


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
    ):
        val = ""
        for sk in src_keys:
            if raw.get(sk):
                val = _clean(raw[sk], lim)
                break
        if val:
            if k == "paper":
                if aid := _paper_arxiv_id(val):
                    val = f"arxiv/{aid}"
                elif val.lower().startswith("doi:"):
                    cand, _, _ = CC.canonical_target(doi=val[4:].strip(), raw_text=val)
                    if cand:
                        val = cand
            out[k] = val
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
    """Drops undocumented or empty keys so output always passes OpenAPI Mission schema validation."""
    out: dict[str, Any] = {}
    for k, lim in (
        ("title", 200), ("summary", 600), ("queue_url", 400),
        ("contribute_url", 400), ("protocol_url", 400), ("prompt", 1600), ("skill", 240),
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


def parse_mission_manifest(text: str) -> dict[str, Any]:
    """Parses a standard reproduction.yaml / mission.yaml into an OpenAPI-compliant Mission dict."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return {}
    if not isinstance(doc, dict):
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
        "tasks": tasks,
        "stats": doc.get("stats"),
    }
    return _finalize_mission(mission)


# ---- Native structured queue & reproduction adapters ----


def _paper_arxiv_id(raw_arxiv: Any) -> str:
    s = str(raw_arxiv or "").strip()
    if not s:
        return ""
    s = re.sub(r"^arXiv:", "", s, flags=re.I)
    s = re.sub(r"v\d+$", "", s)
    if re.match(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})$", s, re.I):
        return s
    return ""


def parse_benchmark_paper_yaml(
    text: str,
    rel_path: str,
    *,
    citing_id: str,
    owner_repo: str,
    branch: str = "main",
    site_url: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]]:
    """Parses a gaussianx-style docs/benchmarks/<category>/<stem>.yml record into (reproductions, refs, page_to_papers)."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return [], [], {}
    if not isinstance(doc, dict) or not isinstance(doc.get("papers"), list):
        return [], [], {}

    # Derive live page URL & page slug hints (used to link queue.yml `page:` entries to arXiv IDs).
    parts = rel_path.removesuffix(".yml").split("/")
    cat_slug = parts[-2] if len(parts) >= 2 else ""
    stem = parts[-1]
    base_site = site_url.rstrip("/") if site_url else ""
    artifact_url = (
        f"{base_site}/benchmarks/{cat_slug}/{stem}/"
        if base_site and cat_slug
        else f"https://github.com/{owner_repo}/blob/{branch}/{rel_path}"
    )

    notes = doc.get("notes") if isinstance(doc.get("notes"), list) else []
    audit = doc.get("audit") if isinstance(doc.get("audit"), dict) else {}
    audit_verdict = str(audit.get("verdict") or audit.get("status") or "").strip().lower()
    audit_meta = {
        k: _clean(audit.get(k), 240)
        for k in ("verdict", "by", "date", "report")
        if audit.get(k)
    }
    methods = doc.get("methods") if isinstance(doc.get("methods"), list) else []
    compute_raw = next(
        (m.get("compute") for m in methods if isinstance(m, dict) and str(m.get("compute") or "").strip()),
        doc.get("compute") or "",
    )
    compute_summary = _first_sentence(_clean_markdown(compute_raw, doc.get("measurements")), 90)
    def _base_ref(raw: Any) -> str:
        return re.sub(r"\(.*$", "", str(raw or "")).strip().lower()

    raw_notes: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for n in notes:
        if not isinstance(n, dict):
            continue
        own_tags = {str(t).strip().lower() for t in (n.get("tags") or []) if t}
        own_refs = {_base_ref(r) for r in (n.get("refs") or []) if _base_ref(r)}
        own_score = _extract_scores(own_tags)
        parts_info: list[tuple[tuple[int | None, int | None], set[str], set[str]]] = []
        all_tags = set(own_tags)
        for part in (n.get("parts") or []):
            if not isinstance(part, dict):
                continue
            ptags_part = {str(t).strip().lower() for t in (part.get("tags") or []) if t}
            prefs_part = {_base_ref(r) for r in (part.get("refs") or []) if _base_ref(r)}
            all_tags.update(ptags_part)
            parts_info.append((_extract_scores(ptags_part), ptags_part, prefs_part))
        any_score = own_score
        for pscore, _, _ in parts_info:
            any_score = _merge_score(any_score, pscore)
        if any_score[0] is not None or any_score[1] is not None or (all_tags & DISCREPANCY_REASON_TAGS):
            nid = _clean(n.get("id"), 120)
            ntitle = _clean(n.get("note") or n.get("title") or nid, 120)
            if ntitle and ntitle not in seen_titles:
                seen_titles.add(ntitle)
                base_entry: dict[str, Any] = {"title": ntitle}
                if nid:
                    base_entry["id"] = nid
                if base_site and cat_slug and nid:
                    base_entry["url"] = f"{artifact_url}#{nid}"
                elif artifact_url:
                    base_entry["url"] = artifact_url
                raw_notes.append({
                    "entry": base_entry,
                    "own_score": own_score,
                    "own_tags": own_tags,
                    "own_refs": own_refs,
                    "parts": parts_info,
                })

    paper_ref_sets: list[set[str]] = []
    for p in doc["papers"]:
        if not isinstance(p, dict):
            paper_ref_sets.append(set())
            continue
        keys: set[str] = set()
        if isinstance(p.get("references"), dict):
            keys.update(_base_ref(k) for k in p["references"].keys() if _base_ref(k))
        if isinstance(p.get("panels"), dict):
            keys.update(_base_ref(k) for k in p["panels"].keys() if _base_ref(k))
        paper_ref_sets.append(keys)
    all_paper_refs = set().union(*paper_ref_sets) if paper_ref_sets else set()

    reports: list[dict[str, Any]] = []
    refs: list[dict[str, Any]] = []
    arxiv_ids: list[str] = []

    for idx, p in enumerate(doc["papers"]):
        if not isinstance(p, dict):
            continue
        ptags = {str(t).strip().lower() for t in (p.get("tags") or []) if t}
        if "theory-paper" in ptags:
            continue
        aid = _paper_arxiv_id(p.get("arxiv"))
        tid = f"arxiv/{aid}" if aid else ""
        if not tid:
            raw_doi = str(p.get("doi") or "").strip()
            if raw_doi:
                tid, _, _ = CC.canonical_target(doi=raw_doi, raw_text=raw_doi)
        if not tid or tid == citing_id:
            continue
        arxiv_ids.append(tid)

        comp = _clean(_expand_measurements(str(p.get("comparison") or ""), doc.get("measurements")), 90)
        cov_detail = _clean(_expand_measurements(str(p.get("coverage") or ""), doc.get("measurements")), 240)
        coverage = comp[:160] if comp else _first_sentence(cov_detail, 120)
        paper_anchor = _clean(p.get("anchor"), 160)
        paper_artifact_url = (
            f"{artifact_url}#{paper_anchor}"
            if base_site and cat_slug and paper_anchor
            else artifact_url
        )

        if "full" in ptags:
            outcome = "reproduced"
            paper_status = "full"
        elif "unconfirmed" in ptags:
            outcome = "discrepancy"
            paper_status = "unconfirmed"
        elif "calculated" in ptags:
            outcome = "partial"
            paper_status = "calculated"
        else:
            outcome = "partial"
            paper_status = "partial"

        # Scope notes and part-level scores strictly to the paper owning their refs on multi-paper pages.
        non_theory_count = sum(
            1
            for pp in doc["papers"]
            if isinstance(pp, dict) and "theory-paper" not in {str(t).strip().lower() for t in (pp.get("tags") or []) if t}
        )
        matched_notes: list[dict[str, Any]] = []
        if raw_notes:
            my_refs = paper_ref_sets[idx]
            for rn in raw_notes:
                own_refs = rn["own_refs"]
                parts_info = rn["parts"]
                if non_theory_count > 1:
                    if all_paper_refs:
                        own_matches = bool(my_refs and (own_refs & my_refs)) or (
                            outcome == "discrepancy" and not (own_refs & all_paper_refs) and (not parts_info or bool(own_refs))
                        )
                        matching_parts = [
                            (pscore, ptags_part)
                            for pscore, ptags_part, prefs_part in parts_info
                            if (my_refs and (prefs_part & my_refs))
                            or (not prefs_part and own_matches)
                            or (outcome == "discrepancy" and prefs_part and not (prefs_part & all_paper_refs))
                        ]
                        if not own_matches and not matching_parts:
                            continue
                        # Combine own score (when note applies to this paper or inherited by matching parts) + matching part scores only.
                        eff_score = rn["own_score"] if (own_matches or matching_parts) else (None, None)
                        eff_tags = set(rn["own_tags"]) if (own_matches or matching_parts) else set()
                        for pscore, ptags_part in matching_parts:
                            eff_score = _merge_score(eff_score, pscore)
                            eff_tags.update(ptags_part)
                    elif outcome == "discrepancy":
                        eff_score = rn["own_score"]
                        eff_tags = set(rn["own_tags"])
                        for pscore, ptags_part, _ in parts_info:
                            eff_score = _merge_score(eff_score, pscore)
                            eff_tags.update(ptags_part)
                    else:
                        continue
                else:
                    eff_score = rn["own_score"]
                    eff_tags = set(rn["own_tags"])
                    for pscore, ptags_part, _ in parts_info:
                        eff_score = _merge_score(eff_score, pscore)
                        eff_tags.update(ptags_part)

                if eff_score[0] is None and eff_score[1] is None and not (eff_tags & DISCREPANCY_REASON_TAGS):
                    continue
                entry = dict(rn["entry"])
                if eff_score[0] is not None:
                    entry["severity"] = eff_score[0]
                if eff_score[1] is not None:
                    entry["confidence"] = eff_score[1]
                matched_notes.append(entry)

        scored_notes = [
            e for e in matched_notes
            if e.get("severity") is not None or e.get("confidence") is not None
        ]
        scored_notes.sort(key=lambda e: (int(e.get("severity") or 0), int(e.get("confidence") or 0)), reverse=True)
        unscored_notes = [
            e for e in matched_notes
            if e.get("severity") is None and e.get("confidence") is None
        ]
        if outcome == "discrepancy":
            paper_discrepancies = scored_notes + unscored_notes
        else:
            paper_discrepancies = scored_notes

        max_severity = int(scored_notes[0]["severity"]) if scored_notes and scored_notes[0].get("severity") is not None else None
        max_confidence = int(scored_notes[0]["confidence"]) if scored_notes and scored_notes[0].get("confidence") is not None else None

        def _fmt_disc(d: dict[str, Any]) -> str:
            s_val, c_val = d.get("severity"), d.get("confidence")
            if s_val and c_val:
                return f"[S{s_val}/C{c_val}] {d['title']}"
            if s_val:
                return f"[S{s_val}] {d['title']}"
            return str(d["title"])

        discrepancy = "; ".join(_fmt_disc(d) for d in paper_discrepancies[:3])[:480] if paper_discrepancies else ""
        verified = audit_verdict == "passed" or ("full" in ptags and audit_verdict != "findings")
        metrics: dict[str, Any] = {
            "tags": sorted(ptags),
            "paper_status": paper_status,
            "page": f"{cat_slug}/{stem}" if cat_slug else stem,
        }
        if cov_detail:
            metrics["summary"] = cov_detail
        if max_severity is not None:
            metrics["max_severity"] = max_severity
        if max_confidence is not None:
            metrics["max_confidence"] = max_confidence
        if audit_meta:
            metrics["audit"] = audit_meta
        if paper_discrepancies:
            metrics["discrepancies"] = paper_discrepancies[:12]

        reports.append({
            "target_id": tid,
            "source_record_id": citing_id,
            "library_id": citing_id,
            "artifact_url": paper_artifact_url,
            "coverage": coverage,
            "outcome": outcome,
            "discrepancy": discrepancy,
            "compute": compute_summary,
            "runtime": "",
            "metrics": metrics,
            "source_kind": "manifest",
            "verified": verified,
        })
        refs.append({
            "citing_id": citing_id,
            "ref_index": len(refs),
            "raw_text": f"Benchmark reproduction of {tid} ({coverage or outcome}) {paper_artifact_url}".strip()[:1200],
            "parsed": {
                "paper": tid,
                "coverage": coverage,
                "outcome": outcome,
                **({"discrepancy": discrepancy} if discrepancy else {}),
                "evidence_url": paper_artifact_url,
            },
            "target_id": tid,
            "target_url": f"https://arxiv.org/abs/{aid}" if aid else paper_artifact_url,
            "relation": "reproduces",
            "extractor": "benchmark_yaml",
            "evidence_url": paper_artifact_url,
        })

    # Map possible queue.yml `page:` slugs (stem, slug, nav_title slug, tokens) to this file's arXiv IDs.
    page_keys: set[str] = {stem.lower(), stem.lower().replace("_", "-")}
    for field in ("slug", "nav_title", "title"):
        if val := str(doc.get(field) or "").strip():
            slugged = re.sub(r"[^a-z0-9]+", "-", val.lower()).strip("-")
            if slugged:
                page_keys.add(slugged)
    # Also add tail tokens like `ions`, `hubbard`, `dicke`, `rabi`, `polaron`, `kondo`, `lgt`, `qsk`.
    tail = stem.split("_")[-1].lower()
    if len(tail) >= 3:
        page_keys.add(tail)
    page_map = {k: list(dict.fromkeys(arxiv_ids)) for k in page_keys if arxiv_ids}
    # Deduplicate references across all manifest/benchmark files and assign sequential repository-wide ref_index values.
    dedup_refs: list[dict[str, Any]] = []
    seen_ref: set[tuple[str, str]] = set()
    for r in refs:
        rk = ((r.get("target_id") or r.get("target_url") or r.get("raw_text", "")[:120]).lower(), r.get("relation") or "reproduces")
        if not rk[0] or rk in seen_ref:
            continue
        seen_ref.add(rk)
        dedup_refs.append({**r, "ref_index": len(dedup_refs)})

    return reports, dedup_refs, page_map


def parse_benchmark_queue_yaml(
    text: str,
    *,
    owner_repo: str,
    branch: str = "main",
    site_url: str = "",
    page_to_papers: dict[str, list[str]] | None = None,
    all_papers: list[str] | None = None,
    completed_count: int = 0,
    discrepancy_count: int = 0,
) -> dict[str, Any]:
    """Parses a gaussianx-style docs/benchmarks/queue.yml into an OpenAPI Mission dict."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return {}
    if not isinstance(doc, dict) or not isinstance(doc.get("runs"), dict):
        return {}

    base_site = site_url.rstrip("/") if site_url else ""
    queue_url = f"{base_site}/benchmarks/queue/" if base_site else f"https://github.com/{owner_repo}/blob/{branch}/docs/benchmarks/queue.yml"
    protocol_url = f"{base_site}/benchmarks/protocol/" if base_site else ""
    contribute_url = f"https://github.com/{owner_repo}/blob/{branch}/benchmarks/contributions/README.md"
    groups = doc.get("groups") if isinstance(doc.get("groups"), dict) else {}
    pmap = page_to_papers or {}
    known_arxiv = [p.removeprefix("arxiv/") for p in (all_papers or []) if p.startswith("arxiv/")]

    def infer_paper(run_id: str, run: dict[str, Any]) -> str:
        anchor = str(run.get("anchor") or "")
        if m := ARXIV_HINT_RE.search(anchor):
            return f"arxiv/{m[1]}"
        # Check refs like "1005-fig15" or "1910-fig2" against known arXiv YYMM prefixes.
        refs_text = " ".join(str(x) for x in (run.get("refs") or [])) + " " + anchor
        for pm in ARXIV_PREFIX_RE.finditer(refs_text):
            pref = pm[1]
            matches = [a for a in known_arxiv if a.startswith(f"{pref}.")]
            if len(matches) == 1:
                return f"arxiv/{matches[0]}"
        page = str(run.get("page") or "").strip().lower()
        if page in pmap and pmap[page]:
            return pmap[page][0]
        for token in reversed(page.split("-")):
            if len(token) >= 4 and token in pmap and len(pmap[token]) == 1:
                return pmap[token][0]
        return ""

    tasks: list[dict[str, Any]] = []
    queue_papers: list[str] = []
    runs = doc["runs"]
    for run_id, run in runs.items():
        if not isinstance(run, dict):
            continue
        rid = _clean(run_id, 80)
        if not rid:
            continue
        paper = infer_paper(rid, run)
        if paper and paper not in queue_papers:
            queue_papers.append(paper)
        group_key = str(run.get("group") or "")
        group_label = _clean(groups.get(group_key) or group_key, 80)
        obs = ", ".join(_clean(o, 60) for o in (run.get("observables") or []) if o)
        compare = _clean(run.get("compare"), 300)
        summary = compare or (f"Observables: {obs}" if obs else "")
        title = _clean(rid.replace("-", " ").title(), 120)
        task: dict[str, Any] = {
            "id": rid,
            "title": title,
            "kind": _clean(run.get("needs") or "compute", 32),
            "group": group_label,
            "url": f"{queue_url}#{rid}" if base_site else queue_url,
            "summary": summary,
        }
        if paper:
            task["paper"] = paper
        tasks.append(task)

    repo_name = owner_repo.split("/", 1)[-1]
    prompt = "\n".join([
        f"Work on an open reproduction task from https://github.com/{owner_repo} ({queue_url}).",
        "Read AGENTS.md and NOTATION.md first, then pick an unclaimed task from the queue (run `npm --prefix docs run prompt -- <task-id>` to print the exact task brief).",
        "Before burning compute, check Delphi (via CLI or MCP) for existing partial reproductions, forum claims, and known discrepancies on the target paper.",
        f"Run the benchmark with {repo_name}, save verifiable outputs, open a PR adding a YAML record under benchmarks/contributions/, and report coverage, compute, runtime, and any discrepancies back to Delphi.",
    ])
    stats: dict[str, int] = {"open_tasks": len(runs)}
    if completed_count:
        stats["completed"] = completed_count
    if discrepancy_count:
        stats["discrepancies"] = discrepancy_count

    return _finalize_mission({
        "title": _clean(doc.get("title") or f"{repo_name} reproduction queue", 180),
        "summary": _clean(doc.get("intro") or f"Open numerical reproduction and verification queue for {owner_repo}.", 500),
        "kind": "reproduction",
        "queue_url": queue_url,
        "contribute_url": contribute_url,
        "protocol_url": protocol_url,
        "skill": "AGENTS.md",
        "prompt": prompt,
        "queue": queue_papers[:50],
        "tasks": tasks[:60],
        "stats": stats,
    })


def parse_certified_gaps_records_yaml(
    text: str,
    *,
    owner_repo: str,
    branch: str = "main",
    site_url: str = "",
) -> dict[str, Any]:
    """Parses a CertifiedGaps-style home_page/_data/records.yml leaderboard into an OpenAPI Mission dict."""
    try:
        import yaml
        doc = yaml.safe_load(text) or {}
    except Exception:
        return {}
    if not isinstance(doc, dict) or not isinstance(doc.get("records"), list):
        return {}

    families = {
        str(f.get("key") or ""): _clean(f.get("name") or f.get("key"), 120)
        for f in (doc.get("families") or [])
        if isinstance(f, dict) and f.get("key")
    }
    base_site = site_url.rstrip("/") if site_url else ""
    queue_url = f"{base_site}/leaderboard.html#challenges" if base_site else f"https://github.com/{owner_repo}/blob/{branch}/home_page/_data/records.yml"
    contribute_url = f"{base_site}/contribute.html" if base_site else f"https://github.com/{owner_repo}/blob/{branch}/CONTRIBUTING.md"

    tasks: list[dict[str, Any]] = []
    queue_ids: list[str] = []

    for ch in doc.get("challenges") or []:
        if not isinstance(ch, dict):
            continue
        cid = _clean(ch.get("id"), 80)
        if not cid:
            continue
        link = _resolve_repo_url(str(ch.get("link") or ""), owner_repo, branch)
        tid = ""
        if link:
            cand, _, _ = CC.canonical_target(url=link, raw_text=link)
            if cand and not cand.startswith("github/"):
                tid = cand
        if tid and tid not in queue_ids:
            queue_ids.append(tid)
        raw_need = str(ch.get("need") or "")
        need = _clean(raw_need, 340)
        kind = "lean" if "lean 4 kernel" in raw_need.lower() or "unconditional" in raw_need.lower() else "certificate"
        task: dict[str, Any] = {
            "id": cid,
            "title": _clean(ch.get("title") or cid, 160),
            "kind": kind,
            "group": families.get(str(ch.get("family") or ""), _clean(ch.get("family"), 80)),
            "url": link or queue_url,
            "summary": need,
        }
        if tid:
            task["paper"] = tid
        tasks.append(task)

    completed = 0
    for rec in doc.get("records") or []:
        if not isinstance(rec, dict):
            continue
        tier = str(rec.get("tier") or "").strip().lower()
        if tier != "target":
            completed += 1
            continue
        rid = _clean(rec.get("id"), 80)
        if not rid:
            continue
        fam = families.get(str(rec.get("family") or ""), _clean(rec.get("family"), 80))
        param = _clean(rec.get("parameter"), 60)
        est = rec.get("estimate") if isinstance(rec.get("estimate"), dict) else {}
        summary = _clean(est.get("text") or rec.get("notes") or f"Certify uniform spectral gap for {fam} ({param}).", 340)
        tasks.append({
            "id": rid,
            "title": f"{fam}: {param}" if fam and param else (fam or rid),
            "kind": "certificate",
            "group": fam,
            "url": f"{base_site}/leaderboard.html#{rid}" if base_site else queue_url,
            "summary": summary,
        })

    repo_name = owner_repo.split("/", 1)[-1]
    prompt = "\n".join([
        f"Work on an open spectral-gap certification challenge or tighter bound in https://github.com/{owner_repo} ({queue_url}).",
        "Read AGENTS.md and CONTRIBUTING.md first. Check existing certified points in home_page/_data/records.yml and Delphi forum threads before running compute.",
        "Produce a standalone Julia checker (`code/models/<slug>/check.jl`), a Lean 4 theorem under `code/leaderboard/` (using only standard axioms), update `home_page/_data/records.yml`, validate with `check_records.jl`, and open a PR.",
    ])

    return _finalize_mission({
        "title": f"{repo_name}: Certified spectral gap challenges & open targets",
        "summary": f"Open computer-certified gap bounds, tighter thresholds, and unconditional Lean 4 kernel proofs across {len(families)} quantum spin chain and ladder families.",
        "kind": "certification",
        "queue_url": queue_url,
        "contribute_url": contribute_url,
        "skill": "AGENTS.md",
        "prompt": prompt,
        "queue": queue_ids[:50],
        "tasks": tasks[:60],
        "stats": {
            "open_tasks": len(tasks),
            "completed": completed,
            "families": len(families),
        },
    })


def discover_repo_mission(
    owner_repo: str,
    branch: str,
    root_files: set[str],
    fetch_text: Callable[[str], str | None],
    *,
    homepage: str = "",
    page_to_papers: dict[str, list[str]] | None = None,
    all_papers: list[str] | None = None,
    completed_count: int = 0,
    discrepancy_count: int = 0,
) -> tuple[str, dict[str, Any]]:
    """Discovers a repository's Mission metadata from mission.yaml / reproduction.yaml or native structured queues."""
    manifest_file = next((n for n in ("mission.yaml", "reproduction.yaml") if n in root_files), "")
    explicit: dict[str, Any] = {}
    raw_doc: dict[str, Any] = {}
    if manifest_file:
        if txt := fetch_text(manifest_file):
            explicit = parse_mission_manifest(txt)
            try:
                import yaml
                parsed = yaml.safe_load(txt)
                if isinstance(parsed, dict):
                    raw_doc = parsed
            except Exception:
                raw_doc = {}

    # Native queue enrichment when declared via mission.yaml pointers or auto-detected in well-known locations.
    derived: dict[str, Any] = {}
    queue_file = str(raw_doc.get("queue_file") or ("docs/benchmarks/queue.yml" if "docs" in root_files else "")).strip()
    leaderboard_file = str(raw_doc.get("leaderboard_file") or ("home_page/_data/records.yml" if "home_page" in root_files else "")).strip()

    if queue_file and (q_txt := fetch_text(queue_file)):
        derived = parse_benchmark_queue_yaml(
            q_txt,
            owner_repo=owner_repo,
            branch=branch,
            site_url=homepage,
            page_to_papers=page_to_papers,
            all_papers=all_papers,
            completed_count=completed_count,
            discrepancy_count=discrepancy_count,
        )
        if derived and not manifest_file:
            manifest_file = queue_file
    elif leaderboard_file and (l_txt := fetch_text(leaderboard_file)):
        derived = parse_certified_gaps_records_yaml(
            l_txt,
            owner_repo=owner_repo,
            branch=branch,
            site_url=homepage,
        )
        if derived and not manifest_file:
            manifest_file = leaderboard_file

    if not explicit and not derived:
        return manifest_file, {}
    # Explicit mission.yaml fields override auto-derived defaults while keeping derived tasks/stats if omitted.
    merged = {**derived, **explicit}
    if derived.get("stats") and explicit.get("stats"):
        merged["stats"] = {**derived["stats"], **explicit["stats"]}
    return manifest_file, _finalize_mission(merged)


def discover_repo_reproductions(
    citing_id: str,
    owner_repo: str,
    branch: str,
    root_files: set[str],
    fetch_text: Callable[[str], str | None],
    *,
    list_benchmark_ymls: Callable[[], list[str]] | None = None,
    homepage: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]]:
    """Harvests structured reproductions from mission.yaml/reproduction.yaml and docs/benchmarks/*/*.yml."""
    reports: list[dict[str, Any]] = []
    refs: list[dict[str, Any]] = []
    page_map: dict[str, list[str]] = {}
    seen_rep: set[tuple[str, str]] = set()

    for rmf in ("reproduction.yaml", "mission.yaml"):
        if rmf not in root_files:
            continue
        if txt := fetch_text(rmf):
            ev = f"https://github.com/{owner_repo}/blob/{branch}/{rmf}"
            r_refs, r_reports = RP.parse_reproduction_manifest(txt, citing_id, manifest_url=ev)
            for rep in r_reports:
                key = (rep["target_id"], rep["artifact_url"])
                if key not in seen_rep:
                    seen_rep.add(key)
                    reports.append(rep)
            refs.extend(r_refs)

    if "docs" in root_files and list_benchmark_ymls:
        skip_names = {"comparisons.yml", "explore.yml", "index.yml", "protocol.yml", "queue.yml", "tags.yml"}
        for rel in list_benchmark_ymls():
            base = rel.rsplit("/", 1)[-1]
            if base in skip_names or rel.count("/") < 3:
                continue
            if txt := fetch_text(rel):
                p_reps, p_refs, p_map = parse_benchmark_paper_yaml(
                    txt,
                    rel,
                    citing_id=citing_id,
                    owner_repo=owner_repo,
                    branch=branch,
                    site_url=homepage,
                )
                for rep in p_reps:
                    key = (rep["target_id"], rep["artifact_url"])
                    if key not in seen_rep:
                        seen_rep.add(key)
                        reports.append(rep)
                refs.extend(p_refs)
                for k, vals in p_map.items():
                    page_map.setdefault(k, [])
                    for v in vals:
                        if v not in page_map[k]:
                            page_map[k].append(v)

    # Deduplicate references across all manifest/benchmark files and assign sequential repository-wide ref_index values.
    dedup_refs: list[dict[str, Any]] = []
    seen_ref: set[tuple[str, str]] = set()
    for r in refs:
        rk = ((r.get("target_id") or r.get("target_url") or r.get("raw_text", "")[:120]).lower(), r.get("relation") or "reproduces")
        if not rk[0] or rk in seen_ref:
            continue
        seen_ref.add(rk)
        dedup_refs.append({**r, "ref_index": len(dedup_refs)})

    return reports, dedup_refs, page_map
