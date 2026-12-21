-- Durable, idempotent background work. Workers claim rows with FOR UPDATE SKIP LOCKED; an expired lease
-- makes an interrupted task claimable again without duplicating committed metadata changes.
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

alter table open_index.tasks enable row level security;
