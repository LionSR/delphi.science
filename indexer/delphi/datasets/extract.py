"""DB-free arXiv availability HTML parser, repository URL normalization, and artifact classification."""

from __future__ import annotations

import html
import re
import urllib.parse
from html.parser import HTMLParser
from typing import Any, Iterable

import delphi.core as CC
import delphi.core.taxonomy as TX
import delphi.sources as S

ROOT = CC.ROOT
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
