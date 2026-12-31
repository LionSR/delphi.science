"""Pure stdlib text, identifier, repository, author, and target normalization primitives."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable
from datetime import date as dt_date, timedelta
from typing import Any

from delphi.core.constants import (
    AIXIV_ONLINE_RE,
    APP_RE,
    ARXIV_RE,
    CATALOG_PATH_RE,
    CATALOG_REPO_RE,
    CYRILLIC_RE,
    DEDICATED_MONOREPOS,
    DEV_INFRA_OWNERS,
    DEV_INFRA_REPOS,
    DEV_TOOL_DESC_RE,
    DEV_TOOL_NAME_RE,
    DEV_TOOL_TOPICS,
    DOI_RE,
    FC_LEAN_RE,
    GENERIC_AUTHORS,
    GENERIC_REPO_NAMES,
    GH_REPO_RE,
    GH_URL_RE,
    HEX_RE,
    IACR_RE,
    LEAN_INFRA_REPOS,
    LEAN_STDLIB_NAMES,
    NON_REPO_GH_OWNERS,
    PALOMAR_RE,
    RESEARCH_REPO_DESC_RE,
    RESEARCH_REPO_TOPICS,
    SPAM_TITLE_RE,
    STOP,
    TWO_LETTER_NON_SURNAMES,
    URL_RE,
    ZENODO_BLOCKED_VENUE_RE,
    ZENODO_EXCLUDED_LANGUAGES,
    ZENODO_SUSPICIOUS_RE,
)

_SURROGATE_PAIR_RE = re.compile(r"[\ud800-\udbff][\udc00-\udfff]")


def _join_surrogate_pair(m: re.Match[str]) -> str:
    hi, lo = ord(m[0][0]), ord(m[0][1])
    return chr(0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00))


def clean_html_text(text: str | None) -> str:
    """Collapses whitespace and HTML entities, dropping tags and NUL characters (matches sources.clean)."""
    s = _SURROGATE_PAIR_RE.sub(_join_surrogate_pair, text or "").replace("\x00", " ")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def clean_text(value: Any, limit: int = 0) -> str:
    """Collapses whitespace to single spaces and optionally truncates with an ellipsis."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def iso_day(value: Any) -> str | None:
    """A date column's value as YYYY-MM-DD, whether the driver gave a date or text; None when empty."""
    return value.isoformat() if isinstance(value, dt_date) else str(value) if value else None


def strip_ver(key: str) -> str:
    """The identifier without its `vN` revision suffix."""
    return re.sub(r"v\d+$", "", key.strip(), flags=re.I)


def arxiv_key(given: str) -> str:
    """The bare arXiv identifier in what a person types: `2610.20058v2`, or a record id `arxiv/2610.20058`."""
    return strip_ver(given.strip().removeprefix("arxiv/").removesuffix("/"))


_URL_RANGE_SPLIT_RE = re.compile(r"(?:--|–|—)(?=https?://)")
_URL_LATEX_TAIL_RE = re.compile(r"(?:\\\\|\\(?:par|newline|linebreak|textbf|emph|textit|url|href)\b|\\).*$")
_LATEX_ACCENT_BRACED_RE = re.compile(r"""\\(["'`^~=.Hvcu rk])\{([A-Za-z])\}""")
_LATEX_ACCENT_BARE_RE = re.compile(r"""\\(["'`^~=])([A-Za-z])""")
_LATEX_SPECIAL_LETTERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\{\\([oOlL])\}"), r"\1"),
    (re.compile(r"\\([oOlL])(?![A-Za-z])"), r"\1"),
    (re.compile(r"\{\\(ae|AE|oe|OE|aa|AA|ss)\}"), r"\1"),
    (re.compile(r"\\(ae|AE|oe|OE|aa|AA|ss)(?![A-Za-z])"), r"\1"),
)
# Standalone non-ASCII Latin letters that PDF extraction frequently splits with surrounding spaces
# (e.g. "Alp ö ge", "Schr ö der", "Erd ős", "Slijep č evi ć"); excludes single-letter Romance words (à, é, ó, ...).
_SPACED_DIACRITIC_RE = re.compile(r"(?<=[A-Za-z])\s+([^\x00-\x7F]{1,2})\s+(?=[a-z])")
_TRAILING_DIACRITIC_RE = re.compile(r"(?<=[A-Za-z]{2})\s+([^\x00-\x7F])(?=$|[^A-Za-z])")
_STANDALONE_ACCENT_WORDS = frozenset("àáâéèêíìóòôúùýÀÁÂÉÈÊÍÌÓÒÔÚÙÝ")


