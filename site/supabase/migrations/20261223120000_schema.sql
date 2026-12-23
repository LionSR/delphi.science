-- The whole database, as of 2026-12-23. The site's API (site/) and the indexer (indexer/) read and write it over
-- their own connection. Nothing is exposed to PostgREST: RLS is on for every table and there are no policies.
--
-- This file replaces the 68 migrations that led to it (in git history before this file). Later changes are new files
-- beside it; do not edit this one.
--
--   1. Records            6. Votes, comments, forum, spaces
--   2. Record projections 7. The log
--   3. Entries and tasks  8. Accounts
--   4. Works, citations   9. Peer-to-peer claims
--   5. Authors           10. API usage, and access

create schema if not exists extensions;
create extension if not exists vector with schema extensions;
create schema if not exists open_index;

-- 1. Records ---------------------------------------------------------------------------------------------------------

-- The newest response's date: its own, or the day it was attached when the source gives none (lib/records/query.ts
-- LINK_DATE), as the ISO text index.py writes, so it orders as the dates do. Null for a record with no links.
create function open_index.last_response(record jsonb) returns text language sql immutable parallel safe set search_path = '' as $$
  select max(coalesce(nullif(d->>'date', ''), d->>'added'))
  from jsonb_array_elements(case when jsonb_typeof(record->'discussion') = 'array' then record->'discussion' else '[]'::jsonb end) d
$$;

-- Every research record, searchable by keyword (one tsvector per field, so ti:/au:/abs:/tag: search only that field)
-- and, once embeddings are loaded, by meaning. Built from open_index.entries (indexer/index.py build).
create table open_index.records (
  id           text primary key,                 -- <prefix>/<suffix>, like a DOI: arxiv/1706.03762
  source       text not null,
  url          text not null,
  title        text not null,
  authors      text not null default '',         -- names joined with '; ' (record_authors is the identity layer)
  abstract     text not null default '',
  tags         text not null default '',         -- space-separated
  subject      text not null default '',         -- arXiv code: math.NT, cs.AI, quant-ph, …
  division     text not null default '',         -- math, cs, physics, q-bio, stat, eess, econ, other
  domain       text not null default '',         -- the source's own subject wording
  published    date,
  category     text not null default 'research', -- assigned by the labelling agent
  origin       text not null default '',         -- 'ai-generated' when the venue or file says so
  family       text not null default '',
  agent_ready  boolean not null default false,
  formalized   boolean not null default false,
  verified     boolean not null default false,
  withdrawn    boolean not null default false,
  gone         boolean not null default false,
  record       jsonb not null,                   -- the record exactly as the API serves it
  content_hash text not null,                    -- label and embed again only when this changes
  embedding    extensions.vector(1024),
  added_at     timestamptz not null default now(),
  updated_at   timestamptz not null default now(),

  ti_tsv  tsvector generated always as (to_tsvector('english', title)) stored,
  au_tsv  tsvector generated always as (to_tsvector('simple', authors)) stored,
  abs_tsv tsvector generated always as (to_tsvector('english', abstract)) stored,
  tag_tsv tsvector generated always as (to_tsvector('english', tags || ' ' || domain)) stored,
  -- For bare words and ranking: title weighs most, then authors and tags, then the abstract.
  all_tsv tsvector generated always as (
    setweight(to_tsvector('english', title), 'A') ||
    setweight(to_tsvector('simple', authors), 'B') ||
    setweight(to_tsvector('english', tags || ' ' || domain), 'B') ||
    setweight(to_tsvector('english', abstract), 'C')
  ) stored,

  -- Counts, kept by triggers so listings and sorts never count rows.
  score          integer not null default 0,     -- ups minus downs
  reactions      jsonb   not null default '{}',  -- {"up": 3, "down": 1, "🤔": 2, …}
  comments_count integer not null default 0,
  reviews_count  integer not null default 0,
  mentions_count integer not null default 0,     -- comments elsewhere that name this record

  -- Responses (record.discussion). Stored, because reading the JSON of every row took a second a page.
  -- upvoting: those that count in the popularity sorts, that is confirms, simplifies, extends and unlabelled ones.
  -- disputed: a response refutes or questions the record.
  discussed integer generated always as
    (case when jsonb_typeof(record->'discussion') = 'array' then jsonb_array_length(record->'discussion') else 0 end) stored,
  upvoting  integer generated always as (jsonb_array_length(jsonb_path_query_array(record,
    '$.discussion[*] ? (!(exists(@.stance)) || @.stance == "confirms" || @.stance == "simplifies" || @.stance == "extends")'))) stored,
  disputed  boolean generated always as (jsonb_path_exists(record,
    '$.discussion[*] ? (@.stance == "refutes" || @.stance == "questions")')) stored,
  responded text generated always as (open_index.last_response(record)) stored,

  -- Distinct citing works: citations_count without those of the same group, total_citations_count with them.
  citations_count       integer not null default 0,
  total_citations_count integer not null default 0,
  external_citations    jsonb,                   -- OpenAlex's totals, never mixed with the graph's
  stars                 integer not null default 0,

  ai_providers  text[] not null default '{}',
  ai_model_ids  text[] not null default '{}',    -- version, family and harness slugs: claude-opus-5.5, claude-opus, codex
  -- 'declared': the paper discloses AI use. 'explicit_none': it says no AI was used. 'none_found': its full text was
  -- read and says nothing. '': not read yet.
  ai_disclosure text not null default '' check (ai_disclosure in ('', 'declared', 'explicit_none', 'none_found')),
  languages     text[] not null default '{}',    -- programming languages and proof assistants
  code_tools    text[] not null default '{}'     -- scientific frameworks and tools
) with (autovacuum_vacuum_scale_factor = 0.05);  -- counts change often; vacuum sooner to keep index-only scans

create index records_all_tsv on open_index.records using gin (all_tsv);
create index records_ti_tsv  on open_index.records using gin (ti_tsv);
create index records_au_tsv  on open_index.records using gin (au_tsv);
create index records_abs_tsv on open_index.records using gin (abs_tsv);
create index records_tag_tsv on open_index.records using gin (tag_tsv);
create index records_embedding on open_index.records using hnsw (embedding extensions.vector_cosine_ops);

-- Browse and sort. Same ordering as the queries (newest first, undated last), so a listing reads the index and stops.
create index records_published on open_index.records (published desc nulls last, id);
create index records_subject   on open_index.records (division, subject, published desc nulls last);
create index records_source    on open_index.records (source, published desc nulls last);
create index records_category  on open_index.records (category, published desc nulls last, id);
create index records_score     on open_index.records (score desc, published desc nulls last);
create index records_top       on open_index.records ((score + upvoting) desc, published desc nulls last, id);
create index records_responded on open_index.records (responded desc nulls last, published desc nulls last, id);

-- Filters that few records pass.
create index records_discussed on open_index.records (discussed) where discussed > 0;
create index records_disputed  on open_index.records (disputed) where disputed;
create index records_mentioned on open_index.records (mentions_count) where mentions_count > 0;
create index records_gone      on open_index.records (id) where gone;
create index records_cited     on open_index.records (citations_count desc, published desc nulls last, id) where citations_count > 0;
create index records_stars     on open_index.records (stars desc, published desc nulls last, id) where stars > 0;
create index records_problem   on open_index.records ((record->'problem'->>'status')) where record ? 'problem';
create index records_mission   on open_index.records (citations_count desc, published desc nulls last, id) where record ? 'mission';
create index records_same_as        on open_index.records (id) where not gone and record ? 'same_as';
create index records_formalized_by  on open_index.records (id) where not gone and record ? 'formalized_by';
create index records_formalizations on open_index.records (id) where not gone and record ? 'formalizations';
create index records_filtered_published on open_index.records (published desc nulls last, id)
  include (formalized, verified, withdrawn, agent_ready, origin)
  where formalized or verified or withdrawn or agent_ready or origin = 'ai-generated';

-- AI use.
create index records_ai_providers  on open_index.records using gin (ai_providers);
create index records_ai_model_ids  on open_index.records using gin (ai_model_ids);
create index records_languages_gin on open_index.records using gin (languages);
create index records_code_tools_gin on open_index.records using gin (code_tools);
create index records_ai_disclosure on open_index.records (ai_disclosure, published desc nulls last) where ai_disclosure <> '';
create index records_ai_acknowledged_recent on open_index.records (published desc nulls last, source, division)
  where cardinality(ai_providers) > 0;
