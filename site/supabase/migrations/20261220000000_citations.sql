-- Structured bibliographic references and the directed citation graph between works.
--
-- record_references keeps every raw reference extracted from an indexed record (from Hexagon's bibliography API,
-- Palomar's provenance, openai-math BibTeX/LaTeX, or DeepSeek on the unstructured tail), including references whose
-- target is not indexed yet so newly added records can be backfilled without re-parsing.
--
-- citations holds deduplicated directed edges pointing at indexed records. citing_id is nullable (on delete set null)
-- so citations from external papers or pruned arXiv records survive in the graph via citing_key.
create table open_index.record_references (
  citing_id    text not null references open_index.records (id) on delete cascade,
  ref_index    integer not null check (ref_index >= 0),
  raw_text     text not null,
  parsed       jsonb not null default '{}',
  target_id    text,
  target_url   text,
  resolved_id  text references open_index.records (id) on delete set null,
  relation     text not null default 'cites'
               check (relation in ('cites', 'formalizes', 'adapts', 'extends', 'uses', 'background')),
  extractor    text not null,
  match_method text,
  confidence   real not null default 1.0 check (confidence >= 0 and confidence <= 1),
  extracted_at timestamptz not null default now(),
  primary key (citing_id, ref_index)
);

create index record_references_resolved
  on open_index.record_references (resolved_id) where resolved_id is not null;
create index record_references_pending_id
  on open_index.record_references (target_id) where resolved_id is null and target_id is not null;
create index record_references_pending_url
  on open_index.record_references (target_url) where resolved_id is null and target_url is not null;

create table open_index.citations (
  citing_key    text not null,
  citing_id     text references open_index.records (id) on delete set null,
  citing_source text not null default '',
  cited_id      text not null references open_index.records (id) on delete cascade,
  relation      text not null default 'cites'
                check (relation in ('cites', 'formalizes', 'adapts', 'extends', 'uses', 'background')),
  same_group    boolean not null default false,
  extractor     text not null,
  confidence    real not null default 1.0 check (confidence >= 0 and confidence <= 1),
  context       text not null default '',
  cited_at      date,
  at            timestamptz not null default now(),
  primary key (citing_key, cited_id, relation),
  check (citing_key <> cited_id)
);

create index citations_cited
  on open_index.citations (cited_id, same_group, cited_at desc nulls last);
create index citations_citing
  on open_index.citations (citing_id) where citing_id is not null;

-- Precomputed incoming citation counts on records, kept by trigger so sort=cited and is:cited never scan edges.
-- citations_count counts distinct independent citing works (not same_group); total_citations_count counts all.
alter table open_index.records
  add column if not exists citations_count       integer not null default 0,
  add column if not exists total_citations_count integer not null default 0;

create index if not exists records_cited
  on open_index.records (citations_count desc, published desc nulls last, id)
  where citations_count > 0;

create function open_index.refresh_citation_counts(rid text) returns void
language sql security invoker set search_path = '' as $$
  update open_index.records set
    citations_count       = (select count(distinct citing_key)::int from open_index.citations where cited_id = rid and not same_group),
    total_citations_count = (select count(distinct citing_key)::int from open_index.citations where cited_id = rid)
  where id = rid;
$$;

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

alter table open_index.record_references enable row level security;
alter table open_index.citations         enable row level security;
