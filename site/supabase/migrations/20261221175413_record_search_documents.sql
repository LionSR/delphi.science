-- Ranking a common term otherwise fetches a separately stored search vector
-- from each matching record. Keep both vectors with the fields used for
-- filtering and breaking ties, without copying the record, votes or embeddings.
set local lock_timeout = '2s';

create table open_index.record_search_documents (
  id text primary key references open_index.records (id) on update cascade on delete cascade,
  published date,
  source text not null,
  category text not null,
  subject text not null,
  division text not null,
  all_tsv tsvector not null,
  au_tsv tsvector not null
);
alter table open_index.record_search_documents enable row level security;
alter table open_index.record_search_documents alter column all_tsv set storage main;

-- An AFTER trigger sees the generated vectors. Updates to votes, citations and
-- embeddings never run this trigger. A metadata-only import can skip the write.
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

revoke execute on function open_index.sync_record_search_document() from public;

create trigger record_search_changed
  after insert or update of published, source, category, subject, division, title, authors, tags, domain, abstract
  on open_index.records for each row execute function open_index.sync_record_search_document();
