-- Evidence-level AI contributions discovered in linked repository activity.
-- Unlike record_ai_models, each row preserves one role, source, and exact disclosure excerpt.
create table if not exists open_index.record_ai_collaborators (
  record_id      text not null references open_index.records (id) on delete cascade,
  evidence_key   text not null,
  repository     text not null,
  model_id       text not null default '',
  tool_ids       text[] not null default '{}',
  agent_label    text not null,
  role           text not null check (role in ('prepared', 'reviewed', 'integrated', 'contributed')),
  contributor    text not null default '',
  evidence_url   text not null,
  evidence_kind  text not null check (evidence_kind in ('pr_body', 'branch', 'commit_trailer', 'history')),
  evidence_level text not null check (evidence_level in ('exact_model', 'model_family', 'tool_only')),
  source_ref     text not null default '',
  disclosed_at   timestamptz,
  raw_evidence   text not null,
  extractor      text not null,
  synced_at      timestamptz not null default now(),
  primary key (record_id, evidence_key)
);

create index if not exists record_ai_collaborators_repository
  on open_index.record_ai_collaborators (repository, record_id);

create index if not exists record_ai_collaborators_model
  on open_index.record_ai_collaborators (model_id, record_id)
  where model_id <> '';

alter table open_index.record_ai_collaborators enable row level security;

-- A lease-like scan ledger lets bounded scheduled runs rotate through every linked repository.
create table if not exists open_index.ai_repository_scans (
  repository          text primary key,
  last_attempt_at     timestamptz,
  last_scanned_at     timestamptz,
  prs_scanned         integer not null default 0,
  commits_scanned     integer not null default 0,
  consecutive_failures integer not null default 0,
  last_error          text not null default ''
);

alter table open_index.ai_repository_scans enable row level security;
