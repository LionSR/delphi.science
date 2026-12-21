#!/usr/bin/env python3
"""Link author-declared data and code repositories from arXiv full text to paper records.

Indexed arXiv papers are selected directly, by publication date, or through OpenAlex full-text search. The parser reads
only data/code availability sections, follows their bibliography references and footnotes, and stores canonical
repository links in Entry.repositories / Record.repositories. Zenodo, GitHub, and Hugging Face artifacts can be
indexed as Delphi records; other supported repository hosts remain external links.

Usage:
    python3 indexer/data_links.py extract 2609.19282 [more arXiv ids ...]
    python3 indexer/data_links.py sync [--days 14 | --since 2026-01-01 | --ids arxiv/2609.19282] [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

import citation_common as CC
import sources as S
import taxonomy as TX

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "data-links"
REPO_SEARCH_TERMS = (
    "zenodo", "github.com", "huggingface.co/datasets", "figshare",
    "edmond.mpg.de", "osf.io", "dataverse", "datadryad",
)
INDEXABLE_SOURCES = {"zenodo", "github", "huggingface"}
IGNORED_GITHUB = {"arxiv/html_feedback", "brucemiller/latexml"}
AVAILABILITY_RE = re.compile(
    r"\b(?:(?:source|research|raw|numerical|experimental|simulation|analysis)[\s-]+)*"
    r"(?:data|datasets?|code|codes)(?:[\s-]+and[\s-]+(?:data|datasets?|code|codes|information))?"
    r"[\s-]+availability\b|\bavailability[\s-]+of[\s-]+(?:research[\s-]+)?(?:data|code)\b",
    re.I,
)
AVAILABLE_RE = re.compile(r"\b(?:available|deposited|archived|hosted|published)\b", re.I)
REPO_TEXT_RE = re.compile(
    r"\b(?:zenodo|github|gitlab|codeberg|huggingface|figshare|edmond|osf|dataverse|dryad)\b", re.I,
)
DATA_RE = re.compile(r"\b(?:data|datasets?|raw\s+data|source\s+data)\b", re.I)
CODE_RE = re.compile(r"\b(?:code|codes|software|notebooks?|scripts?|simulation\s+code)\b", re.I)
HEADINGS = {f"h{i}" for i in range(1, 7)}
PLATFORM_LABELS = {
    "zenodo": "Zenodo", "github": "GitHub", "gitlab": "GitLab", "codeberg": "Codeberg",
    "huggingface": "Hugging Face", "figshare": "Figshare", "edmond": "Edmond", "osf": "OSF",
    "dataverse": "Dataverse", "dryad": "Dryad",
}


def _clean(value: Any, limit: int = 600) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")


def _platform(url: str) -> str:
    host = _host(url)
    path = urllib.parse.urlsplit(url).path.lower()
    if "zenodo." in urllib.parse.unquote(path) or host == "zenodo.org":
        return "zenodo"
    if "figshare" in host or "figshare" in path:
        return "figshare"
    if host == "github.com":
        return "github"
    if host == "gitlab.com":
        return "gitlab"
    if host == "codeberg.org":
        return "codeberg"
    if host == "huggingface.co" and path.startswith("/datasets/"):
        return "huggingface"
    if host == "edmond.mpg.de":
        return "edmond"
    if host == "osf.io":
        return "osf"
    if "dataverse" in host:
        return "dataverse"
    if host == "datadryad.org" or "dryad" in path:
        return "dryad"
    return ""


def canonical_repository(raw_url: str) -> tuple[str, str] | None:
    """Returns (canonical URL, platform) for a data/code repository link."""
    url = html.unescape(str(raw_url or "")).strip().rstrip(".,;:)>]}")
    if not url.startswith(("https://", "http://")):
        return None
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = urllib.parse.unquote(parsed.path)
    platform = _platform(url)
    if not platform:
        return None
    if platform == "zenodo":
        m = re.search(r"(?:10\.5281/zenodo\.|/records?/)(\d+)", path, re.I)
        if not m:
            return None
        return f"https://zenodo.org/records/{m.group(1)}", platform
    if platform in ("github", "gitlab", "codeberg"):
        parts = [p for p in path.split("/") if p]
        if len(parts) < 2:
            return None
        owner, name = parts[0], re.sub(r"\.git$", "", parts[1])
        if f"{owner}/{name}".lower() in IGNORED_GITHUB:
            return None
        return f"https://{host}/{owner}/{name}", platform
    if platform == "huggingface":
        parts = [p for p in path.split("/") if p]
        if len(parts) < 3:
            return None
        return f"https://huggingface.co/datasets/{parts[1]}/{parts[2]}", platform
    if platform in ("figshare", "dryad") and host in ("doi.org", "dx.doi.org"):
        return f"https://doi.org{parsed.path}", platform
    query = parsed.query if platform in ("dataverse", "edmond") and "persistentId=" in parsed.query else ""
    return urllib.parse.urlunsplit(("https", host, parsed.path.rstrip("/"), query, "")), platform


def candidate_record_id(url: str) -> str | None:
    try:
        source, key = S.detect(url)
    except ValueError:
        return None
    return f"{source.name}/{key}" if source.name in INDEXABLE_SOURCES else None


def repository_kind(text: str) -> str:
    data, code = bool(DATA_RE.search(text)), bool(CODE_RE.search(text))
    return "data-and-code" if data and code else "code" if code else "data"


class AvailabilityParser(HTMLParser):
    """Collects text and links in availability blocks and the bibliography blocks they cite."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.section = ""
        self.in_availability = False
        self.skip = 0
        self.open_ids: list[tuple[str, str]] = []

    def _finish(self) -> None:
        if self.current is None:
            return
        block = self.current
        block["text"] = _clean("".join(block.pop("parts")), 8000)
        text = f"{block.get('section', '')} {block['text']}"
        block["availability"] = bool(
            block["availability"] or AVAILABILITY_RE.search(text)
            or (AVAILABLE_RE.search(block["text"]) and REPO_TEXT_RE.search(block["text"]) and DATA_RE.search(block["text"]))
        )
        if block["text"] or block["links"] or block["id"]:
            self.blocks.append(block)
        self.current = None

    def _start(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._finish()
        attr = dict(attrs)
        inherited_id = next((value for _, value in reversed(self.open_ids) if value), "")
        self.current = {
            "tag": tag, "id": attr.get("id") or inherited_id, "parts": [], "links": [],
            "section": self.section, "availability": self.in_availability,
        }

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self.skip += 1
            return
        if self.skip:
            return
        if tag in HEADINGS:
            self._start(tag, attrs)
        elif tag in ("p", "li"):
            if self.current is not None and (tag == "li" or self.current["tag"] == "p"):
                self._finish()
            if self.current is None:
                self._start(tag, attrs)
        if self.current is not None:
            attr = dict(attrs)
            if attr.get("id") and not self.current["id"]:
                self.current["id"] = attr["id"]
            if tag == "a" and attr.get("href"):
                self.current["links"].append(attr["href"])
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.open_ids.append((tag, dict(attrs).get("id") or ""))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if self.current is not None:
            if tag in HEADINGS and self.current["tag"] == tag:
                heading = _clean("".join(self.current["parts"]), 300)
                if heading:
                    self.section = heading
                    self.in_availability = bool(AVAILABILITY_RE.search(heading))
                self._finish()
            elif tag in ("p", "li") and self.current["tag"] == tag:
                self._finish()
        for i in range(len(self.open_ids) - 1, -1, -1):
            if self.open_ids[i][0] == tag:
                del self.open_ids[i:]
                break

    def handle_data(self, data: str) -> None:
        if not self.skip and self.current is not None:
            self.current["parts"].append(data)

    def close(self) -> None:
        super().close()
        self._finish()


def extract_repositories(page_html: str, *, extracted_at: str = "") -> list[dict[str, Any]]:
    """Extracts canonical repository links from data/code availability statements and their cited references."""
    parser = AvailabilityParser()
    parser.feed(page_html)
    parser.close()
    by_id = {b["id"]: b for b in parser.blocks if b["id"]}
    found: dict[str, dict[str, Any]] = {}
    for block in parser.blocks:
        if not block["availability"]:
            continue
        urls = list(block["links"])
        for href in block["links"]:
            if href.startswith("#") and (target := by_id.get(urllib.parse.unquote(href[1:]))):
                urls.extend(target["links"])
        evidence_text = f"{block.get('section', '')} {block['text']}"
        for raw in urls:
            if canonical := canonical_repository(raw):
                url, platform = canonical
                if url in found:
                    continue
                found[url] = {
                    "url": url,
                    "platform": platform,
                    "kind": repository_kind(evidence_text),
                    "evidence": _clean(block["text"], 600),
                    **({"section": _clean(block.get("section", ""), 160)} if block.get("section") else {}),
                    **({"extracted_at": extracted_at} if extracted_at else {}),
                }
    return list(found.values())


def fetch_arxiv_html(arxiv_id: str, *, refresh: bool = False) -> str | None:
    clean_id = re.sub(r"v\d+$", "", arxiv_id)
    url = f"https://arxiv.org/html/{clean_id}"
    raw = CC.cached_bytes(url, "html", timeout=25, retries=2, refresh=refresh, cache_root=CACHE, user_agent=S.USER_AGENT)
    if raw and (b"ltx_" in raw[:10000] or b"<article" in raw[:10000] or b"<section" in raw[:10000]):
        return raw.decode("utf-8", "replace")
    return None


def _arxiv_id(value: str) -> str:
    return re.sub(r"^arxiv/", "", value.strip()).removesuffix("/")


def merge_repository_links(old: Iterable[dict[str, Any]], new: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for repo in [*old, *new]:
        if isinstance(repo, dict) and repo.get("url"):
            merged[str(repo["url"])] = {**merged.get(str(repo["url"]), {}), **repo}
    return list(merged.values())


def repository_category(entry: dict[str, Any]) -> str:
    if entry.get("source") in ("github", "lean") or (entry.get("source") == "zenodo" and entry.get("domain") == "software"):
        return "library"
    if entry.get("source") == "zenodo" and entry.get("domain") == "dataset":
        return "dataset"
    return "research"


def enrich_repository_entry(entry: dict[str, Any], papers: list[dict[str, Any]], *, extracted_at: str) -> dict[str, Any]:
    """Fills missing artifact subjects/tags from parent papers and deterministically classifies the artifact."""
    out = dict(entry)
    if not out.get("tags"):
        tags = list(dict.fromkeys(str(tag) for paper in papers for tag in (paper.get("tags") or []) if tag))[:10]
        if tags:
            out["tags"] = tags
    if TX.subject_of(str(out.get("domain") or "")):
        return out
    parent_subject = next((
        subject for paper in papers
        if (subject := str(paper.get("subject") or TX.subject_of(str(paper.get("domain") or ""))))
    ), "")
    if not parent_subject:
        return out
    old_review = out.get("review") or {}
    if TX.subject_of("", str(old_review.get("subject") or "")):
        return out
    out["review"] = {
        "category": old_review.get("category") or repository_category(out),
        **old_review,
        "subject": parent_subject,
        "reason": old_review.get("reason") or "Subject inherited from the paper that declares this repository.",
        "by": old_review.get("by") or "data-links",
        "at": old_review.get("at") or extracted_at,
    }
    return out


def discover_candidates(since: str, *, max_pages: int, refresh: bool = False) -> list[str]:
    import arxiv_citations as A

    found = A.discover_openalex_candidates(
        since=since, queries=REPO_SEARCH_TERMS, max_pages=max_pages, refresh=refresh,
    )
    return sorted(found, reverse=True)


def cmd_extract(args: argparse.Namespace) -> int:
    today = dt.date.today().isoformat()
    for aid in args.arxiv_ids:
        aid = _arxiv_id(aid)
        page = fetch_arxiv_html(aid, refresh=args.refresh)
        repos = extract_repositories(page or "", extracted_at=today) if page else []
        print(json.dumps({"id": f"arxiv/{aid}", "html": bool(page), "repositories": repos}, ensure_ascii=False, indent=2))
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    import index as I
    import store
    from external_citations import _upsert_promoted_entry

    c = store.conn()
    today = dt.date.today()
    since = args.since or (today - dt.timedelta(days=args.days)).isoformat()
    if args.ids:
        aids = [_arxiv_id(a) for a in args.ids.split(",") if a.strip()]
    elif args.all_indexed:
        rows = c.execute(
            """
            SELECT id FROM open_index.records
            WHERE source = 'arxiv' AND NOT gone AND (published IS NULL OR published >= %s::date)
            ORDER BY published DESC NULLS LAST, id DESC LIMIT %s
            """,
            [since, args.limit],
        ).fetchall()
        aids = [rid[6:] for (rid,) in rows]
    else:
        aids = discover_candidates(since, max_pages=args.max_pages, refresh=args.refresh)
    aids = list(dict.fromkeys(aids))[: args.limit]
    record_ids = [f"arxiv/{aid}" for aid in aids]
    rows = c.execute(
        "SELECT id, record FROM open_index.records WHERE source = 'arxiv' AND NOT gone AND id = ANY(%s)",
        [record_ids],
    ).fetchall() if record_ids else []
    papers = {rid: rec for rid, rec in rows if isinstance(rec, dict)}
    print(f"data-links: scanning {len(papers)} indexed papers ({len(aids)} candidates since {since})", flush=True)

    def inspect(aid: str) -> tuple[str, list[dict[str, Any]]]:
        page = fetch_arxiv_html(aid, refresh=args.refresh)
        return f"arxiv/{aid}", extract_repositories(page, extracted_at=today.isoformat()) if page else []

    extracted: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for aid, repos in pool.map(inspect, [rid[6:] for rid in papers]):
            if repos:
                extracted[aid] = repos

    parents: dict[str, list[dict[str, Any]]] = {}
    for paper_id, repos in extracted.items():
        for repo in repos:
            if candidate := candidate_record_id(repo["url"]):
                parents.setdefault(candidate, []).append(papers[paper_id])
    candidates = sorted(parents)
    existing_rows = c.execute(
        "SELECT id, record FROM open_index.records WHERE id = ANY(%s) AND NOT gone", [candidates],
    ).fetchall() if candidates else []
    artifact_records = {rid: rec for rid, rec in existing_rows if isinstance(rec, dict)}
    added = enriched = failed = 0
    if args.index_repositories:
        for rid in candidates:
            stored = store.get(rid)
            try:
                if stored:
                    old_entry = stored[1]
                else:
                    source, key = rid.split("/", 1)
                    old_entry = {
                        **S.BY_NAME[source].fetch(key), "added": today.isoformat(),
                        "added_by": "harvest:paper-data-repository", "refreshed": today.isoformat(),
                    }
                entry = enrich_repository_entry(old_entry, parents[rid], extracted_at=today.isoformat())
                item = I.to_item(entry)
                if not item:
                    continue
                old_record = artifact_records.get(rid) or {}
                served = {**old_record, **item}
                changed_record = any(old_record.get(k) != served.get(k) for k in ("category", "subject", "division", "tags"))
                if args.dry_run:
                    if not stored:
                        print(f"  [dry-run] would index {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}")
                        added += 1
                    elif entry != old_entry or changed_record:
                        print(f"  [dry-run] would classify {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}")
                        enriched += 1
                    artifact_records[rid] = served or item
                    continue
                if not stored:
                    with c.cursor() as cur:
                        _upsert_promoted_entry(cur, entry, item)
                    added += 1
                    print(f"  + indexed {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}", flush=True)
                elif entry != old_entry or changed_record:
                    if entry != old_entry:
                        store.save(stored[0], entry)
                    with c.cursor() as cur:
                        store.upsert_record(cur, served, update=True)
                    enriched += 1
                    print(f"  classified {rid} as {item.get('category')} / {item.get('subject') or 'uncategorized'}", flush=True)
                artifact_records[rid] = served or item
            except (S.NotFound, S.SourceError) as exc:
                failed += 1
                print(f"  skip {rid}: {exc}", file=sys.stderr)

    changed = 0
    for rid, repos in extracted.items():
        linked = []
        for repo in repos:
            repo = dict(repo)
            if candidate := candidate_record_id(repo["url"]):
                if candidate in artifact_records or (args.dry_run and args.index_repositories):
                    repo["record_id"] = candidate
                if artifact := artifact_records.get(candidate):
                    repo["title"] = artifact["title"]
                    if artifact.get("category"):
                        repo["category"] = artifact["category"]
                    if artifact.get("subject"):
                        repo["subject"] = artifact["subject"]
            linked.append(repo)
        stored = store.get(rid)
        if not stored:
            continue
        merged = merge_repository_links(stored[1].get("repositories") or [], linked)
        if args.dry_run:
            for repo in linked:
                print(f"  [dry-run] {rid} -> {repo['url']} ({repo.get('record_id') or 'external'})")
            changed += 1
            continue
        ref, entry = stored
        new_entry = {**entry, "repositories": merged}
        store.save(ref, new_entry)
        with c.cursor() as cur:
            store.upsert_record(cur, {**papers[rid], "repositories": merged}, update=True)
        changed += 1
        print(f"  linked {rid}: {len(linked)} repositories", flush=True)
    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}data-links: linked {sum(map(len, extracted.values()))} repositories on {changed} papers; indexed {added}, classified {enriched}, failed {failed}.")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract", help="print repository links found in arXiv HTML without a database")
    ex.add_argument("arxiv_ids", nargs="+")
    ex.add_argument("--refresh", action="store_true")
    ex.set_defaults(func=cmd_extract)
    sp = sub.add_parser("sync", help="link repositories on indexed arXiv records")
    sp.add_argument("--ids", help="comma-separated arXiv ids, bypassing OpenAlex discovery")
    sp.add_argument("--days", type=int, default=14)
    sp.add_argument("--since", help="earliest publication date for discovery (YYYY-MM-DD)")
    sp.add_argument("--all-indexed", action="store_true", help="scan every indexed arXiv paper since the cutoff instead of OpenAlex host matches")
    sp.add_argument("--max-pages", type=int, default=5)
    sp.add_argument("--limit", type=int, default=500, help="maximum papers to scan; raise this for complete backfills")
    sp.add_argument("--workers", type=int, default=6)
    sp.add_argument("--refresh", action="store_true")
    sp.add_argument("--no-index-repositories", dest="index_repositories", action="store_false")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(func=cmd_sync, index_repositories=True)
    return ap


def main(argv: Iterable[str] | None = None) -> int:
    args = parser().parse_args(list(argv) if argv is not None else None)
    if args.cmd == "sync" and not (os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")):
        print("data-links: SUPABASE_DB_URL / DATABASE_URL not set; skipping.")
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
