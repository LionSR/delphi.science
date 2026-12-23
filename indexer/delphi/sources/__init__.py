"""Source adapters: one class per site or registry that hosts research outputs.

Each adapter has match(url) -> key or None, fetch(key) -> entry, and harvest(query, n) -> entries.
Entries are plain dicts in the shape of the Entry schema (site/lib/api/openapi.ts). A record that cannot be
read raises NotFound or SourceError.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator

from delphi.core.constants import ROOT, _BLOCKLIST, _compile_venue_pattern

CACHE = ROOT / ".cache"
USER_AGENT = "delphi/0.1 (+https://github.com/LionSR/delphi.science; research index, metadata only)"
SUMMARY_CHARS = 600


class NotFound(Exception):
    """The record does not exist or is not public."""


class SourceError(Exception):
    """The source answered, but not in the shape this adapter expects."""


class Unreachable(SourceError):
    """The site did not answer at all."""


class HarvestDeadline(Exception):
    """Raised inside source HTTP reads once a harvest run's wall-clock deadline passes."""


# ---- HTTP: cached, with a per-host delay ----

_last_hit: dict[str, float] = {}
DELAY = {
    "data.palomar-registry.org": 0.1,
    "www.anthropic.com": 1.0,
    "export.arxiv.org": 3.0,
    "arxiv.org": 1.0,
    "eprint.iacr.org": 0.5,
    "hexagonmath.org": 0.5,
    "aixiv.online": 0.5,
    "www.openproblemgarden.org": 0.5,
    "api.semanticscholar.org": 1.5,
    "api.stackexchange.com": 1.0,
    "api.openalex.org": 0.12,
    "api.x.ai": 0.5,
}
TOKEN: str | None = None  # GitHub token, set by index.py
DEADLINE: float | None = None  # Monotonic wall-clock deadline during harvest, set by index.py


def _check_deadline() -> float:
    """Raises HarvestDeadline if DEADLINE has passed; returns remaining seconds (or 45.0 if unbounded)."""
    if DEADLINE is None:
        return 45.0
    left = DEADLINE - time.monotonic()
    if left <= 0:
        raise HarvestDeadline("out of time")
    return left


def cache_path(url: str, *, accept: str | None = None, data: bytes | None = None) -> Path:
    return CACHE / hashlib.sha1(f"{accept}|{url}".encode() + (b"|" + data if data else b"")).hexdigest()


def invalidate_cache(url: str, *, accept: str | None = None, data: bytes | None = None) -> None:
    cache_path(url, accept=accept, data=data).unlink(missing_ok=True)


