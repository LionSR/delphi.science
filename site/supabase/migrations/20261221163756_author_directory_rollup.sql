-- The public author directory is read in many different orders. Store its statistics once
-- per (work scope, citing source, canonical author), with an empty source for all sources.
-- Only this projection is replaceable. The graph and bylines remain authoritative.
create table open_index.author_directory_stats (
  scope text not null,
  source text not null,
  author_id bigint not null,
  key text not null,
  kind text not null,
  name text not null,
  citations integer not null,
  work_count integer not null,
  h_index integer not null,
  i10_index integer not null,
  ai_works integer not null,
  citing_sources jsonb not null,
  monthly jsonb not null,
  primary key (scope, source, author_id)
);
create index author_directory_rank on open_index.author_directory_stats
  (scope, source, citations desc, h_index desc, work_count desc, ai_works desc);

create table open_index.author_directory_state (
  singleton boolean primary key default true check (singleton),
  sources text[] not null,
  refreshed_at timestamptz not null
);
create table open_index.author_directory_changes (xid xid8 primary key);
alter table open_index.author_directory_stats enable row level security;
alter table open_index.author_directory_state enable row level security;
alter table open_index.author_directory_changes enable row level security;

-- A batch import creates one marker per transaction. Writers never wait on a shared counter.
-- Votes, reactions, and updates to live citation totals do not invalidate this projection.
create function open_index.mark_author_directory() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  insert into open_index.author_directory_changes values (pg_current_xact_id()) on conflict do nothing;
  return null;
end
$$;

set local lock_timeout = '2s';

create trigger directory_records after insert or delete or truncate or update of id, gone, source, origin, published
  on open_index.records for each statement execute function open_index.mark_author_directory();
create trigger directory_authors after insert or delete or truncate or update of key, name, kind, canonical_id
  on open_index.authors for each statement execute function open_index.mark_author_directory();
create trigger directory_bylines after insert or delete or truncate or update of author_id, byline, position, record_id
  on open_index.record_authors for each statement execute function open_index.mark_author_directory();
create trigger directory_members after insert or delete or truncate or update of work_id, record_id
  on open_index.work_records for each statement execute function open_index.mark_author_directory();
create trigger directory_citations after insert or delete or truncate or update of
  citing_id, citing_key, cited_id, citing_source, cited_at, eligible, relation
  on open_index.citations for each statement execute function open_index.mark_author_directory();

