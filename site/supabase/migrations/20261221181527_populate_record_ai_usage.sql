-- Build the small exclusion index concurrently before applying this file on a live installation.
set local lock_timeout = '2s';

insert into open_index.record_ai_usage (id, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids, raw_models, quote)
select
  id, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids,
  record -> 'ai_models', coalesce(record -> 'ai_acknowledgement' ->> 'quote', '')
from open_index.records
where cardinality(ai_providers) > 0 or cardinality(ai_model_ids) > 0 or record ? 'ai_models'
for share
on conflict (id) do nothing;
analyze open_index.record_ai_usage;
create index if not exists records_gone on open_index.records (id) where gone;
