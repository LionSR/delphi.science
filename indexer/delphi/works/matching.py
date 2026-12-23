"""Pure title, slug, and person-level author matching for canonical work grouping."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_GREEK_MAP = {
    "α": " alpha ", "β": " beta ", "γ": " gamma ", "δ": " delta ", "ε": " epsilon ",
    "ζ": " zeta ", "η": " eta ", "θ": " theta ", "λ": " lambda ", "μ": " mu ",
    "ν": " nu ", "ξ": " xi ", "π": " pi ", "ρ": " rho ", "σ": " sigma ",
    "τ": " tau ", "φ": " phi ", "χ": " chi ", "ψ": " psi ", "ω": " omega ",
    "Δ": " delta ", "Γ": " gamma ", "Λ": " lambda ", "Π": " pi ", "Σ": " sigma ",
    "Φ": " phi ", "Ψ": " psi ", "Ω": " omega ",
}
_SUBSCRIPT_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹", "01234567890123456789")

_HONORIFIC_RE = re.compile(r"\b(?:ph\.?d\.?|dr\.?|prof\.?|jr\.?|sr\.?|ii|iii|iv)\b", re.I)
_PAREN_HANDLE_RE = re.compile(r"\(([^()]{2,40})\)")
_GH_REPO_RE = re.compile(r"github\.com/([^/\s#?]+/[^/\s#?]+)", re.I)

_AUTHOR_STOP = frozenset({
    "the", "and", "for", "with", "from", "lab", "labs", "team", "group",
    "research", "institute", "university", "authors", "author", "collaboration",
    "anonymous", "unknown", "project", "community", "foundation", "inc", "llc",
    "van", "von", "der", "den", "del", "della", "de", "la", "le", "da", "dos", "das",
})

_ORG_AUTHORS = frozenset({
    "openai", "anthropic", "claude", "google", "google deepmind", "deepmind",
    "nous research", "cogentic", "yang-mills-group", "axiommath", "harmonic",
    "leanprover-community", "qudeleap", "mistral", "meta ai",
})

_SLUG_STOP = frozenset({
    "lean", "lean4", "math", "mathlib", "mathlib4", "proof", "proofs", "formal",
    "formalization", "formalizations", "formalize", "formalized", "theorem", "theorems",
    "conjecture", "conjectures", "paper", "papers", "project", "code", "palomar",
    "erdos", "problem", "problems", "with", "from", "into", "over", "under", "about",
    "public", "main", "repo", "notes", "study", "studies", "results", "result",
    "bound", "bounds", "fixed", "finite", "infinite", "general", "exact", "sharp",
    "explicit", "new", "upper", "lower", "short", "simple", "theory", "model", "models",
    "random", "tree", "trees", "graph", "graphs", "group", "groups", "space", "spaces",
    "function", "functions", "number", "numbers", "series", "value", "values", "linear",
    "equation", "equations",
})


@dataclass(frozen=True)
class LinkEvidence:
    a: str
    b: str
    rule: str
    detail: str = ""


@dataclass(frozen=True)
class WorkGroup:
    work_id: str
    title: str
    members: tuple[tuple[str, str], ...]  # ((record_id, relation), ...)
    rules: tuple[str, ...]


def norm_title(title: str) -> str:
    """Normalizes a title for cross-source exact matching, preserving Greek names and stripping LaTeX wrappers."""
    s = (title or "").translate(_SUBSCRIPT_MAP)
    s = re.sub(r"[\u2010-\u2015\u2212]", " ", s)
    for ch, repl in _GREEK_MAP.items():
        if ch in s:
            s = s.replace(ch, repl)
    # Strip TeX command names that only format text, keep Greek/math command names as words
    s = re.sub(r"\\(?:emph|textbf|textit|text|mathrm|mathbf|mathcal|mathbb|operatorname)\s*\{([^{}]*)\}", r" \1 ", s)
    s = re.sub(r"\\([a-zA-Z]+)", r" \1 ", s)
    s = s.replace("$", " ")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def norm_summary_prefix(summary: str, length: int = 80) -> str:
    s = norm_title(summary)
    return s[:length] if len(s) >= length else ""


def norm_gh_slug(url: str) -> str:
    m = _GH_REPO_RE.search(url or "")
    if not m:
        return ""
    slug = m.group(1).rstrip("/")
    if slug.lower().endswith(".git"):
        slug = slug[:-4]
    return slug.lower()


def record_gh_slug_and_owner(record_id: str, repo_url: str = "") -> tuple[str, str]:
    """Extracts canonical `(owner/repo, owner)` from a record's repo URL or `github/owner__repo` ID."""
    slug = norm_gh_slug(repo_url)
    if not slug and (record_id or "").startswith("github/"):
        slug = record_id[7:].replace("__", "/", 1).lower()
    owner = slug.split("/", 1)[0] if "/" in slug else ""
    return slug, owner