def get(
    url: str,
    *,
    accept: str | None = None,
    cache: bool = True,
    max_age: float = 86400,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> bytes:
    """The body at url; with data, the body of a POST of that JSON. Extra headers are not part of the cache key."""
    _check_deadline()
    host = urllib.parse.urlsplit(url).hostname or ""
    path = cache_path(url, accept=accept, data=data)
    if cache and path.exists() and time.time() - path.stat().st_mtime < max_age:
        return path.read_bytes()
    wait = DELAY.get(host, 0.2) - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        if DEADLINE is not None and time.monotonic() + wait > DEADLINE:
            raise HarvestDeadline("out of time")
        time.sleep(wait)
    headers = {"User-Agent": USER_AGENT, **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if accept:
        headers["Accept"] = accept
    if host == "api.github.com" and TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    try:
        for attempt in (1, 2):  # retry once: arXiv sometimes times out
            try:
                timeout = min(45.0, max(1.0, _check_deadline()))
                with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
                    body = r.read()
                break
            except (TimeoutError, ConnectionResetError):
                if attempt == 2:
                    raise Unreachable(f"timed out reading {url}") from None
                if DEADLINE is not None and time.monotonic() + 5 > DEADLINE:
                    raise HarvestDeadline("out of time") from None
                time.sleep(5)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503) or attempt == 2:
                    raise
                delay = int(e.headers.get("Retry-After") or (3 if e.code == 503 else 20))
                # OpenAlex sends a day-long Retry-After once the shared free budget is spent.
                if host == "api.openalex.org" and delay > 60:
                    raise
                if DEADLINE is not None and time.monotonic() + delay > DEADLINE:
                    raise HarvestDeadline("out of time") from None
                time.sleep(delay)  # rate limited or transient 503: wait once and retry
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NotFound(url) from None
        raise SourceError(f"HTTP {e.code} from {url}") from None
    except urllib.error.URLError as e:
        raise Unreachable(f"cannot reach {url}: {e.reason}") from None
    finally:
        _last_hit[host] = time.time()
    if cache:
        CACHE.mkdir(exist_ok=True)
        path.write_bytes(body)
    return body


def get_json(url: str, accept: str = "application/json", **kw: Any) -> Any:
    try:
        return json.loads(get(url, accept=accept, **kw))
    except json.JSONDecodeError:
        raise SourceError(f"{url} did not return JSON") from None


def get_text(url: str, **kw: Any) -> str:
    return get(url, **kw).decode("utf-8", "replace")


# ---- Text helpers ----

# Some sites (ai.viXra) write characters outside the BMP as two UTF-16 halves: &#55349;&#56395;.
SURROGATE_PAIR = re.compile(r"&#(5[5-6]\d{3});&#(5[6-7]\d{3});")


def _join_pair(m: re.Match[str]) -> str:
    hi, lo = int(m[1]), int(m[2])
    if 0xD800 <= hi <= 0xDBFF and 0xDC00 <= lo <= 0xDFFF:
        return chr(0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00))
    return m[0]


# Real HTML tags/comments only, never mathematical inequalities like `0 < r <= 1` or `1671/2000 < C_{13b}`.
HTML_TAG = re.compile(
    r"<!--[\s\S]*?-->"
    r"|</?(?:a|abbr|b|blockquote|br|center|code|dd|del|div|dl|dt|em|font|h[1-6]|hr|i|img|ins|kbd|li|mark|math|mfrac|mi|mn|mo|mrow|msub|msup|ol|p|pre|q|s|script|section|small|span|strong|style|sub|sup|table|tbody|td|tfoot|th|thead|tr|u|ul)\b[^>]*>"
    r"|</?[a-zA-Z][a-zA-Z0-9:-]*(?:\s+[a-zA-Z_:][\w:.-]*\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))+\s*/?>",
    re.I,
)
_MATH_SPAN = re.compile(r"\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$`[^`\n]+`\$|(?<!\\)\$(?!\s)[^$\n]+?(?<!\s)(?<!\\)\$(?!\d)")
_UNCLOSED_MATH = re.compile(r"(?<!\\)(?:\$\$|\\\[|\\\(|(?<!\$)\$)")
_STANDALONE_CURRENCY = re.compile(r"^\$\d[\d,]*(?:\.\d+)?[kKmMbB]?(?=[\s,.;:)\]]|$)")


def clean(text: str | None) -> str:
    """Collapse whitespace and HTML entities; drop HTML tags and NUL characters, which Postgres text cannot hold."""
    text = SURROGATE_PAIR.sub(_join_pair, text or "").replace("\x00", " ")
    text = HTML_TAG.sub(" ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _find_unclosed_in_range(text: str, start: int, end: int) -> int:
    for m in _UNCLOSED_MATH.finditer(text, start, end):
        if m.group(0) == "$" and _STANDALONE_CURRENCY.match(text[m.start() :]):
            continue
        return m.start()
    return -1


def _unclosed_math_start(text: str) -> int:
    """Index of an unclosed trailing math opener ($, $$, \\(, \\[), or -1 if math delimiters are balanced."""
    pos = 0
    for m in _MATH_SPAN.finditer(text):
        hit = _find_unclosed_in_range(text, pos, m.start())
        if hit >= 0:
            return hit
        pos = m.end()
    return _find_unclosed_in_range(text, pos, len(text))


def trim(text: str | None, n: int = SUMMARY_CHARS) -> str:
    text = clean(text)
    if len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0]
    unclosed = _unclosed_math_start(cut)
    if unclosed >= 0:
        cut = cut[:unclosed].rstrip()
    return cut + "…"


