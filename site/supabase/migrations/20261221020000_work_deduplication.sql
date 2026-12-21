-- Canonical work deduplication: open_index.works + open_index.work_records as the single source of truth
-- for grouping different representations of the same underlying work (e.g. preprint + companion repo /
-- Lean formalization / lab announcement / cross-venue mirror) so no work or citation is counted twice.

-- 1. Every record belongs to at most one canonical work, and deleting a work cascades its memberships.
alter table open_index.work_records
  drop constraint if exists work_records_work_id_fkey,
  add constraint work_records_work_id_fkey
    foreign key (work_id) references open_index.works (id) on delete cascade;

create unique index if not exists work_records_record_unique
  on open_index.work_records (record_id);

create index if not exists work_records_work_id
  on open_index.work_records (work_id);

-- 2. Canonical work resolution helpers (single source of truth across SQL, API, and UI).
create or replace function open_index.canonical_work_id(rid text) returns text
language sql stable security invoker set search_path = '' as $$
  select coalesce((select wr.work_id from open_index.work_records wr where wr.record_id = rid), rid);
$$;

create or replace function open_index.work_member_ids(rid text) returns setof text
language sql stable security invoker set search_path = '' as $$
  with target as (
    select open_index.canonical_work_id(rid) as wid
  )
  select wr.record_id
  from open_index.work_records wr
  join target t on wr.work_id = t.wid
  union
  select t.wid from target t
  union
  select rid;
$$;

-- 3. Canonical work-level citation view: lifts both ends to canonical work_id and excludes intra-work self-edges.
create or replace view open_index.work_citations
with (security_invoker = true) as
select
  coalesce(cited_wr.work_id, c.cited_id) as cited_work_id,
  coalesce(citing_wr.work_id, c.citing_id, c.citing_key) as citing_work_id,
  c.citing_key,
  c.citing_id,
  c.citing_source,
  c.cited_id,
  c.relation,
  c.same_group,
  c.eligible,
  c.evidence_url,
  c.context,
  c.citing_title,
  c.citing_authors,
  c.citing_url,
  c.cited_at
from open_index.citations c
left join open_index.work_records cited_wr on cited_wr.record_id = c.cited_id
left join open_index.work_records citing_wr on citing_wr.record_id = coalesce(c.citing_id, c.citing_key)
where coalesce(citing_wr.work_id, c.citing_id, c.citing_key) <> coalesce(cited_wr.work_id, c.cited_id);

-- 4. Work-aware citation count refresh: counts distinct citing canonical works across all representations
-- of the cited work, excludes intra-work self-citations, and keeps every member record's count in sync.
create or replace function open_index.refresh_citation_counts(rid text) returns void
language plpgsql security invoker set search_path = '' as $$
declare
  wid text := open_index.canonical_work_id(rid);
  indep_cnt integer := 0;
  total_cnt integer := 0;
begin
  with members as (
    select open_index.work_member_ids(wid) as member_id
  ),
  per_citing_work as (
    select
      coalesce(cwr.work_id, c.citing_id, c.citing_key) as citing_work_id,
      bool_or(c.same_group) as same_group
    from open_index.citations c
    join members m on m.member_id = c.cited_id
    left join open_index.work_records cwr on cwr.record_id = coalesce(c.citing_id, c.citing_key)
    where c.eligible
      and coalesce(cwr.work_id, c.citing_id, c.citing_key) <> wid
    group by coalesce(cwr.work_id, c.citing_id, c.citing_key)
  )
  select
    count(*) filter (where not same_group)::int,
    count(*)::int
  into indep_cnt, total_cnt
  from per_citing_work;

  update open_index.records r set
    citations_count       = coalesce(indep_cnt, 0),
    total_citations_count = coalesce(total_cnt, 0)
  where r.id in (select open_index.work_member_ids(wid));
end $$;

-- 5. Keep work_records invariant (primary record always has a row when present in records) and refresh
-- affected citation counts whenever work memberships change.
create or replace function open_index.sync_work_records() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  moved_id text;
  target_id text;
begin
  if tg_op = 'INSERT' or tg_op = 'UPDATE' then
    if new.record_id <> new.work_id and exists (select 1 from open_index.records where id = new.work_id) then
      insert into open_index.work_records (work_id, record_id, relation)
      values (new.work_id, new.work_id, 'primary')
      on conflict (record_id) do nothing;
    end if;
  end if;

  if tg_op = 'DELETE' or tg_op = 'UPDATE' then
    perform open_index.refresh_citation_counts(old.work_id);
    if old.record_id <> old.work_id then
      perform open_index.refresh_citation_counts(old.record_id);
    end if;
  end if;
  if tg_op = 'INSERT' or tg_op = 'UPDATE' then
    perform open_index.refresh_citation_counts(new.work_id);
  end if;

  moved_id := coalesce(new.record_id, old.record_id);
  for target_id in
    select distinct c.cited_id from open_index.citations c where c.citing_id = moved_id
  loop
    perform open_index.refresh_citation_counts(target_id);
  end loop;

  return null;
end $$;

drop trigger if exists work_records_sync on open_index.work_records;
create trigger work_records_sync
  after insert or update or delete on open_index.work_records
  for each row execute function open_index.sync_work_records();