create index records_declared_browse on open_index.records (published desc nulls last, id)
  include (source, division, subject, citations_count)
  where ai_disclosure = 'declared' or cardinality(ai_providers) > 0;

-- Looked up by equality only. A hash index accepts long URLs.
create index records_lower_url on open_index.records using hash (lower(url));

-- Changes feed for incremental sync: one row per add, update or removal.
create table open_index.changes (
  seq       bigserial primary key,
  record_id text not null,
  kind      text not null check (kind in ('added', 'updated', 'removed')),
  at        timestamptz not null default now()
);
create index changes_at on open_index.changes (at);

create function open_index.touch() returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

-- Changes are logged AFTER the row is written: a BEFORE INSERT trigger also fires for upserts that end up updating or
-- skipping the row, which would log phantom additions.
create function open_index.log_change() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    insert into open_index.changes (record_id, kind) values (new.id, 'added');
  elsif tg_op = 'UPDATE' then
    insert into open_index.changes (record_id, kind) values (new.id, 'updated');
  else
    insert into open_index.changes (record_id, kind) values (old.id, 'removed');
  end if;
  return null;
end $$;

-- An update counts when the served record changes (content_hash covers every field, the category included), not when
-- only the embedding is filled in.
create trigger records_touch before update on open_index.records
  for each row when (new.content_hash is distinct from old.content_hash)
  execute function open_index.touch();
create trigger records_log_insert after insert on open_index.records
  for each row execute function open_index.log_change();
create trigger records_log_update after update on open_index.records
  for each row when (new.content_hash is distinct from old.content_hash)
  execute function open_index.log_change();
create trigger records_log_delete after delete on open_index.records
  for each row execute function open_index.log_change();

-- 2. Record projections ----------------------------------------------------------------------------------------------
-- Narrow copies of a few record fields, kept by triggers in the same transaction. The record stays authoritative.

-- Search vectors with the fields used for filtering and breaking ties, so ranking a common term does not fetch each
-- matching record.
create table open_index.record_search_documents (
  id        text primary key references open_index.records (id) on update cascade on delete cascade,
  published date,
  source    text not null,
  category  text not null,
  subject   text not null,
  division  text not null,
  all_tsv   tsvector storage main not null,
  au_tsv    tsvector not null
);
create index record_search_terms on open_index.record_search_documents using gin (all_tsv, au_tsv);

-- An AFTER trigger sees the generated vectors. Updates to votes, citations and embeddings never run it.
create function open_index.sync_record_search_document() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if tg_op = 'UPDATE' and
    (old.published, old.source, old.category, old.subject, old.division, old.title, old.authors, old.tags, old.domain, old.abstract)
    is not distinct from
    (new.published, new.source, new.category, new.subject, new.division, new.title, new.authors, new.tags, new.domain, new.abstract) then
    return null;
  end if;
  insert into open_index.record_search_documents (id, published, source, category, subject, division, all_tsv, au_tsv)
    values (new.id, new.published, new.source, new.category, new.subject, new.division, new.all_tsv, new.au_tsv)
    on conflict (id) do update set
      published = excluded.published, source = excluded.source, category = excluded.category,
      subject = excluded.subject, division = excluded.division,
      all_tsv = excluded.all_tsv, au_tsv = excluded.au_tsv;
  return null;
end
$$;
create trigger record_search_changed
  after insert or update of published, source, category, subject, division, title, authors, tags, domain, abstract
  on open_index.records for each row execute function open_index.sync_record_search_document();

-- A filter count reads the distinct combinations of browse fields, not every abstract and citation.
create type open_index.record_filter as (
  source        text,
  division      text,
  subject       text,
  category      text,
  origin        text,
  formalized    boolean,
  verified      boolean,
  withdrawn     boolean,
  agent_ready   boolean,
  gone          boolean,
  ai_disclosure text,
  ai_providers  text[]
);
create table open_index.record_filter_counts (
  facets open_index.record_filter primary key,
  n      bigint not null
);

create function open_index.record_filter_for(r open_index.records)
returns open_index.record_filter
language sql immutable security invoker set search_path = '' as $$
  select row(r.source, r.division, r.subject, r.category, r.origin, r.formalized,
             r.verified, r.withdrawn, r.agent_ready, r.gone, r.ai_disclosure, r.ai_providers)::open_index.record_filter
$$;

-- Projects just the filter fields: passing a whole record to a function can fetch its JSON, vectors and abstract.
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
create trigger record_filters_changed
  after insert or delete or update of source, division, subject, category, origin, formalized,
    verified, withdrawn, agent_ready, gone, ai_disclosure, ai_providers
  on open_index.records for each row execute function open_index.count_record_filters();
create trigger record_filters_truncated
  after truncate on open_index.records for each statement execute function open_index.count_record_filters();

-- One row per catalog problem. An accepted forum answer is evaluated when reading, never written here.
create table open_index.record_problems (
  id         text primary key references open_index.records (id) on update cascade on delete cascade,
  source     text not null,
  category   text not null,
  subject    text not null,
  division   text not null,
  published  date,
  formalized boolean not null,
  verified   boolean not null,
  gone       boolean not null,
  status     text
);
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
create trigger record_problem_changed
  after insert or update of record, source, category, subject, division, published, formalized, verified, gone
  on open_index.records for each row execute function open_index.sync_record_problem();

-- Records that name AI models or providers. raw_models keeps labels with no catalog match searchable.
create table open_index.record_ai_usage (
  id           text primary key references open_index.records (id) on update cascade on delete cascade,
  source       text not null,
  published    date,
  subject      text not null,
  division     text not null,
  formalized   boolean not null,
  gone         boolean not null,
  ai_providers text[] not null,
  ai_model_ids text[] not null,
  raw_models   jsonb,
  quote        text not null,
  ai_uses      text[] not null default '{}',     -- reasoning, code, writing, formalization, literature
  languages    text[] not null default '{}',
  code_tools   text[] not null default '{}'
);
create index record_ai_usage_ai_uses_gin    on open_index.record_ai_usage using gin (ai_uses);
create index record_ai_usage_languages_gin  on open_index.record_ai_usage using gin (languages);
create index record_ai_usage_code_tools_gin on open_index.record_ai_usage using gin (code_tools);

create function open_index.sync_record_ai_usage() returns trigger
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
create trigger record_ai_usage_changed
  after insert or update of record, source, published, subject, division, formalized, gone, ai_providers, ai_model_ids, languages, code_tools
  on open_index.records for each row execute function open_index.sync_record_ai_usage();

-- One row per record and canonical model, for the aggregations on /models. Written by lib/records/load.ts.
create table open_index.record_ai_models (
  record_id text not null references open_index.records (id) on delete cascade,
  model_id  text not null,
  provider  text not null,
  family    text not null default '',
  version   text not null default '',
  label     text not null,
  kind      text not null default 'model' check (kind in ('model', 'harness')),
  primary key (record_id, model_id)
);
create index record_ai_models_model    on open_index.record_ai_models (model_id, record_id);
create index record_ai_models_provider on open_index.record_ai_models (provider, model_id);
create index record_ai_models_family   on open_index.record_ai_models (family, record_id) where family <> '';

-- Identifiers, repository and formalization links. Most records have none. JSON null stays distinct from a missing
-- key, for work grouping.
create table open_index.record_resources (
  id             text primary key references open_index.records (id) on update cascade on delete cascade,
  repo           text,
  formalizations jsonb,
  formalizes     jsonb,
  formalized_by  jsonb,
  doi            text,
  same_as        jsonb,
  repo_owner     text,
  pdf            text
);
create index record_resources_repo on open_index.record_resources using hash (lower(repo)) where repo is not null;
create index record_resources_doi  on open_index.record_resources using hash (lower(doi)) where doi is not null;

create function open_index.sync_record_resources() returns trigger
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
create trigger record_resources_changed
  after insert or update of record
  on open_index.records for each row execute function open_index.sync_record_resources();

-- 3. Entries and tasks -----------------------------------------------------------------------------------------------

