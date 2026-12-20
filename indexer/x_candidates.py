"""Finds recent X posts that may respond to indexed AI-generated records, through either the X API's recent
search (X_BEARER_TOKEN, up to 7 days) or xAI's x_search tool (XAI_API_KEY, arbitrary date range, verified
live via X's public oEmbed endpoint).

Prints a Markdown report to stdout: each post with its author's name, handle and bio (when available), the
record it is about, and the `python3 indexer/index.py discuss` command to attach it after review. Nothing is
attached, and nothing is written to disk: a post's text is not kept anywhere, as the README promises for X.

  X_BEARER_TOKEN=... python3 indexer/x_candidates.py [--days 4] [--max-results 25]
  XAI_API_KEY=...    python3 indexer/x_candidates.py [--days 7] [--record openai-math/The-abc-conjecture]

A post is about a record when it links the record (its GitHub folder, page or mirror) or matches one of
the static QUERIES or dynamically generated queries for recent/top-cited records. Posts already attached
are left out when SUPABASE_DB_URL is set.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable

import sources as S

SEARCH = "https://api.x.com/2/tweets/search/recent"
XAI_RESPONSES = "https://api.x.ai/v1/responses"
DEFAULT_XAI_MODEL = "grok-4-1-fast-non-reasoning"
NOT_RETWEETS = " -is:retweet"
# (query, records it is about); with an empty list, each post's links identify the record.
QUERIES: list[tuple[str, list[str]]] = [
    ('url:"github.com/openai/math" OR url:"mathcommunity.github.io/oai-math-revised" OR url:"math.mit.edu/~drew" OR url:"serfatysylvia.github.io/AI-proofs-commentary"', []),
    ('url:"github.com/anthropics" OR url:"anthropic.com/research" OR url:"hexagonmath.org" OR url:"palomar-registry.org"', []),
    ('url:"github.com/google-deepmind/formal-papers" OR url:"github.com/google-deepmind/superhuman" OR url:"cogentic_research_papers"', []),
    ('"Exponential Time Hypothesis" OR "ETH is false" OR "refutation of ETH"',
     ["openai-math/The-Exponential-Time-Hypothesis-is-False", "lean/anthropics__formal-math__eth"]),
    ('("local smoothing" OR "Kakeya conjecture") (OpenAI OR proof)', ["openai-math/Local-smoothing-for-the-Euclidean-wave-equation"]),
    ('"quasi-Riemann" OR "quasi Riemann hypothesis"', ["openai-math/The-Quasi-Riemann-Hypothesis"]),
    ('"Siegel zero" OR "Siegel zeros" OR "Siegel zeroes" OR "Landau-Siegel"', ["openai-math/Uniform-exclusion-of-Landau-Siegel-zeros"]),
    ('"Unique Games" (OpenAI OR proof OR proved OR theorem)', ["openai-math/The-Unique-Games-Theorem"]),
    ('"matrix multiplication" ("2.25" OR "9/4")', ["openai-math/Matrix-Multiplication-Nine-Fourths"]),
    ('"integer multiplication" "n log n"', ["openai-math/Integer-multiplication-below-n-log-n"]),
    ('"Fermat\'s Last Theorem" (Lean OR Claude OR formalized OR formalised)',
     ["anthropic-science/formalizing-fermats-last-theorem", "lean/anthropics__fermats-last-theorem"]),
    ('(3SUM OR APSP) (Claude OR Anthropic OR subquadratic OR subcubic)', ["lean/anthropics__formal-math__3sum-apsp"]),
    ('("zeta zeros" OR "critical line") (Claude OR Anthropic)', ["anthropic-science/riemann-zeta", "lean/anthropics__formal-math__zeta23"]),
    ('("nine loops" OR "nine-loop" OR "9-loop") (amplitude OR Claude)', ["anthropic-science/yes-claude-can-do-nine-loops"]),
    ('"Navier-Stokes" (OpenAI OR blowup OR "blow-up")', ["web/openai-navier-stokes", "github/openai__NavierStokesAndEuler"]),
    ('"Haldane gap" (OpenAI OR proof)', ["openai-math/The-periodic-spin-one-Haldane-gap"]),
    ('("Cohen-Lenstra" OR "5-torsion" OR "3-torsion") (DeepMind OR Pagano OR Cogentic OR Bhargava)',
     ["cogentic/cohen_lenstra__average_5_torsion", "cogentic/cohen_lenstra__second_moment_3_torsion"]),
    ('("formal-papers" OR "PaperLib") (DeepMind OR Lean)', ["github/google-deepmind__formal-papers"]),
    ('("Fable 5.2" OR "Hawking-Page" OR "spinless modular bootstrap") (Anthropic OR Claude)',
     ["anthropic-science/claude-black-hole-physics", "hexagon/2611.00174", "hexagon/2611.00175"]),
    ('("exotic four-sphere" OR "exotic 4-sphere") (OpenAI OR Khovanov OR Lean)',
     ["openai-math/Exotic-four-spheres-detected-by-Khovanov-homology", "openai-math/Polynomial-monopole-degrees-and-infinitely-many-exotic-four-spheres"]),
    ('("MIP*=RE" OR "MIP* = RE") (Lean OR Vidick OR channel capacity)',
     ["palomar/PALOMAR-2026-10-09-000012", "github/LionSR__MIPStarRE"]),
]
# Words in a bio that suggest a researcher; the reviewer still decides, as the README asks.
RESEARCHER = re.compile(r"\b(prof(essor)?\.?|mathematician|physicist|computer scientist|theorist|ph\.?d|postdoc|lecturer|faculty|"
                        r"researcher|research scientist|universit(y|é|ät|at)|institut[e]?|college|\.edu)\b", re.I)
SKIP_HANDLES = {"grok"}  # bots that answer every thread
LAB_SOURCES = ("openai-math", "yang-mills-group", "anthropic-science", "cogentic", "hexagon", "palomar", "web", "lean")
SOURCE_QUALIFIERS = {
    "openai-math": '(OpenAI OR Lean OR Sutherland OR "arithmetic tensor")',
    "yang-mills-group": "(OpenAI OR Yang-Mills OR Lean)",
    "anthropic-science": "(Anthropic OR Claude OR Lean)",
    "lean": "(Lean OR formalization OR Claude OR OpenAI)",
    "cogentic": "(Cogentic OR Google OR DeepMind)",
    "hexagon": "(Hexagon OR hexagonmath OR Lean)",
    "palomar": "(Palomar OR palomar-registry OR Lean)",
    "web": "(proof OR Lean OR OpenAI OR Claude)",
    "github": "(Lean OR formalization OR PaperLib OR formal-papers OR OpenAI OR DeepMind)",
}
STATUS_URL = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[^/\s\"'<>)]+/status/(\d+)")
HANDLE_FROM_URL = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/\d+")
HREF_URL = re.compile(r'href=["\'](https?://[^"\']+)["\']')
XAI_RATE_LIMIT = re.compile(r"error 429|rate limit|unable to fetch", re.I)
DEFAULT_XAI_DELAY = 2.5


def norm(url: str) -> str:
    """host/path, lower-case, without www., a trailing slash, or GitHub's tree|blob/<branch>."""
    p = urllib.parse.urlsplit(url.strip())
    path = re.sub(r"^/([^/]+/[^/]+)/(?:tree|blob)/[^/]+", r"/\1", p.path) if p.hostname == "github.com" else p.path
    path = re.sub(r"(?<=\d)v\d+$", "", path.rstrip("/"))  # any version of a preprint: hexagonmath.org/abs/2610.00577v2
    return f"{(p.hostname or '').removeprefix('www.')}{path}".lower()