-- The application supplies its source list, so adding a source also invalidates the snapshot.
-- Readers can continue to use the previous complete generation during a refresh.
create function open_index.refresh_author_directory(ai_sources text[]) returns boolean
language plpgsql security invoker set search_path = '' set jit = off as $$
begin
  if not exists (select from open_index.author_directory_changes)
     and exists (select from open_index.author_directory_state where sources = ai_sources) then
    return false;
  end if;
  if not pg_try_advisory_xact_lock(7262121116375600) then
    if exists (select from open_index.author_directory_state) then
      return false;
    end if;
    -- Only a new installation has no previous generation to show.
    perform pg_advisory_xact_lock(7262121116375600);
    if exists (select from open_index.author_directory_state where sources = ai_sources) then
      return false;
    end if;
  end if;

  -- Clear only visible markers before reading the graph. Changes committed during the build
  -- remain pending. A rollback restores both the markers and the previous directory.
  delete from open_index.author_directory_changes;
  merge into open_index.author_directory_stats d
  using (
    WITH ai_citations AS (
      SELECT DISTINCT ON (wc.cited_work_id, wc.citing_work_id)
             wc.cited_work_id AS work_id, wc.citing_work_id AS citing_key, wc.citing_source,
             coalesce(wc.cited_at, citing.published) AS cited_at
      FROM open_index.work_citations wc
      LEFT JOIN open_index.records citing ON citing.id = wc.citing_id
      WHERE wc.eligible AND wc.citing_source = ANY($1)
      ORDER BY wc.cited_work_id, wc.citing_work_id,
               (wc.citing_id = wc.citing_work_id) DESC NULLS LAST,
               (wc.relation = 'cites') DESC,
               coalesce(wc.cited_at, citing.published) DESC NULLS LAST
    ),
    cited_work_ids AS (
      SELECT DISTINCT work_id FROM ai_citations
    ),
    cited_work_members AS (
      SELECT cw.work_id, cw.work_id AS record_id FROM cited_work_ids cw
      UNION
      SELECT cw.work_id, wr.record_id
      FROM cited_work_ids cw
      JOIN open_index.work_records wr ON wr.work_id = cw.work_id
    ),
    -- The canonical author can be credited on several representations of the same work.
    cited_work_authors AS (
      SELECT DISTINCT ON (a.id, cwm.work_id)
             cwm.work_id, a.id AS author_id,
             CASE WHEN raw_a.canonical_id IS NULL THEN ra.byline ELSE a.name END AS author_name
      FROM cited_work_members cwm
      JOIN open_index.records r ON r.id = cwm.record_id AND NOT r.gone
      JOIN open_index.record_authors ra ON ra.record_id = r.id
      JOIN open_index.authors raw_a ON raw_a.id = ra.author_id
      JOIN open_index.authors a ON a.id = coalesce(raw_a.canonical_id, raw_a.id)
      WHERE a.kind <> 'unknown'
      ORDER BY a.id, cwm.work_id, (raw_a.canonical_id IS NULL) DESC, (r.id = cwm.work_id) DESC, ra.position
    ),
    -- Include uncited authored works in the AI work counts.
    ai_works AS (
      SELECT coalesce(wr.work_id, r.id) AS work_id, bool_or(r.origin = 'ai-generated') AS generated
      FROM open_index.records r
      LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
      WHERE NOT r.gone AND (r.source = ANY($1) OR r.origin = 'ai-generated')
      GROUP BY 1
    ),
    ai_members AS (
      SELECT work_id, work_id AS record_id, generated FROM ai_works
      UNION
      SELECT aw.work_id, wr.record_id, aw.generated FROM ai_works aw JOIN open_index.work_records wr ON wr.work_id = aw.work_id
    ),
    authored AS (
      SELECT coalesce(a.canonical_id, a.id) AS author_id, count(DISTINCT m.work_id)::int AS n,
             count(DISTINCT m.work_id) FILTER (WHERE m.generated)::int AS generated
      FROM ai_members m
      JOIN open_index.record_authors ra ON ra.record_id = m.record_id
      JOIN open_index.authors a ON a.id = ra.author_id
      JOIN open_index.records r ON r.id = m.record_id AND NOT r.gone
      GROUP BY 1
    ),
    edges AS (
      SELECT work_id, citing_source, to_char(cited_at, 'YYYY-MM') AS month, count(*)::int AS n FROM ai_citations
      GROUP BY 1, 2, 3
    ),
    -- Each edge contributes to the overall results and to its own citing source.
    -- The empty scope covers all works. The other scopes use the same definitions as author profiles.
    facts AS (
      SELECT ca.author_id, ca.work_id, ca.author_name, e.citing_source, e.month, e.n, s.scope, f.source
      FROM cited_work_authors ca
      JOIN edges e ON e.work_id = ca.work_id
      LEFT JOIN ai_works aw ON aw.work_id = ca.work_id
      CROSS JOIN LATERAL (VALUES (''), ('non-arxiv'), ('ai-generated')) s(scope)
      CROSS JOIN LATERAL (VALUES (''), (e.citing_source)) f(source)
      WHERE s.scope = '' OR (s.scope = 'non-arxiv' AND aw.work_id IS NOT NULL) OR (s.scope = 'ai-generated' AND aw.generated)
    ),
    -- One pass supplies per-work citation ranks, preferred bylines and the two histograms.
    -- Keep ranks for names separate from ranks for works.
    subtotals AS (
      SELECT scope, source, author_id, work_id, author_name, citing_source, month,
             sum(n)::int AS n,
             row_number() OVER (PARTITION BY scope, source, author_id, grouping(work_id, author_name)
                                ORDER BY sum(n) DESC, length(author_name) DESC, author_name) AS rank
      FROM facts
      GROUP BY scope, source, author_id, GROUPING SETS ((work_id), (author_name), (citing_source), (month))
    ),
    stats AS (
      SELECT scope, source, author_id, max(author_name) FILTER (WHERE rank = 1) AS name,
             sum(n) FILTER (WHERE work_id IS NOT NULL)::int AS citations, count(work_id)::int AS work_count,
             count(work_id) FILTER (WHERE n >= rank)::int AS h_index,
             count(work_id) FILTER (WHERE n >= 10)::int AS i10_index,
             jsonb_object_agg(citing_source, n) FILTER (WHERE citing_source IS NOT NULL) AS citing_sources,
             coalesce(jsonb_object_agg(month, n) FILTER (WHERE month IS NOT NULL), '{}'::jsonb) AS monthly
      FROM subtotals GROUP BY 1, 2, 3
    )
    SELECT s.scope, s.source, s.author_id, a.key, a.kind, s.name, s.citations, s.work_count, s.h_index, s.i10_index,
           coalesce(CASE WHEN s.scope = 'ai-generated' THEN ac.generated ELSE ac.n END, 0) AS ai_works, s.citing_sources,
           s.monthly
    FROM stats s JOIN open_index.authors a ON a.id = s.author_id
    LEFT JOIN authored ac ON ac.author_id = s.author_id
  ) s on (d.scope, d.source, d.author_id) = (s.scope, s.source, s.author_id)
  when matched and
    (d.key, d.kind, d.name, d.citations, d.work_count, d.h_index, d.i10_index, d.ai_works, d.citing_sources, d.monthly)
    is distinct from
    (s.key, s.kind, s.name, s.citations, s.work_count, s.h_index, s.i10_index, s.ai_works, s.citing_sources, s.monthly)
  then update set
    key = s.key, kind = s.kind, name = s.name, citations = s.citations, work_count = s.work_count,
    h_index = s.h_index, i10_index = s.i10_index, ai_works = s.ai_works,
    citing_sources = s.citing_sources, monthly = s.monthly
  when not matched by target then insert values (
    s.scope, s.source, s.author_id, s.key, s.kind, s.name, s.citations, s.work_count, s.h_index,
    s.i10_index, s.ai_works, s.citing_sources, s.monthly
  )
  when not matched by source then delete;

  insert into open_index.author_directory_state (sources, refreshed_at)
    values (ai_sources, clock_timestamp())
    on conflict (singleton) do update set sources = excluded.sources, refreshed_at = excluded.refreshed_at;
  return true;
end
$$;

revoke execute on function open_index.mark_author_directory() from public;
revoke execute on function open_index.refresh_author_directory(text[]) from public;
