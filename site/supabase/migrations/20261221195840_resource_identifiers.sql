-- Keep identifiers alongside repo and formalization links. Most records have none.
-- Change the trigger before the data copy so new imports cannot miss the backfill.
set local lock_timeout = '2s';

alter table open_index.record_resources
add column doi text,
add column same_as jsonb,
add column repo_owner text,
add column pdf text;

create index record_resources_doi on open_index.record_resources using hash (lower(doi)) where doi is not null;

create or replace function open_index.sync_record_resources() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  fields constant text[] := array['repo', 'formalizations', 'formalizes', 'formalized_by', 'doi', 'same_as', 'repo_owner', 'pdf'];
begin
  if new.record ?| fields then
    insert into open_index.record_resources as resources
        (id, repo, formalizations, formalizes, formalized_by, doi, same_as, repo_owner, pdf)
      values (
        new.id, new.record->>'repo', new.record->'formalizations', new.record->'formalizes', new.record->'formalized_by',
        new.record->>'doi', new.record->'same_as', new.record->>'repo_owner', new.record->>'pdf'
      )
      on conflict (id) do update set
        repo = excluded.repo, formalizations = excluded.formalizations,
        formalizes = excluded.formalizes, formalized_by = excluded.formalized_by,
        doi = excluded.doi, same_as = excluded.same_as, repo_owner = excluded.repo_owner, pdf = excluded.pdf
      where resources is distinct from excluded;
  elsif tg_op = 'UPDATE' and old.record ?| fields then
    delete from open_index.record_resources where id = new.id;
  end if;
  return null;
end
$$;

revoke execute on function open_index.sync_record_resources() from public;
