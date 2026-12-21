-- 3-state AI disclosure tracking on checked records:
--   'declared'      — paper/deposit discloses AI assistance or AI models
--   'explicit_none' — author explicitly declares no AI / generative AI was used
--   'none_found'    — full text was fetched and inspected; no AI disclosure found
--   ''              — unchecked (full text not yet inspected)

alter table open_index.records
  add column if not exists ai_disclosure text not null default ''
  check (ai_disclosure in ('', 'declared', 'explicit_none', 'none_found'));

create index if not exists records_ai_disclosure
  on open_index.records (ai_disclosure, published desc nulls last)
  where ai_disclosure <> '';

-- Backfill existing records that already carry verified AI providers as 'declared'.
update open_index.records
set ai_disclosure = 'declared',
    record = record || '{"ai_disclosure":"declared"}'::jsonb
where cardinality(ai_providers) > 0
  and ai_disclosure = '';
