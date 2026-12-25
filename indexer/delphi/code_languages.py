"""Canonical programming language, proof assistant, and scientific framework/tool extraction and persistence.

Loads the shared taxonomy from `site/lib/records/code-languages.json` and supports three complementary signals:
  1. GitHub Linguist + repository topics via batched GraphQL (`sync_github_languages`).
  2. Negation-aware deterministic rule extraction on AI declarations and text (`extract_code_stack`, `sync_code_languages_rules`).
  3. Helium LLM classification export/import (`export_helium_candidates`, `import_helium_results`) with provenance
     tracking in `languages_by` (`github`, `rules`, `helium`, `github+helium`). DeepSeek's daily answers
     (`delphi.batch.daily`) go through the same import as `deepseek` and `github+deepseek`.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any, Iterable

from delphi.ai_ack.uses import _positive_clauses
from delphi.core.constants import MODEL_LABELERS, site_file

CATALOG_PATH: Path = site_file("lib/records/code-languages.json")


def _load_catalog() -> dict[str, Any]:
    if CATALOG_PATH.exists():
        return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {"ignored_linguist": [], "languages": [], "tools": []}


_CATALOG: dict[str, Any] = _load_catalog()
IGNORED_LINGUIST: frozenset[str] = frozenset(s.lower() for s in _CATALOG.get("ignored_linguist", []))

LANGUAGES: tuple[dict[str, Any], ...] = tuple(_CATALOG.get("languages", []))
TOOLS: tuple[dict[str, Any], ...] = tuple(_CATALOG.get("tools", []))

LANGUAGE_IDS: tuple[str, ...] = tuple(x["id"] for x in LANGUAGES)
TOOL_IDS: tuple[str, ...] = tuple(x["id"] for x in TOOLS)
_LANG_ORDER: dict[str, int] = {x: i for i, x in enumerate(LANGUAGE_IDS)}
_TOOL_ORDER: dict[str, int] = {x: i for i, x in enumerate(TOOL_IDS)}

# Map lowercased GitHub Linguist names and aliases -> canonical IDs.
LINGUIST_TO_LANG: dict[str, str] = {}
LANG_ALIAS_TO_ID: dict[str, str] = {}
for _item in LANGUAGES:
    _id = _item["id"]
    LANG_ALIAS_TO_ID[_id] = _id
    LANG_ALIAS_TO_ID[_item["label"].lower()] = _id
    for _ln in _item.get("linguist") or []:
        LINGUIST_TO_LANG[_ln.lower()] = _id
        LANG_ALIAS_TO_ID[_ln.lower()] = _id
    for _al in _item.get("aliases") or []:
        LANG_ALIAS_TO_ID[_al.lower()] = _id

TOOL_ALIAS_TO_ID: dict[str, str] = {}
for _item in TOOLS:
    _id = _item["id"]
    TOOL_ALIAS_TO_ID[_id] = _id
    TOOL_ALIAS_TO_ID[_item["label"].lower()] = _id
    for _al in _item.get("aliases") or []:
        TOOL_ALIAS_TO_ID[_al.lower()] = _id


def normalize_languages(items: Iterable[str], *, preserve_order: bool = True, max_items: int = 6) -> list[str]:
    """Normalizes language/proof-assistant names or IDs to canonical IDs."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        key = str(raw or "").strip().lower()
        cid = LINGUIST_TO_LANG.get(key) or LANG_ALIAS_TO_ID.get(key)
        if cid and cid not in seen:
            seen.add(cid)
            out.append(cid)
    if not preserve_order:
        out.sort(key=lambda x: _LANG_ORDER.get(x, 999))
    return out[:max_items]


