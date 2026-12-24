# Operations, indexing, and curation

Runbook for maintaining the Delphi.science index, curating external responses, operating the moderation gate, and running scheduled workflows. For local development without credentials, see [README.md](../README.md#local-development) and [CONTRIBUTING.md](../CONTRIBUTING.md).

## Environment

Operator scripts read `SUPABASE_DB_URL` from the environment (`vercel env pull` writes it to `site/.env.local`):

```bash
pip install -r indexer/requirements.txt
set -a; . site/.env.local; set +a
```

## Indexing and classification

- **Ingestion:** Any public record from a supported source that resolves with a title and is not yet indexed is accepted. Users and their agents share a limit of 20 direct submissions per day.
- **Metadata:** Title, authors, abstract (truncated to ~600 characters), date, and URLs are fetched from upstream APIs with per-host rate limiting and disk caching in `.cache/`. General HTTPS pages are fetched through `site/scripts/read-web.ts` with size and timeout limits, so reading or refreshing web URLs from Python requires Node.js.
- **Harvest:** `indexer/index.py harvest` runs the jobs in `indexer/harvest.json` and adds records not yet indexed; it does not change existing ones. Hexagon and Palomar, which need one request per record, are asked only for new records. An arXiv job has a start date (`since`) and is read in ranges of `window_days` submission days: ranges that can still gain papers on every run, each older one once a week (for papers cross-listed later), all of them with `--all-windows`. arXiv is read last, newest ranges first. With `--max-minutes` the harvest keeps what it has read and stops, so the build and load after it always run.
- **Refresh:** `indexer/index.py refresh` re-fetches the 200 stalest entries older than 7 days (the daily job also takes the 3,000 stalest arXiv entries, 100 per request), keeps the stored title and summary of an OpenAI manuscript until its edition or withdrawal changes, relabels entries whose title or abstract changed, and marks HTTP 404 responses as `gone`.
- **Background metadata tasks:** New incomplete arXiv entries automatically enqueue an `arxiv_metadata` row in `open_index.tasks`. `indexer/tasks.py work` claims bounded batches with `FOR UPDATE SKIP LOCKED` and 15-minute leases, fetches up to 200 records at a time, and commits idempotent metadata patches with task completion in 50-record transactions. Failures back off exponentially for up to 8 attempts; interrupted leases become claimable again. The hourly metadata workflow processes at most 5,000 tasks. Use `enqueue --missing` for an explicit backfill, `enqueue --retry-failed` to reset failed tasks, and `stats` to inspect queue totals.
- **Classification:** `indexer/index.py label` uses DeepSeek (`indexer/delphi/data/prompts/label.md`) to assign a category (`research`, `library`, `dataset`, `non-research`, `fiction`, `low-info`, or `harmful`), an arXiv subject code, and up to 4 topic tags. Standalone `github` and `lean` repositories default to `category:library` (surfaced under the **Libraries** header view while remaining searchable in global search and `sort=cited`). Entries labeled `harmful` remain in `open_index.entries` but are omitted from `dist/index.json` and search. Classification is optional metadata, not peer review.
- **Open problems:** A record with a `problem` object is a research problem or conjecture, not a paper (`is:problem`, `is:open`, `is:solved`). Its summary is the statement, with the untruncated authoritative text in `problem.statement` where the source supplies it. `problem.status` comes from the source, except that any response labelled `solves` (which needs a person's approval), or an accepted answer to a public forum question that names the problem, marks the served problem solved. Unaccepting the forum answer restores the source-derived status; stored source metadata is unchanged. Formal Conjectures (`google-deepmind/formal-conjectures`) is read from the repository tarball, one record per Lean file that tags a statement `research open` or `research solved`. Its Erdős folder is skipped until erdosproblems.com agrees, and arXiv-based files keep no statement text. The harvest job is off in `indexer/delphi/data/harvest.json` until enabled. The paper or MathOverflow question a file is named after goes in `formalizes` (shown as "Posed in"; the paper's page lists the problem under "Stated in Lean"), and its formal-proof links in `formalizations`. A paper that settles a problem is attached with `discuss --stance solves`. A problem has no publication date, so it sorts after dated records. Its page lists the public forum topics that name it and, for the reader alone, their private spaces whose description names its id. Duplicate listings are joined by collection and number, by their exact full statement after only Unicode and whitespace normalization, or by a reviewed cross-source ID group in `indexer/delphi/data/problem-links.json`; case and punctuation remain significant for exact-statement matching. The first ID in a reviewed group supplies the preferred statement, and merged source entries keep contributing during later builds. Related formulations in that file stay separate and receive bidirectional related-problem links. The preferred source supplies the statement for automatic matches, while duplicates contribute the newest dated status (most resolved when no listing is dated), latest check date, evidence, references, variants and aliases. An editor-linked `solves` response takes precedence over duplicate source statuses, and a solved record does not retain a `claimed_solved` badge. A source-disputed or controversially open conjecture keeps resolution status `open` and sets `disputed`, so it carries the disputed badge and matches `is:disputed`; the newest dated duplicate controls that flag too.
- **OpenQuantumProblems.com:** `jpbruneton/open_quantum_problems`, distinct from IQOQI Vienna. The adapter statically reads the documented `cat-*.js` data without executing it, excluding archived entries and retaining full statements, dated literature updates, evidence, residual questions, relations and cross-catalogue links. `claimed-solved` stays `open` with `claimed_solved: true`; it never becomes `solved` from a claim or Lean badge alone. Reported Lean formalizations are linked and marked as not rerun by the source.
- **TNLean problem catalog:** `LionSR/TNLean/docs/open_problems.md`, a dated reference list for tensor-network and many-body questions. It distinguishes open, announced and library-proved states and links source passages and declarations. CertifiedGaps is linked as certificate/bound evidence on spectral-gap questions, not harvested as another problem list.
- **IAMP / Aizenman archive:** the 13 expert-written 1998–99 statements at `web.math.princeton.edu/~aizenman/OpenProblems_MathPhys/`, with contributor attribution and original text. Its two solved markers are retained as historical evidence. No current check date is assigned; later progress belongs in linked responses or newer connected records.
- **Physics Open Problems:** `jgmcm/problems`, 84 many-body, condensed-matter, statistical-physics and adjacent exact problems. The adapter reads the site's validated `data.js`, preserving the normative full statement, verification target, cross-references and references. Every status is a provisional literature assessment dated 20–21 July 2026, shown with that date rather than as a current verification; ordinary refresh re-reads the catalog, and linked solutions or newer duplicate listings can mark a problem solved.
- **Physics Commons:** OpenRSI's public `commons_founding.json` and `commons.json`, including founding problems and its own frontier tasks. Records preserve full statements, status-check dates and evidence grades, references, scoped remaining questions, verification methods and accepted community results as source evidence. Source-declared aliases resolve to canonical PC ids and are not harvested separately. `in_openphysics_bench` only adds benchmark metadata: a checker verdict or OpenPhysics-Bench score never marks the original problem solved.
- **IQOQI Vienna Open Quantum Problems:** records use the titles, problem numbers, categories, links and open/solved statuses from the two IQOQI listing tables. Delphi supplies its own one- or two-sentence synopses from `indexer/delphi/data/iqoqi-synopses.json` and links to the original statements. No original problem prose or discussion text is copied because no reuse licence is stated. The ordinary daily build also fills empty synopses for previously indexed entries. IQOQI supplies the source status; a linked `solves` response marks the served record solved as above. Add related work using the existing `discuss` command.
- **QIQCOP Zoo:** `qiqc-op.com` is read from its `api/index.json`. Its `LICENSING.md` lists the records whose text is confirmed CC BY 4.0; only those keep a statement, and the list is read again on every harvest and refresh.
- **Open Problem Garden:** `openproblemgarden.org`, read from its own pages; its footer puts the content under the GNU Free Documentation License. About half of its listings are spam posted as problems, so a page is taken only when it names an author or its statement holds a formula. The site states no status, so its records start as open until a linked solution marks them solved. Where UnsolvedMath lists the same problem (same collection and number), this record is the one served. Harvest reads only pages not yet indexed.
- **UnsolvedMath:** `ulamai/UnsolvedMath` on Hugging Face gathers named problem lists (Oberwolfach reports, AIM lists, the Kourovka Notebook, Kirby's list, Open Problem Garden and others). Its statuses and some statements are machine-made, so records carry its name as their source and link the original statement where the dataset gives one (`problem.source`). Its notes and literature reviews are not taken, and its Erdős set is skipped. When two sources list the same collection and number, the build serves the one from the source that comes first in `SOURCES` (Formal Conjectures before UnsolvedMath) and keeps the most resolved status among the duplicate listings. Problem records are not sent to the labelling model.
- **Zenodo:** Incoming citations from Zenodo onto indexed 2026 arXiv papers in math, quant-ph, hep-th, hep-lat, math-ph, and harvested TCS categories (`cs.CC`, `cs.DS`, `cs.DM`, `cs.GT`, `cs.LO`, `cs.CG`, `cs.FL`, `cs.PL`, `cs.SC`, `cs.CR`, `cs.DC`), whose titles name a formalization, a formal verification, or a gap (Haldane, Yang–Mills, mass gap, spectral gap, Lean, a proof assistant, AKLT, including a double hyphen, a hyphenated gap, British formalisation, and formally verified; not formalism or a bare formal), are recorded by `indexer/repo_citations.py zenodo-citers`. It asks OpenAlex which Zenodo deposits cite those papers (`primary_location.source.id:s4306400562`), writes the citation edges, and adds each deposit under the cited Zenodo id. An older version id stays that id when Zenodo answers with a later concept record. Deposits OpenAlex lists that Zenodo no longer serves stay citation edges only. The unfiltered publication firehose is disabled; use an explicit `--query` for a reviewed category backfill, for example `indexer/index.py harvest --source zenodo --query 'resource_type.type:publication AND keywords:"quantum information"' --limit 1000 --dry-run`. The source reads 25-record API pages up to the requested limit and filters suspicious uploads. An explicit source with `--query` also works when that source has no scheduled job; otherwise the override requires at most one enabled job for the selected source. Zenodo subject tags are often empty, so category harvests are separate from the citation scan.
- **Data and code repositories:** `indexer/data_links.py sync` reads data/code availability sections in arXiv HTML, follows bibliography citations to repository DOIs, stores canonical links and evidence in `repositories[]`, and indexes Zenodo/GitHub/Hugging Face artifacts so paper pages link to their Delphi records. Zenodo `software` deposits become `library`, Zenodo `dataset` deposits become `dataset`, and missing subjects/tags are inherited from the parent paper. Other recognized hosts are GitLab, Codeberg, Figshare, Edmond, OSF, Dataverse, and Dryad. The daily job scans all indexed arXiv papers from the last two days (`--all-indexed`), because OpenAlex and INSPIRE full-text host search miss some availability-section links. A plain `sync` instead uses OpenAlex host discovery; use `--all-indexed --since YYYY-MM-DD --limit N` for a complete backfill. Use `extract <arxiv id>` for a database-free check, or `sync --ids arxiv/<id> --dry-run` to inspect writes.
- **"Note added" cross-references:** `indexer/note_added.py` deterministically extracts `"Note added"` / `"Note added in proof"` / `"Note added after …"` / `"Added in proof"` / `"Note on related work"` sections and paragraph lead-ins from arXiv HTML (skipping TOCs and bibliographies), plus `[Note added …]` blocks in abstracts, resolves `#bib...` anchors and inline arXiv/IACR/Hexagon/OpenAI/Anthropic/DOI references against indexed records, and upserts verified edges into `open_index.record_references` (`extractor="note_added"`, `ref_index >= 900000`) and `open_index.citations`. With `--apply --attach-responses`, high-confidence links are idempotently appended to the target record's `entry["discussion"]` without overwriting existing entries or auto-setting disputing stances (`questions`). Use `--cached-only` for zero-network scans of cached HTML, `--openalex` for all-fields OpenAlex full-text discovery, `--inspire` for bisected INSPIRE-HEP discovery, or `extract <arxiv id>` for a database-free check.
- **Crossref:** `indexer/crossref_authors.py <DOI> --record-id <record id>` enriches publisher-DOI records with deposited authorship, ORCID assertions, references, and citation counts through the free Crossref REST API. Use `--dry-run` to inspect metadata without writes. Crossref does not generally cover DataCite/Zenodo DOIs, so Zenodo metadata and manuscript extraction remain the comprehensive path.
- **AI collaboration history:** `indexer/ai_collaborations.py` scans linked public GitHub repositories for explicit AI disclosures in PR bodies, commit trailers, and root `AGENTS.md` History sections, with branch-name tool evidence as a lower-confidence fallback. Each event retains its role, contributor, date, exact excerpt, and evidence URL on every Delphi record linked to that repository. Exact model versions are never inferred from branch names. Scheduled runs examine five least-recently-attempted eligible repositories per day, with at most 100 PRs, 100 commits, and one History file per repository. Failed repositories are isolated from the rest of the batch and retried with exponential backoff up to 24 hours; evidence outside the fetched PR/commit pages is preserved. Page rendering reads only Postgres. Use `--dry-run` for a database-free preview and `--all-linked` for the bounded rotating queue.
- **Lean libraries & cited GitHub repositories:** Automated `github` harvest jobs run daily for the entire community: `lean-reservoir` (`query: "reservoir:min_stars=3"`) reads the official `leanprover/reservoir-index` tarball (excluding Lean/Mathlib toolchain plumbing, catalogs, and pure devtools) and flags Lean packages `formalized: true`; `github-formalization-yaml` (`query: "formalization_yaml:min_stars=1"`) discovers public GitHub repositories shipping a `mathlib-initiative` `formalization.yaml` manifest (excluding multi-package corpora handled by `sync-corpora`); `axiommath-lean` (`query: "org:AxiomMath language:Lean"`) tracks standalone Lean proof repositories; and `github-cited` (`query: "cited:3"`) promotes any unresolved research `github/*` repository cited by at least 3 distinct indexed works in `open_index.record_references`, enriching titles, authors, DOIs, and licenses from `CITATION.cff`. `indexer/citations.py extract` parses `lakefile.toml`, `lakefile.lean`, `lake-manifest.json`, `formalization.yaml` (root and `lean/`), `NOTICE` / `THIRD_PARTY*.md`, `CITATION.cff`, `.bib`/`.tex`, and `README.md` (including single-paper Lean formalization leads for arXiv and Hexagon) across `github` and `lean` records; `indexer/lean_links.py sync` checks `formalization.yaml` epistemic verification metadata across all GitHub/Lean evidence and scans non-arXiv papers (`hexagon`, `aixiv-online`, `openai-math`) alongside arXiv; `indexer/repo_citations.py discover` additionally finds reverse Lake/NOTICE dependents and citing OpenAlex/Zenodo works.
- **Tracked source details:** APP (`agenticpapers.app`) is harvested from `https://agenticpapers.app/papers/index.json`. Hexagon tracks `authorship` and `human_understanding` (`none`, `some`, `all`). IACR ePrint (`iacr/<YYYY>__<NNN>`) is harvested from `https://eprint.iacr.org/oai` via OAI-PMH `oai_dc` in 30-day date windows (filtered to `published >= since`, skipping DeepSeek labeling as `domain: cs.CR` is already set). Unmoderated venues (`vixra.org`, `aixiv.science`, `clawxiv.org`, `jaigp.org`) are blocked in `BLOCKED_HOSTS` in `indexer/sources.py`.

## External responses and candidate discovery

`indexer/index.py discuss` attaches responses from researchers, labs, journals, and established research blogs (excluding anonymous accounts, aggregators, and reposts). X posts store only author, handle, and date via oEmbed and render through X's embed widget so deleted posts disappear automatically; other links store title, URL, author, date, and a verbatim excerpt.

For pages without embedded metadata (such as standalone PDFs) or guest posts needing attribution overrides, pass `--title`, `--author`, and `--date`; untitled pages are otherwise skipped, and rechecks preserve manual metadata. MathOverflow, Math.SE, CSTheory.SE, and Physics.SE links query the Stack Exchange API and credit answer URLs (`/a/<id>` or `/questions/<id>/<slug>/<answer id>`) to the answer's author. `discuss --recheck` runs daily to drop dead links.

`indexer/candidates.py` discovers candidate responses across five streams:

- Research blog feeds listed in `indexer/delphi/data/blogs.json` (mapped to full author names; retries with browser headers on HTTP 403), plus Andrew Sutherland's MIT Lean verification index (`math.mit.edu/~drew/`).
- New arXiv papers mentioning OpenAI, GPT, Anthropic, Claude, or Cogentic outside language-model categories, plus referenced AI-generated records parsed from arXiv HTML bibliographies.
- New arXiv papers that cite a record and mention it in their abstract (via INSPIRE for physics and Semantic Scholar otherwise, falling back to OpenAlex if Semantic Scholar returns HTTP 429; set `S2_API_KEY` to avoid shared rate limits).
- New Zenodo works whose bibliographies cite an indexed record and whose abstracts name that work or an independent cited author; own earlier versions are excluded.
- MathOverflow, CSTheory.SE, and Physics.SE posts, plus Bluesky posts linking lab release pages, verification pages, or discussed, recent, or top-cited records.

Direct links and citations match deterministically; lab-only mentions match against that lab's record titles and appear last. Each report omits candidates already listed in earlier reports in the same folder, and a candidate in it is reviewed by a person before it is attached. With `--attach`, as the daily workflow runs it, DeepSeek first decides on the candidates from arXiv, IACR ePrint and the listed blogs, hubs and accounts (`indexer/delphi/responses/attach.py`): it must quote the words that respond to the record. Candidates from open sites (Stack Exchange, Bluesky, GitHub, Zenodo), and those by the record's own authors, always stay in the report.

### Radar: unexpected finds

`indexer/radar.py` looks beyond the listed researchers, every day at 11:41 UTC (`.github/workflows/radar.yml`), and prints at most five finds of each kind into the run's summary. Nothing is written to a record.

- **News from anywhere:** the feeds of labs, magazines and forums, Google News, Hacker News, and X, as listed in `indexer/delphi/data/radar.json`. DeepSeek rates each new item, groups reports of one event, and leaves out the routine. An event that only one outlet reports is marked as not confirmed.
- **New papers that meet an open problem:** rules pair the new papers with every open problem by the rare words they share, leaving out pairs that cite each other or share an author. DeepSeek says how the paper bears on the problem and must quote both; a second question tries to refute it, and its objection is printed with the find.

X is searched only when the secret `X_BEARER_TOKEN` is set. The X API charges for each post it returns ($0.005 on 2026-12-24, and author profiles may cost extra), and `x_posts` in `radar.json` limits them to 60 a day. The text of a post goes to the model and is not kept or printed.

### Stances and reception summaries

The daily review gives each new response a stance; `refutes`, `questions`, `priority` and `solves` are stored only when a person approves them. Editors can set any stance with `discuss --stance`:

| Stance | Meaning | Effect |
| --- | --- | --- |
| `refutes` | Identifies an error invalidating the main claim | Flags record `is:disputed` |
| `questions` | Flags an incomplete step, Lean/prose mismatch, or weaker result than claimed | Flags record `is:disputed` |
| `priority` | Claims prior work, an earlier proof, or a scooping dispute | Flags record `is:priority-disputed` (listed on `/responses/priority`); neutral for popularity and distinct from `is:disputed` |
| `confirms` | Independently verifies or formalizes the result | Contributes to popularity |
| `simplifies` | Provides a shorter or cleaner proof | Contributes to popularity |
| `extends` | Builds on the result | Contributes to popularity |
| `solves` | Settles the open problem a problem record states (proof, disproof or answer) | Marks the served `problem.status` as `solved`; the stored source metadata is unchanged |
| `reacts` | Commentary without a specific technical claim | Neutral |

Unlabeled links also contribute to popularity. `discuss --propose-stances` generates suggested stance commands via an LLM (`indexer/delphi/data/prompts/stance.md`) for editor review.

Discussed records can also carry a 1–2 sentence `reception` summary with date, supporting links, and reviewer (`reviewed_by`). Draft one with `reception <id> --draft` (`indexer/delphi/data/prompts/reception.md`); a draft is published with `--reviewed-by`. The daily review publishes summaries without a reviewer, and pages mark them as AI-generated. Any change to a record's linked responses withholds its summary until it is written or reviewed again.

### Indexer command reference

```bash
python3 indexer/index.py add <url or id> --dry-run                        # inspect metadata without writing
python3 indexer/index.py harvest [--source palomar] [--limit N] [--max-minutes M] [--dry-run]
python3 indexer/index.py harvest --source arxiv --all-windows             # read every arXiv submission range since 2026-01-01
python3 indexer/index.py label [--all] [--labeler deepseek|none|canned:<file.json>]
python3 indexer/index.py refresh [--older-than 7] [--arxiv-limit 3000] [--dry-run]
python3 indexer/index.py discuss openai-math/<key> <url>...               # attach external responses
python3 indexer/index.py discuss --recheck [<record id>...]               # drop dead links
python3 indexer/index.py discuss <record id> <url>... --stance confirms   # set response stance
python3 indexer/index.py discuss <record id> <pdf> --title "..." --author "..." [--date YYYY-MM-DD]
python3 indexer/index.py discuss --propose-stances [<record id>...]       # propose stance commands
python3 indexer/index.py reception <record id> --draft                    # draft a reception summary
python3 indexer/index.py reception <record id> --reviewed-by <login> [--text "..."] [--links <url>...]
python3 indexer/index.py reception                                        # list published, draft, and stale summaries
python3 indexer/index.py build                                            # write dist/index.json
python3 indexer/tasks.py work [--limit 1000]                               # drain durable arXiv metadata tasks
python3 indexer/tasks.py enqueue [--missing] [--retry-failed]              # explicit backfill / failed-task retry
python3 indexer/tasks.py stats                                             # queue totals by status
python3 indexer/candidates.py [--days 7]                                  # find candidate responses
python3 indexer/citations.py extract [--fraction 0.2 | --limit N] [--dry-run]  # extract complete bibliographies and resolve citations
python3 indexer/citations.py resolve [--dry-run]                          # re-run deterministic resolution on unresolved refs
python3 indexer/citations.py inspect-unresolved [--limit 25]              # inspect unindexed targets and ambiguous candidates
python3 indexer/citations.py resolve-llm --allow-paid-deepseek --max-cost-usd 0.25  # resolve ambiguous refs with DeepSeek Flash
python3 indexer/citations.py stats                                        # citation graph summary and top cited records
python3 indexer/crossref_authors.py <DOI> [--record-id <record id>] [--dry-run]  # free publisher-DOI authorship and reference enrichment
python3 indexer/arxiv_citations.py discover [--since 2026-08-01 | --days 14] [--dry-run]  # reverse arXiv citations to AI records
python3 indexer/arxiv_citations.py stats                                  # arXiv vs. AI-repo citation breakdown
python3 indexer/repo_citations.py discover [--ids github/LionSR__TNLean]  # discover Lake/NOTICE/code/OpenAlex/Zenodo citations for repos
python3 indexer/repo_citations.py consolidate [--dry-run]                 # consolidate 1-to-1 GitHub+Palomar duplicates & cross-link multi-theorem repos
python3 indexer/repo_citations.py sync-stars [--dry-run]                  # batch-sync GitHub star counts via GraphQL (github, standalone lean, app, single-repo palomar)
python3 indexer/code_languages.py sync-github [--limit N] [--dry-run]     # batch-sync GitHub Linguist languages & topics via GraphQL (repo-backed records & linked repositories[])
python3 indexer/code_languages.py sync-rules [--dry-run]                  # deterministic extraction of languages & scientific frameworks from AI declarations and formalizations
python3 indexer/code_languages.py export-helium [--out /tmp/helium_code.jsonl] [--limit 2000]  # export use:code/formalization candidates for Helium classification
python3 indexer/code_languages.py import-helium <results.jsonl> [--dry-run]  # validate and merge Helium language/framework classifications into Postgres
python3 indexer/code_languages.py stats                                   # language and framework coverage summary
python3 indexer/repo_citations.py suggest-repos [--min-cites 5]           # list top unresolved cited GitHub repos in record_references
python3 indexer/repo_citations.py zenodo-citers [--ids arxiv/2611.11049] [--dry-run]  # Zenodo citers of the formalization and gap class
python3 indexer/data_links.py extract 2609.19282                       # inspect author-linked data/code repositories
python3 indexer/data_links.py sync [--all-indexed --days 2 | --since 2026-01-01 | --ids arxiv/2609.19282] [--dry-run]
python3 indexer/experiment_links.py extract 2309.10552                 # inspect experimental realizations in arXiv HTML
python3 indexer/experiment_links.py sync-curated [--dry-run]           # sync curated theory-to-experiment links
python3 indexer/experiment_links.py sync [--days 14 | --since 2026-01-01] [--index-targets] [--dry-run]
python3 indexer/note_added.py extract 2610.12345 [--cache-root PATH] [--offline]  # inspect 'Note added' sections (DB-free)
python3 indexer/note_added.py scan [--cached-only | --openalex | --inspire | --abstracts] [--since 2026-01-01] [--dry-run | --apply --attach-responses]
python3 indexer/ai_acknowledgements.py crawl-non-arxiv [--skip-checked] [--days 14] [--fetch-readmes] [--workers 6] [--dry-run]  # 3-state AI disclosures across non-arXiv registries
python3 indexer/ai_acknowledgements.py crawl-arxiv [--since 2026-01-01] [--until 2026-08-01] [--mode all|positive|no-ai] [--cohort formalized|discussed|ai-authors] [--division math] [--skip-existing]  # bisected INSPIRE/arXiv-comment/PDF or cohort AI disclosures
python3 indexer/ai_acknowledgements.py resync-cached [--workers 8] [--refresh]  # re-parse cached arXiv full text into 3-state AI disclosures
python3 indexer/ai_acknowledgements.py stats                              # AI disclosure coverage, providers, and model versions
python3 indexer/ai_collaborations.py LionSR/CertifiedGaps --dry-run        # inspect repository PR/commit/History AI evidence without writes
python3 indexer/ai_collaborations.py --all-linked [--max-repos 5] [--refresh]  # sync a bounded, rotating set of linked repositories
python3 indexer/batch_curate.py audit                                     # inspect live curation gaps (subjects, stances, receptions, tags, summaries, AI models/uses)
python3 indexer/batch_curate.py export <kind> -o <file.json>              # export deduplicated batch for parallel LLM/editorial curation (see docs/batch-curation.md)
python3 indexer/batch_curate.py run [--only <question>...] [--limit N]       # ask DeepSeek every open question (docs/batch-curation.md)
python3 indexer/batch_curate.py settle [--approve <name>...] [--dismiss <name>...]  # answers that wait for a person
python3 indexer/batch_curate.py apply <kind> <file.json> [--apply]        # dry-run validate and batch-apply curated metadata to records + entries
X_BEARER_TOKEN=... python3 indexer/x_candidates.py [--days 4]            # query X API v2 (stdout only)
XAI_API_KEY=... python3 indexer/x_candidates.py [--days 7] [--record id] # query X via xAI x_search + oEmbed verification (stdout only)
```

## DeepSeek in the indexer

DeepSeek Flash runs every day, after the rules and within a spending cap. What it is asked, how answers are checked and what waits for a person is in [batch-curation.md](batch-curation.md#the-daily-review).

- **When:** `responses.yml` (04:17 UTC), the labels in `daily.yml` (about 05:50 UTC, right after the harvest), `deepseek.yml` (10:23 UTC) and `radar.yml` (11:41 UTC), all outside DeepSeek's peak hours (01:00–04:00 and 06:00–10:00 UTC, Monday to Friday), when a token costs twice as much.
- **Cap:** Five steps ask (linking responses, labels at import, labels before the review, the review itself, the radar), and each stops at $0.50, so a day costs at most $2.50. Worst-case cost is reserved before each request at the rate of the hour; if token usage is missing from the reply, the full reservation is deducted. What did not fit is asked the next day.
- **Switches:** The repository variables `ORI_DEEPSEEK_ENABLED` (`false` turns it off) and `ORI_DEEPSEEK_MAX_RUN_USD` (the cap of each step) override the defaults in the workflows. The key is the GitHub secret `DEEPSEEK_API_KEY`, or else the Supabase Vault secret `deepseek_api_key`.
- **Failures:** Reaching the cap is a normal end. An empty balance or a refused key fails the run, so that GitHub notifies the owner.
- **On your own machine** it is off unless you pass `--allow-paid-deepseek --max-cost-usd <USD>`. For labels, `--labeler none` or `--labeler canned:<file.json>` asks nothing (other provider names are rejected).
- **Prices** are in `indexer/delphi/index/deepseek.py`, read on 2026-12-23: $0.30/M input tokens ($0.006 cached) and $1.20/M output tokens at peak hours, half of that otherwise.

## Publication moderation internals

Public submissions, forum posts, record reviews, and public vote notes pass through `site/lib/moderation/moderate.ts` before storage (public policy at [/moderation](https://delphi.science/moderation), `site/app/moderation/page.tsx`):

- **Decisions:** `ACCEPT`, `REQUEST_REVISION`, `REJECT`, or `REVIEW_NEEDED`. Only `ACCEPT` publishes.
- **Model and fail-closed behavior:** Runs `deepseek-flash` in non-thinking JSON mode using `DEEPSEEK_API_KEY` or the Supabase Vault secret `deepseek_api_key`. Missing keys or empty, malformed, or failed responses block publication with no bypass or fallback provider. An unusable answer is asked for once more. The runtime log has the cause of a failure, as `moderation failed: DeepSeek answered HTTP 402` (an empty balance). Tests must inject a mock moderator explicitly.
- **Error contract:** Always returns `{error:{code,message,fix}}` with HTTP 422 `moderation_rejected`, 409 `moderation_review_needed`, or 503 `moderation_unavailable`.
- **Drafts and rate limits:** Refused text is not stored server-side; the browser keeps local drafts per author and form. All moderated routes share a 30-attempt daily limit per user and their agents, recorded in a private audit table.
- **Operator isolation:** `indexer/index.py add` supports `--dry-run` only so public submissions cannot bypass moderation. Scheduled operator jobs run separately from public submission endpoints.

## Scheduled workflows and releases

| Workflow / config | Purpose |
| --- | --- |
| `.github/workflows/daily.yml` | Daily harvest, labels, build and Postgres load, with refresh and link recheck beside it, then citation/formalization sync and rollups (05:30 UTC). The jobs after the load run even when it fails, and a step that fails turns its job red without stopping the steps after it. Run one slice with `gh workflow run daily.yml -f task=<slice>` |
| `.github/workflows/deepseek.yml` | Daily labels, load and review by DeepSeek Flash (10:23 UTC). Started by hand with names under `approve` or `dismiss`, it settles answers that wait for a person |
| `.github/workflows/radar.yml` | Daily radar (11:41 UTC): research news from anywhere, and new papers that bear on an open problem, in the run's summary |
| `.github/workflows/metadata-tasks.yml` | Hourly bounded worker for durable arXiv metadata tasks, with lease recovery and exponential retry backoff |
| `.github/workflows/ai-disclosures.yml` | Daily (08:15 UTC) and manual key-free AI disclosure crawl: non-arXiv registries, bisected INSPIRE-HEP, arXiv comments (`cat:math.*` and TCS `cs.*`), PDF fallback, and math/CS cohorts |
| `.github/workflows/responses.yml` | Daily `indexer/candidates.py` run (04:17 UTC, 4-day window) that links the clear responses with DeepSeek and writes a deduplicated report of the others to the run's summary. Earlier reports are kept in the Actions cache for deduplication, and nothing is committed |
| `.github/workflows/test.yml` | CI test suite: builds the sample index on PGlite, then runs the Python tests with `tsc --noEmit` and the site tests in three parts, side by side |
| `.github/workflows/release-cli.yml` | Publishes `cli/` to npm as `delphi-science` on `cli-v*` tags via OIDC trusted publishing ([cli/PUBLISHING.md](../cli/PUBLISHING.md)) |
| `.github/workflows/usage-retention.yml` | Optional cleanup of usage counters older than 90 UTC dates ([usage-analytics.md](usage-analytics.md)) |
| `.github/workflows/author-check.yml` | Enforces a Vercel team commit email (`VERCEL_TEAM_EMAILS`, e.g., `14889516+LionSR@users.noreply.github.com`) |
| `indexer/delphi/data/harvest.json` | Configures scheduled harvest jobs (`"enabled": false` disables a job) |

- **Plugin packaging:** Run `cd site && npm run plugin` to build `dist/delphi-plugin.zip` and `dist/chatgpt-app-submission.json` (see [site/plugin/TESTING.md](../site/plugin/TESTING.md)).
- **Usage analytics:** Off by default; see [usage-analytics.md](usage-analytics.md) for environment flags, privacy bounds, and Vercel cost considerations.
- **Page cache:** The CDN stores the public pages listed as `SHARED_PAGES` in `site/next.config.ts` for 60 seconds, for readers without a session cookie. After that it may answer with the old page once more, for up to five minutes, while it fetches the new one. A page belongs in that list only if everyone who is signed out gets the same content. Signed-in readers always get a fresh page: inside Vercel their request goes to the same address with `?signed_in=1`, which is never stored. `x-vercel-cache` in the response says which happened.
- **Other addresses:** `www.delphi.science` and `open-research-index.vercel.app` send pages, record JSON and new sign-ins to `delphi.science`, for signed-in readers too (`OTHER_HOSTS` in `site/next.config.ts`). The rest of the API and MCP still answer there. Do not turn on Vercel's redirect for the whole domain: clients drop their key when a redirect leads to another host.
- **Builds:** Vercel skips the build when `site/` is the same as in the branch's last deployment (`ignoreCommand` in `site/vercel.json`). To build anyway, redeploy from the dashboard without the ignored build step.
