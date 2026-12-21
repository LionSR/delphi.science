"""Source adapters: one class per site or registry that hosts research outputs.

Each adapter has match(url) -> key or None, fetch(key) -> entry, and harvest(query, n) -> entries.
Entries are plain dicts in the shape of the Entry schema (site/lib/api/openapi.ts). A record that cannot be
read raises NotFound or SourceError.

Implementations live in `indexer/source_adapters/`:
  - `source_adapters.core`             — HTTP client, text/HTML utilities, blocklist, Source base class
  - `source_adapters.discussions`      — X oEmbed, YouTube, Stack Exchange, and web discussion link readers
  - `source_adapters.github`           — GitHub, Lean Reservoir tarball, and citation-driven repo discovery
  - `source_adapters.archives`         — arXiv, Zenodo, Hugging Face, DOI, and bounded Web fallback
  - `source_adapters.research_venues`  — OpenAI Math, Palomar, Formalization, Anthropic Science, Cogentic, Yang–Mills, Hexagon, aiXiv.online
  - `source_adapters.problems_math`    — Formal Conjectures, Open Problem Garden, UnsolvedMath
  - `source_adapters.problems_physics` — IQOQI OQP, QIQCOP Zoo, Physics Open Problems, Physics Commons, Open Quantum Problems, IAMP Archive, TNLean
"""

from __future__ import annotations

import re
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET

from source_adapters.archives import ArXiv, Doi, HuggingFace, Web, Zenodo, web_key
from source_adapters.core import (
    BLOCKED_GH_OWNERS,
    BLOCKED_HOSTS,
    BLOCKED_VENUE_META_RE,
    CACHE,
    DELAY,
    HERE,
    MINOR_WORDS,
    ROOT,
    SUMMARY_CHARS,
    SURROGATE_PAIR,
    TOKEN,
    USER_AGENT,
    MetaParser,
    NotFound,
    Source,
    SourceError,
    _BLOCKED_GH_RE,
    _BLOCKLIST,
    _join_pair,
    _last_hit,
    blocked,
    clean,
    get,
    get_json,
    get_text,
    iso_date,
    markdown_text,
    owner_name,
    readme_lead,
    repo_title,
    today,
    trim,
)
from source_adapters.discussions import (
    GITHUB_BOILERPLATE,
    GITHUB_HOSTS,
    LINK_CHARS,
    OEMBED,
    SE_ANSWER,
    SE_QUESTION,
    STACKEXCHANGE,
    X_HOSTS,
    YOUTUBE_BOILERPLATE,
    YOUTUBE_HOSTS,
    discussion_link,
    page_author,
    parse_oembed,
    passage,
    stackexchange,
    stackexchange_item,
    web_link,
    youtube,
)
from source_adapters.github import (
    RESERVOIR_DEV_KEYWORDS,
    RESERVOIR_RESEARCH_KEYWORDS,
    RESERVOIR_TARBALL,
    GitHub,
    _NON_REPO_GH_OWNERS,
    _cited_github_repos,
    _claimed_github_repos,
    _parse_citation_cff,
    _parse_mission_manifest,
    _reservoir_entries,
)
from source_adapters.problems_math import FormalConjectures, OpenProblemGarden, UnsolvedMath
from source_adapters.problems_physics import (
    IampArchive,
    IqoqiOqp,
    OpenQuantumProblems,
    PhysicsCommons,
    PhysicsOpenProblems,
    Qiqc,
    TNLeanProblems,
)
from source_adapters.research_venues import (
    AI_NAMES,
    AiXivOnline,
    AnthropicScience,
    Cogentic,
    Formalization,
    Hexagon,
    OpenAIMath,
    Palomar,
    YangMillsGroup,
)

# The first adapter that matches wins, so specific ones come before GitHub, DOI and Web.
SOURCES: list[Source] = [
    OpenAIMath(),
    Palomar(),
    AnthropicScience(),
    Cogentic(),
    YangMillsGroup(),
    Hexagon(),
    AiXivOnline(),
    ArXiv(),
    Zenodo(),
    HuggingFace(),
    Formalization(),
    FormalConjectures(),
    OpenQuantumProblems(),
    TNLeanProblems(),
    Qiqc(),
    IqoqiOqp(),
    PhysicsCommons(),
    PhysicsOpenProblems(),
    IampArchive(),
    OpenProblemGarden(),
    UnsolvedMath(),
    GitHub(),
    Doi(),
    Web(),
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