def normalize_tools(items: Iterable[str], *, preserve_order: bool = False, max_items: int = 8) -> list[str]:
    """Normalizes framework/tool names or IDs to canonical IDs."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        key = str(raw or "").strip().lower()
        cid = TOOL_ALIAS_TO_ID.get(key)
        if cid and cid not in seen:
            seen.add(cid)
            out.append(cid)
    if not preserve_order:
        out.sort(key=lambda x: _TOOL_ORDER.get(x, 999))
    return out[:max_items]


def normalize_linguist_languages(
    raw: dict[str, int] | list[dict[str, Any]] | None,
    *,
    min_share: float = 0.05,
    max_langs: int = 4,
) -> list[str]:
    """Converts GitHub Linguist language bytes (REST map or GraphQL edges) into primary-first canonical IDs.

    Filters paper/build boilerplate (TeX, HTML, Makefile, Dockerfile, etc.) and drops secondary Shell scripts.
    """
    if not raw:
        return []
    pairs: list[tuple[str, int]] = []
    if isinstance(raw, dict):
        for name, size in raw.items():
            if isinstance(size, (int, float)) and size > 0:
                pairs.append((str(name), int(size)))
    elif isinstance(raw, list):
        for edge in raw:
            if not isinstance(edge, dict):
                continue
            size = edge.get("size")
            node = edge.get("node") or {}
            name = node.get("name") if isinstance(node, dict) else edge.get("name")
            if name and isinstance(size, (int, float)) and size > 0:
                pairs.append((str(name), int(size)))

    by_id: dict[str, int] = {}
    for name, size in pairs:
        low = name.strip().lower()
        if low in IGNORED_LINGUIST:
            continue
        cid = LINGUIST_TO_LANG.get(low)
        if not cid:
            continue
        by_id[cid] = by_id.get(cid, 0) + size

    if not by_id:
        return []

    total = sum(by_id.values())
    if "shell" in by_id and len(by_id) > 1 and (by_id["shell"] / total) < 0.5:
        by_id.pop("shell")
        total = sum(by_id.values())

    ordered = sorted(by_id.items(), key=lambda kv: (-kv[1], _LANG_ORDER.get(kv[0], 999)))
    out: list[str] = []
    for idx, (cid, size) in enumerate(ordered):
        if idx == 0 or (size / total) >= min_share:
            out.append(cid)
        if len(out) >= max_langs:
            break
    return out


def extract_github_topics_stack(topics: Iterable[str]) -> tuple[list[str], list[str]]:
    """Extracts canonical languages and tools from GitHub repository topics."""
    langs: list[str] = []
    tools: list[str] = []
    for raw in topics:
        t = str(raw or "").strip().lower().replace("_", "-")
        if not t:
            continue
        if t in ("lean4", "lean-4", "lean-prover", "lean"):
            langs.append("lean")
        elif t in ("rocq", "coq", "coq-prover"):
            langs.append("rocq")
        elif t in ("isabelle", "isabelle-hol"):
            langs.append("isabelle")
        elif t in ("sagemath",):
            langs.append("sage")
        elif t in ("wolfram-language", "mathematica"):
            langs.append("mathematica")
        elif t in LANG_ALIAS_TO_ID and len(t) >= 3:
            langs.append(LANG_ALIAS_TO_ID[t])
        if t in TOOL_ALIAS_TO_ID:
            tools.append(TOOL_ALIAS_TO_ID[t])
    return normalize_languages(langs), normalize_tools(tools)


# High-precision word-boundary regexes for free-text extraction (quotes, abstracts, availability text).
# Short/ambiguous names (C, R, Go, GAP, Magma, Sage, Lean, Julia, Z3, Triton) require code/math-software context.
_LANG_PATTERNS: dict[str, re.Pattern[str]] = {
    "python": re.compile(r"\b(?:python\s*3?|cython|cpython|pypy)\b", re.I),
    "lean": re.compile(
        r"\blean\s*[34]\b|\bmathlib4?\b|\blean\s+(?:proof|proofs|formali[sz]\w*|code|library|prover|repository|scripts?|files?|verification|kernel)\b"
        r"|\b(?:formali[sz]\w*|verified|checked|proved|proven|written|implemented)\s+(?:\w+\s+){0,3}in\s+lean\b",
        re.I,
    ),
    "cpp": re.compile(r"(?<!\w)(?:c\+\+|cpp)(?!\w)", re.I),
    "c": re.compile(
        r"\bC\s*/\s*C\+\+|\bC\s+(?:code|codebase|scripts?|programs?|implementation|library|compiler|extension|kernels?|routines?|bindings?)\b"
        r"|\b(?:written|implemented|coded|programmed)\s+in\s+C\b(?!\s*[+#\d])",
    ),
    "julia": re.compile(r"\bJulia\b(?!\s+sets?\b)(?=(?:[^.;]{0,40}\b(?:code|script|scripts|package|packages|language|implementation|simulation|numerical|library|notebook|environment)\b|\s*\d|\s*\.jl))|\b(?:in|using|with)\s+Julia\b(?!\s+sets?\b)|\bJuliaLang\b", re.I),
    "rust": re.compile(r"\bRust\b(?:\s+(?:code|codebase|crate|library|implementation|program|scripts?|language|compiler))|\b(?:in|using|written\s+in|implemented\s+in)\s+Rust\b|\bRustLang\b", re.I),
    "cuda": re.compile(r"\b(?:CUDA|cuBLAS|cuSPARSE|cuSolver)\b", re.I),
    "mathematica": re.compile(r"\b(?:Mathematica|Wolfram\s+Language|WolframScript|Wolfram\s+Mathematica)\b", re.I),
    "matlab": re.compile(r"\b(?:MATLAB|GNU\s+Octave)\b", re.I),
    "r": re.compile(
        r"\bR\s+(?:code|scripts?|packages?|programming|statistical\s+(?:software|environment)|implementation|markdown)\b"
        r"|\b(?:written|implemented|coded|programmed)\s+in\s+R\b(?=\s*(?:[,.;)]|\band\b|\bfor\b|\bto\b|\bwith\b|$))"
        r"|\bRStudio\b",
    ),
    "fortran": re.compile(r"\bFortran(?:\s*(?:77|90|95|2003|2008|2018))?\b", re.I),
    "jupyter": re.compile(r"\bJupyter(?:\s+notebooks?|\s*Lab)?\b", re.I),
    "typescript": re.compile(r"\bTypeScript\b", re.I),
    "javascript": re.compile(r"\b(?:JavaScript|Node\.?js)\b", re.I),
    "go": re.compile(r"\bGolang\b|\bGo\s+(?:code|codebase|programs?|library|implementation|compiler|language)\b"),
    "java": re.compile(r"\bJava\b(?!\s*Script)", re.I),
    "haskell": re.compile(r"\bHaskell\b", re.I),
    "ocaml": re.compile(r"\bOCaml\b", re.I),
    "scala": re.compile(r"\bScala\b(?:\s+(?:code|library|implementation|language))|\b(?:in|using)\s+Scala\b"),
    "zig": re.compile(r"\bZig\s+(?:code|compiler|language|implementation)\b"),
    "swift": re.compile(r"\bSwift\s+(?:code|language|implementation|package)\b"),
    "csharp": re.compile(r"(?<!\w)C#(?!\w)|\bC-Sharp\b", re.I),
    "shell": re.compile(r"\b(?:Bash|Shell)\s+scripts?\b", re.I),
    "sql": re.compile(r"\b(?:SQL|PostgreSQL|SQLite|DuckDB)\b"),
    "sage": re.compile(r"\bSageMath\b|\bSage\s+(?:code|scripts?|notebooks?|software|computations?)\b", re.I),
    "gap": re.compile(r"\bGAP\s*(?:4|package|system|software|code|scripts?|computations?)\b|\b(?:in|using)\s+GAP\b"),
    "magma": re.compile(r"\bMagma\s+(?:code|scripts?|computations?|software|system|package|algebra)\b|\b(?:in|using)\s+Magma\b"),
    "pari": re.compile(r"\bPARI\s*/\s*GP\b|\bPARI-GP\b", re.I),
    "maple": re.compile(r"\bMaple\s+(?:code|scripts?|software|worksheet|computations?|package)\b|\b(?:in|using)\s+Maple\b"),
    "verilog": re.compile(r"\b(?:SystemVerilog|Verilog|VHDL)\b", re.I),
    "rocq": re.compile(r"\b(?:Rocq(?:\s+Prover)?|Coq)\b(?!\s+au\s+vin)", re.I),
    "isabelle": re.compile(r"\bIsabelle(?:/HOL)?\b", re.I),
    "agda": re.compile(r"\b(?:Cubical\s+)?Agda\b", re.I),
    "metamath": re.compile(r"\bMetamath\b", re.I),
    "hol-light": re.compile(r"\bHOL\s*Light\b|\bHOL4\b", re.I),
    "mizar": re.compile(r"\bMizar\b", re.I),
    "idris": re.compile(r"\bIdris\s*2?\b", re.I),
    "tlaplus": re.compile(r"\bTLA\+", re.I),
}

_TOOL_PATTERNS: dict[str, re.Pattern[str]] = {
    "mathlib": re.compile(r"\bMathlib\s*4?\b", re.I),
    "pytorch": re.compile(r"\bPyTorch\b", re.I),
    "jax": re.compile(r"\b(?:JAX|Flax|Optax|Equinox)\b"),
    "tensorflow": re.compile(r"\b(?:TensorFlow|Keras)\b", re.I),
    "numpy": re.compile(r"\bNumPy\b", re.I),
    "scipy": re.compile(r"\bSciPy\b", re.I),
    "sympy": re.compile(r"\bSymPy\b", re.I),
    "scikit-learn": re.compile(r"\b(?:scikit-learn|sklearn)\b", re.I),
    "triton": re.compile(r"\bTriton\s+(?:kernels?|compiler|code|GPU|DSL)\b|\bOpenAI\s+Triton\b", re.I),
    "qiskit": re.compile(r"\bQiskit\b", re.I),
    "pennylane": re.compile(r"\bPennyLane\b", re.I),
    "cirq": re.compile(r"\bCirq\b"),
    "qutip": re.compile(r"\bQuTiP\b", re.I),
    "itensor": re.compile(r"\bITensors?(?:\.jl)?\b", re.I),
    "tenpy": re.compile(r"\bTeNPy\b", re.I),
    "openmm": re.compile(r"\bOpenMM\b", re.I),
    "lammps": re.compile(r"\bLAMMPS\b"),
    "z3": re.compile(r"\b(?:Z3Py|Z3\s+(?:SMT|solver|theorem\s+prover)|SMT\s+solver\s+Z3)\b|\b(?:using|with|via)\s+Z3\b"),
    "cvc5": re.compile(r"\b(?:cvc5|CVC4)\b", re.I),
    "gurobi": re.compile(r"\bGurobi(?:py)?\b", re.I),
    "cvxpy": re.compile(r"\b(?:CVXPY|MOSEK)\b", re.I),
    "sat-solver": re.compile(r"\b(?:CaDiCaL|Kissat|MiniSat|CryptoMiniSat|PySAT|SAT\s+solvers?)\b", re.I),
    "matplotlib": re.compile(r"\b(?:Matplotlib|Seaborn)\b", re.I),
    "tikz": re.compile(r"\b(?:TikZ|PGFPlots|Asymptote)\b", re.I),
}


_COMMA_NOT_CUT = re.compile(r",\s*(?:and\s+)?not\b", re.I)


def extract_code_stack(text: str | None) -> tuple[list[str], list[str]]:
    """Extracts canonical `(languages, code_tools)` from free text with clause-level negation filtering."""
    raw = (text or "").strip()
    if not raw:
        return [], []
    clauses = []
    for cl in _positive_clauses(raw):
        m = _COMMA_NOT_CUT.search(cl)
        trimmed = cl[: m.start()].strip() if m else cl
        if trimmed:
            clauses.append(trimmed)
    if not clauses:
        return [], []
    joined = " ; ".join(clauses)
    langs: list[str] = []
    for cid in LANGUAGE_IDS:
        pat = _LANG_PATTERNS.get(cid)
        if pat and pat.search(joined):
            langs.append(cid)
    tools: list[str] = []
    for cid in TOOL_IDS:
        pat = _TOOL_PATTERNS.get(cid)
        if pat and pat.search(joined):
            tools.append(cid)
    # Mathlib implies Lean.
    if "mathlib" in tools and "lean" not in langs:
        langs.append("lean")
    return normalize_languages(langs, preserve_order=False), normalize_tools(tools, preserve_order=False)


def labeled_by(provenance: str) -> str:
    """The model in a `languages_by` tag, or ""."""
    return next((p for p in provenance.split("+") if p in MODEL_LABELERS), "")


def merge_provenance(old_by: str, new_by: str) -> str:
    """Combines `languages_by` provenance tags: `rules`, `github`, a model of MODEL_LABELERS, or `github+<model>`."""
    old = (old_by or "").strip().lower()
    new = (new_by or "").strip().lower()
    if not new:
        return old
    model = labeled_by(new) or labeled_by(old)
    if model and "github" in (*old.split("+"), *new.split("+")):
        return f"github+{model}"
    if new == "github" or labeled_by(new):
        return new
    return old or new


def merge_code_stack(
    *,
    old_langs: Iterable[str],
    old_tools: Iterable[str],
    old_by: str,
    new_langs: Iterable[str],
    new_tools: Iterable[str],
    new_by: str,
) -> tuple[list[str], list[str], str]:
    """Merges languages and tools with provenance precedence:

    - GitHub Linguist languages take primary ordering over rule/Helium guesses, while appending non-overlapping Helium languages
      (e.g., if a paper also mentions Mathematica alongside a Python repo).
    - Tools always union cleanly across GitHub topics and Helium/rules.
    - `rules` never overwrites `github` or a model's answer.
    """
    ob = (old_by or "").strip().lower()
    nb = (new_by or "").strip().lower()
    ol = normalize_languages(old_langs, preserve_order=True)
    ot = normalize_tools(old_tools)
    nl = normalize_languages(new_langs, preserve_order=True)
    nt = normalize_tools(new_tools)

    if nb == "rules" and ob not in ("", "rules"):
        return ol, ot, ob

    if nb == "github":
        # GitHub Linguist is authoritative for primary language order; keep extra Helium languages if any.
        if labeled_by(ob):
            merged_l = normalize_languages([*nl, *ol], preserve_order=True)
        else:
            merged_l = nl or ol
        merged_t = normalize_tools([*ot, *nt])
        return merged_l, merged_t, merge_provenance(ob, nb)

    if nb in MODEL_LABELERS:
        if "github" in ob.split("+"):
            # Keep GitHub primary language order, allow Helium to refine Jupyter or add paper-only languages.
            base = [x for x in ol if not (x == "jupyter" and "python" in nl)]
            merged_l = normalize_languages([*base, *nl], preserve_order=True)
            merged_t = normalize_tools([*ot, *nt])
            return merged_l, merged_t, merge_provenance(ob, nb)
        return nl, nt, nb

    # rules (when old_by is empty or rules)
    return nl, nt, "rules"


def apply_code_languages_batch(
    conn: Any,
    rows: list[dict[str, Any]],
    *,
    batch_size: int = 500,
) -> tuple[int, int]:
    """Batch-updates `languages`, `code_tools`, and `languages_by` in both `open_index.records` and `open_index.entries`.

    Each row in `rows` has: `{"id": str, "languages": list[str], "code_tools": list[str], "languages_by": str}`.
    Updating `open_index.records` automatically syncs `open_index.record_ai_usage` via trigger.
    """
    import delphi.db.store as store

    if not rows:
        return 0, 0
    has_lang_col = store.has_column(conn, "records", "languages")
    has_tool_col = store.has_column(conn, "records", "code_tools")
    rec_updated = 0
    ent_updated = 0
    with conn.cursor() as cur:
        for start in range(0, len(rows), batch_size):
            chunk = rows[start : start + batch_size]
            raw = json.dumps(chunk, ensure_ascii=False)
            col_sets: list[str] = []
            if has_lang_col:
                col_sets.append(
                    "languages = coalesce((SELECT array_agg(x) FROM jsonb_array_elements_text(v.languages) AS x), '{}'::text[])"
                )
            if has_tool_col:
                col_sets.append(
                    "code_tools = coalesce((SELECT array_agg(x) FROM jsonb_array_elements_text(v.code_tools) AS x), '{}'::text[])"
                )
            col_prefix = (",\n                    ".join(col_sets) + ",\n                    ") if col_sets else ""
            cur.execute(
                f"""
                UPDATE open_index.records AS r
                SET {col_prefix}record = (
                        r.record - 'languages' - 'code_tools' - 'languages_by'
                        || CASE WHEN jsonb_array_length(v.languages) > 0 THEN jsonb_build_object('languages', v.languages) ELSE '{{}}'::jsonb END
                        || CASE WHEN jsonb_array_length(v.code_tools) > 0 THEN jsonb_build_object('code_tools', v.code_tools) ELSE '{{}}'::jsonb END
                        || CASE WHEN v.languages_by <> '' THEN jsonb_build_object('languages_by', v.languages_by) ELSE '{{}}'::jsonb END
                    ),
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, languages jsonb, code_tools jsonb, languages_by text)
                WHERE r.id = v.id
                """,
                [raw],
            )
            rec_updated += cur.rowcount
            cur.execute(
                """
                UPDATE open_index.entries AS e
                SET entry = (
                        e.entry - 'languages' - 'code_tools' - 'languages_by'
                        || CASE WHEN jsonb_array_length(v.languages) > 0 THEN jsonb_build_object('languages', v.languages) ELSE '{}'::jsonb END
                        || CASE WHEN jsonb_array_length(v.code_tools) > 0 THEN jsonb_build_object('code_tools', v.code_tools) ELSE '{}'::jsonb END
                        || CASE WHEN v.languages_by <> '' THEN jsonb_build_object('languages_by', v.languages_by) ELSE '{}'::jsonb END
                    ),
                    version = e.version + 1,
                    updated_at = now()
                FROM jsonb_to_recordset(%s::jsonb) AS v(id text, languages jsonb, code_tools jsonb, languages_by text)
                WHERE e.id = v.id
                """,
                [raw],
            )
            ent_updated += cur.rowcount
    return rec_updated, ent_updated


def _gh_graphql(query: str, token: str) -> dict[str, Any]:
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "delphi-code-languages/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def fetch_github_repo_stacks(slugs: list[str], token: str, *, batch_size: int = 40) -> dict[str, tuple[list[str], list[str]]]:
    """Batch-fetches GitHub Linguist languages and repository topics via GraphQL for `owner/repo` slugs."""
    unique = list(dict.fromkeys(s for s in slugs if "/" in s))
    out: dict[str, tuple[list[str], list[str]]] = {}
    for start in range(0, len(unique), batch_size):
        chunk = unique[start : start + batch_size]
        fields = []
        for i, slug in enumerate(chunk):
            owner, name = slug.split("/", 1)
            o_esc = owner.replace("\\", "").replace('"', "")
            n_esc = name.replace("\\", "").replace('"', "")
            fields.append(
                f'r{i}: repository(owner: "{o_esc}", name: "{n_esc}") {{ '
                f'languages(first: 8, orderBy: {{field: SIZE, direction: DESC}}) {{ edges {{ size node {{ name }} }} }} '
                f'repositoryTopics(first: 10) {{ nodes {{ topic {{ name }} }} }} }}'
            )
        try:
            payload = _gh_graphql("query { " + " ".join(fields) + " }", token)
        except Exception as err:
            print(f"  [code-languages] GraphQL batch {start} error: {err}", file=sys.stderr, flush=True)
            continue
        data = payload.get("data") or {}
        for i, slug in enumerate(chunk):
            node = data.get(f"r{i}")
            if not isinstance(node, dict):
                continue
            edges = (node.get("languages") or {}).get("edges") or []
            topics = [
                ((n or {}).get("topic") or {}).get("name") or ""
                for n in ((node.get("repositoryTopics") or {}).get("nodes") or [])
            ]
            langs = normalize_linguist_languages(edges)
            topic_langs, topic_tools = extract_github_topics_stack(topics)
            merged_langs = normalize_languages([*langs, *topic_langs], preserve_order=True)
            out[slug.lower()] = (merged_langs, topic_tools)
    return out


def sync_github_languages(conn: Any, token: str, *, dry_run: bool = False, limit: int = 0) -> dict[str, int]:
    """Syncs GitHub Linguist languages & topics for repo-backed records and papers with linked GitHub repositories."""
    import delphi.core as CC

    sql = """
        SELECT id, source, url,
               coalesce(record->>'repo', '') AS repo,
               record->'repositories' AS repositories,
               coalesce(record->'languages', '[]'::jsonb) AS languages,
               coalesce(record->'code_tools', '[]'::jsonb) AS code_tools,
               coalesce(record->>'languages_by', '') AS languages_by,
               formalized
        FROM open_index.records
        WHERE NOT gone
          AND (
            source IN ('github', 'lean', 'app', 'palomar', 'yang-mills-group')
            OR coalesce(record->>'repo', '') LIKE '%github.com/%'
            OR (jsonb_typeof(record->'repositories') = 'array' AND jsonb_array_length(record->'repositories') > 0)
          )
        ORDER BY id
    """ + (f" LIMIT {int(limit)}" if limit else "")
    rows = conn.execute(sql).fetchall()

    # Track Palomar monorepos so subpath/multi-theorem Palomar records default cleanly to ['lean']
    # instead of inheriting a whole monorepo's Python/CI scripts.
    pal_counts: dict[str, int] = {}
    parsed: list[tuple[str, str, str, str, list[dict[str, Any]], list[str], list[str], str, bool]] = []
    needed_slugs: list[str] = []

    for rid, src, url, repo, repos_json, old_l, old_t, old_by, formalized in rows:
        repos_list = repos_json if isinstance(repos_json, list) else []
        slug = CC.norm_gh_repo(repo) or CC.norm_gh_repo(url) or ""
        if src == "palomar" and slug:
            pal_counts[slug.lower()] = pal_counts.get(slug.lower(), 0) + 1
        parsed.append((rid, src, url or "", slug, repos_list, list(old_l or []), list(old_t or []), old_by or "", bool(formalized)))

    for rid, src, url, slug, repos_list, _old_l, _old_t, _old_by, _formalized in parsed:
        is_pal_mono = bool(src == "palomar" and slug and (slug.lower() in CC.DEDICATED_MONOREPOS or pal_counts.get(slug.lower(), 0) > 1))
        if slug and not is_pal_mono:
            needed_slugs.append(slug)
        for link in repos_list:
            if isinstance(link, dict) and link.get("url"):
                lslug = CC.norm_gh_repo(str(link["url"]))
                if lslug:
                    needed_slugs.append(lslug)

    stacks = fetch_github_repo_stacks(needed_slugs, token) if needed_slugs else {}

    updates: list[dict[str, Any]] = []
    repo_link_updates: list[tuple[str, list[dict[str, Any]]]] = []
    for rid, src, url, slug, repos_list, old_l, old_t, old_by, formalized in parsed:
        is_pal_mono = bool(src == "palomar" and slug and (slug.lower() in CC.DEDICATED_MONOREPOS or pal_counts.get(slug.lower(), 0) > 1))
        gh_langs: list[str] = []
        gh_tools: list[str] = []
        if is_pal_mono or src == "palomar":
            if slug and not is_pal_mono and slug.lower() in stacks:
                gh_langs, gh_tools = stacks[slug.lower()]
            if "lean" not in gh_langs:
                gh_langs = normalize_languages(["lean", *gh_langs], preserve_order=True)
        elif slug and slug.lower() in stacks:
            gh_langs, gh_tools = stacks[slug.lower()]
            if src == "lean" and "lean" not in gh_langs:
                gh_langs = normalize_languages(["lean", *gh_langs], preserve_order=True)

        # Enrich linked repositories[] on papers and propagate their languages to the paper.
        if repos_list:
            new_repos: list[dict[str, Any]] = []
            repo_links_changed = False
            for link in repos_list:
                if not isinstance(link, dict):
                    new_repos.append(link)
                    continue
                link_copy = dict(link)
                lslug = CC.norm_gh_repo(str(link.get("url") or ""))
                if lslug and lslug.lower() in stacks:
                    ll, lt = stacks[lslug.lower()]
                    if ll:
                        if link_copy.get("languages") != ll:
                            link_copy["languages"] = ll
                            repo_links_changed = True
                        gh_langs = normalize_languages([*gh_langs, *ll], preserve_order=True)
                    if lt:
                        gh_tools = normalize_tools([*gh_tools, *lt])
                new_repos.append(link_copy)
            if repo_links_changed:
                repo_link_updates.append((rid, new_repos))

        if not gh_langs and not gh_tools:
            continue
        merged_l, merged_t, merged_by = merge_code_stack(
            old_langs=old_l,
            old_tools=old_t,
            old_by=old_by,
            new_langs=gh_langs,
            new_tools=gh_tools,
            new_by="github",
        )
        if merged_l != old_l or merged_t != old_t or merged_by != old_by:
            updates.append({
                "id": rid,
                "languages": merged_l,
                "code_tools": merged_t,
                "languages_by": merged_by,
            })

    rec_w, ent_w = (0, 0)
    if not dry_run:
        if updates:
            rec_w, ent_w = apply_code_languages_batch(conn, updates)
        if repo_link_updates:
            with conn.cursor() as cur:
                for rid, new_repos in repo_link_updates:
                    raw_repos = json.dumps(new_repos, ensure_ascii=False)
                    cur.execute(
                        "UPDATE open_index.records SET record = jsonb_set(record, '{repositories}', %s::jsonb, true), updated_at = now() WHERE id = %s",
                        [raw_repos, rid],
                    )
                    cur.execute(
                        "UPDATE open_index.entries SET entry = jsonb_set(entry, '{repositories}', %s::jsonb, true), version = version + 1, updated_at = now() WHERE id = %s",
                        [raw_repos, rid],
                    )

    return {
        "scanned_records": len(parsed),
        "unique_repos_queried": len(set(s.lower() for s in needed_slugs)),
        "repos_resolved": len(stacks),
        "updated": len(updates),
        "repo_links_enriched": len(repo_link_updates),
        "records_written": rec_w,
        "entries_written": ent_w,
    }


def sync_code_languages_rules(conn: Any, *, dry_run: bool = False) -> dict[str, int]:
    """Deterministic backfill of `languages` and `code_tools` from AI declaration quotes and formalization flags.

    Preserves rows already classified by GitHub or a model.
    """
    rows = conn.execute(
        """
        WITH candidates AS (
            SELECT u.id, u.quote, u.ai_uses
            FROM open_index.record_ai_usage u
            WHERE NOT u.gone
              AND (u.ai_uses && ARRAY['code', 'formalization']::text[] OR u.quote <> '')
            UNION
            SELECT r.id, '' AS quote, '{}'::text[] AS ai_uses
            FROM open_index.records r
            WHERE NOT r.gone AND r.formalized
        )
        SELECT r.id,
               coalesce(nullif(c.quote, ''), r.record->'ai_acknowledgement'->>'quote', '') AS quote,
               r.formalized,
               r.source,
               coalesce(r.record->'languages', '[]'::jsonb) AS languages,
               coalesce(r.record->'code_tools', '[]'::jsonb) AS code_tools,
               coalesce(r.record->>'languages_by', '') AS languages_by,
               c.ai_uses
        FROM (
            SELECT id, max(quote) AS quote,
                   coalesce(array_agg(DISTINCT u_el) FILTER (WHERE u_el IS NOT NULL), '{}'::text[]) AS ai_uses
            FROM candidates
            LEFT JOIN LATERAL unnest(ai_uses) AS u_el ON true
            GROUP BY id
        ) c
        JOIN open_index.records r ON r.id = c.id
        WHERE NOT r.gone
          AND coalesce(r.record->>'languages_by', '') IN ('', 'rules')
        ORDER BY r.id
        """
    ).fetchall()

    updates: list[dict[str, Any]] = []
    for rid, quote, formalized, source, old_l, old_t, old_by, ai_uses in rows:
        langs, tools = extract_code_stack(quote)
        if formalized and "lean" not in langs and source in ("palomar", "lean", "formal-conjectures"):
            langs = normalize_languages(["lean", *langs], preserve_order=True)
        elif formalized and "lean" not in langs and not langs:
            langs = ["lean"]
        if not langs and not tools:
            continue
        old_l_list = list(old_l or [])
        old_t_list = list(old_t or [])
        if old_by != "rules" or old_l_list != langs or old_t_list != tools:
            updates.append({
                "id": rid,
                "languages": langs,
                "code_tools": tools,
                "languages_by": "rules",
            })

    rec_w, ent_w = (0, 0)
    if not dry_run and updates:
        rec_w, ent_w = apply_code_languages_batch(conn, updates)

    return {
        "checked": len(rows),
        "updated": len(updates),
        "records_written": rec_w,
        "entries_written": ent_w,
    }


def export_helium_candidates(
    conn: Any,
    *,
    limit: int = 2000,
    only_unclassified: bool = True,
) -> list[dict[str, Any]]:
    """Exports `use:code` / `use:formalization` and code-backed records for Helium language/framework classification."""
    by_filter = (
        "AND coalesce(r.record->>'languages_by', '') !~ '(helium|deepseek)'"
        if only_unclassified
        else ""
    )
    rows = conn.execute(
        f"""
        SELECT r.id,
               r.source,
               r.title,
               coalesce(r.abstract, '') AS abstract,
               coalesce(u.quote, '') AS quote,
               coalesce(u.ai_uses, '{{}}'::text[]) AS ai_uses,
               coalesce(r.record->'languages', '[]'::jsonb) AS languages,
               coalesce(r.record->'code_tools', '[]'::jsonb) AS code_tools,
               coalesce(r.record->>'languages_by', '') AS languages_by
        FROM open_index.records r
        LEFT JOIN open_index.record_ai_usage u ON u.id = r.id
        WHERE NOT r.gone
          {by_filter}
          AND (
            (u.id IS NOT NULL AND u.ai_uses && ARRAY['code', 'formalization']::text[] AND u.quote <> '')
            OR (r.category = 'library' AND coalesce(r.record->'languages', '[]'::jsonb) = '[]'::jsonb)
          )
        ORDER BY
          (coalesce(r.record->'languages', '[]'::jsonb) = '[]'::jsonb) DESC,
          r.published DESC NULLS LAST,
          r.id ASC
        LIMIT %s
        """,
        [int(limit)],
    ).fetchall()
    return [
        {
            "id": rid,
            "source": src,
            "title": title,
            "abstract": (abstract or "")[:500],
            "quote": (quote or "")[:800],
            "ai_uses": list(ai_uses or []),
            "current_languages": list(cur_l or []),
            "current_tools": list(cur_t or []),
            "languages_by": cur_by or "",
        }
        for rid, src, title, abstract, quote, ai_uses, cur_l, cur_t, cur_by in rows
    ]


def import_helium_results(
    conn: Any,
    items: Iterable[dict[str, Any]],
    *,
    by: str = "helium",
    dry_run: bool = False,
) -> dict[str, int]:
    """Validates and merges a model's classifications (`id`, `languages`, `code_tools`) into Postgres."""
    parsed: dict[str, tuple[list[str], list[str]]] = {}
    skipped = 0
    for row in items:
        if not isinstance(row, dict) or not row.get("id"):
            skipped += 1
            continue
        rid = str(row["id"]).strip()
        langs = normalize_languages(row.get("languages") or [], preserve_order=True)
        tools = normalize_tools(row.get("code_tools") or row.get("tools") or [])
        if "mathlib" in tools and "lean" not in langs:
            langs = normalize_languages([*langs, "lean"], preserve_order=True)
        parsed[rid] = (langs, tools)

    if not parsed:
        return {"input": 0, "matched": 0, "updated": 0, "skipped": skipped, "records_written": 0, "entries_written": 0}

    existing = conn.execute(
        """
        SELECT id,
               coalesce(record->'languages', '[]'::jsonb),
               coalesce(record->'code_tools', '[]'::jsonb),
               coalesce(record->>'languages_by', '')
        FROM open_index.records
        WHERE id = ANY(%s)
        """,
        [list(parsed)],
    ).fetchall()

    updates: list[dict[str, Any]] = []
    for rid, old_l, old_t, old_by in existing:
        nl, nt = parsed[rid]
        merged_l, merged_t, merged_by = merge_code_stack(
            old_langs=list(old_l or []),
            old_tools=list(old_t or []),
            old_by=old_by or "",
            new_langs=nl,
            new_tools=nt,
            new_by=by,
        )
        updates.append({
            "id": rid,
            "languages": merged_l,
            "code_tools": merged_t,
            "languages_by": merged_by,
        })

    rec_w, ent_w = (0, 0)
    if not dry_run and updates:
        rec_w, ent_w = apply_code_languages_batch(conn, updates)

    return {
        "input": len(parsed),
        "matched": len(existing),
        "updated": len(updates),
        "skipped": skipped,
        "records_written": rec_w,
        "entries_written": ent_w,
    }


def coverage(conn: Any) -> dict[str, list[tuple[str, int]]]:
    """How many live records have each `languages_by` value, and the 20 most common languages and tools."""
    by_provenance = conn.execute(
        """
        SELECT coalesce(record->>'languages_by', ''), count(*)
        FROM open_index.records
        WHERE NOT gone AND (record ? 'languages' OR record ? 'code_tools' OR record ? 'languages_by')
        GROUP BY 1 ORDER BY 2 DESC
        """
    ).fetchall()
    top = {
        column: conn.execute(
            f"""
            SELECT x, count(*)
            FROM open_index.records, unnest({column}) AS x
            WHERE NOT gone AND cardinality({column}) > 0
            GROUP BY 1 ORDER BY 2 DESC LIMIT 20
            """
        ).fetchall()
        for column in ("languages", "code_tools")
    }
    return {"languages_by": by_provenance, **top}