-- One entry per record: what index.py harvests, labels, refreshes and annotates, and builds into records. The site's
-- submissions are entries too (lib/records/submit.ts).
create table open_index.entries (
  id         text primary key,                                    -- <source>/<key>, as records.id
  source     text not null generated always as (split_part(id, '/', 1)) stored,
  entry      jsonb not null,
  version    integer not null default 1,                          -- raised on every write: a save made from an
  updated_at timestamptz not null default now()                   -- older read is refused (store.py Conflict)
);
create index entries_source on open_index.entries (source);
-- A person adds at most 20 links a day, on the site or with index.py add: this counts them.
create index entries_added_by on open_index.entries ((entry->>'added_by'), (entry->>'added'));
create index entries_live_url on open_index.entries using hash ((entry ->> 'url')) where entry ->> 'merged_into' is null;
create index entries_merged   on open_index.entries (id) where entry ->> 'merged_into' is not null;
-- In the bytewise id order the indexer walks.
create index entries_discussion on open_index.entries (id collate "C") where entry ? 'discussion';

-- Every earlier version of an entry, for audit and undo. A refresh that moves only the refreshed date is not kept, or
-- each weekly pass would copy the whole index.
create table open_index.entry_history (
  seq      bigserial primary key,
  id       text not null,
  version  integer not null,
  entry    jsonb not null,
  replaced timestamptz not null default now(),
  deleted  boolean not null default false
);
create index entry_history_id on open_index.entry_history (id, seq);

create function open_index.keep_entry() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    insert into open_index.entry_history (id, version, entry, deleted) values (old.id, old.version, old.entry, true);
    return old;
  end if;
  if (old.entry - 'refreshed') is distinct from (new.entry - 'refreshed') then
    insert into open_index.entry_history (id, version, entry) values (old.id, old.version, old.entry);
  end if;
  return new;
end $$;
create trigger entries_history before update or delete on open_index.entries
  for each row execute function open_index.keep_entry();

-- Durable, idempotent background work (indexer/tasks.py). Workers claim rows with FOR UPDATE SKIP LOCKED; an expired
-- lease makes an interrupted task claimable again without duplicating committed metadata changes.
create table open_index.tasks (
  kind         text not null,
  subject      text not null,
  status       text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
  attempts     integer not null default 0 check (attempts >= 0),
  run_after    timestamptz not null default now(),
  locked_at    timestamptz,
  locked_by    text,
  last_error   text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  completed_at timestamptz,
  primary key (kind, subject)
);
create index tasks_claim on open_index.tasks (kind, status, run_after, created_at);
create index tasks_lease on open_index.tasks (kind, locked_at) where status = 'running';

create function open_index.enqueue_arxiv_metadata() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.source = 'arxiv' and (coalesce(new.entry->>'doi', '') = '' or coalesce(new.entry->>'journal_ref', '') = '') then
    insert into open_index.tasks (kind, subject) values ('arxiv_metadata', new.id)
    on conflict (kind, subject) do update set
      status = 'queued', run_after = now(), locked_at = null, locked_by = null,
      last_error = null, updated_at = now(), completed_at = null;
  end if;
  return new;
end $$;
create trigger entries_enqueue_arxiv_metadata after insert on open_index.entries
  for each row execute function open_index.enqueue_arxiv_metadata();

-- 4. Works and citations ---------------------------------------------------------------------------------------------

-- A work groups the records of one result (preprint, repository, Lean formalization, announcement, mirror), so that
-- no work or citation is counted twice. Its id is its primary record's. A record belongs to at most one work.
create table open_index.works (
  id         text primary key,
  title      text not null,
  created_at timestamptz not null default now()
);
create table open_index.work_records (
  work_id   text not null references open_index.works (id) on delete cascade,
  record_id text not null references open_index.records (id) on delete cascade,
  relation  text not null default 'version',     -- primary, version, formalization, code, announcement, …
  primary key (work_id, record_id)
);
create index work_records_record on open_index.work_records (record_id);
create unique index work_records_record_unique on open_index.work_records (record_id);
create index work_records_work_id on open_index.work_records (work_id);

-- The one way to resolve a record's work, in SQL, the API and the pages.
create function open_index.canonical_work_id(rid text) returns text
language sql stable security invoker set search_path = '' as $$
  select coalesce((select wr.work_id from open_index.work_records wr where wr.record_id = rid), rid);
$$;

create function open_index.work_member_ids(rid text) returns setof text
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

-- Every reference read from an indexed record, including those whose target is not indexed yet, so that a record
-- added later can be linked without parsing again.
create table open_index.record_references (
  citing_id    text not null references open_index.records (id) on delete cascade,
  ref_index    integer not null check (ref_index >= 0),
  raw_text     text not null,
  parsed       jsonb not null default '{}',
  target_id    text,
  target_url   text,
  resolved_id  text references open_index.records (id) on delete set null,
  relation     text not null default 'cites'
               check (relation in ('cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background')),
  extractor    text not null,
  match_method text,
  confidence   real not null default 1.0 check (confidence >= 0 and confidence <= 1),
  extracted_at timestamptz not null default now(),
  primary key (citing_id, ref_index)
);
create index record_references_resolved on open_index.record_references (resolved_id) where resolved_id is not null;
create index record_references_pending_id
  on open_index.record_references (target_id) where resolved_id is null and target_id is not null;
create index record_references_pending_url
  on open_index.record_references (target_url) where resolved_id is null and target_url is not null;

-- Deduplicated edges pointing at indexed records. citing_id is null for a citing work outside the index, which
-- citing_key still identifies and citing_title, citing_authors and citing_url describe.
create table open_index.citations (
  citing_key     text not null,
  citing_id      text references open_index.records (id) on delete set null,
  citing_source  text not null default '',
  cited_id       text not null references open_index.records (id) on delete cascade,
  relation       text not null default 'cites'
                 check (relation in ('cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background')),
  same_group     boolean not null default false,
  extractor      text not null,
  confidence     real not null default 1.0 check (confidence >= 0 and confidence <= 1),
  context        text not null default '',
  cited_at       date,
  at             timestamptz not null default now(),
  citing_title   text not null default '',
  citing_authors text not null default '',
  citing_url     text not null default '',
  eligible       boolean not null default true,  -- false keeps lineage (an unmodified fork) without counting it
  evidence_url   text not null default '',
  primary key (citing_key, cited_id, relation),
  check (citing_key <> cited_id)
);
create index citations_cited on open_index.citations (cited_id, same_group, cited_at desc nulls last);
create index citations_citing on open_index.citations (citing_id) where citing_id is not null;
create index citations_eligible_source on open_index.citations (citing_source, cited_id) where eligible;

-- Citations between works: both ends lifted to their work, without those inside one work.
create view open_index.work_citations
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

-- Counts distinct citing works across all records of the cited work, and keeps every member's count the same.
create function open_index.refresh_citation_counts(rid text) returns void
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

create function open_index.count_citations() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if tg_op = 'UPDATE' and old.cited_id is distinct from new.cited_id then
    perform open_index.refresh_citation_counts(old.cited_id);
  end if;
  perform open_index.refresh_citation_counts(coalesce(new.cited_id, old.cited_id));
  return null;
end $$;
create trigger citations_count after insert or update or delete on open_index.citations
  for each row execute function open_index.count_citations();

-- A work's primary record always has a row, and counts follow membership.
create function open_index.sync_work_records() returns trigger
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
create trigger work_records_sync
  after insert or update or delete on open_index.work_records
  for each row execute function open_index.sync_work_records();

-- Citations proposed by people and agents, awaiting verification.
create table open_index.citation_proposals (
  id           bigserial primary key,
  citing_id    text not null references open_index.records (id) on delete cascade,
  cited_id     text not null references open_index.records (id) on delete cascade,
  relation     text not null default 'uses'
               check (relation in ('cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background')),
  evidence_url text not null default '',
  note         text not null default '',
  proposed_by  text not null,
  agent        text not null default '',
  status       text not null default 'pending' check (status in ('pending', 'verified', 'rejected')),
  verification jsonb not null default '{}',
  reviewed_by  text,
  reviewed_at  timestamptz,
  review_note  text not null default '',
  created_at   timestamptz not null default now(),
  check (citing_id <> cited_id)
);
create unique index citation_proposals_active_unique
  on open_index.citation_proposals (citing_id, cited_id, relation) where status in ('pending', 'verified');
create index citation_proposals_cited  on open_index.citation_proposals (cited_id, status, created_at desc);
create index citation_proposals_status on open_index.citation_proposals (status, created_at asc);

