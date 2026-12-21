-- A paper can have an original model label with no catalog match. Keep those
-- labels searchable alongside normalized IDs and the fields used for analytics.
set local lock_timeout = '2s';

create table open_index.record_ai_usage (
  id text primary key references open_index.records (id) on update cascade on delete cascade,
  source text not null,
  published date,
  subject text not null,
  division text not null,
  formalized boolean not null,
  gone boolean not null,
  ai_providers text[] not null,
  ai_model_ids text[] not null,
  raw_models jsonb,
  quote text not null
);
alter table open_index.record_ai_usage enable row level security;

create function open_index.sync_record_ai_usage() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if cardinality(new.ai_providers) > 0 or cardinality(new.ai_model_ids) > 0 or new.record ? 'ai_models' then
    insert into open_index.record_ai_usage as u
      (id, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids, raw_models, quote)
      values (new.id, new.source, new.published, new.subject, new.division, new.formalized, new.gone,
              new.ai_providers, new.ai_model_ids, new.record->'ai_models', coalesce(new.record->'ai_acknowledgement'->>'quote', ''))
      on conflict (id) do update set
        source = excluded.source, published = excluded.published, subject = excluded.subject,
        division = excluded.division, formalized = excluded.formalized, gone = excluded.gone,
        ai_providers = excluded.ai_providers, ai_model_ids = excluded.ai_model_ids,
        raw_models = excluded.raw_models, quote = excluded.quote
      where u is distinct from excluded;
  elsif tg_op = 'UPDATE' and (cardinality(old.ai_providers) > 0 or cardinality(old.ai_model_ids) > 0 or old.record ? 'ai_models') then
    delete from open_index.record_ai_usage where id = new.id;
  end if;
  return null;
end
$$;

revoke execute on function open_index.sync_record_ai_usage() from public;
create trigger record_ai_usage_changed
  after insert or update of record, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids
  on open_index.records for each row execute function open_index.sync_record_ai_usage();