class Records:
    """The records a post's link can point at: by the OpenAI Math preprint folder, or by the record's URL as a prefix."""

    FOLDER = re.compile(r"github\.com/openai/math/(?:tree|blob)/[^/]+/preprints/([^/?#]+)|oai-math-revised/papers/([^/?#]+)", re.I)

    def __init__(self, entries: Iterable[dict[str, Any]]):
        self.by_id: dict[str, dict[str, Any]] = {}
        self.by_folder: dict[str, str] = {}
        self.prefixes: list[tuple[str, str]] = []
        for e in entries:
            rid = f"{e['source']}/{e['key']}"
            self.by_id[rid] = e
            if e["source"] == "openai-math":
                self.by_folder[e["url"].rstrip("/").rsplit("/", 1)[-1].lower()] = rid
            elif "/" in norm(e.get("url") or ""):  # a bare domain would match every link to that site
                self.prefixes.append((norm(e["url"]), rid))
        self.prefixes.sort(key=lambda p: -len(p[0]))  # the longest, most specific prefix first

    def linked(self, url: str) -> str | None:
        if m := self.FOLDER.search(url):
            return self.by_folder.get((m[1] or m[2]).lower())
        u = norm(url)
        return next((rid for p, rid in self.prefixes if u == p or u.startswith(p + "/")), None)


