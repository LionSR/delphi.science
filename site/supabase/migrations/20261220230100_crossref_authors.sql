-- External author identifiers and deposited authorship evidence, initially ingested from Crossref.
alter table open_index.authors
  drop constraint authors_kind_check,
  add constraint authors_kind_check check (kind in ('person', 'organization', 'software-agent'));

alter table open_index.record_authors
  add column raw_byline text not null default '',
  add column raw_orcid text not null default '',
  add column affiliations jsonb not null default '[]'::jsonb,
  add column raw_metadata jsonb not null default '{}'::jsonb,
  add column evidence_source text not null default '',
  add column evidence_url text not null default '',
  add column synced_at timestamptz;

with split as (
  select r.id as record_id, s.ordinality::integer as position, trim(s.name) as raw_byline
  from open_index.records r
  cross join lateral regexp_split_to_table(coalesce(r.authors, ''), ';') with ordinality as s(name, ordinality)
)
update open_index.record_authors ra
set raw_byline = split.raw_byline
from split
where ra.record_id = split.record_id and ra.position = split.position;

update open_index.record_authors set raw_byline = byline where raw_byline = '';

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

alter table open_index.author_identifiers enable row level security;