def _fold_ascii(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch))


def _is_latin_diacritic_fragment(frag: str) -> bool:
    if len(frag) == 1 and frag in _STANDALONE_ACCENT_WORDS:
        return False
    return all(ord(ch) > 127 and unicodedata.name(ch, "").startswith("LATIN ") for ch in frag)


def fold_latex_text(text: str | None) -> str:
    """Decodes LaTeX diacritics (Alp\\"oge, Erd\\H{o}s), heals PDF-spaced accents (Alp ö ge), and folds to ASCII."""
    s = text or ""
    if not s:
        return ""
    if "\\" in s:
        s = re.sub(r"""\{\\(["'`^~=.Hvcu rk])([A-Za-z])\}""", r"\2", s)
        s = _LATEX_ACCENT_BRACED_RE.sub(r"\2", s)
        s = _LATEX_ACCENT_BARE_RE.sub(r"\2", s)
        for pat, repl in _LATEX_SPECIAL_LETTERS:
            s = pat.sub(repl, s)
    if any(ord(ch) > 127 for ch in s):
        # Run twice for consecutive split diacritics such as "Slijep č evi ć".
        for _ in range(2):
            s = _SPACED_DIACRITIC_RE.sub(lambda m: m[1] if _is_latin_diacritic_fragment(m[1]) else m[0], s)
        s = _TRAILING_DIACRITIC_RE.sub(lambda m: m[1] if _is_latin_diacritic_fragment(m[1]) else m[0], s)
    return _fold_ascii(s)


def norm_title(text: str | None) -> str:
    t = fold_latex_text(text)
    t = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", t)
    t = re.sub(r"[^a-z0-9]+", " ", clean_html_text(t).lower())
    return re.sub(r"\s+", " ", t).strip()


def title_words(text: str | None) -> list[str]:
    found = re.findall(r"[a-z][a-z0-9-]+", norm_title(text))
    return [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in found if w not in STOP and len(w) > 2]


def clean_url(u: str | None) -> str | None:
    if not u:
        return None
    u = _URL_LATEX_TAIL_RE.sub("", u.strip())
    u = _URL_RANGE_SPLIT_RE.split(u, maxsplit=1)[0]
    u = u.rstrip(".,;:)>]}")
    return u if u.startswith(("http://", "https://")) else None


def extract_urls(text: str | None) -> list[str]:
    """Extracts all deduplicated cleaned http(s) URLs from text, splitting glued URL ranges (url1--url2)."""
    if not text:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw_u in URL_RE.findall(text):
        for part in _URL_RANGE_SPLIT_RE.split(raw_u):
            u = clean_url(part)
            if u and u not in seen:
                seen.add(u)
                out.append(u)
    return out


def norm_gh_repo(url_or_slug: str | None) -> str | None:
    """Extracts case-preserved 'owner/repo' from a GitHub URL or bare slug, filtering non-repo GitHub paths."""
    if not url_or_slug:
        return None
    s = url_or_slug.strip().rstrip("/")
    if m := GH_URL_RE.search(s):
        slug = m[1]
    elif re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", s):
        slug = s
    else:
        return None
    if slug.lower().endswith(".git"):
        slug = slug[:-4]
    owner, name = slug.split("/", 1)
    if owner.lower() in NON_REPO_GH_OWNERS:
        return None
    return f"{owner}/{name}"


def github_repo(url: str | None) -> str | None:
    """Lowercased 'owner/repo' extracted from a GitHub URL, or None."""
    if not url:
        return None
    m = GH_REPO_RE.search(url)
    if not m:
        return None
    slug = m[1].lower()
    owner = slug.split("/", 1)[0]
    return None if owner in NON_REPO_GH_OWNERS else slug