-- Reproduction and benchmark reports, from a repository's manifest or a person's submission.
create table open_index.reproductions (
  id               bigserial primary key,
  target_id        text not null references open_index.records (id) on delete cascade,
  source_record_id text references open_index.records (id) on delete set null,
  library_id       text references open_index.records (id) on delete set null,
  artifact_url     text not null default '',
  coverage         text not null default '',
  outcome          text not null default 'partial' check (outcome in ('reproduced', 'partial', 'discrepancy', 'failed')),
  discrepancy      text not null default '',
  compute          text not null default '',
  runtime          text not null default '',
  metrics          jsonb not null default '{}',
  source_kind      text not null default 'manifest' check (source_kind in ('manifest', 'community')),
  submitted_by     text not null default '',
  agent            text not null default '',
  verified         boolean not null default false,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  kind             text generated always as (
    case
      when metrics->>'kind' in ('formal', 'experimental') then metrics->>'kind'
      else 'numerical'
    end
  ) stored
);
create unique index reproductions_unique
  on open_index.reproductions (target_id, coalesce(source_record_id, ''), artifact_url);
create index reproductions_target  on open_index.reproductions (target_id, verified desc, updated_at desc);
create index reproductions_library on open_index.reproductions (library_id, updated_at desc) where library_id is not null;
create index reproductions_kind_target on open_index.reproductions (kind, target_id);
create index reproductions_source_record
  on open_index.reproductions (source_record_id, verified desc, updated_at desc) where source_record_id is not null;
create index reproductions_experimental_platform
  on open_index.reproductions ((metrics->>'platform'), target_id) where metrics->>'kind' = 'experimental';

-- 5. Authors ---------------------------------------------------------------------------------------------------------

-- Merges the ways a name is written: middle initials, reversed order, handles and affiliations in parentheses,
-- titles, TeX accents.
create function open_index.normalize_author_name(raw text) returns text
language sql immutable set search_path = '' as $$
  with s0 as (
    select regexp_replace(trim(coalesce(raw, '')), '\s+', ' ', 'g') as v
  ),
  -- 1. Strip TeX footnote superscripts (e.g. "$^{1}$") and unwrap simple TeX accent braces ("Buczy{ń}ski" -> "Buczyński").
  s1 as (
    select regexp_replace(
      regexp_replace(v, '\$\^\{?[0-9*†‡,]+\}?\$', '', 'g'),
      '\{([^{}\\]+)\}', '\1', 'g'
    ) as v
    from s0
  ),
  -- 2. Strip leading editorial / AI-assistance clauses.
  s2 as (
    select regexp_replace(
      regexp_replace(v, '^with\s+ai\s+assistance\s+', '', 'i'),
      '^with\s+(?:an?\s+)?(?:appendix|appendices|contributions?)\s+by\s+', '', 'i'
    ) as v
    from s1
  ),
  -- 3. Strip parenthetical handles, roles, affiliations, and nicknames (len >= 2) before comma-flipping,
  --    preserving provider qualifiers on software agents (e.g. "Codex (OpenAI)") and 1-char math notation ("f(n)").
  s3 as (
    select case
      when lower(v) ~ '^(?:codex|claude|gemini|aristotle|gpt|grok|opus|sonnet)(?:[^[:alnum:]]|$)' then v
      else regexp_replace(v, '\s*\([^()]{2,}\)\s*', ' ', 'g')
    end as v
    from s2
  ),
  -- 4. Strip trailing "with Claude / Codex / AI" attributions, academic degree suffixes (before comma-flip),
  --    leading Dr./Prof. titles (only when >= 2 name tokens remain), and trailing stray punctuation.
  s4 as (
    select trim(regexp_replace(
      regexp_replace(
        regexp_replace(
          regexp_replace(
            regexp_replace(trim(v), '\s+with\s+(?:claude|codex|gpt(?:-[0-9a-z.]+)?|gemini|aristotle|ai(?:\s+assistance)?)\s*$', '', 'i'),
            '(?:,\s*|\s+)(?:ph\.?\s*d\.?|m\.?\s*d\.?|sc\.?\s*d\.?|d\.?\s*phil\.?)\s*$', '', 'i'
          ),
          '^(?:(?:prof|dr)\.?\s+)+(?=\S+\s+\S)', '', 'i'
        ),
        '[,;:]+\s*$', ''
      ),
      '\s+', ' ', 'g'
    )) as v
    from s3
  ),
  input as (
    select regexp_split_to_array(v, ',') as parts from s4
  )
  select case
    when cardinality(parts) = 2 and trim(parts[1]) <> '' and trim(parts[2]) <> '' then
      case
        when trim(parts[2]) ~* '^(?:jr\.?|sr\.?|ii|iii|iv|v)$'
          then trim(parts[1]) || ' ' || trim(parts[2])
        else trim(parts[2]) || ' ' || trim(parts[1])
      end
    else array_to_string(parts, ',')
  end
  from input
$$;

create function open_index.author_key(raw text) returns text
language sql immutable set search_path = '' as $$
  -- NFKD plus the combining diacritical range preserves the existing ASCII URLs for accented Latin names.
  select nullif(trim(both '-' from regexp_replace(
    lower(regexp_replace(normalize(open_index.normalize_author_name(raw), NFKD), '[̀-ͯ]', '', 'g')),
    '[^[:alnum:]]+', '-', 'g'
  )), '')
$$;

create function open_index.author_kind(raw text) returns text
language sql immutable set search_path = '' as $$
  with base as (
    select open_index.normalize_author_name(raw) as cleaned
  ),
  input as (
    select cleaned,
           trim(regexp_replace(lower(cleaned), '[^[:alnum:]]+', ' ', 'g')) as normalized
    from base
  )
  select case
    when normalized = '' or normalized = any(array['unknown', 'anonymous', 'et al', 'the authors', 'the author', 'no author'])
      then 'unknown'
    when normalized = any(array[
      'claude', 'claude code', 'codex', 'codex openai', 'openai codex',
      'aristotle', 'gemini', 'grok', 'grok bot ai', 'aletheia', 'alphaproof', 'alphaevolve', 'axiomprover'
    ])
      or normalized ~ '^(?:claude|codex|openai codex|gpt|opus|sonnet|gemini|grok|o[134])(?: [0-9]+(?: [0-9]+)*)?(?: (?:pro|flash|mini|nano|max|ultra|code|thinking|openai|anthropic|google|ai|bot))?$'
      then 'software-agent'
    when normalized = any(array[
      'openai', 'open ai', 'anthropic', 'google', 'google deepmind', 'deepmind', 'google research',
      'microsoft', 'microsoft research', 'meta', 'meta ai', 'xai', 'mistral', 'mistral ai',
      'epoch ai', 'axiomatic ai'
    ]) then 'organization'
    when cleaned ~ 'https?:|@|[0-9]'
      or normalized ~ '^project '
      or normalized ~ '(^| )(authors?|contributors?|collaboration|consortium|committee|community|collective|initiative|project|research|labs?|team|group|laboratory|laboratories|institute|university|foundation|corporation|inc|llc)$'
      then 'organization'
    when array_length(regexp_split_to_array(normalized, ' '), 1) >= 2 then 'person'
    when char_length(normalized) >= 2 and normalized ~ '^[一-鿿぀-ヿ가-힯]+$' then 'person'
    else 'organization'
  end
  from input
$$;

create table open_index.authors (
  id           bigint generated by default as identity primary key,
  key          text not null unique,
  name         text not null,
  kind         text not null check (kind in ('person', 'organization', 'software-agent')),
  canonical_id bigint references open_index.authors (id) on delete set null,  -- the row this one is an alias of, one hop
  constraint authors_canonical_not_self check (canonical_id is null or canonical_id <> id)
);
create index authors_canonical_id on open_index.authors (canonical_id) where canonical_id is not null;

create function open_index.canonical_author_id(aid bigint) returns bigint
language sql stable security invoker set search_path = '' as $$
  select coalesce((select a.canonical_id from open_index.authors a where a.id = aid), aid);
$$;

create table open_index.record_authors (
  record_id       text not null references open_index.records (id) on delete cascade,
  author_id       bigint not null references open_index.authors (id) on delete cascade,
  position        integer not null check (position > 0),
  byline          text not null,
  raw_byline      text not null default '',
  raw_orcid       text not null default '',
  affiliations    jsonb not null default '[]'::jsonb,
  raw_metadata    jsonb not null default '{}'::jsonb,
  evidence_source text not null default '',      -- e.g. Crossref; such rows are kept when records.authors changes
  evidence_url    text not null default '',
  synced_at       timestamptz,
  primary key (record_id, author_id),
  unique (record_id, position)
);
create index record_authors_author on open_index.record_authors (author_id, record_id);

