# Batch Curation Procedures

Every day at 10:23 UTC, `.github/workflows/deepseek.yml` does this work by itself with DeepSeek Flash; see [the daily review](#the-daily-review). The procedure after it is for larger batches and for other models, run by hand.

## The daily review

`python3 indexer/batch_curate.py run` puts every open question to the model (`indexer/delphi/batch/daily.py`). Three rules hold for each question:

1. **Rules first.** A query or a rule selects what is really open: a declaration whose uses the patterns cannot tell, a reference whose title nearly matches a record, a link without a stance. What a rule can decide never reaches the model.
2. **Every answer is checked** against a fixed vocabulary, the candidates that were given, or a verbatim quote that must stand in the text. An unusable answer is asked for again in smaller batches and then dropped.
3. **Asked once.** `open_index.tasks` keeps what was asked (kind `llm:<question>`, the item and a hash of what was sent), so only new or changed records cost anything.

| Question | What it fills in | Waits for a person |
| --- | --- | --- |
| `stances` | What an attached response says about the record | `refutes`, `questions`, `solves` |
| `receptions` | The AI-generated summary of two or more responses, once none of the record's stances waits | |
| `problem-status` | Problems whose own text says that they are settled | `solved` |
| `problem-prizes` | Prizes the text offers | every prize |
| `proposals` | Readers' citation proposals that no identifier proves | those without a quoted reference |
| `records` | Missing subject, tags and summary, in one question | |
| `ai-disclosures`, `ai-uses`, `languages` | Unclear AI declarations, what AI was used for, and code languages | |
| `references` | Bibliography entries that name an indexed record (its repository, its id, or its title with an author) but not exactly | |

New records are labelled as they are imported (`index.py label` in `daily.yml`), and once more just before the review for those added since, and `candidates.py --attach` links new responses at 04:17 UTC.

What waits is listed in the summary of the workflow run, each with a short name. Start the workflow by hand with the names under `approve` or `dismiss`, or run:

```bash
python3 indexer/batch_curate.py settle                          # list them
python3 indexer/batch_curate.py settle --approve 1a2b3c4d --dismiss 5e6f7a8b
python3 indexer/batch_curate.py run --only stances --limit 20 --allow-paid-deepseek --max-cost-usd 0.05
```

## By hand

Standard operator runbook for running high-throughput LLM/editorial curation batches (for example via parallel Gemini Helium/Flash workflows) safely against live Supabase Postgres.

All commands read `SUPABASE_DB_URL` from the environment (`set -a; . site/.env.local; set +a`) and live behind `indexer/batch_curate.py` and `indexer/delphi/batch/`.

### 4-Step Procedure

Every batch job follows the same four stages:

### 1. Audit live gaps

```bash
python3 indexer/batch_curate.py audit
```

Inspects current live counts for missing `division`, missing `summary`, missing `tags`, unlabelled `discussion` stances, discussed records lacking `reception` drafts, and declared AI quotes lacking `ai_model_ids` or `ai_uses`.

### 2. Export a deduplicated batch

```bash
python3 indexer/batch_curate.py export <kind> -o scratch/<kind>.json
```

Supported export kinds:

| Kind | Scope | Deduplication / Guard |
| --- | --- | --- |
| `subjects` | Live records without arXiv `division` | Only rows with empty `division` |
| `stances` | Unlabelled `discussion[]` links | Only links with empty `stance` |
| `receptions` | Records with `>= 2` discussions and no `reception` | Run after `stances` so drafts see fresh stances |
| `problem-status` | `open` problems mentioning solved/proved/disproved/counterexample | Conservative audit target set |
| `problem-prizes` | Problems without `prize` mentioning `$` / `prize` / `bounty` / `award` | Filters out non-monetary mentions during classification |
| `ai-models` | Declared AI quotes with `0` `ai_model_ids` | Deduplicated by `(quote, raw_models)` + emits canonical `catalog` |
| `ai-uses` | Declared AI quotes with `0` `ai_uses` and `uses_by <> 'helium'` | Deduplicated by unique `quote` |
| `tags-core` | Core non-problem sources without `tags` | `github`, `anthropic-crypto-notes`, `zenodo`, `openai-math`, etc. |
| `tags-problems` | Curated problem catalogs without `tags` | `formal-conjectures`, `physics-commons`, `open-problem-garden`, `iamp`, etc. |
| `summaries` | Live records with empty or `< 20`-char `summary` | Includes `problem.statement` and URL for factual distillation |

For ambiguous unresolved citations (`open_index.record_references`), use `indexer/citations.py inspect-unresolved` or `indexer/delphi/citations/llm_resolve.py` (strictly rejecting critiques, Lean-vs-paper mismatches, different series parts, and umbrella repos).

### 3. Classify in parallel (with guardrails)

When running parallel LLM workers (e.g., 10–30 concurrent Helium/Flash batches of ~60–120 items):

- **Disable extra tool calls in batch prompts:** Instruct classification workers explicitly not to call read/search/shell tools—classify strictly from the supplied JSON and return via structured schema output so no worker stalls.
- **Enforce canonical vocabularies:**
  - `subjects`: must be in `delphi.core.taxonomy.NAMES` (division derived via `TX.division_of(code)`).
  - `stances`: one of `STANCES` (`refutes`, `questions`, `confirms`, `simplifies`, `extends`, `solves`, `reacts`) or `none` (left unlabelled for bare X posts).
  - `ai-models`: strictly whitelist IDs from `delphi.ai_ack.catalog.MODEL_BY_ID`. Never guess a version (e.g., never confuse Claude Opus 4.5 / 4.6 / 5.5 vs generic `claude`), and never touch records that already have `ai_model_ids`.
  - `ai-uses`: negation-aware subset of `reasoning`, `code`, `writing`, `formalization`, `literature`. Exclude product names (`Claude Code`, `VS Code`) from `code` and non-prose phrases (`writing code`, `Lean proofs were written`) from `writing`.
  - `problem-status`: default to `open` unless the text explicitly states that this specific problem was solved, claimed-solved, or partially settled.
  - `summaries`: base strictly on supplied title/statement/tags/URL; return `""` when metadata is opaque rather than inventing claims.
- **Never backfill `authorship` on arXiv:** `authorship` is strictly source-declared venue metadata (Hexagon, aiXiv.online); do not synthesize it from free text.
- **Spot-check before writing:** Always inspect a sample (and 100% of small high-impact outputs such as `refutes`/`questions` stances, `problem-prizes`, and recovered `ai-models`) before passing `--apply`.

### 4. Dry-run validate, apply, and verify

```bash
# Dry-run validation (default; writes nothing)
python3 indexer/batch_curate.py apply <kind> scratch/out_<kind>.json

# Commit atomically to both open_index.records and open_index.entries
python3 indexer/batch_curate.py apply <kind> scratch/out_<kind>.json --apply

# Re-audit live totals
python3 indexer/batch_curate.py audit
```

## Safety Invariants

- **Dual persistence (`records` + `entries`):** Every applier updates both `open_index.records` (immediately live on the site and triggering `record_problems` / `record_ai_usage` syncs) and `open_index.entries` (incrementing `entries.version` for optimistic concurrency and ensuring `review.category` is populated whenever a `review` object is created, so subsequent `store.save()` and `indexer/index.py build` runs stay schema-valid).
- **Canonical problem status & stale reception handling:** `claimed-solved` sets `problem.claimed_solved = true` while keeping `problem.status = 'open'`; `solved` strips `claimed_solved`. Updating `discussion` stances drops any cached `reception` from the served `records.record` so stale summaries are withheld until re-reviewed.
- **Non-destructive guards:** Every SQL `UPDATE` checks that the target field is still empty/unset (`division = ''`, `status = 'open'`, `prize = ''`, `tags = ''`, `array_length(ai_model_ids, 1) = 0`, `NOT (entry ? 'reception')`). Existing curated values and LLM version mappings are never overwritten.
- **Transparent AI reception summaries:** `apply receptions` stores unreviewed drafts by default, or pass `--auto` to publish directly as AI-generated summaries (`auto: true`, `drafted_by: "helium"`, no `reviewed_by`, rendered as *"AI-generated summary"* on record pages). Any subsequent change to `discussion[]` still marks the summary `stale` via `basis(discussion)` so outdated summaries are never served. Human editors can override any summary via `python3 indexer/index.py reception <id> --reviewed-by <login>`.
- **Generated columns:** `records.disputed`, `records.upvoting`, `records.discussed`, and `*_tsv` columns are `GENERATED ALWAYS` and recompute automatically when `record`, `abstract`, or `tags` change.

## Media, Podcast, Talk & Conference Whitelist (`indexer/media_whitelist.json`)

Multi-creator video and podcast platforms (YouTube, Vimeo, Spotify, Apple Podcasts, SoundCloud, TikTok, Bilibili, etc.) and non-academic talk/workshop URLs are gated by default when attaching responses via `indexer/index.py discuss`:

- **Grow the canonical whitelist:** Add verified research institute channels, researcher personal channels, vetted science communication channels, podcasts, and conference/workshop portals directly to `indexer/media_whitelist.json`. YouTube channels are matched by verified `channel_id` (`UC...`) or `@handle` (never bare display name, preventing spoofing); entries with `"poll": true` are also polled by `indexer/candidates.py`.
- **One-off editorial overrides:** For a vetted one-off researcher interview on a general news/conference channel that does not belong on the permanent whitelist, pass `--allow-unlisted`:
  ```bash
  python3 indexer/index.py discuss <record_id> <url> --allow-unlisted
  ```
- **Audit stored media links:** Verify all existing media/talk/workshop links in Postgres against `indexer/media_whitelist.json` (resolving YouTube channels via oEmbed):
  ```bash
  python3 indexer/index.py discuss --audit-media
  ```
