-- /problems counts every problem by collection, prize, checker, claim and dispute. Reading those from the JSON of
-- 24,662 records took 4.4 seconds; as columns of the problem catalog they take 0.13. Production has had these columns
-- and this function since 23 December 2026, from a migration that never reached this directory, so there this file
-- changes nothing. A new database gets them here.
-- collection is '' when a problem has none, and null only in a row that waits for the copy at the end.
do $$ begin
  perform set_config('lock_timeout', '2s', true);
  alter table open_index.record_problems
    add column if not exists collection     text,
    add column if not exists verification   text,
    add column if not exists has_prize      boolean not null default false,
    add column if not exists claimed_solved boolean not null default false,
    add column if not exists disputed       boolean not null default false,
    add column if not exists discussed      integer not null default 0;
end $$;

-- disputed and discussed are generated from the record, so the trigger on `record` also covers them.
create or replace function open_index.sync_record_problem() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  problem jsonb;
begin
  if new.record ? 'problem' then
    problem := new.record->'problem';
    insert into open_index.record_problems as p
      (id, source, category, subject, division, published, formalized, verified, gone, status,
       collection, verification, has_prize, claimed_solved, disputed, discussed)
    values
      (new.id, new.source, new.category, new.subject, new.division, new.published,
       new.formalized, new.verified, new.gone, problem->>'status',
       lower(coalesce(problem->>'collection', '')), problem->>'verification',
       coalesce(problem->>'prize', '') <> '', (problem->>'claimed_solved')::boolean is true,
       new.disputed or (problem->>'disputed')::boolean is true, new.discussed)
    on conflict (id) do update set
      source = excluded.source, category = excluded.category, subject = excluded.subject,
      division = excluded.division, published = excluded.published, formalized = excluded.formalized,
      verified = excluded.verified, gone = excluded.gone, status = excluded.status,
      collection = excluded.collection, verification = excluded.verification,
      has_prize = excluded.has_prize, claimed_solved = excluded.claimed_solved,
      disputed = excluded.disputed, discussed = excluded.discussed
    where p is distinct from excluded;
  elsif tg_op = 'UPDATE' and old.record ? 'problem' then
    delete from open_index.record_problems where id = new.id;
  end if;
  return null;
end
$$;

update open_index.record_problems p set
  collection = lower(coalesce(r.record->'problem'->>'collection', '')),
  verification = r.record->'problem'->>'verification',
  has_prize = coalesce(r.record->'problem'->>'prize', '') <> '',
  claimed_solved = (r.record->'problem'->>'claimed_solved')::boolean is true,
  disputed = r.disputed or (r.record->'problem'->>'disputed')::boolean is true,
  discussed = r.discussed
from open_index.records r where r.id = p.id and p.collection is null;