_LATEX_ACCENTS: dict[str, dict[str, str]] = {
    "`": {"a": "à", "e": "è", "i": "ì", "o": "ò", "u": "ù", "A": "À", "E": "È", "I": "Ì", "O": "Ò", "U": "Ù"},
    "'": {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú", "y": "ý", "c": "ć", "n": "ń", "s": "ś", "z": "ź",
          "A": "Á", "E": "É", "I": "Í", "O": "Ó", "U": "Ú", "Y": "Ý", "C": "Ć", "N": "Ń", "S": "Ś", "Z": "Ź"},
    "^": {"a": "â", "e": "ê", "i": "î", "o": "ô", "u": "û", "A": "Â", "E": "Ê", "I": "Î", "O": "Ô", "U": "Û"},
    '"': {"a": "ä", "e": "ë", "i": "ï", "o": "ö", "u": "ü", "y": "ÿ", "A": "Ä", "E": "Ë", "I": "Ï", "O": "Ö", "U": "Ü"},
    "~": {"a": "ã", "n": "ñ", "o": "õ", "A": "Ã", "N": "Ñ", "O": "Õ"},
    "=": {"a": "ā", "e": "ē", "i": "ī", "o": "ō", "u": "ū", "A": "Ā", "E": "Ē", "I": "Ī", "O": "Ō", "U": "Ū"},
    "H": {"o": "ő", "u": "ű", "O": "Ő", "U": "Ű"},
    "v": {"c": "č", "s": "š", "z": "ž", "r": "ř", "e": "ě", "n": "ň", "C": "Č", "S": "Š", "Z": "Ž", "R": "Ř"},
    "c": {"c": "ç", "C": "Ç", "s": "ş", "S": "Ş"},
}
_LATEX_TEXT_CMD = re.compile(r"\\(emph|textit|textbf|texttt|textrm|textsf|textsc|href|url)\{")
_LATEX_ACCENT_RE = re.compile(r"\\([`'^\"~=])\{?([A-Za-z])\}?|\\([Hvc])\{([A-Za-z])\}")


def _read_braced(text: str, open_brace: int) -> tuple[str, int] | None:
    if open_brace >= len(text) or text[open_brace] != "{":
        return None
    depth = 0
    i = open_brace
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            i += 2
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace + 1 : i], i + 1
        i += 1
    return None


def _unwrap_latex_commands(prose: str, depth: int = 0) -> str:
    if "\\" not in prose or depth >= 4:
        return prose
    out: list[str] = []
    i = 0
    while i < len(prose):
        m = _LATEX_TEXT_CMD.match(prose, i)
        if m:
            cmd = m.group(1)
            first = _read_braced(prose, m.end() - 1)
            if first:
                arg1, after1 = first
                if cmd == "href":
                    second = _read_braced(prose, after1)
                    if second:
                        out.append(_unwrap_latex_commands(second[0], depth + 1))
                        i = second[1]
                        continue
                else:
                    out.append(_unwrap_latex_commands(arg1, depth + 1))
                    i = after1
                    continue
        out.append(prose[i])
        i += 1
    return "".join(out)


_HTML_MATH_SYMBOLS = {
    "−": "-", "–": "-", "×": r"\times ", "·": r"\cdot ", "≤": r"\le ", "≥": r"\ge ",
    "α": r"\alpha ", "β": r"\beta ", "γ": r"\gamma ", "δ": r"\delta ", "ε": r"\varepsilon ",
    "θ": r"\theta ", "λ": r"\lambda ", "μ": r"\mu ", "π": r"\pi ", "σ": r"\sigma ",
    "τ": r"\tau ", "ω": r"\omega ", "Ω": r"\Omega ", "Δ": r"\Delta ", "Σ": r"\Sigma ",
}
_SUP_SUB_TAG_RE = re.compile(r"<(sup|sub)>((?:[^<\n]|</?(?:i|em|b|strong|span)>){1,80})</\1>", re.I)
_HTML_TOWER_RE = re.compile(r"\b([A-Za-z0-9]+)\^\(([^()\n]*?<su[pb]>[^<\n]+</su[pb]>[^()\n]*?)\)", re.I)
_HTML_BASE_SUP_SUB_RE = re.compile(
    r"(?:(?<!\w)\*([A-Za-z0-9]{1,3})\*|(\([^()\n]{1,36}\))|\b([A-Za-z]{1,2}|\d+))((?:<(?:sup|sub)>(?:[^<\n]|</?(?:i|em|b|strong|span)>){1,80}</(?:sup|sub)>)+)",
    re.I,
)


