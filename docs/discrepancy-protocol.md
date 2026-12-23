# Delphi Discrepancy & Proof-Gap Protocol (`delphi-discrepancies/v1`)

Delphi links post-publication discrepancies, errata, and formalization notes to indexed papers and lecture notes under one shared protocol across:

- **Numerical reproductions** (`gaussianx` benchmark YAML, `mission.yaml`)
- **Formalization proof-gap corpora** (`MIPStarRE`, `TNLean`, `QICLean`, `texra-blueprint`)
- **Autonomous AI formalization corpora** (`google-deepmind/formal-papers`)

The goal is epistemic calibration: real confirmed corrections are linked prominently to the source entry, minor nitpicks stay visibly minor, formalization-side scope debt is never misrepresented as an error in the source paper, and unaudited AI notes are never presented as confirmed errata.

## 1. Three orthogonal axes

Every finding separates **target**, **severity**, and **confidence**:

### A. `target`: source paper vs. formalization/implementation

| Value | Meaning | Attached to source paper on Delphi? |
| --- | --- | --- |
| `source` | A discrepancy in a stated version of the cited paper or lecture notes (typo, omitted hypothesis, sign/constant error, false intermediate lemma, refuted theorem). | **Yes** |
| `formalization` | A limit, refactoring, or scope restriction of the Lean development or reproduction code (`scope-restriction`, `unfaithful`, `open-gap`, internal repo audits). | **No** (stays on the repository's own audit page) |

### B. `severity` (`S1`–`S5`): effect on the cited claim

Identical scale to `gaussianx`'s benchmark protocol:

| Code | Label | Numerical reproduction | Formal proof-gap / erratum |
| --- | --- | --- | --- |
| **S1** | Minimal effect | Negligible shift within plotting/reading noise | Cosmetic / notational wording or implicit standing convention or endpoint (nitpick; e.g. `MIPStarRE` `issue-1100`, `naimark-dilation` wording) |
| **S2** | Small shift | Small quantitative shift; qualitative picture unchanged | Local typo, sign/prefactor error, or degenerate boundary hypothesis (`0 < k`, `tr(A) ≥ 0`); fixed locally without changing the proof architecture |
| **S3** | Noticeable change | Clear quantitative difference or missing term | Substantive proof-step gap, false intermediate proposition requiring a new proof route, or materially stronger side condition (`k ≥ md` → `k ≥ 400md`, open residual `η`, `CPSV16` Prop. C.15); headline conclusion still holds |
| **S4** | Large change | Major regime or qualitative feature disagrees | Main theorem requires a major new structural hypothesis or loses a headline regime, though a weakened version survives |
| **S5** | Changes conclusion or validity | Contradicts the headline claim | Explicit counterexample refuting a main theorem with no local repair |

### C. `confidence` (`C1`–`C5`): strength of verification

| Code | Label | Numerical reproduction | Formal proof-gap / erratum |
| --- | --- | --- | --- |
| **C1** | Preliminary indication | Unchecked single run or digitized estimate | Autonomous AI prose note without verified counterexample (`google-deepmind/formal-papers` `agent-reviewed`) |
| **C2** | Limited evidence | Partial run or unconfirmed parameter inference | Autonomous AI Lean counterexample, not human-audited for source conventions or version |
| **C3** | Direct comparison | Converged run directly comparing against cited version | Formalizer human-checked against exact TeX/PDF lines and standing conventions (`TNLean` / `QICLean` notes) |
| **C4** | Consistent checks | Independent audit or multiple checks agree | Independent auditor or dual formalization confirms the discrepancy |
| **C5** | Independent checks agree | Independent reproductions / author agree | **Confirmed by a source author** (e.g. Zhengfeng Ji's review of `MIPStarRE` LIDT notes) or adopted in a revised version / published erratum |

## 2. Outcome & badge gating on Delphi

Findings attach to an `open_index.reproductions` row inside `metrics.discrepancies[]` (sorted by severity then confidence) with top-level `metrics.max_severity` and `metrics.max_confidence`.

| Finding profile | Report `outcome` | Card badge | Record page display |
| --- | --- | --- | --- |
| `target: "formalization"` | Unchanged | Unchanged | Filtered out of source paper findings |
| `S1` nitpick (`target: "source"`) | Unchanged | Unchanged | Filtered off Delphi paper pages (`minor_note_count`; stays in repo `/paper-gaps/`) |
| `S2`–`S3` (any `C`) on a completed Lean proof | Keeps `reproduced` | `proved · via <repo>` (accent) | Listed under the verification row with `S/C` pills and direct note/arXiv jump links |
| `C1`–`C2` unaudited AI notes (`formal-papers`) | Keeps `partial` / `linked` | `Lean · via formal-papers` (muted) | Muted `Formalization notes (AI, unaudited · vN)` link directly to `README.md#formalization-notes` |
| `S4`–`S5` with `C3`–`C5` | Promotes to `discrepancy` | Warning badge with `S/C` (`is:discrepancy`) | Highlighted findings list with `S4`/`S5` warn pill |
| `S5` Lean disproof of a main goal | `discrepancy` + disproof flag | `disproved` (`is:disproved`) | Highlighted Lean counterexample link |

## 3. Canonical manifest schema (`delphi-discrepancies/v1`)

Repositories can publish findings directly via `discrepancies.yml` / `paper-gaps.json` (or via `indexer/curated_discrepancies.json` in Delphi):

```json
{
  "schema": "delphi-discrepancies/v1",
  "repos": {
    "LionSR/MIPStarRE": {
      "source_record_id": "github/LionSR__MIPStarRE",
      "audit_url": "https://sirui-lu.com/MIPStarRE/paper-gaps/"
    }
  },
  "findings": [
    {
      "id": "issue-906-main-formal-k-bound",
      "repo": "LionSR/MIPStarRE",
      "target_id": "arxiv/2009.12982",
      "source_version": "arXiv:2009.12982v1",
      "target": "source",
      "kind": "local-correction",
      "status": "resolved",
      "severity": 3,
      "confidence": 5,
      "confirmed_by": "author",
      "location": "Thm 6.1",
      "source_anchor": "S6.Thmtheorem1",
      "title": "Side condition k ≥ md insufficient for pasting; requires k ≥ 400md",
      "url": "https://sirui-lu.com/MIPStarRE/paper-gaps/issue-906-main-formal-k-bound.pdf"
    }
  ]
}
```

### Direct jump links into arXiv papers

For `arxiv/<id>` targets, any finding can jump straight to the exact cited theorem, equation, or page alongside the gap note link via one of:

- `source_anchor`: LaTeXML HTML ID (e.g. `"S6.Thmtheorem1"` → `https://arxiv.org/html/2009.12982v1#S6.Thmtheorem1`)
- `source_quote`: text fragment on arXiv HTML (`https://arxiv.org/html/<id>#:~:text=...`)
- `source_page`: 1-based PDF page number (`https://arxiv.org/pdf/<id>#page=<N>`)
- `source_url`: explicit HTTPS URL to any source passage (journal HTML, PDF page, or lecture-note section)

Delphi displays at most 3 top findings per report on one compact line each (`S3 C5 <title -> note> <Thm 6.1 -> arXiv> author-confirmed`), with `+N more in report` linking to the repository's full gap index.

### Optional LaTeX macro for `texra-blueprint`

In `docs/paper-gaps/*.tex`, a single backwards-compatible macro beside `\gapnote{<kind>}{<status>}` keeps the LaTeX note as the single source of truth:

```latex
\gapnote{local-correction}{resolved}
\gapscore{source}{3}{5}[author]
```

where the arguments are `{target}{severity}{confidence}[confirmed_by]` (`confirmed_by` in `none | formalizer | auditor | author | erratum`). `texra-blueprint paper-gaps site` can emit `paper-gaps.json` directly from these markers plus `[paper_gaps.sources]` in `texra-blueprint.toml`.
