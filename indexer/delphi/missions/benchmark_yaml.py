"""Native structured benchmark YAML parsers (`docs/benchmarks/*/*.yml` paper records and `queue.yml`)."""

from __future__ import annotations

import re
from typing import Any

from delphi.core.identity import clean_text
import delphi.core as CC
from delphi.manifests.yaml_util import safe_yaml_dict
from delphi.missions.manifest import _dedup_refs, _finalize_mission, _paper_arxiv_id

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


def _clean_markdown(text: Any, measurements: Any = None, limit: int = 0) -> str:
    """Strips markdown links, emphasis, and backticks after expanding gaussianx measurement placeholders."""
    s = _expand_measurements(str(text or ""), measurements)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\[[^\]]+\]", r"\1", s)
    s = s.replace("`", "").replace("**", "")
    return clean_text(s, limit)


def _first_sentence(text: str, limit: int = 90) -> str:
    """Returns the concise leading hardware/summary clause without breaking on Fig./Eq. abbreviations."""
    s = clean_text(text)
    if not s:
        return ""
    if " · " in s:
        head = s.split(" · ", 1)[0].strip()
        if head:
            return clean_text(head, limit)
    m = re.match(r"^(.+?(?<!\bFig)(?<!\bFigs)(?<!\bEq)(?<!\bEqs)(?<!\bSec)(?<!\bRef)(?<!\bvs)[.!?])(?:\s+|$)", s)
    first = m[1] if m else s
    return clean_text(first, limit)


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


def _base_ref(raw: Any) -> str:
    return re.sub(r"\(.*$", "", str(raw or "")).strip().lower()


def _parse_benchmark_notes(
    notes: list[Any],
    *,
    artifact_url: str,
    base_site: str,
    cat_slug: str,
) -> list[dict[str, Any]]:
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
        if any_score[0] is None and any_score[1] is None and not (all_tags & DISCREPANCY_REASON_TAGS):
            continue
        nid = clean_text(n.get("id"), 120)
        ntitle = clean_text(n.get("note") or n.get("title") or nid, 120)
        if not ntitle or ntitle in seen_titles:
            continue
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
    return raw_notes