def _html_math_fragment_to_tex(fragment: str) -> str:
    s = re.sub(r"</?(?:i|em|b|strong|span)>", "", fragment, flags=re.I)
    s = re.sub(r"\*([^*\n]+)\*", r"\1", s)
    s = html.unescape(s)
    for ch, cmd in _HTML_MATH_SYMBOLS.items():
        if ch in s:
            s = s.replace(ch, cmd)
    s = re.sub(r"√\s*\(([^()]+)\)", r"\\sqrt{\1}", s)
    s = re.sub(r"√\s*log\s+([A-Za-z0-9]+)", r"\\sqrt{\\log \1}", s)
    s = re.sub(r"√\s*([A-Za-z0-9]+)", r"\\sqrt{\1}", s)
    s = re.sub(r"(?<!\\)\b(log|polylog|poly)\b", lambda m: r"\log" if m[1] == "log" else rf"\operatorname{{{m[1]}}}", s)
    s = re.sub(r"(\\[A-Za-z]+)\s+([(),+\-*/^_])", r"\1\2", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _convert_html_sup_sub_prose(prose: str) -> str:
    if "<sup" not in prose.lower() and "<sub" not in prose.lower():
        return prose
    # Preserve English ordinals like 1<sup>st</sup> as plain text.
    text = re.sub(r"(\d+)<sup>(st|nd|rd|th)</sup>", r"\1\2", prose, flags=re.I)

    def _tower(m: re.Match[str]) -> str:
        base = m[1]
        inner = _SUP_SUB_TAG_RE.sub(
            lambda sm: ("^{" if sm[1].lower() == "sup" else "_{") + _html_math_fragment_to_tex(sm[2]) + "}",
            m[2],
        )
        return f"${base}^{{{_html_math_fragment_to_tex(inner)}}}$"

    text = _HTML_TOWER_RE.sub(_tower, text)

    def _base_sup_sub(m: re.Match[str]) -> str:
        base = _html_math_fragment_to_tex(m[1] or m[2] or m[3] or "")
        scripts = "".join(
            ("^{" if sm[1].lower() == "sup" else "_{") + _html_math_fragment_to_tex(sm[2]) + "}"
            for sm in _SUP_SUB_TAG_RE.finditer(m[4])
        )
        return f"${base}{scripts}$"

    return _HTML_BASE_SUP_SUB_RE.sub(_base_sup_sub, text)


def _convert_html_sup_sub(text: str) -> str:
    if "<sup" not in text.lower() and "<sub" not in text.lower():
        return text
    parts: list[str] = []
    pos = 0
    for m in _MATH_SPAN.finditer(text):
        if m.start() > pos:
            parts.append(_convert_html_sup_sub_prose(text[pos : m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    if pos < len(text):
        parts.append(_convert_html_sup_sub_prose(text[pos:]))
    return "".join(parts)


def _strip_markdown_prose(prose: str) -> str:
    text = _unwrap_latex_commands(prose)
    text = re.sub(r"(^|\n)>[ \t]*", r"\1", text)
    text = re.sub(r"(^|\n)#{1,6}[ \t]+", r"\1", text)
    text = re.sub(r"(?<!\w)\[([^\[\]]+)\]\((?:https?://[^)\s]+|mailto:[^)\s]+|[A-Za-z0-9._/#-]+)\)", r"\1", text)
    # Bold **…** (supports nested *italic* and ** … ** with interior spaces, while skipping infix operators like y**(1/m)).
    text = re.sub(
        r"(?<![\w*])\*\*(?!\*)[ \t]*((?:[^*\n]|\*[^*\n]+\*)+?)[ \t]*\*\*(?!\*)",
        lambda m: m.group(1).strip() if m.group(1).strip() else m.group(0),
        text,
    )
    text = re.sub(r"(?<![\w/.-])__(?=\S)(.+?)(?<=\S)__(?![\w/.-])", r"\1", text)
    # Digit-prefixed italicized single-letter variables like `3*n*`, `5.23*n*`, `3*n*/2`.
    text = re.sub(r"(?<=\d)\*([A-Za-z])\*(?![A-Za-z*])", r"\1", text)
    # *italic*, not a^* or x*y; allow Unicode superscripts like `*n*²`.
    text = re.sub(r"(?<![A-Za-z0-9_*\\^])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![A-Za-z0-9_*])", r"\1", text)
    text = re.sub(r"``([^`\n\"]+)(?:''|\")", r"“\1”", text)
    text = re.sub(r"(?<!`)`([^`\n]+)`(?!`)", r"\1", text)
    text = _LATEX_ACCENT_RE.sub(
        lambda m: _LATEX_ACCENTS.get(m.group(1) or m.group(3), {}).get(m.group(2) or m.group(4), m.group(0)),
        text,
    )
    text = re.sub(r"(?<=[.\w])~(?=\w)", " ", text)
    return text


def markdown_text(markdown: str) -> str:
    """Markdown as text for clean(): links become their text, headings/emphasis/code/LaTeX text commands go, math stays intact."""
    markdown = markdown.replace("\x00", " ")
    markdown = re.sub(r"```math[ \t]*\n([\s\S]*?)\n```", lambda m: f"$${m[1].strip()}$$", markdown)
    spans: list[str] = []

    def _stash_math(m: re.Match[str]) -> str:
        span = m.group(0)
        if span.startswith("$`") and span.endswith("`$"):
            span = f"${span[2:-2]}$"
        idx = len(spans)
        spans.append(span)
        return f"\x00M{idx}\x00"

    masked = _MATH_SPAN.sub(_stash_math, markdown)
    stripped = _strip_markdown_prose(masked)
    restored = re.sub(r"\x00M(\d+)\x00", lambda m: spans[int(m.group(1))], stripped)
    return html.escape(restored, quote=False)


def normalize_text(text: str | None) -> str:
    """Single-line plain text with HTML tags, Markdown markup, and LaTeX text commands stripped while preserving math."""
    raw = SURROGATE_PAIR.sub(_join_pair, text or "").replace("\x00", " ").replace("\r\n", "\n")
    raw = _convert_html_sup_sub(raw)
    raw = HTML_TAG.sub(" ", raw)
    raw = html.unescape(raw)
    if not raw.strip():
        return ""
    return clean(markdown_text(raw))


def normalize_summary(text: str | None, n: int = SUMMARY_CHARS) -> str:
    """Normalizes Markdown/fenced-math/LaTeX before collapsing whitespace and trimming without splitting math."""
    return trim(normalize_text(text), n)


def normalize_title(text: str | None) -> str:
    """Canonical record title: clean single-line text without Markdown or LaTeX text-mode wrappers."""
    return normalize_text(text)


def normalize_paragraphs(text: str | None) -> str:
    """Paragraph-preserving normalization for multi-paragraph problem statements (keeps \\n\\n and $$…$$ blocks)."""
    raw = SURROGATE_PAIR.sub(_join_pair, text or "").replace("\x00", " ").replace("\r\n", "\n")
    raw = re.sub(r"```math[ \t]*\n([\s\S]*?)\n```", lambda m: f"\n\n$${m[1].strip()}$$\n\n", raw)
    paragraphs = [normalize_text(p) for p in re.split(r"\n{2,}", raw)]
    return "\n\n".join(p for p in paragraphs if p)


def readme_lead(readme: str) -> tuple[str, str]:
    """A README's first heading, and its first paragraph of prose."""
    head = re.search(r"^#\s+(.+)$", readme, re.M)
    para = next((b for b in re.split(r"\n\s*\n", readme) if b.strip() and not b.lstrip().startswith(("#", "!", "[!", "<", "|", "```"))), "")
    return (head[1].strip() if head else "", para)


def iso_date(text: str | None) -> str:
    """Accepts 2026-10-22T…, 2026/10/22, or 2026-10-22; returns YYYY-MM-DD or ''."""
    m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", text or "")
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def iso_time(text: str | None) -> str | None:
    """A timestamp with an explicit zone as YYYY-MM-DDTHH:MM:SSZ in UTC, else None: a time in an unknown zone is not kept."""
    try:
        at = dt.datetime.fromisoformat((text or "").strip())
    except ValueError:
        return None
    return at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at.tzinfo else None


class MetaParser(HTMLParser):
    """Collects <meta name|property=… content=…> (repeated names become lists), <title>, and the first
    <h1> and <p>, for pages that carry no metadata at all."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.meta: dict[str, list[str]] = {}
        self.title = self.h1 = self.p = ""
        self._in_title = False
        self._in = ""  # "h1" or "p" while inside the first of each
        if text:
            self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "meta" and a.get("content") is not None:
            name = (a.get("name") or a.get("property") or "").lower()
            if name:
                self.meta.setdefault(name, []).append(a["content"] or "")
        self._in_title = tag == "title" and not self.title  # the document's title, not the SVG icons' <title>s after it
        if tag in ("h1", "p") and not getattr(self, tag) and not self._in:
            self._in = tag

    def handle_endtag(self, tag: str) -> None:
        self._in_title = False
        if tag == self._in:
            self._in = ""

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._in:
            setattr(self, self._in, getattr(self, self._in) + data)

    def one(self, name: str) -> str:
        """The first value of a meta tag, or ''."""
        return (self.meta.get(name) or [""])[0]


# ---- Adapters ----


class Source:
    name = ""  # the source label, and the first part of its record ids (<source>/<key>)
    label = ""  # shown on the page
    origin = ""  # "ai-generated" when the venue declares its papers are
    patterns: list[str] = []
    stored: frozenset[str] | set[str] = frozenset()  # record ids already indexed, set by harvest, for a source that pays one request per record

    def match(self, url: str) -> str | None:
        for p in self.patterns:
            m = re.match(p, url.strip())
            if m:
                return self.key_of(m)
        return None

    def key_of(self, m: re.Match[str]) -> str:
        return m.group(1)

    def fetch(self, key: str) -> dict[str, Any]:
        raise NotImplementedError

    def fetch_url(self, url: str) -> dict[str, Any]:
        return self.fetch(self.match(url) or "")

    def refetch(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Fetches the record again, for refresh."""
        return self.fetch(entry["key"])

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        raise NotImplementedError(f"{self.name} has no harvest")

    def entry(self, key: str, **fields: Any) -> dict[str, Any]:
        e = {"key": key, "source": self.name, **{k: v for k, v in fields.items() if v is not None}}
        if self.origin and "origin" not in e:
            e["origin"] = self.origin
        if isinstance(e.get("title"), str):
            e["title"] = normalize_title(e["title"])
        if isinstance(e.get("summary"), str) and e["summary"]:
            e["summary"] = normalize_summary(e["summary"])
        prob = e.get("problem")
        if isinstance(prob, dict) and isinstance(prob.get("statement"), str) and prob["statement"]:
            e["problem"] = {**prob, "statement": normalize_paragraphs(prob["statement"])}
        if not e.get("title"):
            raise SourceError(f"{self.name}:{key} has no title")
        return e


# Venues whose listings are mostly pseudoscience or single-author AI paper factories (shared via site/lib/records/blocklist.json).
BLOCKED_HOSTS: tuple[str, ...] = tuple(_BLOCKLIST["hosts"])
BLOCKED_GH_OWNERS: frozenset[str] = frozenset(_BLOCKLIST["venue_github_owners"])
BLOCKED_VENUE_META_RE = _compile_venue_pattern(_BLOCKLIST["venue_metadata_patterns"])
_BLOCKED_GH_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/[\w.-]+(?:\.git)?(?:[/?#].*)?$|"
    r"^(?!10\.\d)([\w.-]+)/[\w.-]+$",
    re.I,
)


def blocked(url: str) -> bool:
    s = url.strip()
    if m := _BLOCKED_GH_RE.match(s):
        owner = (m[1] or m[2] or "").lower()
        if owner in BLOCKED_GH_OWNERS:
            return True
    host = (urllib.parse.urlsplit(s if "://" in s else f"https://{s}").hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS)


def today() -> str:
    return dt.date.today().isoformat()


# ---- Adapters and discussion helpers, defined in submodules that import the names above ----

from delphi.sources.discussion import (  # noqa: E402, F401
    OEMBED,
    STACKEXCHANGE,
    X_HOSTS,
    discussion_link,
    discussion_link_with_meta,
    page_author,
    parse_oembed,
    stackexchange,
    stackexchange_item,
)
from delphi.sources.general import (  # noqa: E402, F401
    ArXiv,
    Doi,
    GitHub,
    HuggingFace,
    IacrEprint,
    Web,
    Zenodo,
    _parse_citation_cff,
    owner_name,
    repo_title,
)
from delphi.sources.registries import (  # noqa: E402, F401
    AiXivOnline,
    AnthropicCryptoNotes,
    AnthropicScience,
    Cogentic,
    Formalization,
    Hexagon,
    OpenAIMath,
    Palomar,
    YangMillsGroup,
)
from delphi.sources.problems_math import (  # noqa: E402, F401
    FormalConjectures,
    OpenProblemGarden,
    UnsolvedMath,
)
from delphi.sources.problems_physics import (  # noqa: E402, F401
    IampArchive,
    IqoqiOqp,
    OpenQuantumProblems,
    PhysicsCommons,
    PhysicsOpenProblems,
    Qiqc,
    TNLeanProblems,
)

# The first adapter that matches wins, so specific ones come before GitHub, DOI and Web.
SOURCES: list[Source] = [
    OpenAIMath(), Palomar(), AnthropicScience(), AnthropicCryptoNotes(), Cogentic(), YangMillsGroup(), Hexagon(), AiXivOnline(),
    ArXiv(), IacrEprint(), Zenodo(), HuggingFace(), Formalization(), FormalConjectures(), OpenQuantumProblems(),
    TNLeanProblems(), Qiqc(), IqoqiOqp(), PhysicsCommons(), PhysicsOpenProblems(), IampArchive(),
    OpenProblemGarden(), UnsolvedMath(), GitHub(), Doi(), Web(),
]
BY_NAME = {s.name: s for s in SOURCES}


def detect(url: str) -> tuple[Source, str]:
    """The adapter and key for a URL or bare ID. Raises ValueError if nothing matches or the venue is blocked."""
    if blocked(url):
        raise ValueError(f"not taken: {url!r} is on a venue this index does not list")
    for s in SOURCES:
        key = s.match(url)
        if key:
            return s, key
    raise ValueError(f"not a URL or a known ID: {url!r}")


TRACKING = re.compile(r"utm_.*|fbclid|gclid|ref|ref_src|r|s|t")  # query parameters that do not identify a page


def identity(url: str) -> str:
    """What a link points at, so two spellings of one link compare equal: its record id, or for any other page its URL
    over https without fragment, tracking parameters or trailing slash (a blog post can be ?p=15979), with X posts
    under x.com."""
    url = urllib.parse.urldefrag(url.strip())[0]
    try:
        src, key = detect(url)
    except ValueError:
        src, key = BY_NAME["web"], ""
    if src.name != "web":
        return f"{src.name}/{key}"
    u = urllib.parse.urlsplit(url)
    host = "x.com" if u.hostname in X_HOSTS else u.hostname or ""
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(u.query) if not TRACKING.fullmatch(k)])
    return urllib.parse.urlunsplit(("https", host, u.path.rstrip("/"), query, ""))
