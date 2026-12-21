-- A filter count should read the distinct combinations of browse fields, not every
-- abstract and citation. The record and its count change in the same transaction.
create type open_index.record_filter as (
  source text,
  division text,
  subject text,
  category text,
  origin text,
  formalized boolean,
  verified boolean,
  withdrawn boolean,
  agent_ready boolean,
  gone boolean,
  ai_disclosure text,
  ai_providers text[]
);

create table open_index.record_filter_counts (
  facets open_index.record_filter primary key,
  n bigint not null
);
alter table open_index.record_filter_counts enable row level security;

create function open_index.record_filter_for(r open_index.records)
returns open_index.record_filter
language sql immutable security invoker set search_path = '' as $$
  select row(r.source, r.division, r.subject, r.category, r.origin, r.formalized,
             r.verified, r.withdrawn, r.agent_ready, r.gone, r.ai_disclosure, r.ai_providers)::open_index.record_filter
$$;

create function open_index.count_record_filters() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  previous_filter open_index.record_filter;
  next_filter open_index.record_filter;
begin
  if tg_op = 'TRUNCATE' then
    delete from open_index.record_filter_counts;
    return null;
  end if;
  if tg_op <> 'INSERT' then previous_filter := open_index.record_filter_for(old); end if;
  if tg_op <> 'DELETE' then next_filter := open_index.record_filter_for(new); end if;
  if previous_filter is not distinct from next_filter then return null; end if;

  -- Take locks in key order even when two records switch groups.
  insert into open_index.record_filter_counts as counts (facets, n)
    select changes.facets, changes.delta
    from (values (previous_filter, -1), (next_filter, 1)) changes (facets, delta)
    where changes.facets is distinct from null
    order by changes.facets
    on conflict (facets) do update set n = counts.n + excluded.n;

  if tg_op <> 'INSERT' then
    delete from open_index.record_filter_counts where facets = previous_filter and n = 0;
  end if;
  return null;
end
$$;

revoke execute on function open_index.record_filter_for(open_index.records) from public;
revoke execute on function open_index.count_record_filters() from public;

-- Install the triggers before counting existing rows. The DDL lock keeps the
-- initial count consistent with concurrent imports, while reads remain available.
set local lock_timeout = '2s';
create trigger record_filters_changed
  after insert or delete or update of source, division, subject, category, origin, formalized,
    verified, withdrawn, agent_ready, gone, ai_disclosure, ai_providers
  on open_index.records for each row execute function open_index.count_record_filters();
create trigger record_filters_truncated
  after truncate on open_index.records for each statement execute function open_index.count_record_filters();

insert into open_index.record_filter_counts (facets, n)
select open_index.record_filter_for(r), count(*)
from open_index.records r
group by 1;
