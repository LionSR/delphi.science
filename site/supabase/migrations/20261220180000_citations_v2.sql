-- Citations v2: reproduction relations, fork/eligibility gating, OpenAlex external scholarly citations,
-- community-proposed dependency/citation claims (with agent + human verification), and structured reproduction reports.

-- 1. Extend valid citation relations to include 'reproduces'.
alter table open_index.record_references
  drop constraint if exists record_references_relation_check,
  add constraint record_references_relation_check
    check (relation in ('cites', 'formalizes', 'adapts', 'extends', 'uses', 'reproduces', 'background'));

alter table open_index.citations
  drop constraint if exists citations_relation_check,
  add constraint citations_relation_check
    check (relation in ('cites', 'formalizes', 'adapts', 'extends', 'uses', 'reproduces', 'background'));

-- 2. Eligibility, evidence provenance, and external citing display metadata on directed citation edges.
-- eligible=false preserves lineage (e.g. unmodified mirror forks) without inflating citations_count.
alter table open_index.citations
  add column if not exists eligible       boolean not null default true,
  add column if not exists evidence_url   text not null default '',
  add column if not exists citing_title   text not null default '',
  add column if not exists citing_authors text not null default '',
  add column if not exists citing_url     text not null default '';

create or replace function open_index.refresh_citation_counts(rid text) returns void
language sql security invoker set search_path = '' as $$
  update open_index.records set
    citations_count       = (select count(distinct citing_key)::int from open_index.citations where cited_id = rid and not same_group and eligible),
    total_citations_count = (select count(distinct citing_key)::int from open_index.citations where cited_id = rid and eligible)
  where id = rid;
$$;

-- 3. External scholarly citation summary from OpenAlex (for human-indexable arXiv/DOI/Zenodo papers).
-- Kept separate from Delphi's verified citation graph counts so third-party totals never mix with graph edges.
alter table open_index.records
  add column if not exists external_citations jsonb;

-- 4. Community- and agent-proposed citation/dependency claims awaiting agent verification and/or human confirmation.
create table if not exists open_index.citation_proposals (
  id           bigserial primary key,
  citing_id    text not null references open_index.records (id) on delete cascade,
  cited_id     text not null references open_index.records (id) on delete cascade,
  relation     text not null default 'uses'
               check (relation in ('cites', 'formalizes', 'adapts', 'extends', 'uses', 'reproduces', 'background')),
  evidence_url text not null default '',
  note         text not null default '',
  proposed_by  text not null,
  agent        text not null default '',
  status       text not null default 'pending'
               check (status in ('pending', 'verified', 'rejected')),
  verification jsonb not null default '{}',
  reviewed_by  text,
  reviewed_at  timestamptz,
  review_note  text not null default '',
  created_at   timestamptz not null default now(),
  check (citing_id <> cited_id)
);

create unique index if not exists citation_proposals_active_unique
  on open_index.citation_proposals (citing_id, cited_id, relation)
  where status in ('pending', 'verified');
create index if not exists citation_proposals_cited
  on open_index.citation_proposals (cited_id, status, created_at desc);
create index if not exists citation_proposals_status
  on open_index.citation_proposals (status, created_at asc);

-- 5. Structured reproduction and benchmark reports (from repo reproduction.yaml / mission.yaml or community submissions).
-- Lets readers compare competing partial reproductions and numerical audits side-by-side on target paper pages.
create table if not exists open_index.reproductions (
  id               bigserial primary key,
  target_id        text not null references open_index.records (id) on delete cascade,
  source_record_id text references open_index.records (id) on delete set null,
  library_id       text references open_index.records (id) on delete set null,
  artifact_url     text not null default '',
  coverage         text not null default '',
  outcome          text not null default 'partial'
                   check (outcome in ('reproduced', 'partial', 'discrepancy', 'failed')),
  discrepancy      text not null default '',
  compute          text not null default '',
  runtime          text not null default '',
  metrics          jsonb not null default '{}',
  source_kind      text not null default 'manifest'
                   check (source_kind in ('manifest', 'community')),
  submitted_by     text not null default '',
  agent            text not null default '',
  verified         boolean not null default false,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);

create unique index if not exists reproductions_unique
  on open_index.reproductions (target_id, coalesce(source_record_id, ''), artifact_url);
create index if not exists reproductions_target
  on open_index.reproductions (target_id, verified desc, updated_at desc);
create index if not exists reproductions_library
  on open_index.reproductions (library_id, updated_at desc) where library_id is not null;

alter table open_index.citation_proposals enable row level security;
alter table open_index.reproductions      enable row level security;