def _ascii_lower(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()


def _normalize_handle(handle: str, *, min_len: int = 4) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "", _ascii_lower(handle))
    return cleaned if len(cleaned) >= min_len else ""


def _parse_author_parts(raw: str) -> tuple[list[tuple[list[str], str]], set[str]]:
    """Returns ([(words, concat_handle), ...], extracted_handles) for an author byline string."""
    entries: list[tuple[list[str], str]] = []
    handles: set[str] = set()
    for part in re.split(r";", raw or ""):
        part = part.strip()
        if not part:
            continue
        for hm in _PAREN_HANDLE_RE.findall(part):
            if h := _normalize_handle(hm, min_len=4):
                handles.add(h)
        cleaned = _PAREN_HANDLE_RE.sub(" ", part)
        cleaned = _HONORIFIC_RE.sub(" ", cleaned)
        # Reorder "Family, Given" if exactly one comma with non-empty sides
        halves = [h.strip() for h in cleaned.split(",") if h.strip()]
        if len(halves) == 2:
            cleaned = f"{halves[1]} {halves[0]}"
        words = [w for w in re.findall(r"[a-z]+", _ascii_lower(cleaned)) if w not in _AUTHOR_STOP]
        if not words:
            continue
        concat = "".join(words)
        if len(words) == 1 and len(concat) >= 4:
            handles.add(concat)
        # Also handle missing-semicolon multi-author strings like "V. Shakhmurov R. Shahmurov"
        entries.append((words, concat))
    return entries, handles


def _is_org_only_author(raw: str) -> bool:
    parts = [p.strip() for p in re.split(r";", raw or "") if p.strip()]
    if not parts:
        return True
    for p in parts:
        low = re.sub(r"\s+", " ", _ascii_lower(p)).strip()
        if low in _ORG_AUTHORS:
            continue
        if re.search(r"\b(?:research|labs?|team|group|community|initiative|institute|university|foundation|ai)\b", low):
            continue
        return False
    return True


def _multiword_entries_match(wa: list[str], wb: list[str]) -> bool:
    """Matches two multi-word parsed author entries by full token overlap or surname + initial/prefix."""
    full_a = {w for w in wa if len(w) >= 2}
    full_b = {w for w in wb if len(w) >= 2}
    if len(full_a) < 2 or len(full_b) < 2:
        return False
    overlap = full_a & full_b
    # (a) Order-invariant full multi-word match (handles East Asian reversed order & middle names)
    if len(overlap) >= 2 and any(len(w) >= 3 for w in overlap):
        return True
    # (b) Shared surname (len >= 4) + matching first-name initial or 3-char prefix from another token
    shared_long = [w for w in overlap if len(w) >= 4]
    if not shared_long:
        return False
    rem_a = [w for w in wa if w not in shared_long]
    rem_b = [w for w in wb if w not in shared_long]
    if not rem_a or not rem_b:
        return False
    has_init_match = any((len(x) == 1 or len(y) == 1) and x[0] == y[0] for x in rem_a for y in rem_b)
    has_prefix_match = any(
        len(x) >= 3 and len(y) >= 3 and (x.startswith(y[:3]) or y.startswith(x[:3]))
        for x in rem_a for y in rem_b
    )
    return has_init_match or has_prefix_match