def is_lean_infra(owner_repo: str) -> bool:
    return owner_repo.lower() in LEAN_INFRA_REPOS


def is_dev_infra_repo(owner_repo: str) -> bool:
    """True for general developer, packaging, build, sandbox, and runtime repositories."""
    low = owner_repo.strip().lower()
    if not low or "/" not in low:
        return False
    owner = low.split("/", 1)[0]
    return low in DEV_INFRA_REPOS or owner in DEV_INFRA_OWNERS


def is_non_research_infra(owner_repo: str) -> bool:
    """True for Lean core/build infrastructure or general developer-tooling repositories."""
    return is_lean_infra(owner_repo) or is_dev_infra_repo(owner_repo)


def is_non_research_github_repo(
    owner_repo: str,
    *,
    title: str = "",
    description: str = "",
    topics: Iterable[str] = (),
    has_citation_cff: bool = False,
) -> bool:
    """Whether a GitHub repository is developer tooling, infrastructure, or a non-research demo/site."""
    low = owner_repo.strip().lower()
    if not low or "/" not in low:
        return True
    if is_non_research_infra(low) or low in DEDICATED_MONOREPOS or is_catalog_repo(low):
        return True
    name = low.split("/", 1)[1]
    desc = (description or "").strip()
    topic_set = {str(t).strip().lower() for t in (topics or ()) if str(t).strip()}
    if has_citation_cff or (topic_set & RESEARCH_REPO_TOPICS) or RESEARCH_REPO_DESC_RE.search(desc):
        return False
    non_lean_topics = topic_set - {"lean", "lean4"}
    if non_lean_topics and non_lean_topics <= DEV_TOOL_TOPICS:
        return True
    if DEV_TOOL_DESC_RE.search(desc) or DEV_TOOL_DESC_RE.search(title or ""):
        return True
    if DEV_TOOL_NAME_RE.match(name):
        return True
    return False


def is_suspicious_zenodo_record(
    title: str,
    *,
    authors: str | Iterable[str] = "",
    summary: str = "",
    language: str = "",
    published: str = "",
    today: str | None = None,
) -> bool:
    """Rejects Russian/Cyrillic Zenodo dumps, ALL-CAPS conference dumps, future-dated uploads, and crackpot titles."""
    t = (title or "").strip()
    if not t:
        return True
    lang = (language or "").strip().lower()
    if lang in ZENODO_EXCLUDED_LANGUAGES:
        return True
    author_text = authors if isinstance(authors, str) else " ".join(str(a) for a in (authors or ()))
    if CYRILLIC_RE.search(t) or CYRILLIC_RE.search(author_text) or CYRILLIC_RE.search(summary or ""):
        return True
    alpha = [ch for ch in t if ch.isalpha()]
    if len(alpha) >= 20 and sum(ch.isupper() for ch in alpha) / len(alpha) >= 0.75:
        return True
    if SPAM_TITLE_RE.search(t) or ZENODO_SUSPICIOUS_RE.search(t):
        return True
    if (
        ZENODO_BLOCKED_VENUE_RE.search(author_text)
        or ZENODO_BLOCKED_VENUE_RE.search(summary or "")
        or ZENODO_BLOCKED_VENUE_RE.search(t)
    ):
        return True
    pub = (published or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub):
        ref_day = dt_date.fromisoformat(today) if today else dt_date.today()
        if pub > (ref_day + timedelta(days=1)).isoformat():
            return True
    return False


def is_lean_stdlib_dep(name: str, url: str) -> bool:
    if name.strip().lower() in LEAN_STDLIB_NAMES:
        return True
    gh = github_repo(url)
    return bool(gh and gh in LEAN_INFRA_REPOS)


def is_catalog_repo(owner_repo: str, path: str = "") -> bool:
    return bool(CATALOG_REPO_RE.search(owner_repo) or (path and CATALOG_PATH_RE.search(path)))


