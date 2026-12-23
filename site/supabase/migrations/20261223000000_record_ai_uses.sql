-- Multi-label AI use categories (reasoning, code, writing, formalization, literature)
-- stored in record->'ai_acknowledgement'->'uses' and projected onto open_index.record_ai_usage
-- for fast GIN-indexed use: search and /models analytics.
set local lock_timeout = '2s';

alter table open_index.record_ai_usage
  add column if not exists ai_uses text[] not null default '{}';

create index if not exists record_ai_usage_ai_uses_gin
  on open_index.record_ai_usage using gin (ai_uses);

create or replace function open_index.sync_record_ai_usage() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  uses text[];
begin
  if cardinality(new.ai_providers) > 0 or cardinality(new.ai_model_ids) > 0 or new.record ? 'ai_models' then
    uses := case
      when jsonb_typeof(new.record->'ai_acknowledgement'->'uses') = 'array' then
        coalesce((select array_agg(v) from jsonb_array_elements_text(new.record->'ai_acknowledgement'->'uses') as v), '{}'::text[])
      else '{}'::text[]
    end;
    insert into open_index.record_ai_usage as u
      (id, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids, raw_models, quote, ai_uses)
      values (new.id, new.source, new.published, new.subject, new.division, new.formalized, new.gone,
              new.ai_providers, new.ai_model_ids, new.record->'ai_models',
              coalesce(new.record->'ai_acknowledgement'->>'quote', ''), uses)
      on conflict (id) do update set
        source = excluded.source, published = excluded.published, subject = excluded.subject,
        division = excluded.division, formalized = excluded.formalized, gone = excluded.gone,
        ai_providers = excluded.ai_providers, ai_model_ids = excluded.ai_model_ids,
        raw_models = excluded.raw_models, quote = excluded.quote, ai_uses = excluded.ai_uses
      where u is distinct from excluded;
  elsif tg_op = 'UPDATE' and (cardinality(old.ai_providers) > 0 or cardinality(old.ai_model_ids) > 0 or old.record ? 'ai_models') then
    delete from open_index.record_ai_usage where id = new.id;
  end if;
  return null;
end
$$;

revoke execute on function open_index.sync_record_ai_usage() from public;