def _single_token_entry_match(single_words: list[str], other_words: list[str], other_concat: str) -> bool:
    """Matches a distinctive single-word author/handle against a full name or concatenated handle."""
    if len(single_words) != 1 or len(single_words[0]) < 5:
        return False
    tok = single_words[0]
    return tok not in _ORG_AUTHORS and (tok == other_concat or (len(other_words) >= 2 and tok == other_words[0]))


def _entries_match(wa: list[str], ca: str, wb: list[str], cb: str) -> bool:
    """Compares two parsed author entries across multi-word and single-token rules."""
    return (
        _multiword_entries_match(wa, wb)
        or _single_token_entry_match(wa, wb, cb)
        or _single_token_entry_match(wb, wa, ca)
    )


def _handle_matches_entries(handles: set[str], entries: list[tuple[list[str], str]]) -> bool:
    """Matches a GitHub handle / username against a concatenated first+last or last+first person name."""
    for h in handles:
        if h in _ORG_AUTHORS:
            continue
        for words, _ in entries:
            real = [w for w in words if len(w) >= 2]
            if len(real) < 2:
                continue
            fwd = real[0] + real[-1]
            rev = real[-1] + real[0]
            if len(fwd) >= 5 and (fwd in h or rev in h):
                return True
    return False


def _has_distinctive_handle_overlap(ha: set[str], hb: set[str]) -> bool:
    """True when two handle sets share a non-org handle of length >= 6."""
    return any(len(h) >= 6 for h in (ha & hb) - _ORG_AUTHORS)


def person_author_match(authors_a: str, authors_b: str, gh_owner_a: str = "", gh_owner_b: str = "") -> bool:
    """High-precision person-level author matcher.

    Handles East Asian reversed order ('Lin Hanlin' <-> 'Hanlin Lin'), Spanish double surnames
    ('Francisco J. Fernández' <-> 'Fernández Fernández Francisco Javier'), initials
    ('V. Shakhmurov' <-> 'Veli Shakhmurov'), honorifics ('Michael Reale, Ph.D.'), and GitHub
    handles containing concatenated full names ('liubaiying101' <-> 'Baiying Liu',
    'QuanyuTang' <-> 'Quanyu Tang'). Rejects common-surname-only collisions like
    'Hong Liu' vs 'Xizhi Liu'.
    """
    ea, ha = _parse_author_parts(authors_a)
    eb, hb = _parse_author_parts(authors_b)
    if gh_a := _normalize_handle(gh_owner_a, min_len=5):
        ha.add(gh_a)
    if gh_b := _normalize_handle(gh_owner_b, min_len=5):
        hb.add(gh_b)

    for wa, ca in ea:
        for wb, cb in eb:
            if _entries_match(wa, ca, wb, cb):
                return True

    if _handle_matches_entries(ha, eb) or _handle_matches_entries(hb, ea):
        return True
    return _has_distinctive_handle_overlap(ha, hb)


def count_shared_person_authors(authors_a: str, authors_b: str) -> int:
    """Counts distinct person author entries in authors_a that match an entry in authors_b."""
    parts_a = [p.strip() for p in re.split(r";", authors_a or "") if p.strip()]
    parts_b = [p.strip() for p in re.split(r";", authors_b or "") if p.strip()]
    return sum(1 for pa in parts_a if any(person_author_match(pa, pb) for pb in parts_b))


def _pub_year(published: str) -> int | None:
    m = re.match(r"^(\d{4})", published or "")
    return int(m.group(1)) if m else None


def _distinctive_slug_tokens(rname: str) -> list[str]:
    norm = norm_title(rname.replace("_", " ").replace("-", " "))
    out: list[str] = []
    for w in norm.split():
        if w in _SLUG_STOP:
            continue
        if len(w) >= 4 or w in {"chi2", "beta", "zeta", "qit", "mps", "ldt", "sat", "rh"}:
            out.append(w)
    return list(dict.fromkeys(out))


def _title_token_jaccard(nt_a: str, nt_b: str) -> float:
    sa = {w for w in nt_a.split() if len(w) >= 3 and w not in _SLUG_STOP}
    sb = {w for w in nt_b.split() if len(w) >= 3 and w not in _SLUG_STOP}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)
