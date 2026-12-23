"""Open problem list adapters for mathematics (Formal Conjectures, Open Problem Garden, UnsolvedMath)."""

from __future__ import annotations

import functools
import html
import io
import re
import tarfile
from typing import Any, Callable, Iterator

import delphi.core.taxonomy as TX
import delphi.sources.base as SB
from delphi.sources.base import NotFound, SUMMARY_CHARS, Source, clean, markdown_text, trim


class FormalConjectures(Source):
    """Open problems and conjectures stated in Lean at google-deepmind/formal-conjectures, one record per file.

    A file is taken when it holds a statement tagged `@[category research open]` or `research solved`; the
    record is open while any such statement is. The statement text is the docstring of the first open one, after
    what it relies on: the file's introduction and the docstrings of the definitions above it.
    Docstrings are CC BY 4.0, or CC BY-SA 4.0 where they come from Wikipedia, MathOverflow or the OEIS (README,
    Licensing). arXiv-based files follow each paper's own licence, so their records name no licence; the statement
    kept is the file's docstring, a sentence or two that credits and links the paper.

    The paper or MathOverflow question a file is named after goes under formalizes, and formal_proof links under
    formalizations: each proves one statement of the file, which settles the problem only when its status is solved.
    """

    name, label = "formal-conjectures", "Formal Conjectures"
    REPO = "google-deepmind/formal-conjectures"
    patterns = [r"^(?:https?://)?github\.com/google-deepmind/formal-conjectures/blob/[^/]+/FormalConjectures/([\w./-]+)\.lean$"]
    # Not taken: Erdős problems (erdosproblems.com reserves its content; needs its owner's permission) and Subsets (lists of other files).
    SKIP = ("ErdosProblems", "Subsets")
    SHARE_ALIKE = ("Wikipedia", "Mathoverflow", "OEIS")
    # Folder: the collection it holds, and how a file name gives the problem's number there.
    COLLECTIONS: dict[str, tuple[str, Callable[[str], str]]] = {
        "GreensOpenProblems": ("green", str), "HilbertProblems": ("hilbert", str), "LittProblems": ("litt", str),
        "Kourovka": ("kourovka", lambda s: s.replace("_", ".")), "OEIS": ("oeis", lambda s: f"A{s}"), "Mathoverflow": ("mathoverflow", str),
        "OpenQuantumProblems": ("open-quantum-problems", str), "OptimizationConstants": ("tao-optimization-constants", str),
        "WrittenOnTheWallII": ("written-on-the-wall-ii", lambda s: s.removeprefix("GraphConjecture")), "Millennium": ("millennium", lambda s: ""),
    }
    PREFIX = {"kourovka": "Kourovka Notebook", "oeis": "OEIS"}  # collections whose file headings do not name them
    STATEMENT = re.compile(r"@\[category research (open|solved)\b([^\]]*)\]")
    PROOF = re.compile(r'formal_proof using \w+ at\s+"([^"]+)"')
    DOC = re.compile(r"/--((?:(?!-/).)*)-/\s*(?:set_option [^\n]* in\s*)*$", re.S)  # the docstring that ends right before a statement
    INTRO = re.compile(r"/-!\s*#[^\n]*\n((?:(?!-/|\*References?:?\*|^#).)*)", re.S | re.M)  # the file's opening text, up to its references
    DEFINED = re.compile(r"/--((?:(?!-/).)*)-/\s*(?:@\[[^\]]*\]\s*)*(?:(?:noncomputable|private|protected|public)\s+)*(?:def|abbrev|structure|class|inductive)\b", re.S)

    def _statement(self, lean: str, at: int) -> str:
        """The problem in words: the docstring before position `at`, led by as much of its context as fits a summary."""
        doc, intro = self.DOC.search(lean[:at]), self.INTRO.search(lean)
        said = markdown_text(doc[1]) if doc else ""
        # Escaped text, so < and > in formulas outlast clean(); lengths are close enough for the budget.
        texts = {clean(t): t for t in map(markdown_text, [intro[1] if intro else "", *self.DEFINED.findall(lean[:at])])}
        context = [t for c, t in texts.items() if c and c not in clean(said)]
        while context and sum(len(clean(t)) + 1 for t in context) + len(clean(said)) > SUMMARY_CHARS:
            context.pop(0)
        return trim(" ".join([*context, said]))

    def key_of(self, m: re.Match[str]) -> str:
        return m[1].replace("/", "__")

    def _entry(self, path: str, lean: str) -> dict[str, Any] | None:
        """The record for FormalConjectures/<path>.lean, or None when it states no research problem."""
        found = list(self.STATEMENT.finditer(lean))
        if not found:
            return None
        folder, stem = path.split("/")[0], path.rsplit("/", 1)[-1]
        first = next((m for m in found if m[1] == "open"), found[0])
        head = re.search(r"^# (.+)$", lean, re.M)
        collection, number = "", ""
        if folder in self.COLLECTIONS:
            collection, number = self.COLLECTIONS[folder][0], self.COLLECTIONS[folder][1](stem)
        title = clean(markdown_text(head[1])) if head else stem
        if collection in self.PREFIX:
            title = f"{self.PREFIX[collection]} {number}" + ("" if number in title else f": {title}")
        msc = next((int(n) for m in found for n in re.findall(r"\d+", m[2].partition("AMS")[2]) if int(n) in TX.FROM_MSC), None)
        problem = {"status": first[1], "collection": collection, "number": number}
        # The paper or question that poses the problem, where the folder names it.
        poses = {"Arxiv": f"arXiv:{path.split('/')[1]}" if path.count("/") > 1 else "", "Mathoverflow": f"https://mathoverflow.net/questions/{stem}"}.get(folder)
        return self.entry(
            path.replace("/", "__"),
            url=f"https://github.com/{self.REPO}/blob/main/FormalConjectures/{path}.lean",
            title=title,
            summary=self._statement(lean, first.start()),
            domain=TX.FROM_MSC[msc] if msc else "",
            license="" if folder == "Arxiv" else "CC-BY-SA-4.0" if folder in self.SHARE_ALIKE else "CC-BY-4.0",
            repo=f"https://github.com/{self.REPO}",
            formalized=True,
            formalizes=[{"identifier": poses, "relationship": "formalizes"}] if poses else [],
            formalizations=list(dict.fromkeys(url for m in found for url in self.PROOF.findall(m[2]))),
            problem={k: v for k, v in problem.items() if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        path = key.replace("__", "/")
        rec = self._entry(path, SB.get_text(f"https://raw.githubusercontent.com/{self.REPO}/main/FormalConjectures/{path}.lean"))
        if not rec:
            raise NotFound(f"{key} states no research problem")
        return rec

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Reads the whole repository in one request (its tarball)."""
        with tarfile.open(fileobj=io.BytesIO(SB.get(f"https://api.github.com/repos/{self.REPO}/tarball/main")), mode="r:gz") as tar:
            for member in tar:
                m = re.match(r"[^/]+/FormalConjectures/(.+)\.lean$", member.name)
                if not m or m[1].split("/")[0] in self.SKIP:
                    continue
                rec = self._entry(m[1], tar.extractfile(member).read().decode())  # type: ignore[union-attr]
                if rec:
                    yield rec


class OpenProblemGarden(Source):
    """openproblemgarden.org: a wiki of open problems, mostly graph theory and combinatorics, one record per problem page.

    Its footer distributes the content under the GNU Free Documentation License. The site states no status, so a
    record is open: it is a garden of open problems. About half of what its listings hold is spam posted as problems;
    a page is taken only when it names an author or its statement holds a formula, and the spam has neither.
    """

    name, label = "open-problem-garden", "Open Problem Garden"
    HOME = "https://www.openproblemgarden.org"
    patterns = [r"^(?:https?://)?(?:www\.)?openproblemgarden\.org/op/([\w-]+)/?$"]
    LISTS = ("category/algebra", "category/analysis", "category/combinatorics", "category/geometry", "category/graph_theory", "category/group_theory",
             "category/logic", "category/number_theory_0", "category/pdes", "category/probability", "category/theoretical_computer_science", "topology", "category/unsorted")
    SUBJECT = {"Algebra": "math.RA", "Analysis": "math.CA", "Combinatorics": "math.CO", "Geometry": "math.MG", "Graph Theory": "math.CO", "Group Theory": "math.GR",
               "Logic": "math.LO", "Number Theory": "math.NT", "PDEs": "math.AP", "Probability": "math.PR", "Theoretical Comp. Sci.": "cs.CC", "Topology": "math.GT"}
    ROW = re.compile(r'view-field-node-title"><a href="/op/([\w-]+)">[^<]*</a></td><td[^>]*>(.*?)</td>', re.S)

    @staticmethod
    def _cell(page: str, label: str) -> list[str]:
        """The values in the page's table under a label such as Author(s)."""
        m = re.search(rf'<span class="label">{re.escape(label)}</span>(.*?)</table>', page, re.S)
        return [t for t in (clean(c).strip(" »") for c in re.findall(r"<td>(.*?)</td>", m[1], re.S)) if t] if m else []

    def fetch(self, key: str) -> dict[str, Any]:
        page = SB.get_text(f"{self.HOME}/op/{key}")
        node, title = re.search(r'<div class="node" id="node-(\d+)"', page), re.search(r'<h1 class="title">(.*?)</h1>', page, re.S)
        body = re.search(r'<div class="problem">(.*?)<div class="(?:discussion|related|bibliography|links)">', page, re.S)
        authors = self._cell(page, "Author(s):")
        if not (node and title and body and (authors or "teximage" in body[1])):
            raise NotFound(f"{key} is not a problem page")
        # A formula is an image whose alt text is its TeX, written "$ G $".
        tex = re.sub(r'<img class="teximage"[^>]*alt="\$\s*(.*?)\s*\$"[^>]*>', lambda m: html.escape(f"${html.unescape(m[1])}$"), body[1], flags=re.S)
        prize = re.search(r'<span class="label">Prize:</span>\s*([^<]*)', page)
        problem = {"status": "open", "collection": "open-problem-garden", "number": node[1], "posed_by": [" ".join(reversed(a.split(", ", 1))) for a in authors],
                   "prize": "" if not prize or clean(prize[1]).lower() in ("none", "no") else clean(prize[1])}
        return self.entry(
            key,
            url=f"{self.HOME}/op/{key}",
            title=clean(title[1]),
            summary=trim(tex),
            domain=self.SUBJECT.get((self._cell(page, "Subject:") or [""])[0], ""),
            tags=self._cell(page, "Keywords:")[:12],
            license="GFDL-1.3-or-later",
            problem={k: v for k, v in problem.items() if v},
        )

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        """Every listed page that is a problem and not yet indexed. A listing row with neither author nor formula may
        still be a problem, so it is read; a row already indexed is not."""
        seen: set[str] = set()
        for path in self.LISTS:
            for n in range(100):
                rows = [key for key, _ in self.ROW.findall(SB.get_text(f"{self.HOME}/{path}?page={n}"))]
                if not set(rows) - seen:  # past the last page the site serves the first again
                    break
                for key in dict.fromkeys(rows):
                    if key in seen or f"{self.name}/{key}" in self.stored:
                        continue
                    seen.add(key)
                    try:
                        yield self.fetch(key)
                    except NotFound:
                        continue
                seen.update(rows)


class UnsolvedMath(Source):
    """Open problems from the UnsolvedMath dataset (ulamai/UnsolvedMath on Hugging Face), one record per published problem.

    The dataset gathers named lists (Oberwolfach reports, AIM workshop lists, the Kourovka Notebook, Kirby's list, Open
    Problem Garden and others). Its statuses and its reworded statements are partly machine-made (README, "machine-generated
    research aids"), so a record says it comes from UnsolvedMath and links the original where the dataset names one. The
    dataset's notes and literature reviews are not taken. Its card licenses the curation CC BY 4.0; source material
    keeps its own terms.
    """

    name, label = "unsolvedmath", "UnsolvedMath"
    DATA = "https://huggingface.co/datasets/ulamai/UnsolvedMath"
    # The dataset has no page per problem, so a record's address is the dataset's with the problem's number.
    patterns = [r"^(?:https?://)?huggingface\.co/datasets/ulamai/UnsolvedMath\?problem=([\w.+-]+)$"]
    SKIP = ("erdos_problems",)  # erdosproblems.com reserves its content; needs its owner's permission
    STATUS = {"open": "open", "partially_solved": "partial", "solved": "solved"}
    # The dataset's sets, under the collection names other sources use for the same lists.
    COLLECTIONS = {
        "green_problems": "green", "hilbert_problems": "hilbert", "kourovka_new_problems_21": "kourovka", "millennium_prize": "millennium",
        "aim_workshop_problem_lists": "aim", "oberwolfach_reports_open_problems": "oberwolfach", "amr_open_problem_lists": "amr",
        "kirby_low_dimensional_topology": "kirby", "opengarden": "open-problem-garden", "smale_problems": "smale", "landau_problems": "landau",
        "darpa_challenges": "darpa", "guy_prime_numbers": "guy", "hardy_littlewood_conjectures": "hardy-littlewood",
    }

    @functools.cache
    def _problems(self) -> dict[str, dict[str, Any]]:
        """Every published problem by its number, from one file of about 80 MB."""
        rows = SB.get_json(f"{self.DATA}/resolve/main/problems.json")
        return {p["problem_number"]: p for p in rows if p.get("published") and (p.get("set") or {}).get("name") not in self.SKIP}

    def _entry(self, p: dict[str, Any]) -> dict[str, Any]:
        number = p["problem_number"]
        collection = self.COLLECTIONS.get((p.get("set") or {}).get("name") or "", "")
        label = number.partition("-")[2]
        by = clean(p.get("proposed_by"))
        problem = {
            "status": self.STATUS.get(p.get("status") or ""), "collection": collection,
            "number": (label.lstrip("0") or "0" if label.isdigit() else label) if collection else "",
            "posed_by": [by] if by and "\\" not in by else [], "posed": p.get("proposed_year") if isinstance(p.get("proposed_year"), int) else None,
            "source": p.get("source_url") or "",
        }
        return self.entry(
            number,
            url=f"{self.DATA}?problem={number}",
            title=clean(markdown_text(p.get("title") or "")),
            summary=trim(markdown_text(p.get("statement") or "")),
            domain=((p.get("category") or {}).get("display_name") or "").lower(),
            license="CC-BY-4.0",
            problem={k: v for k, v in problem.items() if v},
        )

    def fetch(self, key: str) -> dict[str, Any]:
        if key not in self._problems():
            raise NotFound(key)
        return self._entry(self._problems()[key])

    def harvest(self, query: str | None, limit: int) -> Iterator[dict[str, Any]]:
        for p in self._problems().values():
            if clean(p.get("title")):
                yield self._entry(p)


