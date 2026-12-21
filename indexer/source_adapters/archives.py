"""General preprint, repository, DOI, and webpage adapters (arXiv, Zenodo, Hugging Face, DOI, Web)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Iterator

from .core import (
    ROOT,
    NotFound,
    Source,
    SourceError,
    _facade,
    clean,
    http_get,
    http_get_json,
    iso_date,
    repo_title,
    trim,
)


class ArXiv(Source):
    name, label = "arxiv", "arXiv"
    patterns = [
        r"^(?:https?://)?(?:www\.)?arxiv\.org/(?:abs|pdf|html)/([\w./-]+?)(?:v\d+)?(?:\.pdf)?/?$",
        r"^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$",
    ]
    NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    PAGE = 1000

    def _feed(self, params: str, cache: bool = True) -> tuple[int, list[ET.Element]]:
        """The total hits and this page's entries. The API reports its own failures as an entry."""
        root = ET.fromstring(http_get(f"https://export.arxiv.org/api/query?{params}", cache=cache))
        entries = root.findall("a:entry", self.NS)
        if any("/api/errors" in e.findtext("a:id", "", self.NS) for e in entries):
            raise SourceError(f"arXiv API error for {params}")
        total = int(root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults", "0"))
        return total, [e for e in entries if e.find("a:title", self.NS) is not None]

    def _entry(self, e: ET.Element) -> dict[str, Any]:
        t = lambda p: (e.findtext(p, "", self.NS) or "").strip()  # noqa: E731
        key = re.sub(r"v\d+$", "", t("a:id").rsplit("/abs/", 1)[-1])
        cat = e.find("x:primary_category", self.NS)
        return self.entry(
            key,
            url=f"https://arxiv.org/abs/{key}",
            title=clean(t("a:title")),
            authors=[clean(a.findtext("a:name", "", self.NS)) for a in e.findall("a:author", self.NS)],
            summary=trim(t("a:summary")),
            domain=cat.get("term", "") if cat is not None else "",
            tags=[c.get("term", "") for c in e.findall("a:category", self.NS)],
            published=iso_date(t("a:published")),
            updated=iso_date(t("a:updated")),
            doi=clean(t("x:doi")),
            journal_ref=clean(t("x:journal_ref")),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        _, found = self._feed(f"id_list={urllib.parse.quote(key)}")
        if not found:
            raise NotFound(f"arXiv:{key}")
        return self._entry(found[0])

    def fetch_many(self, keys: list[str], batch: int = 25) -> dict[str, dict[str, Any]]:
        """Batch-fetches arXiv entries via comma-separated id_list (much faster than sequential fetch)."""
        out: dict[str, dict[str, Any]] = {}
        clean_keys = list(dict.fromkeys(re.sub(r"v\d+$", "", k.strip()) for k in keys if k.strip()))
        for i in range(0, len(clean_keys), batch):
            chunk = clean_keys[i : i + batch]
            _, found = self._feed(f"id_list={urllib.parse.quote(','.join(chunk))}&max_results={len(chunk)}")
            for elem in found:
                try:
                    item = self._entry(elem)
                    out[item["key"]] = item
                except SourceError:
                    continue
        return out

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        q = urllib.parse.quote(query or "")
        start, total = 0, limit
        while start < min(limit, total):
            params = f"search_query={q}&sortBy=submittedDate&sortOrder=descending&start={start}&max_results={min(self.PAGE, limit - start)}"
            for attempt in range(3):  # the API sometimes answers with an error or an empty page: retry uncached
                try:
                    total, page = self._feed(params, cache=attempt == 0)
                except SourceError:
                    page = []
                if page or start >= total:
                    break
                time.sleep(10)
            if not page:
                if start >= total:
                    return
                raise SourceError(f"arXiv returned nothing at {start} of {total} for {query!r}")
            yield from map(self._entry, page)
            start += len(page)


class Zenodo(Source):
    name, label = "zenodo", "Zenodo"
    patterns = [
        r"^(?:https?://)?zenodo\.org/(?:records?|doi/10\.5281/zenodo\.)/?(\d+)",
        r"^(?:https?://doi\.org/)?10\.5281/zenodo\.(\d+)$",
    ]

    def _entry(self, d: dict[str, Any], *, key: str | None = None) -> dict[str, Any]:
        m = d.get("metadata", {})
        # Zenodo answers an older version id with the latest concept record. A fetch
        # by the id a citation already uses keeps that id, so the record matches the edge.
        returned = str(d["id"])
        rid = key or returned
        pinned = key is not None and key != returned
        raw_tags = m.get("keywords") or []
        if not isinstance(raw_tags, list):
            raw_tags = [raw_tags] if isinstance(raw_tags, str) else []
        return self.entry(
            rid,
            url=f"https://zenodo.org/records/{rid}" if pinned else (d.get("links", {}).get("self_html") or f"https://zenodo.org/records/{returned}"),
            title=clean(m.get("title")),
            authors=[clean(c.get("name")) for c in m.get("creators", [])],
            summary=trim(m.get("description")),
            tags=[t for t in raw_tags if isinstance(t, str)],
            domain=(m.get("resource_type") or {}).get("type", ""),
            published=iso_date(m.get("publication_date")),
            doi=f"10.5281/zenodo.{rid}" if pinned else d.get("doi", ""),
        )

    def fetch(self, key: str) -> dict[str, Any]:
        return self._entry(http_get_json(f"https://zenodo.org/api/records/{key}"), key=key)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        import citation_common as CC

        yielded, page = 0, 1
        seen: set[str] = set()
        while yielded < limit:
            params = urllib.parse.urlencode({"q": query or "", "sort": "mostrecent", "size": 25, "page": page})
            hits = http_get_json(f"https://zenodo.org/api/records?{params}").get("hits", {}).get("hits", [])
            if not hits:
                return
            for d in hits:
                key = str(d["id"])
                if key in seen:
                    continue
                seen.add(key)
                m = d.get("metadata") or {}
                title = clean(m.get("title"))
                authors = [clean(c.get("name")) for c in (m.get("creators") or []) if isinstance(c, dict)]
                desc = trim(m.get("description"))
                lang = str(m.get("language") or "")
                pub = iso_date(m.get("publication_date"))
                if CC.is_suspicious_zenodo_record(title, authors=authors, summary=desc, language=lang, published=pub):
                    continue
                yield self._entry(d)
                yielded += 1
                if yielded >= limit:
                    return
            if len(hits) < 25:
                return
            page += 1


class HuggingFace(Source):
    name, label = "huggingface", "Hugging Face"
    patterns = [r"^(?:https?://)?huggingface\.co/((?:datasets/|spaces/)?[\w.-]+/[\w.-]+)/?$"]

    def key_of(self, m: re.Match[str]) -> str:
        path = m.group(1)
        kind = path.split("/")[0] if path.startswith(("datasets/", "spaces/")) else "models"
        return f"{kind}__{path.removeprefix(kind + '/').replace('/', '__')}"

    def fetch(self, key: str) -> dict[str, Any]:
        kind, rest = key.split("__", 1)
        repo = rest.replace("__", "/", 1)
        d = http_get_json(f"https://huggingface.co/api/{kind}/{repo}")
        page = "" if kind == "models" else f"{kind}/"
        card = d.get("cardData") or {}
        return self.entry(
            key,
            url=f"https://huggingface.co/{page}{repo}",
            title=repo_title(repo.split("/")[-1]),
            authors=[d.get("author") or repo.split("/")[0]],
            summary=trim(card.get("description") or (d.get("description") if isinstance(d.get("description"), str) else "")),
            tags=[t for t in d.get("tags", []) if ":" not in t][:12],
            domain=kind.rstrip("s"),
            published=iso_date(d.get("createdAt")),
            updated=iso_date(d.get("lastModified")),
        )


class Doi(Source):
    """Any DOI, resolved through doi.org content negotiation (Crossref, DataCite, …)."""

    name, label = "doi", "DOI"
    patterns = [r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        return m.group(1).replace("/", "__")

    def fetch(self, key: str) -> dict[str, Any]:
        doi = key.replace("__", "/")
        d = http_get_json(f"https://doi.org/{urllib.parse.quote(doi, safe='/')}", accept="application/vnd.citationstyles.csl+json")
        parts = ((d.get("issued") or {}).get("date-parts") or [[]])[0]
        return self.entry(
            key,
            url=f"https://doi.org/{doi}",
            title=clean(d.get("title") if isinstance(d.get("title"), str) else (d.get("title") or [""])[0]),
            authors=[clean(f"{a.get('given', '')} {a.get('family', '')}") or clean(a.get("literal")) for a in d.get("author", [])],
            summary=trim(d.get("abstract")),
            domain=d.get("type", ""),
            published="-".join(f"{p:02d}" for p in parts) if len(parts) == 3 else "",
            doi=doi,
        )


def web_key(url: str) -> str:
    """Readable, deterministic key for a web URL: '<host>__<path-slug>' (matching source-fetch.ts webKey)."""
    u = urllib.parse.urlsplit(url.strip())
    host = (u.hostname or "").lower().removeprefix("www.")
    raw = re.sub(r"\.(?:html?|pdf)$", "", u.path.rstrip("/"), flags=re.I)
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    normalized = f"{u.scheme.lower()}://{u.netloc.lower()}{u.path or '/'}{('?' + u.query) if u.query else ''}"
    h = hashlib.sha1(normalized.encode()).hexdigest()[:6]
    if not slug:
        return f"{host}__{h}"
    if u.query or len(slug) > 64:
        return f"{host}__{slug[:57].rstrip('-')}-{h}"
    return f"{host}__{slug}"


class Web(Source):
    """Anything else: the page's own citation_* or Open Graph tags."""

    name, label = "web", "Web"
    patterns = [r"^(https?://\S+)$"]

    def key_of(self, m: re.Match[str]) -> str:
        return web_key(m.group(1))

    def fetch_url(self, url: str) -> dict[str, Any]:
        subproc = getattr(_facade(), "subprocess", subprocess)
        try:
            result = subproc.run(
                ["node", "--experimental-strip-types", "site/scripts/read-web.ts"],
                cwd=ROOT,
                input=json.dumps({"url": url}),
                text=True,
                capture_output=True,
                timeout=12,
            )
            if result.returncode or len(result.stdout) > 16_384:
                raise SourceError("bounded webpage retrieval could not complete")
            data = json.loads(result.stdout)
            if isinstance(data, dict) and data.get("error") == "not_found":
                raise NotFound("public webpage not found")
            if not isinstance(data, dict) or data.get("source") != "web" or not data.get("title"):
                raise SourceError("public HTML metadata is unavailable or unsupported")
            return data
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise SourceError("bounded webpage retrieval requires Node.js") from error

    def refetch(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {**self.fetch_url(entry["url"]), "key": entry["key"]}