def record_query(entry: dict[str, Any]) -> str:
    """Builds a focused X search query from a record's title and source lab."""
    title = S.clean(entry.get("title") or "")
    title = re.sub(r"\$[^$]*\$", " ", title)  # strip inline LaTeX
    title = title.replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")
    if ":" in title:
        head = title.split(":", 1)[0].strip()
        if len(head.split()) >= 2:
            title = head
    title = re.sub(r"^(?:The|A|An|On)\s+", "", title, flags=re.I).strip()
    title = re.sub(r'["`()\[\]{}]', "", title)
    words = title.split()[:6]
    while len(words) > 2 and words[-1].lower().strip(" ,.;:-") in {"a", "an", "and", "for", "in", "of", "on", "the", "to", "with"}:
        words.pop()
    phrase = " ".join(words).strip(" ,.;:-")
    if not phrase:
        phrase = entry.get("key", "").replace("-", " ")
    qualifier = SOURCE_QUALIFIERS.get(entry.get("source", ""), "(OpenAI OR Anthropic OR Lean)")
    return f'"{phrase}" {qualifier}'


def dynamic_queries(entries: Iterable[dict[str, Any]], *, citations: dict[str, int] | None = None,
                    since: dt.date | None = None, limit: int = 12,
                    existing: Iterable[tuple[str, list[str]]] = QUERIES) -> list[tuple[str, list[str]]]:
    """Generates queries for recent or top-cited lab records not already covered by static QUERIES."""
    if limit <= 0:
        return []
    citations = citations or {}
    covered = {rid for _, rids in existing for rid in rids}
    cutoff = since.isoformat() if since else ""
    ranked: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for e in entries:
        rid = f"{e['source']}/{e['key']}"
        if rid in covered or not e.get("title"):
            continue
        cites = citations.get(rid, 0)
        pub = (e.get("published") or "")[:10]
        if cites <= 0 and not (cutoff and pub >= cutoff):
            continue
        discussed = len(e.get("discussion") or [])
        # Prioritize undiscussed high-citation records, then recent releases.
        ranked.append(((1 if discussed == 0 else 0, cites, pub), e))
    ranked.sort(key=lambda x: x[0], reverse=True)
    out: list[tuple[str, list[str]]] = []
    seen_families: set[str] = set()
    for _, e in ranked:
        fam = f"{e['source']}:{e.get('family') or e['key']}"
        if fam in seen_families:
            continue
        seen_families.add(fam)
        rid = f"{e['source']}/{e['key']}"
        out.append((record_query(e), [rid]))
        if len(out) >= limit:
            break
    return out


def build_queries(entries: Iterable[dict[str, Any]], *, records_filter: list[str] | None = None,
                  citations: dict[str, int] | None = None, since: dt.date | None = None,
                  dynamic_limit: int = 12, include_static: bool = True) -> list[tuple[str, list[str]]]:
    """Assembles the queries for a run: explicit --record targets, or static QUERIES plus dynamic recent/top-cited records."""
    by_id = {f"{e['source']}/{e['key']}": e for e in entries}
    if records_filter:
        out = []
        for rid in records_filter:
            if e := by_id.get(rid):
                out.append((record_query(e), [rid]))
            else:
                # Allow querying even without a DB load by turning the slug into a phrase.
                slug = rid.split("/", 1)[-1].replace("-", " ").replace("_", " ")
                out.append((f'"{slug}" (OpenAI OR Anthropic OR Lean)', [rid]))
        return out
    base = list(QUERIES) if include_static else list(QUERIES[:2])
    return base + dynamic_queries(entries, citations=citations, since=since, limit=dynamic_limit, existing=base)


# ---- Backend 1: X API v2 recent search ----