def is_distinctive_repo_name(name: str) -> bool:
    """Whether a repository name is specific enough to query by bare name in OpenAlex/Zenodo without false positives."""
    if len(name) < 6 or name.lower() in GENERIC_REPO_NAMES:
        return False
    has_upper = any(c.isupper() for c in name)
    has_lower = any(c.islower() for c in name)
    internal_upper = any(c.isupper() for c in name[1:])
    if has_upper and has_lower and internal_upper and "-" not in name and "_" not in name:
        return True
    low = name.lower()
    if "-" in low and len(low) >= 10 and any(tok in low.split("-") for tok in ("lean", "lean4", "qec", "sslp", "mipstarre", "qiclean", "tnlean")):
        return True
    return False


class UnionFind:
    """Path-compressed disjoint-set forest with deterministic lexicographic/numeric roots."""

    def __init__(self, items: Iterable[Any]):
        self.parent: dict[Any, Any] = {x: x for x in items}

    def find(self, x: Any) -> Any:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: Any, b: Any) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra < rb:
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb
        return True


def normalize_doi(raw: str | None) -> str:
    """Normalizes a DOI URL/prefix into a canonical lowercase DOI, or '' if invalid."""
    doi = (raw or "").strip()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I)
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.I).rstrip(".,;").lower()
    return doi if re.match(r"^10\.\d{4,9}/\S+$", doi) else ""


def normalize_orcid(raw: str | None) -> str:
    """Validates ISO 7064 Mod 11-2 checksum and returns canonical https://orcid.org/XXXX-XXXX-XXXX-XXXX, or ''."""
    value = (raw or "").strip().upper()
    value = re.sub(r"^HTTPS?://ORCID\.ORG/", "", value)
    value = re.sub(r"^ORCID:\s*", "", value)
    compact = value.replace("-", "")
    if not re.match(r"^\d{15}[\dX]$", compact):
        return ""
    total = 0
    for char in compact[:15]:
        total = (total + int(char)) * 2
    check = (12 - total % 11) % 11
    if compact[-1] != ("X" if check == 10 else str(check)):
        return ""
    return f"https://orcid.org/{compact[:4]}-{compact[4:8]}-{compact[8:12]}-{compact[12:]}"


def surnames(authors_str: str) -> set[str]:
    out = set()
    for part in (authors_str or "").split(";"):
        name = part.strip()
        if not name or name.lower() in GENERIC_AUTHORS:
            continue
        last = name.split(",", 1)[0].strip() if "," in name else name.split()[-1]
        last = re.sub(r"[^a-zA-Z-]", "", fold_latex_text(last)).lower()
        if len(last) >= 2 and last not in GENERIC_AUTHORS and last not in TWO_LETTER_NON_SURNAMES:
            out.add(last)
    return out


def full_names(authors_str: str) -> set[str]:
    """Normalized full author names ('first last'), so 2-letter surnames like 'Sirui Lu' or 'Xi He' match accurately."""
    out = set()
    for part in (authors_str or "").split(";"):
        name = part.strip()
        if not name or name.lower() in GENERIC_AUTHORS:
            continue
        if "," in name:
            last, first = [x.strip() for x in name.split(",", 1)]
            name = f"{first} {last}".strip()
        norm = re.sub(r"[^a-z]+", " ", fold_latex_text(name).lower()).strip()
        if len(norm.split()) >= 2 and norm not in GENERIC_AUTHORS:
            out.add(norm)
    return out


def authors_overlap(
    a_authors: str = "",
    b_authors: str = "",
    *,
    a_surnames: set[str] | None = None,
    b_surnames: set[str] | None = None,
    a_full: set[str] | None = None,
    b_full: set[str] | None = None,
) -> bool:
    """True when two author lists share a non-generic surname or normalized full name."""
    sa = surnames(a_authors) if a_surnames is None else a_surnames
    sb = surnames(b_authors) if b_surnames is None else b_surnames
    if sa and sb and (sa & sb):
        return True
    fa = full_names(a_authors) if a_full is None else a_full
    fb = full_names(b_authors) if b_full is None else b_full
    return bool(fa and fb and (fa & fb))


def _detect_source_url(u: str) -> tuple[str, str] | None:
    from delphi.sources import detect

    try:
        src, key = detect(u)
    except ValueError:
        return None
    return (src.name, key) if src.name != "web" else None