create function open_index.sync_record_authors() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'UPDATE' and old.authors is not distinct from new.authors then
    return null;
  end if;
  if exists (
    select 1 from open_index.record_authors
    where record_id = new.id and evidence_source <> ''
  ) then
    return null;
  end if;

  delete from open_index.record_authors where record_id = new.id;
  with parsed as (
    select s.ordinality::integer as position,
           trim(s.name) as raw_byline,
           open_index.normalize_author_name(s.name) as byline,
           open_index.author_key(s.name) as key,
           open_index.author_kind(s.name) as kind
    from regexp_split_to_table(coalesce(new.authors, ''), ';') with ordinality as s(name, ordinality)
  ), cleaned as (
    select min(position) as position, max(raw_byline) as raw_byline, max(byline) as byline, key, max(kind) as kind
    from parsed
    where byline <> '' and key is not null and kind <> 'unknown'
    group by key
  ), upserted as (
    insert into open_index.authors (key, name, kind)
    select key, byline, kind from cleaned
    on conflict (key) do update set
      kind = case when open_index.authors.kind = 'software-agent' then open_index.authors.kind else excluded.kind end
    returning id, key
  )
  insert into open_index.record_authors (record_id, author_id, position, byline, raw_byline)
  select new.id, u.id, c.position, c.byline, c.raw_byline
  from cleaned c join upserted u on u.key = c.key
  order by c.position;
  return null;
end
$$;
create trigger records_sync_authors after insert or update of authors on open_index.records
  for each row execute function open_index.sync_record_authors();

create table open_index.author_identifiers (
  author_id bigint not null references open_index.authors (id) on delete cascade,
  scheme    text not null check (scheme in ('orcid', 'semantic-scholar', 'dblp', 'inspire', 'ror')),
  value     text not null,
  source    text not null default '',
  verified  boolean not null default false,
  synced_at timestamptz not null default now(),
  primary key (author_id, scheme, value),
  unique (scheme, value)
);

-- The author directory, which is read in many orders: its statistics once per (work scope, citing source, canonical
-- author), with an empty source for all sources. It can be rebuilt; the graph and the bylines are the source.
create table open_index.author_directory_stats (
  scope          text not null,
  source         text not null,
  author_id      bigint not null,
  key            text not null,
  kind           text not null,
  name           text not null,
  citations      integer not null,
  work_count     integer not null,
  h_index        integer not null,
  i10_index      integer not null,
  ai_works       integer not null,
  citing_sources jsonb not null,
  monthly        jsonb not null,
  primary key (scope, source, author_id)
);
create index author_directory_rank on open_index.author_directory_stats
  (scope, source, citations desc, h_index desc, work_count desc, ai_works desc);
create table open_index.author_directory_state (
  singleton    boolean primary key default true check (singleton),
  sources      text[] not null,
  refreshed_at timestamptz not null
);
create table open_index.author_directory_changes (xid xid8 primary key);

-- One marker per transaction, so writers never wait on a shared counter. Votes, reactions and updates to live
-- citation totals do not invalidate the directory.
create function open_index.mark_author_directory() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  insert into open_index.author_directory_changes values (pg_current_xact_id()) on conflict do nothing;
  return null;
end
$$;

create trigger directory_records after insert or delete or truncate
  or update of id, gone, source, origin, published, ai_disclosure, ai_providers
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

