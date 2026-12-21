-- Fast AI-provider filtering (model:openai, is:ai-acknowledged, is:multi-model) and /models analytics.
alter table open_index.records
  add column if not exists ai_providers text[] not null default '{}';

create index if not exists records_ai_providers
  on open_index.records using gin (ai_providers);

create index if not exists records_ai_acknowledged_recent
  on open_index.records (published desc nulls last, source, division)
  where cardinality(ai_providers) > 0;
