# Delphi.science

Layout, local setup and operator commands are in [README.md](README.md),
[CONTRIBUTING.md](CONTRIBUTING.md) and [docs/operations.md](docs/operations.md).
This file holds what a change needs and those are easy to miss.

## Commands

Setup: `pip install -r indexer/requirements.txt` (Python 3.12 or later) and
`cd site && npm ci` (CI uses Node 22).

```bash
# Python tests, all / one file (from the root)
python3 -m unittest discover -s indexer/tests -t indexer
python3 -m unittest discover -s indexer/tests -t indexer -p 'test_tasks.py'

# Site tests and type check (from site/)
npm test
node --test --experimental-strip-types lib/paging.test.ts
npx tsc --noEmit -p .
```

The site tests read `dist/index.json`. Build it from the sample entries first:

```bash
cd site && npm run db -- --entries ../fixtures/entries.jsonl   # keeps running, prints a URL
SUPABASE_DB_URL="<that URL>" python3 indexer/index.py build     # second shell, from the root
```

CI (`.github/workflows/test.yml`) runs every `indexer/tests/test_*.py`, which is
more than the three files CONTRIBUTING.md lists.

## Production safety

- The site connects to `DATABASE_URL` when it is set; the indexer uses
  `SUPABASE_DB_URL`, then `DATABASE_URL`. A `site/.env.local` pulled from Vercel
  points both at production. For local work set them empty
  (`DATABASE_URL= SUPABASE_DB_URL= npm run dev`) or to the local server.
- Production goes through a transaction-mode pooler. Never use a session-level
  `SET` there, it stays on the pooled connection. Use `SET LOCAL` in a
  transaction, or `BEGIN READ ONLY` for read-only checks.
- A schema change is a new file in `site/supabase/migrations/`; never edit an
  old one. Keep it additive: a maintainer applies it before the merge, while
  the old code is still serving. Say at the top of the PR that it carries one.
  `supabase db push` targets the local database unless given `--remote`.
- Time a migration that touches every row on a copy of the data first, and
  backfill in small batches.

## Code

- Operations and schemas are defined in `site/lib/api/openapi*.ts`. After a
  change run `npm run openapi` in `site/` and commit `site/openapi.json` and
  `cli/api.json`. Derive types from the schema rather than declaring them again.
- Tests run on PGlite, which differs from the production driver (postgres.js).
  Pass a `jsonb` parameter as a value, never `JSON.stringify(...)`, and try new
  SQL against a real Postgres 17 before merging.
- Indexer library code is in `indexer/delphi/`. Top-level scripts in `indexer/`
  (`index.py`, `citations.py`, …) are CLI entry points, and `indexer/delphi/`
  must not import them (`indexer/tests/test_delphi_library.py`).
- Source prefixes in `site/lib/records/prefixes.json` are never reused.
- Tests use a mock moderator and never call a paid model.
- Read `site/AGENTS.md` before writing Next.js code.

## Conventions

- Plain prose in docs, comments, site text and PRs.
- This repository is public: no secrets or personal data in code, fixtures,
  tests or commit messages.
- A change in behaviour comes with a test for it. Merges are squashes.