def canonical_target(
    *,
    arxiv_id: str | None = None,
    hex_id: str | None = None,
    doi: str | None = None,
    url: str | None = None,
    raw_text: str = "",
) -> tuple[str | None, str | None, str | None]:
    """Extracts deterministic (target_id, target_url, doi) from structured fields and raw text."""
    norm_doi = (doi or "").strip().rstrip(".,;)") or None
    if norm_doi and norm_doi.lower().startswith("https://doi.org/"):
        norm_doi = norm_doi.split("doi.org/", 1)[1]
    if hex_id:
        hid = strip_ver(hex_id)
        return f"hexagon/{hid}", f"https://hexagonmath.org/abs/{hid}", norm_doi
    if arxiv_id:
        aid = strip_ver(re.sub(r"^arXiv:\s*", "", arxiv_id, flags=re.I))
        return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
    if m := FC_LEAN_RE.search(f"{url or ''} {raw_text}"):
        fc_key = m[1].replace("/", "__")
        return f"formal-conjectures/{fc_key}", f"https://github.com/google-deepmind/formal-conjectures/blob/main/FormalConjectures/{m[1]}.lean", norm_doi
    if m := PALOMAR_RE.search(raw_text):
        return f"palomar/{m[1]}", f"https://data.palomar-registry.org/entries/{m[1]}", norm_doi
    if m := APP_RE.search(raw_text):
        return f"app/{m[1]}", f"https://agenticpapers.app/papers/{m[1]}/", norm_doi

    urls = [u for u in (clean_url(url),) if u] or extract_urls(raw_text)
    for u in urls:
        if detected := _detect_source_url(u):
            src_name, key = detected
            return f"{src_name}/{key}", u, norm_doi

    if m := HEX_RE.search(raw_text):
        hid = strip_ver(m[1])
        return f"hexagon/{hid}", f"https://hexagonmath.org/abs/{hid}", norm_doi
    if m := AIXIV_ONLINE_RE.search(raw_text):
        aid = strip_ver(m[1])
        return f"aixiv-online/{aid}", f"https://aixiv.online/abs/{aid}", norm_doi
    if m := IACR_RE.search(raw_text):
        ep = m[1]
        return f"iacr/{ep.replace('/', '__')}", f"https://eprint.iacr.org/{ep}", norm_doi
    if m := ARXIV_RE.search(raw_text):
        aid = strip_ver(m[1])
        return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
    if norm_doi:
        if norm_doi.lower().startswith("10.48550/arxiv."):
            aid = strip_ver(norm_doi.lower().split("arxiv.", 1)[1])
            return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", norm_doi
        return f"doi/{norm_doi.replace('/', '__')}", f"https://doi.org/{norm_doi}", norm_doi
    if m := DOI_RE.search(raw_text):
        d = m[1].rstrip(".,;)")
        if d.lower().startswith("10.48550/arxiv."):
            aid = strip_ver(d.lower().split("arxiv.", 1)[1])
            return f"arxiv/{aid}", f"https://arxiv.org/abs/{aid}", d
        return f"doi/{d.replace('/', '__')}", f"https://doi.org/{d}", d

    return None, (urls[0] if urls else None), norm_doi


def reference(text: str, parsed: dict[str, Any], extractor: str, relation: str = "cites", **target: str | None) -> dict[str, Any]:
    """What a citing work says about another, and which work that is. `target` holds what canonical_target reads,
    when there is more than the text."""
    target_id, target_url, doi = canonical_target(**{"raw_text": text, **target})
    return {
        "raw_text": text,
        "parsed": {"doi": doi, **parsed} if doi else dict(parsed),
        "target_id": target_id,
        "target_url": target_url,
        "relation": relation,
        "extractor": extractor,
    }


def bibtex_reference(item: dict[str, Any], relation: str = "cites") -> dict[str, Any]:
    """The reference in an entry that parse_bibtex read."""
    fields = item["parsed"]
    eprint = fields.get("eprint", "")
    is_arxiv = "arxiv" in (fields.get("archiveprefix", "") + eprint + fields.get("note", "")).lower() or re.match(r"^\d{4}\.\d{4,5}", eprint)
    return reference(
        item["raw_text"], fields, "bibtex", relation,
        arxiv_id=eprint if is_arxiv and eprint else None, doi=fields.get("doi"), url=fields.get("url"),
    )
