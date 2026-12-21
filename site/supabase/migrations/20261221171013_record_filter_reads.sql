-- Project just the filter fields. Passing a whole record to a SQL function
-- can fetch out-of-line JSON, search vectors and abstracts during imports.
create or replace function open_index.count_record_filters() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare
  previous_filter open_index.record_filter;
  next_filter open_index.record_filter;
begin
  if tg_op = 'TRUNCATE' then
    delete from open_index.record_filter_counts;
    return null;
  end if;
  if tg_op <> 'INSERT' then
    previous_filter := row(
      old.source, old.division, old.subject, old.category, old.origin, old.formalized, old.verified,
      old.withdrawn, old.agent_ready, old.gone, old.ai_disclosure, old.ai_providers
    )::open_index.record_filter;
  end if;
  if tg_op <> 'DELETE' then
    next_filter := row(
      new.source, new.division, new.subject, new.category, new.origin, new.formalized, new.verified,
      new.withdrawn, new.agent_ready, new.gone, new.ai_disclosure, new.ai_providers
    )::open_index.record_filter;
  end if;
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

-- Let small filtered feeds read publication order without visiting every
-- record. All five predicates can share the same partial covering index.
-- On a live installation the index can be built concurrently in advance.
set local lock_timeout = '2s';
create index if not exists records_filtered_published
  on open_index.records (published desc nulls last, id)
  include (formalized, verified, withdrawn, agent_ready, origin)
  where formalized or verified or withdrawn or agent_ready or origin = 'ai-generated';
