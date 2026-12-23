"""Source adapters: one class per site or registry that hosts research outputs.

Each adapter has match(url) -> key or None, fetch(key) -> entry, and harvest(query, n) -> entries.
Entries are plain dicts in the shape of the Entry schema (site/lib/api/openapi.ts). A record that cannot be
read raises NotFound or SourceError.
"""

from __future__ import annotations

import re
import urllib.parse

from delphi.sources.base import (  # noqa: F401
    CACHE,
    DEADLINE,
    DELAY,
    HTML_TAG,
    ROOT,
    SUMMARY_CHARS,
    SURROGATE_PAIR,
    TOKEN,
    USER_AGENT,
    HarvestDeadline,
    MetaParser,
    NotFound,
    Source,
    SourceError,
    Unreachable,
    blocked,
    cache_path,
    clean,
    get,
    get_json,
    get_text,
    invalidate_cache,
    iso_date,
    iso_time,
    markdown_text,
    normalize_paragraphs,
    normalize_summary,
    normalize_text,
    normalize_title,
    readme_lead,
    today,
    trim,
)
from delphi.sources.discussion import (  # noqa: F401
    LINK_CHARS,
    OEMBED,
    RESPONSE_TYPES,
    STACKEXCHANGE,
    X_HOSTS,
    YOUTUBE_HOSTS,
    discussion_link,
    discussion_link_with_meta,
    infer_response_type,
    page_author,
    parse_oembed,
    passage,
    stackexchange,
    stackexchange_item,
)
from delphi.sources.general import (  # noqa: F401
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
from delphi.sources.registries import (  # noqa: F401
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
from delphi.sources.problems_math import (
    FormalConjectures,
    OpenProblemGarden,
    UnsolvedMath,
)
from delphi.sources.problems_physics import (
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
    OpenAIMath(), Palomar(), AnthropicScience(), AnthropicCryptoNotes(), Cogentic(), YangMillsGroup(),
    Hexagon(), AiXivOnline(), ArXiv(), IacrEprint(), Zenodo(), HuggingFace(), Formalization(), FormalConjectures(),
    OpenQuantumProblems(), TNLeanProblems(), Qiqc(), IqoqiOqp(), PhysicsCommons(), PhysicsOpenProblems(),
    IampArchive(), OpenProblemGarden(), UnsolvedMath(), GitHub(), Doi(), Web(),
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
