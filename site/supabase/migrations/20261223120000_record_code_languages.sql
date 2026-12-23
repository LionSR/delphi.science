-- Canonical programming languages, proof assistants, and scientific frameworks/tools
-- stored on records (and mirrored onto open_index.record_ai_usage via trigger)
-- for GIN-indexed lang:/tool: search and /models analytics.
set local lock_timeout = '2s';

alter table open_index.records
  add column if not exists languages text[] not null default '{}',
  add column if not exists code_tools text[] not null default '{}';

create index if not exists records_languages_gin
  on open_index.records using gin (languages);

create index if not exists records_code_tools_gin
  on open_index.records using gin (code_tools);

alter table open_index.record_ai_usage
  add column if not exists languages text[] not null default '{}',
  add column if not exists code_tools text[] not null default '{}';

create index if not exists record_ai_usage_languages_gin
  on open_index.record_ai_usage using gin (languages);

create index if not exists record_ai_usage_code_tools_gin
  on open_index.record_ai_usage using gin (code_tools);

create or replace function open_index.sync_record_ai_usage() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  uses text[];
  langs text[];
  tools text[];
begin
  if cardinality(new.ai_providers) > 0 or cardinality(new.ai_model_ids) > 0 or new.record ? 'ai_models' then
    uses := case
      when jsonb_typeof(new.record->'ai_acknowledgement'->'uses') = 'array' then
        coalesce((select array_agg(v) from jsonb_array_elements_text(new.record->'ai_acknowledgement'->'uses') as v), '{}'::text[])
      else '{}'::text[]
    end;
    langs := case
      when cardinality(new.languages) > 0 then new.languages
      when jsonb_typeof(new.record->'languages') = 'array' then
        coalesce((select array_agg(v) from jsonb_array_elements_text(new.record->'languages') as v), '{}'::text[])
      else '{}'::text[]
    end;
    tools := case
      when cardinality(new.code_tools) > 0 then new.code_tools
      when jsonb_typeof(new.record->'code_tools') = 'array' then
        coalesce((select array_agg(v) from jsonb_array_elements_text(new.record->'code_tools') as v), '{}'::text[])
      else '{}'::text[]
    end;
    insert into open_index.record_ai_usage as u
      (id, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids, raw_models, quote, ai_uses, languages, code_tools)
      values (new.id, new.source, new.published, new.subject, new.division, new.formalized, new.gone,
              new.ai_providers, new.ai_model_ids, new.record->'ai_models',
              coalesce(new.record->'ai_acknowledgement'->>'quote', ''), uses, langs, tools)
      on conflict (id) do update set
        source = excluded.source, published = excluded.published, subject = excluded.subject,
        division = excluded.division, formalized = excluded.formalized, gone = excluded.gone,
        ai_providers = excluded.ai_providers, ai_model_ids = excluded.ai_model_ids,
        raw_models = excluded.raw_models, quote = excluded.quote, ai_uses = excluded.ai_uses,
        languages = excluded.languages, code_tools = excluded.code_tools
      where u is distinct from excluded;
  elsif tg_op = 'UPDATE' and (cardinality(old.ai_providers) > 0 or cardinality(old.ai_model_ids) > 0 or old.record ? 'ai_models') then
    delete from open_index.record_ai_usage where id = new.id;
  end if;
  return null;
end
$$;

revoke execute on function open_index.sync_record_ai_usage() from public;

drop trigger if exists record_ai_usage_changed on open_index.records;
create trigger record_ai_usage_changed
  after insert or update of record, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids, languages, code_tools
  on open_index.records for each row execute function open_index.sync_record_ai_usage();