def _scope_notes_for_paper(
    raw_notes: list[dict[str, Any]],
    *,
    my_refs: set[str],
    all_paper_refs: set[str],
    non_theory_count: int,
    outcome: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scopes note & part-level scores to one paper and returns `(scored_notes, paper_discrepancies)`."""
    matched: list[dict[str, Any]] = []
    for rn in raw_notes:
        own_refs, parts_info = rn["own_refs"], rn["parts"]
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
                eff_score = rn["own_score"]
                eff_tags = set(rn["own_tags"])
                for pscore, ptags_part in matching_parts:
                    eff_score = _merge_score(eff_score, pscore)
                    eff_tags.update(ptags_part)
            elif outcome == "discrepancy":
                eff_score, eff_tags = rn["own_score"], set(rn["own_tags"])
                for pscore, ptags_part, _ in parts_info:
                    eff_score = _merge_score(eff_score, pscore)
                    eff_tags.update(ptags_part)
            else:
                continue
        else:
            eff_score, eff_tags = rn["own_score"], set(rn["own_tags"])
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
        matched.append(entry)

    scored = [e for e in matched if e.get("severity") is not None or e.get("confidence") is not None]
    scored.sort(key=lambda e: (int(e.get("severity") or 0), int(e.get("confidence") or 0)), reverse=True)
    unscored = [e for e in matched if e.get("severity") is None and e.get("confidence") is None]
    return scored, (scored + unscored if outcome == "discrepancy" else scored)


def _format_discrepancy_summary(discrepancies: list[dict[str, Any]]) -> str:
    def _fmt(d: dict[str, Any]) -> str:
        s_val, c_val = d.get("severity"), d.get("confidence")
        if s_val and c_val:
            return f"[S{s_val}/C{c_val}] {d['title']}"
        return f"[S{s_val}] {d['title']}" if s_val else str(d["title"])

    return "; ".join(_fmt(d) for d in discrepancies[:3])[:480] if discrepancies else ""


def _build_benchmark_page_map(doc: dict[str, Any], stem: str, arxiv_ids: list[str]) -> dict[str, list[str]]:
    if not arxiv_ids:
        return {}
    page_keys: set[str] = {stem.lower(), stem.lower().replace("_", "-")}
    for field in ("slug", "nav_title", "title"):
        if val := str(doc.get(field) or "").strip():
            if slugged := re.sub(r"[^a-z0-9]+", "-", val.lower()).strip("-"):
                page_keys.add(slugged)
    tail = stem.split("_")[-1].lower()
    if len(tail) >= 3:
        page_keys.add(tail)
    dedup_ids = list(dict.fromkeys(arxiv_ids))
    return {k: dedup_ids for k in page_keys}


def _benchmark_paper_outcome(ptags: set[str]) -> tuple[str, str]:
    """Maps benchmark paper status tags to `(outcome, paper_status)`."""
    if "full" in ptags:
        return "reproduced", "full"
    if "unconfirmed" in ptags:
        return "discrepancy", "unconfirmed"
    if "calculated" in ptags:
        return "partial", "calculated"
    return "partial", "partial"


def _extract_benchmark_page_context(
    doc: dict[str, Any],
    rel_path: str,
    *,
    owner_repo: str,
    branch: str,
    site_url: str,
) -> dict[str, Any]:
    """Extracts page-level URLs, audit verdict/metadata, compute summary, and parsed discrepancy notes."""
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
    audit_meta = {k: clean_text(audit.get(k), 240) for k in ("verdict", "by", "date", "report") if audit.get(k)}
    methods = doc.get("methods") if isinstance(doc.get("methods"), list) else []
    compute_raw = next(
        (m.get("compute") for m in methods if isinstance(m, dict) and str(m.get("compute") or "").strip()),
        doc.get("compute") or "",
    )
    compute_summary = _first_sentence(_clean_markdown(compute_raw, doc.get("measurements")), 90)
    raw_notes = _parse_benchmark_notes(notes, artifact_url=artifact_url, base_site=base_site, cat_slug=cat_slug)
    return {
        "cat_slug": cat_slug,
        "stem": stem,
        "base_site": base_site,
        "artifact_url": artifact_url,
        "audit_verdict": audit_verdict,
        "audit_meta": audit_meta,
        "compute_summary": compute_summary,
        "raw_notes": raw_notes,
    }


def _collect_paper_ref_sets(papers: list[Any]) -> tuple[list[set[str]], set[str], int]:
    """Collects per-paper figure/panel ref keys, their union, and the non-theory paper count."""
    paper_ref_sets: list[set[str]] = []
    non_theory_count = 0
    for p in papers:
        keys: set[str] = set()
        if isinstance(p, dict):
            for field in ("references", "panels"):
                if isinstance(p.get(field), dict):
                    keys.update(_base_ref(k) for k in p[field].keys() if _base_ref(k))
            ptags = {str(t).strip().lower() for t in (p.get("tags") or []) if t}
            if "theory-paper" not in ptags:
                non_theory_count += 1
        paper_ref_sets.append(keys)
    all_paper_refs = set().union(*paper_ref_sets) if paper_ref_sets else set()
    return paper_ref_sets, all_paper_refs, non_theory_count


def _build_benchmark_paper_entry(
    p: dict[str, Any],
    *,
    my_refs: set[str],
    all_paper_refs: set[str],
    non_theory_count: int,
    ctx: dict[str, Any],
    measurements: Any,
    citing_id: str,
    ref_index: int,
) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    """Builds `(target_id, report, reference)` for one non-theory paper entry in a benchmark YAML."""
    ptags = {str(t).strip().lower() for t in (p.get("tags") or []) if t}
    if "theory-paper" in ptags:
        return None
    aid = _paper_arxiv_id(p.get("arxiv"))
    tid = f"arxiv/{aid}" if aid else ""
    if not tid and (raw_doi := str(p.get("doi") or "").strip()):
        tid, _, _ = CC.canonical_target(doi=raw_doi, raw_text=raw_doi)
    if not tid or tid == citing_id:
        return None

    comp = clean_text(_expand_measurements(str(p.get("comparison") or ""), measurements), 90)
    cov_detail = clean_text(_expand_measurements(str(p.get("coverage") or ""), measurements), 240)
    coverage = comp[:160] if comp else _first_sentence(cov_detail, 120)
    paper_anchor = clean_text(p.get("anchor"), 160)
    artifact_url = ctx["artifact_url"]
    paper_artifact_url = (
        f"{artifact_url}#{paper_anchor}"
        if ctx["base_site"] and ctx["cat_slug"] and paper_anchor
        else artifact_url
    )

    outcome, paper_status = _benchmark_paper_outcome(ptags)
    raw_notes = ctx["raw_notes"]
    scored_notes, paper_discrepancies = (
        _scope_notes_for_paper(
            raw_notes,
            my_refs=my_refs,
            all_paper_refs=all_paper_refs,
            non_theory_count=non_theory_count,
            outcome=outcome,
        )
        if raw_notes
        else ([], [])
    )
    max_severity = int(scored_notes[0]["severity"]) if scored_notes and scored_notes[0].get("severity") is not None else None
    max_confidence = int(scored_notes[0]["confidence"]) if scored_notes and scored_notes[0].get("confidence") is not None else None
    discrepancy = _format_discrepancy_summary(paper_discrepancies)
    audit_verdict = ctx["audit_verdict"]
    verified = audit_verdict == "passed" or ("full" in ptags and audit_verdict != "findings")

    cat_slug, stem = ctx["cat_slug"], ctx["stem"]
    metrics: dict[str, Any] = {
        "tags": sorted(ptags),
        "paper_status": paper_status,
        "page": f"{cat_slug}/{stem}" if cat_slug else stem,
        **({"summary": cov_detail} if cov_detail else {}),
        **({"max_severity": max_severity} if max_severity is not None else {}),
        **({"max_confidence": max_confidence} if max_confidence is not None else {}),
        **({"audit": ctx["audit_meta"]} if ctx["audit_meta"] else {}),
        **({"discrepancies": paper_discrepancies[:12]} if paper_discrepancies else {}),
    }
    report: dict[str, Any] = {
        "target_id": tid,
        "source_record_id": citing_id,
        "library_id": citing_id,
        "artifact_url": paper_artifact_url,
        "coverage": coverage,
        "outcome": outcome,
        "discrepancy": discrepancy,
        "compute": ctx["compute_summary"],
        "runtime": "",
        "metrics": metrics,
        "source_kind": "manifest",
        "verified": verified,
    }
    ref: dict[str, Any] = {
        "citing_id": citing_id,
        "ref_index": ref_index,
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
    }
    return tid, report, ref


def parse_benchmark_paper_yaml(
    text: str,
    rel_path: str,
    *,
    citing_id: str,
    owner_repo: str,
    branch: str = "main",
    site_url: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]]:
    """Parses a gaussianx-style `docs/benchmarks/<category>/<stem>.yml` record into `(reproductions, refs, page_to_papers)`."""
    doc = safe_yaml_dict(text)
    if not doc or not isinstance(doc.get("papers"), list):
        return [], [], {}

    ctx = _extract_benchmark_page_context(doc, rel_path, owner_repo=owner_repo, branch=branch, site_url=site_url)
    paper_ref_sets, all_paper_refs, non_theory_count = _collect_paper_ref_sets(doc["papers"])

    reports: list[dict[str, Any]] = []
    refs: list[dict[str, Any]] = []
    arxiv_ids: list[str] = []
    measurements = doc.get("measurements")

    for idx, p in enumerate(doc["papers"]):
        if not isinstance(p, dict):
            continue
        built = _build_benchmark_paper_entry(
            p,
            my_refs=paper_ref_sets[idx],
            all_paper_refs=all_paper_refs,
            non_theory_count=non_theory_count,
            ctx=ctx,
            measurements=measurements,
            citing_id=citing_id,
            ref_index=len(refs),
        )
        if not built:
            continue
        tid, report, ref = built
        arxiv_ids.append(tid)
        reports.append(report)
        refs.append(ref)

    return reports, _dedup_refs(refs), _build_benchmark_page_map(doc, ctx["stem"], arxiv_ids)


def _infer_queue_run_paper(
    run: dict[str, Any],
    *,
    pmap: dict[str, list[str]],
    known_arxiv: list[str],
) -> str:
    """Infers the canonical target paper ID for a benchmark queue run from anchor, refs, or page map."""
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


def _build_queue_run_task(
    run_id: Any,
    run: dict[str, Any],
    *,
    groups: dict[str, Any],
    queue_url: str,
    base_site: str,
    paper: str,
) -> dict[str, Any] | None:
    """Builds a normalized Mission task entry for one `queue.yml` run."""
    rid = clean_text(run_id, 80)
    if not rid:
        return None
    group_key = str(run.get("group") or "")
    group_label = clean_text(groups.get(group_key) or group_key, 80)
    obs = ", ".join(clean_text(o, 60) for o in (run.get("observables") or []) if o)
    compare = clean_text(run.get("compare"), 300)
    summary = compare or (f"Observables: {obs}" if obs else "")
    task: dict[str, Any] = {
        "id": rid,
        "title": clean_text(rid.replace("-", " ").title(), 120),
        "kind": clean_text(run.get("needs") or "compute", 32),
        "group": group_label,
        "url": f"{queue_url}#{rid}" if base_site else queue_url,
        "summary": summary,
    }
    if paper:
        task["paper"] = paper
    return task


def _benchmark_queue_prompt(owner_repo: str, queue_url: str, repo_name: str) -> str:
    return "\n".join([
        f"Work on an open reproduction task from https://github.com/{owner_repo} ({queue_url}).",
        "Read AGENTS.md and NOTATION.md first, then pick an unclaimed task from the queue (run `npm --prefix docs run prompt -- <task-id>` to print the exact task brief).",
        "Before burning compute, check Delphi (via CLI or MCP) for existing partial reproductions, forum claims, and known discrepancies on the target paper.",
        f"Run the benchmark with {repo_name}, save verifiable outputs, open a PR adding a YAML record under benchmarks/contributions/, and report coverage, compute, runtime, and any discrepancies back to Delphi.",
    ])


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
    """Parses a gaussianx-style `docs/benchmarks/queue.yml` into an OpenAPI Mission dict."""
    doc = safe_yaml_dict(text)
    if not doc or not isinstance(doc.get("runs"), dict):
        return {}

    base_site = site_url.rstrip("/") if site_url else ""
    queue_url = (
        f"{base_site}/benchmarks/queue/"
        if base_site
        else f"https://github.com/{owner_repo}/blob/{branch}/docs/benchmarks/queue.yml"
    )
    protocol_url = f"{base_site}/benchmarks/protocol/" if base_site else ""
    contribute_url = f"https://github.com/{owner_repo}/blob/{branch}/benchmarks/contributions/README.md"
    groups = doc.get("groups") if isinstance(doc.get("groups"), dict) else {}
    pmap = page_to_papers or {}
    known_arxiv = [p.removeprefix("arxiv/") for p in (all_papers or []) if p.startswith("arxiv/")]

    tasks: list[dict[str, Any]] = []
    queue_papers: list[str] = []
    runs = doc["runs"]
    for run_id, run in runs.items():
        if not isinstance(run, dict):
            continue
        paper = _infer_queue_run_paper(run, pmap=pmap, known_arxiv=known_arxiv)
        task = _build_queue_run_task(
            run_id,
            run,
            groups=groups,
            queue_url=queue_url,
            base_site=base_site,
            paper=paper,
        )
        if not task:
            continue
        if paper and paper not in queue_papers:
            queue_papers.append(paper)
        tasks.append(task)

    repo_name = owner_repo.split("/", 1)[-1]
    stats: dict[str, int] = {"open_tasks": len(runs)}
    if completed_count:
        stats["completed"] = completed_count
    if discrepancy_count:
        stats["discrepancies"] = discrepancy_count

    return _finalize_mission({
        "title": clean_text(doc.get("title") or f"{repo_name} reproduction queue", 180),
        "summary": clean_text(doc.get("intro") or f"Open numerical reproduction and verification queue for {owner_repo}.", 500),
        "kind": "reproduction",
        "queue_url": queue_url,
        "contribute_url": contribute_url,
        "protocol_url": protocol_url,
        "skill": "AGENTS.md",
        "prompt": _benchmark_queue_prompt(owner_repo, queue_url, repo_name),
        "queue": queue_papers[:50],
        "tasks": tasks[:60],
        "stats": stats,
    })