def search(query: str, start: dt.datetime, max_results: int, token: str) -> dict[str, Any]:
    params = {"query": query + NOT_RETWEETS, "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "max_results": max(10, min(100, max_results)),
              "tweet.fields": "created_at,author_id,entities,referenced_tweets", "expansions": "author_id",
              "user.fields": "name,username,description,verified,public_metrics"}
    req = urllib.request.Request(f"{SEARCH}?{urllib.parse.urlencode(params)}",
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": S.USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise S.SourceError(f"X API HTTP {e.code} for {query[:40]!r}") from None
    except urllib.error.URLError as e:
        raise S.SourceError(f"cannot reach the X API: {e.reason}") from None


def posts(reply: dict[str, Any], about: list[str], records: Records) -> list[dict[str, Any]]:
    """The reply's posts, each with its author and the records it is about (named by the query or linked)."""
    users = {u["id"]: u for u in (reply.get("includes") or {}).get("users", [])}
    out = []
    for t in reply.get("data") or []:
        if any(r.get("type") == "retweeted" for r in t.get("referenced_tweets") or []):
            continue
        u = users.get(t.get("author_id"), {})
        links = [x.get("unwound_url") or x.get("expanded_url") or "" for x in (t.get("entities") or {}).get("urls", [])]
        ids = list(dict.fromkeys([*about, *filter(None, map(records.linked, links))]))
        ids = [i for i in ids if i in records.by_id]
        if not ids or u.get("username", "").lower() in SKIP_HANDLES:
            continue
        out.append({"id": t["id"], "url": f"https://x.com/{u.get('username', 'i/web')}/status/{t['id']}", "text": t.get("text", ""),
                    "date": (t.get("created_at") or "")[:10], "name": u.get("name", ""), "handle": u.get("username", ""),
                    "bio": u.get("description", ""), "followers": (u.get("public_metrics") or {}).get("followers_count", 0),
                    "researcher": bool(RESEARCHER.search(u.get("description", ""))), "records": ids})
    return out


# ---- Backend 2: xAI Responses API (x_search) + live X oEmbed verification ----


def xai_prompt(query: str, about: list[str], records: Records) -> str:
    """Builds the x_search prompt for one query."""
    if about:
        targets = "; ".join(f"{rid} ({records.by_id[rid].get('title', '')})" if rid in records.by_id else rid for rid in about)
        focus = f"specifically discussing, verifying, extending, or critiquing: {targets} (search terms: {query})"
    else:
        focus = f"linking any of these research pages or repositories: {query}"
    return (
        f"Search X for posts {focus}. "
        "Focus on identifiable mathematicians, scientists, professors, PhDs, Lean formalizers, research labs, or science journalists; "
        "skip retweets, generic AI news aggregators, and @grok. "
        "Output one line per post in the exact format: https://x.com/<handle>/status/<id> | <author's X profile bio>"
    )


def xai_search(prompt: str, start: dt.date, end: dt.date, api_key: str, model: str = DEFAULT_XAI_MODEL,
               *, allowed_handles: list[str] | None = None) -> dict[str, Any]:
    """Queries xAI's Responses API with the x_search tool over [start, end], retrying on HTTP 429 or
    xAI's silent HTTP-200 internal tool-429 responses."""
    tool: dict[str, Any] = {"type": "x_search", "from_date": start.isoformat(), "to_date": end.isoformat()}
    if allowed_handles:
        tool["allowed_x_handles"] = allowed_handles[:10]
    payload = {"model": model, "tools": [tool], "input": prompt}
    for attempt in range(1, 4):
        req = urllib.request.Request(
            XAI_RESPONSES,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": S.USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                reply = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(int(e.headers.get("Retry-After") or 6 * attempt))
                continue
            raise S.SourceError(f"xAI API HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise S.SourceError(f"cannot reach the xAI API: {getattr(e, 'reason', e)}") from None
        # xAI can return HTTP 200 with a rate-limit error string and zero status URLs.
        ids, _ = extract_xai_status_ids(reply)
        raw_text = "\n".join(
            c.get("text") or "" for item in reply.get("output") or [] if item.get("type") == "message"
            for c in item.get("content") or [] if c.get("type") == "output_text"
        )
        if not ids and XAI_RATE_LIMIT.search(raw_text):
            if attempt < 3:
                time.sleep(6 * attempt)
                continue
            raise S.SourceError("xAI x_search internal rate limit (429)")
        return reply
    raise S.SourceError("xAI API failed")


def approved_handles(entries: Iterable[dict[str, Any]]) -> list[str]:
    """Unique researcher handles already attached across indexed discussions, sorted case-insensitively."""
    seen: dict[str, str] = {}
    for e in entries:
        for d in e.get("discussion") or []:
            if m := HANDLE_FROM_URL.search(d.get("url", "")):
                h = m[1]
                if h.lower() not in SKIP_HANDLES and h.lower() != "i":
                    seen.setdefault(h.lower(), h)
    return [seen[k] for k in sorted(seen)]


def handle_batch_prompt(handles: list[str]) -> str:
    """Builds an x_search prompt sweeping a batch of up to 10 approved researcher handles."""
    who = ", ".join(f"@{h}" for h in handles)
    return (
        f"List all posts by {who} discussing AI-generated math, physics, CS, or cryptography proofs, "
        "OpenAI Math, Anthropic formal-math, Hexagon, Palomar, Cogentic, Lean 4 formalizations, "
        "or major recent arXiv preprints. Skip retweets. "
        "Output one line per post in the exact format: https://x.com/<handle>/status/<id> | <short topic>"
    )


def deduplicate_retweets(found_posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drops likely retweet copies that share identical text (modulo URLs) with an earlier status id."""
    seen_norm: set[str] = set()
    kept: list[dict[str, Any]] = []
    # Sort by numeric status id ascending so the original tweet precedes later retweets.
    for p in sorted(found_posts, key=lambda x: int(x["id"]) if str(x.get("id", "")).isdigit() else 0):
        norm_text = re.sub(r"https?://\S+", "", p.get("text") or "").strip().lower()[:120]
        if len(norm_text) >= 40 and norm_text in seen_norm:
            continue
        if len(norm_text) >= 40:
            seen_norm.add(norm_text)
        kept.append(p)
    return kept


def extract_xai_status_ids(reply: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """Extracts unique status ids from xAI output text and citations, plus best-effort bio hints per id."""
    ids: list[str] = []
    bios: dict[str, str] = {}
    for item in reply.get("output") or []:
        if item.get("type") != "message":
            continue
        for content in item.get("content") or []:
            if content.get("type") != "output_text":
                continue
            text = content.get("text") or ""
            for line in text.splitlines():
                if m := STATUS_URL.search(line):
                    sid = m[1]
                    ids.append(sid)
                    if "|" in line:
                        hint = line.split("|", 1)[1].strip()
                        if hint and sid not in bios:
                            bios[sid] = hint[:200]
            for m in STATUS_URL.finditer(text):
                ids.append(m[1])
            for ann in content.get("annotations") or []:
                if m := STATUS_URL.search(ann.get("url") or ""):
                    ids.append(m[1])
    return list(dict.fromkeys(ids)), bios


def verify_oembed(status_id: str) -> dict[str, Any] | None:
    """Verifies a status id live via X's public oEmbed endpoint, returning canonical author, handle, date, text, and links."""
    q = urllib.parse.urlencode({"url": f"https://x.com/i/status/{status_id}", "omit_script": "true", "dnt": "true"})
    try:
        data = S.get_json(f"{S.OEMBED}?{q}", cache=False)
    except (S.NotFound, S.SourceError):
        return None
    parsed = S.parse_oembed(data)
    raw_html = data.get("html") or ""
    # Extract tweet body inside <p ...>...</p> when present, otherwise strip all tags.
    p_match = re.search(r"<p[^>]*>(.*?)</p>", raw_html, re.S | re.I)
    text = S.clean(html.unescape(p_match[1] if p_match else raw_html))
    links = [html.unescape(u) for u in HREF_URL.findall(raw_html)]
    return {**parsed, "id": status_id, "text": text, "links": links}


def expand_shortlink(url: str) -> str:
    """Expands a t.co shortlink via a single non-redirecting HEAD request."""
    if urllib.parse.urlsplit(url).hostname != "t.co":
        return url

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: Any, **kwargs: Any) -> Any:
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(urllib.request.Request(url, method="HEAD", headers={"User-Agent": S.USER_AGENT}), timeout=10)
    except urllib.error.HTTPError as e:
        if loc := e.headers.get("Location"):
            return loc
    except (urllib.error.URLError, TimeoutError):
        pass
    return url


def xai_posts(reply: dict[str, Any], about: list[str], records: Records, *,
              start: dt.date, end: dt.date, known: set[str], max_results: int) -> list[dict[str, Any]]:
    """Verifies status ids returned by xAI via oEmbed and maps them onto indexed records."""
    status_ids, bios = extract_xai_status_ids(reply)
    out = []
    for sid in status_ids:
        if sid in known:
            continue
        if len(out) >= max_results:
            break
        verified = verify_oembed(sid)
        if not verified:
            continue
        handle = verified.get("handle") or ""
        if handle.lower() in SKIP_HANDLES:
            continue
        day = verified.get("date") or ""
        if day and not (start.isoformat() <= day <= end.isoformat()):
            continue
        raw_links = verified.get("links") or []
        links = [expand_shortlink(u) for u in raw_links] if not about else raw_links
        linked = [r for u in links if (r := records.linked(u))]
        ids = list(dict.fromkeys([*about, *linked]))
        if records.by_id:
            ids = [i for i in ids if i in records.by_id]
        if not ids:
            continue
        bio = bios.get(sid, "")
        out.append({
            "id": sid,
            "url": verified["url"],
            "text": verified.get("text", ""),
            "date": day,
            "name": verified.get("author", "") or handle,
            "handle": handle,
            "bio": bio,
            "followers": 0,
            "researcher": bool(RESEARCHER.search(bio)),
            "records": ids,
        })
    return out


def attached_ids(entries: Iterable[dict[str, Any]]) -> set[str]:
    """Status ids of X posts already attached to any record."""
    return {m[1] for e in entries for d in e.get("discussion") or [] if (m := re.search(r"/status/(\d+)", d.get("url", "")))}


def report(found: list[dict[str, Any]], records: Records, start: dt.date, end: dt.date, errors: list[str], checked: bool,
           backend: str = "x") -> str:
    lines = [f"# X posts, {start} to {end}", "",
             f"Found by `x_candidates.py` ({backend} backend); nothing is attached. Keep only identifiable researchers, labs and journals "
             "(no anonymous accounts, aggregators or reposts), and only posts about that record's result.", ""]
    lines += [f"> Not searched: {e}" for e in errors] + ([] if checked else ["> Not checked against attached links (no SUPABASE_DB_URL)."])
    if not found:
        return "\n".join(lines + ["", "No new posts.", ""])
    lines.append(f"{len(found)} posts.")
    for p in sorted(found, key=lambda p: (not p["researcher"], -p["followers"], p["date"])):
        mark = "bio suggests a researcher" if p["researcher"] else "bio does not say"
        meta = f"{mark}, {p['followers']} followers" if p["followers"] else mark
        lines += ["", f"## {p['name']} (@{p['handle']}), {p['date']}: {meta}",
                  f"> {S.trim(p['bio'], 200) or 'no bio returned (check profile on X)'}", "", S.trim(p["text"], 300), ""]
        for rid in p["records"]:
            title = (records.by_id.get(rid) or {}).get("title", "")[:90]
            lines.append(f"- `{rid}`: {title}")
            lines.append(f"  `python3 indexer/index.py discuss {rid} {p['url']}`")
    return "\n".join(lines) + "\n"


def lab_entries() -> list[dict[str, Any]]:
    import index as I  # needs the database only here
    return [e for _, e in I.load("source = ANY(%s)", [list(LAB_SOURCES)])]


def citation_counts() -> dict[str, int]:
    """Citation counts from open_index.records for prioritizing dynamic queries; empty when unavailable."""
    try:
        import store
        if not (store.URL or os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")):
            return {}
        rows = store.conn().execute(
            "SELECT id, citations_count FROM open_index.records WHERE source = ANY(%s) AND citations_count > 0",
            [list(LAB_SOURCES)],
        ).fetchall()
        return {rid: int(cnt) for rid, cnt in rows}
    except (Exception, SystemExit):
        return {}


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=4, help="how far back to search (capped at 7 for X API; arbitrary for xAI)")
    ap.add_argument("--max-results", type=int, default=25, help="posts per query, 10 to 100")
    ap.add_argument("--backend", choices=("auto", "x", "xai"), default="auto",
                    help="search backend: X API v2 (X_BEARER_TOKEN), xAI x_search (XAI_API_KEY), or auto")
    ap.add_argument("--xai-model", default=DEFAULT_XAI_MODEL, help=f"xAI model for --backend xai (default: {DEFAULT_XAI_MODEL})")
    ap.add_argument("--record", action="append", dest="records", help="search only for this record id (repeatable)")
    ap.add_argument("--dynamic-limit", type=int, default=12, help="max dynamic queries for recent/top-cited records (0 to disable)")
    ap.add_argument("--static-only", action="store_true", help="run only the static QUERIES list")
    ap.add_argument("--handles", action="store_true", help="in xai mode, also sweep approved researcher handles in batches of 10")
    ap.add_argument("--xai-delay", type=float, default=DEFAULT_XAI_DELAY, help="seconds to pause between sequential xAI calls")
    a = ap.parse_args(list(argv) if argv is not None else None)

    x_token = os.environ.get("X_BEARER_TOKEN", "").strip()
    xai_key = os.environ.get("XAI_API_KEY", "").strip()
    backend = a.backend
    if backend == "auto":
        backend = "x" if x_token else ("xai" if xai_key else "")
    if backend == "x" and not x_token:
        print("set X_BEARER_TOKEN to an X API bearer token (or use --backend xai with XAI_API_KEY)", file=sys.stderr)
        return 2
    if backend == "xai" and not xai_key:
        print("set XAI_API_KEY to an xAI API key for x_search (or set X_BEARER_TOKEN)", file=sys.stderr)
        return 2
    if not backend:
        print("set X_BEARER_TOKEN (X API recent search) or XAI_API_KEY (xAI x_search)", file=sys.stderr)
        return 2

    try:
        entries = lab_entries()
    except Exception as err:  # no database here: search anyway, against nothing attached
        print(f"records not loaded ({type(err).__name__}); linked posts cannot be matched", file=sys.stderr)
        entries = []
    citations = citation_counts() if entries and not a.static_only and not a.records else {}
    records = Records(entries)
    known = attached_ids(entries)

    end = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    span = min(a.days, 7) if backend == "x" else max(a.days, 1)
    start = end - dt.timedelta(days=span) + dt.timedelta(minutes=1)
    recent_since = end.date() - dt.timedelta(days=30)

    # In xAI mode without explicit --record, prioritize direct link queries + dynamic recent/top-cited queries
    # to avoid burning quota on stale static queries unless --static-only is explicitly requested.
    include_static = True if (backend == "x" or a.static_only) else False
    dyn_limit = 0 if a.static_only else a.dynamic_limit
    queries = build_queries(entries, records_filter=a.records, citations=citations, since=recent_since,
                            dynamic_limit=dyn_limit, include_static=include_static)

    found: dict[str, dict[str, Any]] = {}
    errors = []
    for idx, (query, about) in enumerate(queries):
        try:
            if backend == "x":
                batch = posts(search(query, start, a.max_results, x_token), about, records)
            else:
                if idx > 0 and a.xai_delay > 0:
                    time.sleep(a.xai_delay)
                reply = xai_search(xai_prompt(query, about, records), start.date(), end.date(), xai_key, a.xai_model)
                batch = xai_posts(reply, about, records, start=start.date(), end=end.date(), known=known, max_results=a.max_results)
            for p in batch:
                if p["id"] in known:
                    continue
                seen = found.setdefault(p["id"], p)  # a post found by two queries: one entry, both records
                seen["records"] = list(dict.fromkeys(seen["records"] + p["records"]))
        except S.SourceError as err:
            errors.append(str(err))
    if backend == "xai" and a.handles and entries:
        handles = approved_handles(entries)
        for i in range(0, len(handles), 10):
            hbatch = handles[i:i + 10]
            if a.xai_delay > 0:
                time.sleep(a.xai_delay)
            try:
                reply = xai_search(handle_batch_prompt(hbatch), start.date(), end.date(), xai_key, a.xai_model, allowed_handles=hbatch)
                for p in xai_posts(reply, [], records, start=start.date(), end=end.date(), known=known, max_results=a.max_results):
                    if p["id"] in known:
                        continue
                    seen = found.setdefault(p["id"], p)
                    seen["records"] = list(dict.fromkeys(seen["records"] + p["records"]))
            except S.SourceError as err:
                errors.append(str(err))
    deduped = deduplicate_retweets(list(found.values()))
    sys.stdout.write(report(deduped, records, start.date(), end.date(), errors, checked=bool(entries), backend=backend))
    return 1 if queries and len(errors) == len(queries) else 0


if __name__ == "__main__":
    sys.exit(main())
