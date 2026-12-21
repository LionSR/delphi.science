-- First-class canonical AI model version & harness indexing across all registries.
-- 1. `records.ai_model_ids` stores canonical model version slugs, parent family slugs, and harness slugs
--    (e.g. {'gpt-6.3-astra', 'gpt-6', 'codex', 'claude-opus-5.5', 'claude-opus'}) for O(log N) GIN search.
-- 2. `record_ai_models` stores normalized per-record model rows for sub-20ms SQL aggregations on /models.

alter table open_index.records
  add column if not exists ai_model_ids text[] not null default '{}';

create index if not exists records_ai_model_ids
  on open_index.records using gin (ai_model_ids);

create table if not exists open_index.record_ai_models (
  record_id text not null references open_index.records (id) on delete cascade,
  model_id  text not null,
  provider  text not null,
  family    text not null default '',
  version   text not null default '',
  label     text not null,
  kind      text not null default 'model' check (kind in ('model', 'harness')),
  primary key (record_id, model_id)
);

create index if not exists record_ai_models_model
  on open_index.record_ai_models (model_id, record_id);

create index if not exists record_ai_models_provider
  on open_index.record_ai_models (provider, model_id);

create index if not exists record_ai_models_family
  on open_index.record_ai_models (family, record_id)
  where family <> '';

alter table open_index.record_ai_models enable row level security;