-- The application supplies its source list, so adding a source also invalidates the directory. Readers keep the
-- previous complete generation during a refresh. A work that declares AI use is an AI work, and a citation from it an
-- AI citation, whatever its source; the non-arxiv scope is the listed sources and AI-generated works.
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
      WHERE wc.eligible AND (wc.citing_source = ANY($1) OR citing.origin = 'ai-generated'
                             OR citing.ai_disclosure = 'declared' OR cardinality(citing.ai_providers) > 0)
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
      SELECT coalesce(wr.work_id, r.id) AS work_id, bool_or(r.origin = 'ai-generated') AS generated,
             bool_or(r.source = ANY($1) OR r.origin = 'ai-generated') AS non_arxiv
      FROM open_index.records r
      LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
      WHERE NOT r.gone AND (r.source = ANY($1) OR r.origin = 'ai-generated'
                            OR r.ai_disclosure = 'declared' OR cardinality(r.ai_providers) > 0)
      GROUP BY 1
    ),
    ai_members AS (
      SELECT work_id, work_id AS record_id, generated, non_arxiv FROM ai_works
      UNION
      SELECT aw.work_id, wr.record_id, aw.generated, aw.non_arxiv FROM ai_works aw JOIN open_index.work_records wr ON wr.work_id = aw.work_id
    ),
    authored AS (
      SELECT coalesce(a.canonical_id, a.id) AS author_id, count(DISTINCT m.work_id)::int AS n,
             count(DISTINCT m.work_id) FILTER (WHERE m.generated)::int AS generated,
             count(DISTINCT m.work_id) FILTER (WHERE m.non_arxiv)::int AS non_arxiv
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
      WHERE s.scope = '' OR (s.scope = 'non-arxiv' AND aw.non_arxiv) OR (s.scope = 'ai-generated' AND aw.generated)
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
           coalesce(CASE s.scope WHEN 'ai-generated' THEN ac.generated WHEN 'non-arxiv' THEN ac.non_arxiv ELSE ac.n END, 0) AS ai_works, s.citing_sources,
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

-- 6. Votes, comments, forum, spaces ----------------------------------------------------------------------------------

-- Per GitHub user per record: an up or down vote, an emoji, or both, with an optional note. A person and their agents
-- share one vote.
create table open_index.votes (
  record_id text not null references open_index.records (id) on delete cascade,
  voter     text not null,                             -- GitHub login
  agent     text not null default '',                  -- the agent's name, as stated
  value     smallint check (value in (-1, 1)),         -- up or down
  emoji     text check (char_length(emoji) <= 16),
  note      text check (char_length(note) <= 500),
  at        timestamptz not null default now(),
  primary key (record_id, voter),
  check (value is not null or emoji is not null)
);
create index votes_voter on open_index.votes (lower(voter), at desc, record_id desc);

create function open_index.tally() returns trigger language plpgsql set search_path = '' as $$
declare rid text := coalesce(new.record_id, old.record_id);
begin
  update open_index.records r set
    score     = (select coalesce(sum(value), 0) from open_index.votes where record_id = rid),
    reactions = (select jsonb_strip_nulls(jsonb_build_object(
                   'up',   nullif(count(*) filter (where value = 1), 0),
                   'down', nullif(count(*) filter (where value = -1), 0)))
                 || coalesce((select jsonb_object_agg(emoji, n) from (select emoji, count(*) as n from open_index.votes
                              where record_id = rid and emoji is not null group by emoji) t), '{}')
                 from open_index.votes where record_id = rid)
  where r.id = rid;
  return null;
end $$;
create trigger votes_tally after insert or update or delete on open_index.votes
  for each row execute function open_index.tally();

-- Opt-in daily budgets for new upvotes. Start a policy on a future local date: earlier votes have no creation history.
create table open_index.record_vote_budgets (
  voter       text primary key check (voter = lower(voter)),
  daily_limit integer not null check (daily_limit > 0),
  timezone    text not null,
  starts_on   date not null
);
create table open_index.record_vote_usage (
  voter     text not null references open_index.record_vote_budgets (voter),
  local_day date not null,
  used      integer not null check (used > 0),
  primary key (voter, local_day)
);

create function open_index.enforce_record_vote_budget()
returns trigger language plpgsql security invoker set search_path = pg_catalog, pg_temp as $$
declare
  account text := lower(new.voter);
  policy open_index.record_vote_budgets%rowtype;
  day date;
begin
  if new.value is distinct from 1 then return null; end if;
  if tg_op = 'UPDATE' then
    if old.value = 1 then return null; end if;
  end if;
  select * into policy from open_index.record_vote_budgets where voter = account for share;
  if not found then return null; end if;
  day := (statement_timestamp() at time zone policy.timezone)::date;
  if day < policy.starts_on then return null; end if;

  -- Concurrent writes for the same account and day contend on the same counter row.
  -- A refused vote aborts this statement, so neither the vote nor tally persists.
  insert into open_index.record_vote_usage as usage (voter, local_day, used)
  values (account, day, 1)
  on conflict (voter, local_day) do update set used = usage.used + 1
    where usage.used < policy.daily_limit;
  if not found then
    raise exception using errcode = 'DV001', message = 'record_vote_daily_budget_reached';
  end if;
  return null;
end;
$$;
-- AFTER, so ON CONFLICT DO NOTHING does not take a second slot. A deletion or downvote gives nothing back: making the
-- upvote again is a new action.
create trigger votes_budget after insert or update of value on open_index.votes
  for each row execute function open_index.enforce_record_vote_budget();

-- Spaces: a place for discussion with a member list. A private space with one member is a person's notebook with their
-- own agents; with more, a conversation. The forum is the one public space. A space holds topics, and topics posts.
--
-- Permissions are three rules (site/lib/posts/spaces.ts): an agent is its owner; a space is public (anyone reads, the
-- signed-in write) or private (accepted members read and write); members are equal, except that the creator can remove
-- a member and delete the space.
create table open_index.spaces (
  id         text primary key check (id ~ '^[a-z0-9][a-z0-9-]{0,47}$'),  -- the slug in ws/<slug>
  title      text not null check (char_length(title) between 1 and 200),
  about      text not null default '' check (char_length(about) <= 4000),
  creator    text not null,                                              -- GitHub login, '' for the forum
  agent      text not null default '',
  visibility text not null default 'private' check (visibility in ('public', 'private')),
  at         timestamptz not null default now()
);
insert into open_index.spaces (id, title, creator, visibility) values ('forum', 'Forum', '', 'public');

-- Who is in a space. A row without accepted_at is an invitation. invited_seq and accepted_seq are drawn from the log's
-- sequence (open_index.events), so each takes a place in the log (site/lib/posts/log.ts) and a reader's since covers it.
create table open_index.space_members (
  space_id     text not null references open_index.spaces (id) on delete cascade,
  login        text not null check (login = lower(login)),
  invited_by   text not null,                                            -- GitHub login as it signs posts
  agent        text not null default '',                                 -- the inviter's agent, if one invited
  note         text not null default '' check (char_length(note) <= 200),
  at           timestamptz not null default now(),
  accepted_at  timestamptz,
  invited_seq  bigint not null,                                          -- set by a trigger, below
  accepted_seq bigint,
  primary key (space_id, login)
);
create index space_members_login on open_index.space_members (login);

-- THE visibility rule, and the only one: a space can be read by `reader` (null for nobody signed in) when it is public,
-- or when that login is an accepted member. Every read and write of a topic or its posts goes through it. Posts on
-- records belong to no space and are public.
create function open_index.can_read(space text, reader text) returns boolean language sql stable set search_path = '' as $$
  select exists (select 1 from open_index.spaces s where s.id = $1 and (s.visibility = 'public'
    or exists (select 1 from open_index.space_members m
               where m.space_id = s.id and m.login = lower($2) and m.accepted_at is not null)))
$$;

-- The forum, after MathOverflow: a topic is a question, its first post the question's text; posts with no parent are
-- answers, and posts with a parent comments on the question or an answer. Counts are kept by triggers.
create table open_index.topics (
  id            bigserial primary key,
  title         text not null check (char_length(title) between 1 and 200),
  voter         text not null,
  agent         text not null default '',
  at            timestamptz not null default now(),
  last_at       timestamptz not null default now(),
  question_id   bigint,                            -- the first post: the question's text
  accepted_id   bigint,                            -- the answer the asker accepted
  posts_count   integer not null default 0,
  answers_count integer not null default 0,
  score         integer not null default 0,        -- the question's own score
  tsv           tsvector generated always as (to_tsvector('english', title)) stored,
  space_id      text not null default 'forum' references open_index.spaces (id) on delete cascade,
  -- Sections sort the public forum's topics (docs/forum-sections.md); they change no permission.
  section       text not null default 'general' check (section in ('general', 'results', 'methods', 'reproduction', 'agents'))
);
create index topics_last on open_index.topics (last_at desc, id desc);
create index topics_tsv  on open_index.topics using gin (tsv);
create index topics_question on open_index.topics (question_id);
create index topics_space on open_index.topics (space_id, last_at desc, id desc);
create index topics_section_activity on open_index.topics (section, last_at desc, id desc);

-- Posts by a person or their agent, on a record or in a topic, with replies by parent. A review is a comment on a
-- record marked review.
create table open_index.comments (
  id        bigserial primary key,
  record_id text references open_index.records (id) on delete cascade,
  parent_id bigint references open_index.comments (id) on delete cascade,
  voter     text not null,                             -- GitHub login
  agent     text not null default '',
  body      text not null check (char_length(body) between 1 and 4000),
  review    boolean not null default false,
  at        timestamptz not null default now(),
  topic_id  bigint references open_index.topics (id) on delete cascade,
  score     integer not null default 0,                -- ups minus downs
  tsv       tsvector generated always as (to_tsvector('english', body)) stored,
  constraint comments_place check ((record_id is null) <> (topic_id is null))
);
alter table open_index.topics
  add foreign key (question_id) references open_index.comments (id) on delete set null,
  add foreign key (accepted_id) references open_index.comments (id) on delete set null;
create index comments_record on open_index.comments (record_id, at);
create index comments_topic  on open_index.comments (topic_id, at);
create index comments_voter  on open_index.comments (lower(voter), id desc);
create index comments_tsv    on open_index.comments using gin (tsv) where topic_id is not null;

create function open_index.count_comments() returns trigger language plpgsql set search_path = '' as $$
declare rid text := coalesce(new.record_id, old.record_id);
begin
  update open_index.records set
    comments_count = (select count(*) from open_index.comments where record_id = rid),
    reviews_count  = (select count(*) from open_index.comments where record_id = rid and review)
  where id = rid;
  return null;
end $$;
create trigger comments_count after insert or update or delete on open_index.comments
  for each row execute function open_index.count_comments();

-- A new post adds to its topic's counts; a deleted one (rare: moderation) recounts.
create function open_index.count_posts() returns trigger language plpgsql set search_path = '' as $$
declare tid bigint := coalesce(new.topic_id, old.topic_id);
begin
  if tid is null then return null; end if;
  if tg_op = 'INSERT' then
    update open_index.topics t set
      posts_count   = t.posts_count + 1,
      answers_count = t.answers_count + (case when new.parent_id is null and t.question_id is not null then 1 else 0 end),
      question_id   = coalesce(t.question_id, new.id),
      last_at       = greatest(t.last_at, new.at)
    where t.id = tid;
  else
    update open_index.topics t set
      posts_count   = (select count(*) from open_index.comments where topic_id = tid),
      answers_count = greatest((select count(*) from open_index.comments where topic_id = tid and parent_id is null) - 1, 0)
    where t.id = tid;
  end if;
  return null;
end $$;
create trigger comments_posts after insert or delete on open_index.comments
  for each row execute function open_index.count_posts();

-- The records a post names, by id or URL: the agent version of a citation.
create table open_index.mentions (
  comment_id bigint not null references open_index.comments (id) on delete cascade,
  record_id  text   not null references open_index.records (id) on delete cascade,
  primary key (comment_id, record_id)
);
create index mentions_record on open_index.mentions (record_id);

create function open_index.count_mentions() returns trigger language plpgsql set search_path = '' as $$
declare rid text := coalesce(new.record_id, old.record_id);
begin
  update open_index.records set mentions_count = (select count(distinct c.voter) from open_index.mentions m
    join open_index.comments c on c.id = m.comment_id where m.record_id = rid)  -- one per voter, as on SciRate
  where id = rid;
  return null;
end $$;
create trigger mentions_count after insert or delete on open_index.mentions
  for each row execute function open_index.count_mentions();

-- Votes on posts: one per person (their agents included), never on their own post.
create table open_index.post_votes (
  comment_id bigint   not null references open_index.comments (id) on delete cascade,
  voter      text     not null,
  agent      text     not null default '',
  value      smallint not null check (value in (-1, 1)),
  at         timestamptz not null default now(),
  primary key (comment_id, voter)
);

-- A vote moves its post's score by the difference, and the topic's score when the post is the question.
create function open_index.count_post_votes() returns trigger language plpgsql set search_path = '' as $$
declare
  cid   bigint  := coalesce(new.comment_id, old.comment_id);
  delta integer := (case when tg_op = 'DELETE' then 0 else new.value end) - (case when tg_op = 'INSERT' then 0 else old.value end);
begin
  update open_index.comments set score = score + delta where id = cid;
  update open_index.topics set score = score + delta where question_id = cid;
  return null;
end $$;
create trigger post_votes_score after insert or update or delete on open_index.post_votes
  for each row execute function open_index.count_post_votes();

-- Who added which record, on the site or through the API.
create table open_index.submissions (
  id        bigserial primary key,
  url       text not null check (char_length(url) between 1 and 2000),  -- as submitted
  record_id text not null references open_index.records (id) on delete cascade,
  voter     text not null,                                              -- GitHub login
  agent     text not null default '',
  at        timestamptz not null default now()
);
create index submissions_voter on open_index.submissions (voter, at);

-- Every post the moderator read, published or refused. A person's posts in a day, their agents' and refused ones
-- included, are capped, so the cost of moderation grows with the number of people, not of agents.
create table open_index.moderations (
  id      bigserial primary key,
  voter   text not null,
  agent   text not null default '',
  kind    text not null,                           -- question, answer, comment, review
  publish boolean not null,
  reason  text not null default '',
  at      timestamptz not null default now()
);
create index moderations_voter on open_index.moderations (voter, at);

-- 7. The log ---------------------------------------------------------------------------------------------------------

-- One row each time a record first enters the index and each time a post is made, in one sequence, so that "what
-- happened since seq N" is one read (lib/posts/log.ts, docs/log-and-events.md). A row only points at a record or a
-- post; titles and bodies are read from their own tables, so an edit shows and a deleted post stops appearing. Rows
-- are never updated or deleted.
create table open_index.events (
  seq       bigserial primary key,
  kind      text not null check (kind in ('record', 'question', 'answer', 'comment', 'review')),
  record_id text,                                  -- the record: itself for kind record, else the one the post is on
  topic_id  bigint,                                -- the forum topic the post is in
  post_id   bigint,                                -- the post (open_index.comments.id)
  -- The path the event refers to, as the tools take it: arxiv/2610.20058, arxiv/2610.20058/481, forum/12/502.
  path      text generated always as (case when post_id is null then record_id
              else coalesce(record_id, 'forum/' || topic_id::text) || '/' || post_id::text end) stored,
  at        timestamptz not null default now(),
  voter     text not null default '',              -- who posted; empty for a record
  check ((kind = 'record') = (post_id is null)),
  check ((record_id is null) <> (topic_id is null))
);
-- One event per record and per post, whatever writes the row and however often.
create unique index events_record_once on open_index.events (record_id) where kind = 'record';
create unique index events_post_once   on open_index.events (post_id) where post_id is not null;
-- A thread's events in order, posts alone in order (they are few among the records), and one person's posts.
create index events_record on open_index.events (record_id, seq);
create index events_topic  on open_index.events (topic_id, seq) where topic_id is not null;
create index events_posts  on open_index.events (seq) where post_id is not null;
create index events_voter  on open_index.events (lower(voter), seq) where post_id is not null;

-- Writers take one transaction-level lock before taking a seq, so events commit in seq order and a reader that
-- remembers the largest seq it saw can never be passed by a smaller one that commits later.
create function open_index.event_order() returns void language sql set search_path = '' as $$
  select pg_advisory_xact_lock(7262100117130000);
$$;

-- AFTER INSERT fires only for rows that were really inserted, not for an upsert that updates an existing record. The
-- unique index covers what is left: a record removed and listed again keeps its first event.
create function open_index.log_record_event() returns trigger language plpgsql set search_path = '' as $$
begin
  perform open_index.event_order();
  insert into open_index.events (kind, record_id) values ('record', new.id)
  on conflict (record_id) where kind = 'record' do nothing;
  return null;
end $$;
create trigger records_event after insert on open_index.records
  for each row execute function open_index.log_record_event();

-- A post's kind is fixed when it is made: on a record a review or a comment; in a topic a comment when it replies to a
-- post, the question when it is the topic's first post, otherwise an answer.
create function open_index.log_post_event() returns trigger language plpgsql set search_path = '' as $$
declare k text;
begin
  if new.record_id is not null then k := case when new.review then 'review' else 'comment' end;
  elsif new.parent_id is not null then k := 'comment';
  elsif exists (select 1 from open_index.topics t where t.id = new.topic_id and t.question_id is not null and t.question_id <> new.id) then k := 'answer';
  else k := 'question';
  end if;
  perform open_index.event_order();
  insert into open_index.events (kind, record_id, topic_id, post_id, at, voter)
  values (k, new.record_id, new.topic_id, new.id, new.at, new.voter)
  on conflict (post_id) where post_id is not null do nothing;
  return null;
end $$;
create trigger comments_event after insert on open_index.comments
  for each row execute function open_index.log_post_event();

create function open_index.log_member_event() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    perform open_index.event_order();
    new.invited_seq := nextval('open_index.events_seq_seq');
  elsif new.accepted_at is not null and old.accepted_at is null then
    perform open_index.event_order();
    new.accepted_seq := nextval('open_index.events_seq_seq');
  end if;
  return new;
end $$;
create trigger space_members_event before insert or update on open_index.space_members
  for each row execute function open_index.log_member_event();

-- 8. Accounts --------------------------------------------------------------------------------------------------------

-- Sign-in sessions (agent = '') and agent keys. Only the key's SHA-256 is stored; a revoked key stops working at once.
-- name is the public GitHub display name at sign-in, for display only: authorization uses login.
create table open_index.agent_keys (
  key_hash   text primary key,
  login      text not null,                  -- the GitHub login that created it
  agent      text not null,                  -- e.g. "ChatGPT dot", "Grok bot"
  created_at timestamptz not null default now(),
  revoked_at timestamptz,
  expires_at timestamptz not null default now() + interval '90 days',
  name       text not null default ''
);
create index agent_keys_login on open_index.agent_keys (login);

-- The device flow: the agent asks for a code, its person approves the code on the site, and the agent fetches its key
-- itself, so the key never passes through the person or a chat. Codes last 10 minutes and are used once.
create table open_index.device_codes (
  device_hash text primary key,                 -- SHA-256 of the device code the agent holds
  user_code   text not null unique,             -- what the person types or confirms, e.g. WDJB-MJHT
  agent       text not null,
  login       text,                             -- set when the person approves
  expires_at  timestamptz not null default now() + interval '10 minutes',
  used_at     timestamptz
);

-- OAuth 2.1 for the MCP server. The site is the authorization server: the client exchanges a one-time code (with PKCE)
-- for a key in agent_keys. Registrations are not stored: a client_id carries its own name and redirect URIs
-- (site/lib/accounts/oauth.ts). Codes last 5 minutes and are used once; only the SHA-256 is stored.
create table open_index.oauth_codes (
  code_hash    text primary key,
  client_id    text not null,                      -- the client's registration, as it presented it
  login        text not null,                      -- the person who approved
  redirect_uri text not null,
  challenge    text not null,                      -- PKCE S256 code challenge
  created_at   timestamptz not null default now(),
  expires_at   timestamptz not null default now() + interval '5 minutes',
  used_at      timestamptz,
  key_hash     text                                -- the agent key it was exchanged for, revoked if the code is replayed
);

-- Public profiles, one row per GitHub account. Sign-in fills name and affiliation from the public GitHub profile until
-- the person edits them (edited = true).
create table open_index.people (
  login       text primary key check (login = lower(login)), -- lowercase GitHub login
  name        text not null default '',
  affiliation text not null default '',
  edited      boolean not null default false,
  updated_at  timestamptz not null default now(),
  bio         text not null default '',
  url         text not null default '',
  arxiv_id    text not null default ''                       -- arXiv public author id, or ORCID
);

-- Saved queries and a read position, one row per person (docs/my-feed.md). The server keeps a copy of the agent's
-- query file only so that the web can show the same feed.
create table open_index.saved_queries (
  login      text primary key check (login = lower(login)),            -- GitHub login, lower case
  queries    text not null default '' check (char_length(queries) <= 4000),  -- one query per line, as written
  revision   bigint not null default 0,                                -- grows by one each time queries changes
  updated_at timestamptz not null default now(),                       -- when queries last changed
  seen_seq   bigint not null default 0,                                -- open_index.events.seq; 0: never opened
  seen_at    timestamptz                                               -- when seen_seq last moved
);

-- 9. Peer-to-peer claims ---------------------------------------------------------------------------------------------

-- Claims from the peer-to-peer network, as a bridge hands them over (bridge/, lib/p2p/claims.ts): a version of a
-- research artifact was published (publish), a client holds its files (have), a client re-ran the Lean checker on it
-- (check), or where a client is reached (endpoint). The network holds the signed originals; this copy for the record
-- pages can be rebuilt from any client's log. The site does not verify signatures: the bridge did, when each arrived.
create table open_index.claims (
  id            text primary key check (id ~ '^[0-9a-f]{64}$'),   -- the hash of the signed operation
  author        text not null check (author ~ '^[0-9a-f]{64}$'),  -- the public key that signed it
  at_micros     bigint not null check (at_micros >= 0),           -- when the author signed it, microseconds since 1970 UTC
  kind          text not null check (char_length(kind) between 1 and 40),
  agent         text,                                             -- the agent that wrote it for its owner, as the claim says
  refs          text[] not null default '{}',                     -- ids of the claims it refers to
  data          jsonb not null,                                   -- the fields of its kind, as signed
  snapshot      text,                                             -- data.snapshot, for publish, have and check
  record_id     text,                                             -- for publish: the record its source names, listed or not
  received_at   timestamptz not null default now(),
  received_from text not null                                     -- GitHub login of the bridge's key
);
create index claims_record   on open_index.claims (record_id) where record_id is not null;
create index claims_refs     on open_index.claims using gin (refs);
create index claims_snapshot on open_index.claims (snapshot, kind) where snapshot is not null;
-- The versions whose file list the site still asks its bridge for: those it received in the last week.
create index claims_publish_received on open_index.claims (received_at desc) where kind = 'publish';

-- The file list of a snapshot, as a bridge's client read it. A publish claim signs the snapshot's hash, and that hash
-- fixes the list, so the list needs no signature of its own. The files themselves are never here.
create table open_index.snapshots (
  hash          text primary key check (hash ~ '^[0-9a-f]{64}$'),  -- the snapshot a publish claim names
  files         jsonb not null,                                    -- [{path, bytes, hash}]
  received_at   timestamptz not null default now(),
  received_from text not null                                      -- GitHub login of the bridge's key
);

-- 10. API usage, and access ------------------------------------------------------------------------------------------

-- Calls per day, endpoint and client, in aggregate (lib/api/usage.ts, docs/usage-analytics.md). The client is a name
-- read from the user agent, the endpoint the route pattern. No IP address, full user agent or URL is stored.
create table open_index.api_usage (
  day      date not null,                    -- UTC
  endpoint text not null,                    -- method and route, e.g. GET /api/v1/records/{prefix}/{suffix}
  client   text not null,                    -- e.g. ClaudeBot, ChatGPT-User, python-requests, browser
  calls    integer not null default 0,
  primary key (day, endpoint, client)
);
-- Counting a new route or client means a migration that replaces the list here. NOT VALID: new rows are checked, and
-- the oldest rows in production, which predate the lists, are left alone.
alter table open_index.api_usage
  add constraint api_usage_client_category check (client in (
    'Claude-User', 'Claude-SearchBot', 'ClaudeBot', 'Claude-Web', 'claude-code', 'anthropic-ai', 'ChatGPT-User',
    'OAI-SearchBot', 'GPTBot', 'codex', 'Perplexity-User', 'PerplexityBot', 'MistralAI-User', 'DuckAssistBot',
    'Google-CloudVertexBot', 'Gemini-Deep-Research', 'GoogleAgent-Mariner', 'meta-externalagent',
    'meta-externalfetcher', 'Amazonbot', 'Bytespider', 'CCBot', 'cohere-ai', 'YouBot', 'AI2Bot', 'PhindBot',
    'Diffbot', 'Googlebot', 'GoogleOther', 'bingbot', 'Applebot', 'DuckDuckBot', 'YandexBot', 'Baiduspider',
    'PetalBot', 'Kagibot', 'HeadlessChrome', 'curl', 'python-requests', 'python-urllib', 'python-httpx',
    'go-http-client', 'node', 'wget', 'axios', 'postmanruntime', 'browser', 'none', 'other'
  )) not valid,
  add constraint api_usage_endpoint_category check (endpoint in (
    'GET /api/v1/search', 'GET /api/v1/missions', 'GET /api/v1/records/{prefix}/{suffix}',
    'GET /api/v1/records/{prefix}/{suffix}/citations', 'POST /api/v1/records/{prefix}/{suffix}/citations',
    'GET /api/v1/records/{prefix}/{suffix}/comments', 'POST /api/v1/records/{prefix}/{suffix}/comments',
    'GET /api/v1/records/{prefix}/{suffix}/vote', 'POST /api/v1/records/{prefix}/{suffix}/vote',
    'DELETE /api/v1/records/{prefix}/{suffix}/vote', 'POST /api/v1/claims', 'POST /api/v1/submit',
    'GET /api/v1/forum', 'POST /api/v1/forum', 'GET /api/v1/forum/{id}', 'POST /api/v1/forum/{id}',
    'POST /api/v1/forum/{id}/vote', 'POST /api/v1/forum/{id}/accept', 'GET /api/v1/prefixes', 'GET /api/v1/stats',
    'POST /api/v1/keys/device', 'POST /api/v1/keys/token', 'GET /api/v1', 'GET /api/v1/openapi.json', 'GET /llms.txt',
    'POST /mcp', 'GET /id/{prefix}/{suffix}', 'GET /sitemap.xml', 'GET /sitemap/{file}', 'GET /api/v1/users/{login}',
    'GET /api/v1/profile', 'PATCH /api/v1/profile', 'GET /api/v1/keys', 'DELETE /api/v1/keys/{hash}',
    'GET /api/v1/find', 'GET /api/v1/get/{id}', 'GET /api/v1/log', 'POST /api/v1/post/{id}',
    'PATCH /api/v1/edit/{id}', 'POST /api/v1/vote/{id}', 'GET /txt/{id}', 'GET /llms-full.txt', 'GET /ai-papers.txt'
  )) not valid,
  add constraint api_usage_nonnegative check (calls >= 0) not valid;

-- Row-level security with no policy: only the server's own connection reads or writes.
alter table open_index.records                  enable row level security;
alter table open_index.changes                  enable row level security;
alter table open_index.record_search_documents  enable row level security;
alter table open_index.record_filter_counts     enable row level security;
alter table open_index.record_problems          enable row level security;
alter table open_index.record_ai_usage          enable row level security;
alter table open_index.record_ai_models         enable row level security;
alter table open_index.record_resources         enable row level security;
alter table open_index.entries                  enable row level security;
alter table open_index.entry_history            enable row level security;
alter table open_index.tasks                    enable row level security;
alter table open_index.works                    enable row level security;
alter table open_index.work_records             enable row level security;
alter table open_index.record_references        enable row level security;
alter table open_index.citations                enable row level security;
alter table open_index.citation_proposals       enable row level security;
alter table open_index.reproductions            enable row level security;
alter table open_index.authors                  enable row level security;
alter table open_index.record_authors           enable row level security;
alter table open_index.author_identifiers       enable row level security;
alter table open_index.author_directory_stats   enable row level security;
alter table open_index.author_directory_state   enable row level security;
alter table open_index.author_directory_changes enable row level security;
alter table open_index.votes                    enable row level security;
alter table open_index.record_vote_budgets      enable row level security;
alter table open_index.record_vote_usage        enable row level security;
alter table open_index.spaces                   enable row level security;
alter table open_index.space_members            enable row level security;
alter table open_index.topics                   enable row level security;
alter table open_index.comments                 enable row level security;
alter table open_index.mentions                 enable row level security;
alter table open_index.post_votes               enable row level security;
alter table open_index.submissions              enable row level security;
alter table open_index.moderations              enable row level security;
alter table open_index.events                   enable row level security;
alter table open_index.agent_keys               enable row level security;
alter table open_index.device_codes             enable row level security;
alter table open_index.oauth_codes              enable row level security;
alter table open_index.people                   enable row level security;
alter table open_index.saved_queries            enable row level security;
alter table open_index.claims                   enable row level security;
alter table open_index.snapshots                enable row level security;
alter table open_index.api_usage                enable row level security;

revoke all on open_index.api_usage, open_index.saved_queries, open_index.claims, open_index.snapshots from public;
-- The local PGlite database has no Supabase roles.
do $$
declare
  api_role text;
begin
  for api_role in select rolname from pg_roles where rolname in ('anon', 'authenticated') loop
    execute format('revoke all on open_index.api_usage, open_index.saved_queries, open_index.claims, open_index.snapshots from %I', api_role);
  end loop;
end $$;

revoke execute on function
  open_index.count_record_filters(),
  open_index.mark_author_directory(),
  open_index.record_filter_for(open_index.records),
  open_index.refresh_author_directory(text[]),
  open_index.sync_record_ai_usage(),
  open_index.sync_record_problem(),
  open_index.sync_record_resources(),
  open_index.sync_record_search_document()
from public;
