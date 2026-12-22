"""Open problem list adapters for physics and quantum information (IQOQI, QIQC, Physics Commons, IAMP, TNLean)."""

from __future__ import annotations

import datetime as dt
import functools
import hashlib
import html
import json
import re
import urllib.parse
from typing import Any, Iterator

import delphi.core.taxonomy as TX
import delphi.sources as S
from delphi.core.constants import HERE
from delphi.sources import NotFound, Source, SourceError, clean, iso_date, markdown_text, trim


class IqoqiOqp(Source):
    """IQOQI listing metadata plus separately authored Delphi synopses."""

    name, label = "iqoqi-oqp", "IQOQI Vienna Open Quantum Problems"
    HOME = "https://oqp.iqoqi.oeaw.ac.at"
    LISTS = (("open", "open-quantum-problems", 1), ("solved", "solved-quantum-problems", 2))
    patterns = [r"^(?:https?://)?oqp\.iqoqi\.oeaw\.ac\.at/([a-z0-9-]+)/?(?:[?#].*)?$"]

    def match(self, url: str) -> str | None:
        key = super().match(url)
        return None if key in ("open-quantum-problems", "solved-quantum-problems", "contact", "team", "forum", "forums", "register") else key

    @staticmethod
    @functools.cache
    def synopses() -> dict[str, str]:
        return json.loads((HERE / "iqoqi-synopses.json").read_text(encoding="utf-8"))

    @classmethod
    def with_synopsis(cls, entry: dict[str, Any]) -> dict[str, Any]:
        """Add a Delphi synopsis, not original prose or a change to the catalogue status."""
        summary = cls.synopses().get(entry["key"])
        if not summary:
            return entry
        return {**entry, "summary": entry.get("summary") or summary,
                "problem": {"source": entry["url"], **entry["problem"]}}

    def _listing(self, status: str, path: str, table_id: int) -> Iterator[dict[str, Any]]:
        page = S.get_text(f"{self.HOME}/{path}")
        table = re.search(rf'<table\b[^>]*\bid="tablepress-{table_id}"[^>]*>(.*?)</table>', page, re.S)
        if not table:
            raise SourceError(f"{self.name}: cannot find the {status} problem table")
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1], re.S):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)
            if not cells:  # column headings
                continue
            if len(cells) != (6 if status == "open" else 7):
                raise SourceError(f"{self.name}: unexpected columns in the {status} problem table")
            number, title = map(clean, cells[:2])
            link = re.search(r'<a\b[^>]*\bhref="([^"]+)"', cells[1])
            url = urllib.parse.urljoin(self.HOME, html.unescape(link[1])) if link else ""
            key = self.match(url)
            if not number.isascii() or not number.isdecimal() or not title or not key:
                raise SourceError(f"{self.name}: malformed row in the {status} problem table")
            yield self.with_synopsis(self.entry(
                key, url=f"{self.HOME}/{key}/", title=title, summary="", license="", domain="quant-ph",
                tags=[clean(cells[-1])] if clean(cells[-1]) else [],
                problem={"status": status, "collection": self.name, "number": number},
            ))

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        records, numbers = {}, set()
        for status, path, table_id in self.LISTS:
            rows = list(self._listing(status, path, table_id))
            if not rows:
                raise SourceError(f"{self.name}: empty {status} problem table")
            for rec in rows:
                key, number = rec["key"], rec["problem"]["number"]
                if key in records or number in numbers:
                    raise SourceError(f"{self.name}: duplicate problem {number} ({key})")
                records[key] = rec
                numbers.add(number)
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        entry = self._catalog().get(key)
        if entry is None:
            raise NotFound(key)
        return entry

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class Qiqc(Source):
    """qiqc-op.com: the Quantum Information and Quantum Computation Open Problem Zoo, a catalog kept by named researchers.

    Its catalog text is CC BY 4.0 only for the records its LICENSING.md lists as confirmed by their authors; earlier
    text waits for that. So a record keeps its statement only when the file lists it, and is otherwise title, status,
    fields and link.
    """

    name, label = "qiqc", "QIQCOP Zoo"
    HOME = "https://qiqc-op.com"
    LICENSING = "https://raw.githubusercontent.com/Naixu-Guo/quantum-open-problems/main/LICENSING.md"
    patterns = [r"^(?:https?://)?qiqc-op\.com/problem/(op_[0-9a-f]{16})(?:/.*)?$", r"^(op_[0-9a-f]{16})$"]
    STATUS = {"Unsolved": "open", "Solved": "solved"}

    @functools.cache
    def _catalog(self) -> tuple[dict[str, dict[str, Any]], frozenset[str]]:
        """Every problem by id, and the ids whose text the licensing file says is confirmed CC BY 4.0."""
        problems = {p["id"]: p for p in S.get_json(f"{self.HOME}/api/index.json")["problems"]}
        return problems, frozenset(re.findall(r"problems_json/(op_[0-9a-f]{16})\.json", S.get_text(self.LICENSING)))

    def _entry(self, p: dict[str, Any], licensed: bool) -> dict[str, Any]:
        posed = (p.get("metadata") or {}).get("posed")
        return self.entry(
            p["id"],
            url=p.get("url") or f"{self.HOME}/problem/{p['id']}/",
            json=p.get("json") or "",
            title=clean(p.get("title")),
            summary=trim(p.get("statement")) if licensed else "",
            domain="quant-ph",
            tags=[*(p.get("fields") or []), *(p.get("topics") or [])][:10],
            updated=iso_date(p.get("updated")),
            license="CC-BY-4.0" if licensed else "",
            problem={k: v for k, v in (("status", self.STATUS.get(p.get("status") or "")), ("collection", "qiqc"),
                                       ("posed", int(posed) if str(posed or "").isdigit() else None)) if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        problems, licensed = self._catalog()
        if key not in problems:
            raise NotFound(key)
        return self._entry(problems[key], key in licensed)

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        problems, licensed = self._catalog()
        for key, p in problems.items():
            if clean(p.get("title")):
                yield self._entry(p, key in licensed)


class PhysicsOpenProblems(Source):
    """The 84 precise many-body and statistical-physics questions at jgmcm/problems.

    The site's validated data.js is read in one request. PROBLEM is the authoritative full statement; its July
    literature assessment is retained as a check date and provisional evidence, not presented as a current verification.
    """

    name, label = "physics-open-problems", "Physics Open Problems"
    HOME = "https://jgmcm.github.io/problems/"
    DATA = "https://raw.githubusercontent.com/jgmcm/problems/main/data.js"
    patterns = [r"^(?:https?://)?jgmcm\.github\.io/problems/?#problem-(\d{3})$"]

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        page = S.get_text(self.DATA)
        m = re.search(r"window\.PHYSICS_OPEN_PROBLEMS\s*=\s*(\[.*\]);?\s*$", page, re.S)
        if not m:
            raise SourceError(f"{self.name}: cannot find the generated catalogue")
        try:
            rows = json.loads(m[1])
        except json.JSONDecodeError:
            raise SourceError(f"{self.name}: invalid generated catalogue") from None
        if not rows:
            raise SourceError(f"{self.name}: empty catalogue")
        records = {}
        for p in rows:
            if p["id"] in records:
                raise SourceError(f"{self.name}: duplicate id {p['id']}")
            records[p["id"]] = self._entry(p)
        return records

    @staticmethod
    def _reference(ref: dict[str, Any]) -> dict[str, Any]:
        citation = clean(ref.get("citation"))
        arxiv = re.search(r"arXiv:\s*(\d{4}\.\d{4,5}|[a-z-]+/\d{7})", citation, re.I)
        doi = re.search(r"\b10\.\d{4,9}/[^\s,]+", citation)
        url = f"https://arxiv.org/abs/{arxiv[1]}" if arxiv else f"https://doi.org/{doi[0].rstrip('.')}" if doi else ""
        return {k: v for k, v in (("title", citation), ("url", url), ("role", "reference")) if v}

    @staticmethod
    def _area_code(area: str) -> str:
        """Maps a Physics Open Problems area string to a canonical arXiv subject code."""
        code = TX.subject_of(area)
        if code:
            return code
        low = area.lower()
        for needle, arxiv_code in (
            ("quantum information", "quant-ph"),
            ("quantum code", "quant-ph"),
            ("quantum foundations", "quant-ph"),
            ("nonlocality", "quant-ph"),
            ("quantum dynamics", "quant-ph"),
            ("tensor network", "quant-ph"),
            ("quantum gas", "cond-mat.quant-gas"),
            ("boson", "cond-mat.quant-gas"),
            ("superconduct", "cond-mat.supr-con"),
            ("random matrices", "math-ph"),
            ("disorder", "cond-mat.dis-nn"),
            ("glass", "cond-mat.dis-nn"),
            ("percolation", "cond-mat.stat-mech"),
            ("statistical mechanics", "cond-mat.stat-mech"),
            ("quasicrystal", "cond-mat.stat-mech"),
            ("critical", "cond-mat.stat-mech"),
            ("deterministic dynamics", "math.DS"),
            ("stochastic", "cond-mat.stat-mech"),
            ("fluid", "physics.flu-dyn"),
            ("active matter", "cond-mat.soft"),
            ("spectral-geometry", "math.SP"),
            ("spectral", "math-ph"),
            ("polaron", "math-ph"),
            ("coulomb", "math-ph"),
            ("density functional", "cond-mat.str-el"),
            ("hall", "cond-mat.str-el"),
            ("electron", "cond-mat.str-el"),
            ("fermion", "cond-mat.str-el"),
            ("magnet", "cond-mat.str-el"),
            ("moiré", "cond-mat.str-el"),
            ("lattice", "cond-mat.str-el"),
            ("harmonic analysis", "math.CA"),
            ("discrete", "math.CO"),
        ):
            if needle in low:
                return arxiv_code
        return "cond-mat"

    def _entry(self, p: dict[str, Any]) -> dict[str, Any]:
        statement = str(p.get("problem") or "").strip()
        if not statement:
            raise SourceError(f"{self.name}:{p.get('id')} has no problem statement")
        checked = ""
        if m := re.match(r"(\d{1,2} [A-Z][a-z]+ \d{4})", p.get("statusChecked") or ""):
            checked = dt.datetime.strptime(m[1], "%d %B %Y").date().isoformat()
        source_status = p.get("status") or ""
        status = {"open": "open", "controversially open": "open", "partial": "partial", "solved": "solved"}.get(source_status)
        if status is None:
            raise SourceError(f"{self.name}:{p.get('id')} has unknown status {source_status!r}")
        return self.entry(
            p["id"],
            url=f"{self.HOME}#problem-{p['id']}", json=self.DATA,
            title=clean(p.get("title")), summary=trim(statement), domain=clean(p.get("area")), tags=p.get("tags") or [],
            license="CC-BY-4.0",
            problem={k: v for k, v in (
                ("statement", statement), ("status", status), ("disputed", source_status == "controversially open" or None),
                ("collection", self.name), ("number", p["id"]),
                ("checked", checked), ("evidence", "provisional literature assessment"),
                ("target", clean(p.get("verificationTarget"))),
                ("references", [self._reference(r) for r in p.get("references") or []]),
                ("related", [f"{self.name}/{key}" for key in p.get("crossReferences") or []]),
            ) if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._catalog():
            raise NotFound(key)
        return self._catalog()[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class PhysicsCommons(Source):
    """OpenRSI Physics Commons: founding problems and its separate frontier/OpenPhysics-Bench tasks.

    Full statements, literature checks, evidence, references, scoped remaining questions and community results come
    from the public JSON. Source-declared aliases resolve to their canonical PC id. Benchmark membership is metadata;
    neither a checker verdict nor a benchmark score changes problem.status.
    """

    name, label = "physics-commons", "Physics Commons"
    HOME = "https://openrsi.foundation/openrsi-physics/"
    DATA = HOME + "data/commons_founding.json"
    OWN_DATA = HOME + "data/commons.json"
    STATUS = {"open": "open", "partially_resolved": "partial", "partial": "partial", "disputed": "open",
              "solved": "solved", "solved by AI": "solved"}

    @staticmethod
    def _pc(number: str | int) -> str:
        digits = str(number).upper().removeprefix("PC-")
        return f"PC-{int(digits):06d}" if digits.isdigit() and int(digits) > 0 else ""

    def match(self, url: str) -> str | None:
        text = url.strip()
        if re.fullmatch(r"PC-\d+", text, re.I):
            return self._pc(text)
        m = re.match(r"^(?:https?://)?openrsi\.foundation/openrsi-physics/#commons/(?:p/)?PC-(\d+)$", text, re.I)
        if m:
            return self._pc(m[1])
        m = re.match(r"^(?:https?://)?openrsi\.foundation/openrsi-physics/#task-([a-z0-9-]+)$", text, re.I)
        return m[1] if m else None

    def _entry(self, p: dict[str, Any], own: bool, fields: dict[str, str], generated: str) -> dict[str, Any]:
        statement = str(p.get("statement") or "").strip()
        if not statement:
            raise SourceError(f"{self.name}:{p.get('id')} has no problem statement")
        key = str(p["id"])
        if not own:
            key = self._pc(key)
        references = []
        for r in p.get("record_sources" if own else "sources") or []:
            title = clean(r.get("title") or r.get("cite") or r.get("venue"))
            year = r.get("year")
            references.append({k: v for k, v in (("title", title), ("url", r.get("url") or ""),
                               ("role", clean(r.get("role")) or "reference"), ("year", year if isinstance(year, int) else None)) if v})
        for r in p.get("settled") or []:
            references.append({k: v for k, v in (("title", clean(r.get("text"))), ("url", r.get("url") or ""),
                               ("role", clean(r.get("locator")) or "evidence")) if v})
        if still_source := p.get("still_open_source"):
            references.append({k: v for k, v in (("title", "Current status evidence"), ("url", still_source.get("url") or ""),
                               ("role", clean(still_source.get("locator")) or "status check")) if v})
        for r in p.get("community_solutions") or []:
            date = iso_date(r.get("date"))
            references.append({k: v for k, v in (("title", trim(r.get("result"), 300)), ("url", r.get("url") or ""),
                               ("role", f"community result ({clean(r.get('status')) or 'accepted'})"),
                               ("year", int(date[:4]) if date else None)) if v})
        references = list({(r.get("title"), r.get("url"), r.get("role"), r.get("year")): r for r in references if r.get("title")}.values())
        remaining = str(p.get("still_open") or "").strip()
        variants = [{"statement": remaining, "source": (p.get("still_open_source") or {}).get("url") or ""}]
        variants = [{k: v for k, v in v.items() if v} for v in variants if remaining and remaining != statement]
        verification = "checker" if own else p.get("verification")
        if p.get("checker_status") == "defective":
            verification = None
        evidence = [str(x) for x in (p.get("evidence"), "published claims disagree" if p.get("status") == "disputed" else "",
                    p.get("status_note"), p.get("community_status"), "checker defective" if p.get("checker_status") == "defective" else "") if x]
        related = [self._pc(r.get("id") or "") for r in p.get("relations") or []]
        status = self.STATUS.get(p.get("status") or "")
        if status is None:
            raise SourceError(f"{self.name}:{key} has unknown status {p.get('status')!r}")
        problem = {k: v for k, v in (
            ("statement", statement), ("status", status),
            ("disputed", p.get("status") == "disputed" or None),
            ("collection", "physics-commons-tasks" if own else self.name), ("number", str(p.get("no") or "")),
            ("posed", p.get("year") if isinstance(p.get("year"), int) else None), ("checked", iso_date(p.get("checked")) or iso_date(generated)),
            ("evidence", "; ".join(dict.fromkeys(evidence))), ("verification", verification),
            ("target", clean(p.get("goal") if own else p.get("checker_scope"))),
            ("benchmark", "OpenPhysics-Bench" if p.get("in_openphysics_bench") else ""),
            ("references", references), ("variants", variants), ("related", [f"{self.name}/{r}" for r in related if r]),
        ) if v}
        return self.entry(
            key, url=f"{self.HOME}{p.get('page') or f'#commons/p/{key}'}", json=self.OWN_DATA if own else self.DATA,
            title=clean(markdown_text(p.get("title") or "")), summary=trim(markdown_text(statement)), domain=fields.get(p.get("field"), p.get("field") or ""),
            tags=p.get("tags") or [], license="CC-BY-4.0; Wikipedia-derived material CC-BY-SA-4.0",
            formalized=verification == "lean", problem=problem,
        )

    @functools.cache
    def _catalog(self) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        founding, own = S.get_json(self.DATA), S.get_json(self.OWN_DATA)
        if len(founding["problems"]) != founding.get("count") or len(own["problems"]) != own.get("count"):
            raise SourceError(f"{self.name}: catalogue count does not match its rows")
        fields = {f["key"]: f["name"] for f in founding.get("fields") or []}
        redirects = {self._pc(a): self._pc(b) for a, b in (founding.get("redirects") or {}).items()}
        redirects.update({self._pc(p["id"]): self._pc(p["redirect_to"]) for p in founding["problems"] if p.get("redirect_to")})
        records = {}
        for p in founding["problems"]:
            if self._pc(p["id"]) not in redirects:
                rec = self._entry(p, False, fields, founding.get("generated") or "")
                if rec["key"] in records:
                    raise SourceError(f"{self.name}: duplicate id {rec['key']}")
                records[rec["key"]] = rec
        for p in own["problems"]:
            rec = self._entry(p, True, {}, own.get("data_generated") or "")
            if rec["key"] in records:
                raise SourceError(f"{self.name}: duplicate id {rec['key']}")
            records[rec["key"]] = rec
        return records, redirects

    def fetch(self, key: str) -> dict[str, Any]:
        key = self.match(key) or key
        records, redirects = self._catalog()
        seen = set()
        while key in redirects and key not in seen:
            seen.add(key)
            key = redirects[key]
        if key not in records:
            raise NotFound(key)
        return records[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog()[0].values())[:limit]


class OpenQuantumProblems(Source):
    """openquantumproblems.com, distinct from IQOQI Vienna: current literature status and claimed solutions.

    The documented cat-*.js data is read statically, without executing upstream JavaScript. A claimed or announced
    resolution stays open/partial and gets claimed_solved; the catalogue's Lean badge means formalized, not reviewed here.
    """

    name, label = "open-quantum-problems", "Open Quantum Problems"
    HOME = "https://openquantumproblems.com"
    REPO = "https://github.com/jpbruneton/open_quantum_problems"
    RAW = "https://raw.githubusercontent.com/jpbruneton/open_quantum_problems/main/app/data"
    patterns = [r"^(?:https?://)?openquantumproblems\.com/p/([A-Z]+\d+)$"]

    @staticmethod
    def _string(text: str, key: str, default: str = "") -> str:
        m = re.search(rf"(?<![\w])\"?{re.escape(key)}\"?\s*:\s*\"((?:\\.|[^\"\\])*)\"", text)
        return json.loads(f'"{m[1]}"') if m else default

    @staticmethod
    def _balanced(text: str, start: int) -> int:
        pairs = {"[": "]", "{": "}"}
        opener = text[start]
        depth, quote, escaped = 0, "", False
        for i in range(start, len(text)):
            c = text[i]
            if quote:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == quote:
                    quote = ""
                continue
            if c in ('"', "`"):
                quote = c
            elif c == opener:
                depth += 1
            elif c == pairs[opener]:
                depth -= 1
                if depth == 0:
                    return i
        raise SourceError(f"open-quantum-problems: unclosed {opener}")

    @classmethod
    def _array(cls, text: str, key: str) -> str:
        m = re.search(rf"\b{re.escape(key)}\s*[:=]\s*\[", text)
        if not m:
            return ""
        end = cls._balanced(text, m.end() - 1)
        return text[m.end():end]

    @classmethod
    def _objects(cls, text: str) -> Iterator[str]:
        at = 0
        while (start := text.find("{", at)) >= 0:
            end = cls._balanced(text, start)
            yield text[start:end + 1]
            at = end + 1

    @classmethod
    def _template(cls, text: str, key: str) -> str:
        m = re.search(rf"\b{re.escape(key)}:\s*(?:r)?`", text)
        if not m:
            return ""
        end = m.end()
        while (end := text.find("`", end)) >= 0 and text[end - 1] == "\\":
            end += 1
        if end < 0:
            raise SourceError(f"open-quantum-problems: unclosed template {key}")
        return text[m.end():end].replace("${OAI}", "https://github.com/openai/math/blob/1581d4cbdd69a0faf34b2089614fe2a814316a6a/")

    @classmethod
    def _url(cls, obj: str) -> str:
        return cls._string(obj, "url") or cls._template(obj, "url")

    def _entry(self, block: str, category: dict[str, str], checked: str, crossrefs: list[str]) -> dict[str, Any]:
        key = self._string(block, "id")
        statement = self._template(block, "statement")
        if not key or not statement:
            raise SourceError(f"{self.name}:{key or 'unknown'} has no id or statement")
        source_status = self._string(block, "status", "open")
        status = {"open": "open", "improved": "partial", "claimed-solved": "open", "solved": "solved"}.get(source_status)
        if status is None:
            raise SourceError(f"{self.name}:{key} has unknown status {source_status!r}")
        claimed = source_status == "claimed-solved"
        horizon = self._string(block, "horizon")
        references = []
        for section, default_role in (("evidence", "evidence"), ("refs", "reference"), ("catalogues", "catalogue")):
            for obj in self._objects(self._array(block, section)):
                title = clean(self._string(obj, "summary") or self._string(obj, "label") or self._string(obj, "title"))
                url = self._url(obj)
                date = self._string(obj, "date")
                role = self._string(obj, "role") or self._string(obj, "catalogue") or default_role
                note = clean(self._string(obj, "note"))
                references.append({k: v for k, v in (("title", title + (f" — {note}" if note else "")), ("url", url),
                                   ("role", role), ("year", int(date[:4]) if iso_date(date) else None)) if v})
        for obj in crossrefs:
            title = clean(self._string(obj, "title"))
            note = clean(self._string(obj, "note"))
            references.append({k: v for k, v in (("title", title + (f" — {note}" if note else "")), ("url", self._url(obj)),
                               ("role", self._string(obj, "catalogue") or "catalogue")) if v})
        related = [f"{self.name}/{self._string(obj, 'id')}" for obj in self._objects(self._array(block, "relations")) if self._string(obj, "id")]
        for obj in [*self._objects(self._array(block, "catalogues")), *crossrefs]:
            try:
                src, other = S.detect(self._url(obj))
                if src.name in ("qiqc", "iqoqi-oqp", "formal-conjectures"):
                    related.append(f"{src.name}/{other}")
            except ValueError:
                pass
        # lean is an object, not an array: read its URL directly from the entry when present.
        lean_url = ""
        lean = re.search(r"\blean:\s*(\{)", block)
        if lean:
            lean_url = self._url(block[lean.start(1):self._balanced(block, lean.start(1)) + 1])
        residual = self._template(block, "residual").strip()
        evidence = [x for x in (horizon, "complete solution claimed; independent assessment pending" if claimed else "",
                                "Lean formalization reported; build not rerun by the catalogue" if lean_url else "") if x]
        return self.entry(
            key, url=f"{self.HOME}/p/{key}", repo=self.REPO,
            title=clean(self._string(block, "title")), summary=trim(statement), domain=TX.subject_of(category["name"]) or "quant-ph", tags=[horizon],
            authors=["Jean-Philippe Bruneton (editor)"], updated=checked, license="CC-BY-4.0", formalized=bool(lean_url),
            formalizations=[lean_url] if lean_url else [],
            problem={k: v for k, v in (
                ("statement", statement), ("status", status), ("claimed_solved", claimed or None),
                ("collection", self.name), ("number", key), ("checked", checked), ("evidence", "; ".join(evidence)),
                ("verification", "lean" if lean_url else ""), ("references", references),
                ("variants", [{"statement": residual}] if residual else []), ("related", list(dict.fromkeys(related))),
            ) if v},
        )

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        aggregator = S.get_text(f"{self.RAW}/problems.js")
        categories = [{"slug": self._string(o, "slug"), "name": self._string(o, "name")}
                      for o in self._objects(self._array(aggregator, "CATEGORIES"))]
        updates: dict[str, str] = {}
        for obj in self._objects(self._array(aggregator, "LITERATURE_UPDATES")):
            date = self._string(obj, "date")
            for key in re.findall(r'"([A-Z]+\d+)"', self._array(obj, "ids")):
                updates[key] = max(updates.get(key, ""), date)
        cross_text = S.get_text(f"{self.RAW}/crossrefs.js")
        cross_keys = dict.fromkeys(re.findall(r"^  ([A-Z]+\d+):", cross_text, re.M))
        crossrefs = {key: list(self._objects(self._array(cross_text, key))) for key in cross_keys}
        sitemap = S.get_text(f"{self.HOME}/sitemap.xml")
        expected = set(re.findall(r"<loc>\s*https://openquantumproblems\.com/p/([A-Z]+\d+)\s*</loc>", sitemap))
        if not expected:
            raise SourceError(f"{self.name}: no problem pages in sitemap")
        records, seen = {}, set()
        for category in categories:
            page = S.get_text(f"{self.RAW}/cat-{category['slug']}.js")
            starts = list(re.finditer(r'^  \{ id: "[A-Z]+\d+"', page, re.M))
            for i, m in enumerate(starts):
                block = page[m.start():starts[i + 1].start() if i + 1 < len(starts) else len(page)]
                key = self._string(block, "id")
                if key in seen:
                    raise SourceError(f"{self.name}: duplicate id {key}")
                seen.add(key)
                if re.search(r"\barchive:\s*\{", block):
                    continue
                rec = self._entry(block, category, max(self._string(block, "reviewedAt", "2026-09-04"), updates.get(key, "")),
                                  crossrefs.get(key, []))
                if rec["key"] in records:
                    raise SourceError(f"{self.name}: duplicate id {rec['key']}")
                records[rec["key"]] = rec
        if not records:
            raise SourceError(f"{self.name}: empty catalogue")
        if seen != expected:
            raise SourceError(f"{self.name}: data/sitemap mismatch; missing={sorted(expected - seen)}, unexpected={sorted(seen - expected)}")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._catalog():
            raise NotFound(key)
        return self._catalog()[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class IampArchive(Source):
    """Michael Aizenman's 1998–99 IAMP archive: original formulations and contributor attribution.

    The archive's solved.gif markers are retained as historical status. No checked date is invented and every entry
    says that current literature status has not been reviewed by this historical source.
    """

    name, label = "iamp", "IAMP Mathematical Physics Archive"
    HOME = "https://web.math.princeton.edu/~aizenman/OpenProblems_MathPhys/"
    patterns = [r"^(?:https?://)?web\.math\.princeton\.edu/~aizenman/OpenProblems_MathPhys/([\w().-]+)\.html$"]
    ENTRY = re.compile(r"^(\d{4})\.([\w()-]+)$")

    @functools.cache
    def _listings(self) -> dict[str, dict[str, Any]]:
        page = S.get_text(self.HOME + "OPlist.html")
        records = {}
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.S | re.I):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S | re.I)
            link = re.search(r'href=["\']?([\w().-]+\.html)', row, re.I)
            if len(cells) < 3 or not link or not self.ENTRY.match(link[1][:-5]):
                continue
            key = link[1][:-5]
            records[key] = {"key": key, "title": clean(cells[0]), "authors": [clean(x) for x in re.split(r"\s+and\s+", clean(cells[1]))],
                            "date": clean(cells[2])}
        expected = {name[:-5] for name in re.findall(r'href=["\']?([\w().-]+\.html)', page, re.I) if self.ENTRY.match(name[:-5])}
        if not records or set(records) != expected:
            raise SourceError(f"{self.name}: archive listing format changed or rows are incomplete")
        return records

    def _entry(self, listing: dict[str, Any], page: str) -> dict[str, Any]:
        key = listing["key"]
        title = re.search(r"<h[12]\b[^>]*>.*?</h[12]>", page, re.S | re.I)
        contributed = re.search(r"<h3\b[^>]*>.*?Contributed by:.*?</h3>", page, re.S | re.I)
        if not title or not contributed:
            raise SourceError(f"{self.name}:{key} has no title or contributor")
        text = re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
        start = contributed.end()
        stop = re.search(r"<h[1-4]\b[^>]*>\s*(?:<[^>]+>\s*)*(?:References:|Back to:|Return:|Mail comments|Further discussion)|"
                         r"<h3\b[^>]*>\s*E\.\s*H\.\s*Lieb,\s*Phys|<hr\b[^>]*>\s*<h3\b[^>]*>\s*<ol", text[start:], re.S | re.I)
        end = start + stop.start() if stop else len(text)
        statement = clean(text[start:end])
        if not statement:
            raise SourceError(f"{self.name}:{key} has an empty statement")
        solved = bool(re.search(r"solved\.gif", page, re.I))
        year = 1900 + int(key[:2])
        return self.entry(
            key, url=f"{self.HOME}{key}.html", title=listing["title"], authors=listing["authors"],
            summary=trim(statement), domain="mathematical physics", license="",
            problem={k: v for k, v in (
                ("statement", statement), ("status", "solved" if solved else "open"), ("collection", self.name),
                ("number", key[:4]), ("posed", year), ("evidence", "Historical archive; current literature status not reviewed" +
                 ("; archive carries a solved marker" if solved else "")),
                ("references", [{"title": "Original IAMP archive statement", "url": f"{self.HOME}{key}.html", "role": "posed", "year": year}]),
            ) if v},
        )

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        return {key: self._entry(listing, S.get_text(f"{self.HOME}{key}.html")) for key, listing in self._listings().items()}

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._listings():
            raise NotFound(key)
        return self._entry(self._listings()[key], S.get_text(f"{self.HOME}{key}.html"))

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


class TNLeanProblems(Source):
    """TNLean's dated tensor-network/many-body reference list, with CertifiedGaps as certificate evidence."""

    name, label = "tnlean", "TNLean Open Problems"
    HOME = "https://github.com/LionSR/TNLean"
    DATA = "https://raw.githubusercontent.com/LionSR/TNLean/main/docs/open_problems.md"
    CERTIFICATES = "https://github.com/LionSR/CertifiedGaps"
    CHECKED = "2026-12-19"

    @staticmethod
    def _cells(row: str) -> list[str]:
        return [c.strip() for c in re.split(r"(?<!\\)\|", row.strip().strip("|"))]

    @staticmethod
    def _status(text: str) -> tuple[str, bool]:
        low = text.lower()
        claimed = "announced" in low
        proved = "proved in the library" in low or "refuted" in low and "library" in low
        open_part = "open" in re.sub(r"\bopen (?:square grids?|chains?)\b", "", low)
        return ("partial" if open_part and (proved or claimed) else "open" if open_part or claimed else "solved" if proved else "open"), claimed

    def _entry(self, key: str, title: str, statement: str, reference: str, status_text: str, peps: bool) -> dict[str, Any]:
        statement = clean(markdown_text(statement))
        status_text = clean(markdown_text(status_text))
        status, claimed = self._status(status_text)
        references = []
        if peps:
            references.append({"title": "Cirac, Garre-Rubio and Pérez-García, Mathematical open problems in projected entangled pair states",
                               "url": "https://arxiv.org/abs/1903.09439", "role": "posed", "year": 2019})
        elif reference:
            references.append({"title": clean(markdown_text(reference)), "role": "posed"})
        urls = re.findall(r"\[[^]]+\]\((https?://[^)]+)\)", reference + " " + status_text)
        for arxiv in re.findall(r"arXiv:(\d{4}\.\d{4,5})", reference + " " + status_text, re.I):
            urls.append(f"https://arxiv.org/abs/{arxiv}")
        for url in dict.fromkeys(urls):
            references.append({"title": url, "url": url, "role": "source"})
        if "gap" in statement.lower():
            references.append({"title": "CertifiedGaps: certificates and spectral-gap bounds", "url": self.CERTIFICATES,
                               "role": "certificates and bounds"})
        references.append({"title": "TNLean library status and declarations", "url": self.DATA, "role": "library status"})
        return self.entry(
            key, url=f"{self.HOME}/blob/main/docs/open_problems.md", repo=self.HOME,
            title=title, summary=trim(statement), domain="quantum many-body physics", tags=["tensor networks"],
            license="Apache-2.0", formalized="library" in status_text.lower(),
            problem={k: v for k, v in (
                ("statement", statement), ("status", status), ("claimed_solved", claimed or None),
                ("collection", "tnlean-peps" if peps else "tnlean-many-body"), ("number", key),
                ("checked", self.CHECKED), ("evidence", status_text),
                ("verification", "lean" if "library" in status_text.lower() else "expert"),
                ("references", references),
            ) if v},
        )

    @functools.cache
    def _catalog(self) -> dict[str, dict[str, Any]]:
        page = S.get_text(self.DATA)
        required = ("Questions of Cirac, Garre-Rubio and Pérez-García", "Spectral gaps of specific models", "Further problems on quantum many-body systems")
        if any(f"## {heading}" not in page for heading in required):
            raise SourceError(f"{self.name}: a documented problem table is missing")
        section, records, statuses = "", {}, {}
        for line in page.splitlines():
            if line.startswith("## "):
                section = clean(line[3:])
                continue
            if not line.startswith("|"):
                continue
            cells = self._cells(line)
            if section == "Questions of Cirac, Garre-Rubio and Pérez-García" and len(cells) == 4 and cells[0].isdigit():
                number = int(cells[0])
                status = cells[3]
                if alias := re.fullmatch(r"As for question (\d+)\.", status):
                    status = statuses.get(int(alias[1]), status)
                statuses[number] = status
                key = f"peps-{number:02d}"
                rec = self._entry(key, f"Cirac–Garre-Rubio–Pérez-García PEPS problem {number}", cells[2], "", status, True)
            elif section in ("Spectral gaps of specific models", "Further problems on quantum many-body systems") and len(cells) == 3 and cells[0] not in ("Problem", "---"):
                statement = clean(markdown_text(cells[0]))
                if "outside the scope" in cells[2].lower():
                    continue
                slug = re.sub(r"[^a-z0-9]+", "-", statement.lower()).strip("-")[:45].strip("-")
                key = f"model-{slug}-{hashlib.sha1(statement.encode()).hexdigest()[:6]}"
                rec = self._entry(key, trim(statement, 120), cells[0], cells[1], cells[2], False)
            else:
                continue
            records[key] = rec
        missing = {f"peps-{i:02d}" for i in range(1, 17)} - records.keys()
        if not records or missing:
            raise SourceError(f"{self.name}: empty reference list or missing PEPS questions {sorted(missing)}")
        return records

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._catalog():
            raise NotFound(key)
        return self._catalog()[key]

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        yield from list(self._catalog().values())[:limit]


