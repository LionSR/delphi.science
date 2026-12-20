-- Optional display metadata for external citing works (citing_id IS NULL), such as downstream GitHub
-- repositories discovered via Lake/NOTICE dependencies, unindexed Zenodo preprints, or arXiv papers.
alter table open_index.citations
  add column if not exists citing_title   text not null default '',
  add column if not exists citing_authors text not null default '',
  add column if not exists citing_url     text not null default '';
