-- Keep one narrow row per catalog problem. The original JSON stays authoritative.
-- An accepted forum answer is evaluated when reading, never written into this table.
set local lock_timeout = '2s';
create table open_index.record_problems (
  id text primary key references open_index.records (id) on update cascade on delete cascade,
  source text not null,
  category text not null,
  subject text not null,
  division text not null,
  published date,
  formalized boolean not null,
  verified boolean not null,
  gone boolean not null,
  status text
);
alter table open_index.record_problems enable row level security;
create index record_problems_latest on open_index.record_problems (published desc nulls last, id);

create function open_index.sync_record_problem() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if new.record ? 'problem' then
    insert into open_index.record_problems as p (id, source, category, subject, division, published, formalized, verified, gone, status)
      values (new.id, new.source, new.category, new.subject, new.division, new.published,
              new.formalized, new.verified, new.gone, new.record->'problem'->>'status')
      on conflict (id) do update set
        source = excluded.source, category = excluded.category, subject = excluded.subject,
        division = excluded.division, published = excluded.published, formalized = excluded.formalized,
        verified = excluded.verified, gone = excluded.gone, status = excluded.status
      where p is distinct from excluded;
  elsif tg_op = 'UPDATE' and old.record ? 'problem' then
    delete from open_index.record_problems where id = new.id;
  end if;
  return null;
end
$$;

revoke execute on function open_index.sync_record_problem() from public;

create trigger record_problem_changed
  after insert or update of record, source, category, subject, division, published, formalized, verified, gone
  on open_index.records for each row execute function open_index.sync_record_problem();
