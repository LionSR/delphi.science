-- Only records with repository or formalization metadata need a resource row.
-- Keep JSON null distinct from a missing key for work grouping.
set local lock_timeout = '2s';

create table open_index.record_resources (
  id text primary key references open_index.records (id) on update cascade on delete cascade,
  repo text,
  formalizations jsonb,
  formalizes jsonb,
  formalized_by jsonb
);
alter table open_index.record_resources enable row level security;
create index record_resources_repo on open_index.record_resources using hash (lower(repo)) where repo is not null;

create function open_index.sync_record_resources() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  fields constant text[] := array['repo', 'formalizations', 'formalizes', 'formalized_by'];
begin
  if new.record ?| fields then
    insert into open_index.record_resources as resources (id, repo, formalizations, formalizes, formalized_by)
      values (new.id, new.record->>'repo', new.record->'formalizations', new.record->'formalizes', new.record->'formalized_by')
      on conflict (id) do update set
        repo = excluded.repo, formalizations = excluded.formalizations,
        formalizes = excluded.formalizes, formalized_by = excluded.formalized_by
      where resources is distinct from excluded;
  elsif tg_op = 'UPDATE' and old.record ?| fields then
    delete from open_index.record_resources where id = new.id;
  end if;
  return null;
end
$$;

revoke execute on function open_index.sync_record_resources() from public;
create trigger record_resources_changed
  after insert or update of record
  on open_index.records for each row execute function open_index.sync_record_resources();
