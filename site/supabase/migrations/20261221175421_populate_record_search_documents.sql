-- Run after the trigger commits, so the backfill holds no DDL lock on records.
-- A concurrent change already wrote the newer version. Leave it in place.
set local lock_timeout = '2s';
insert into open_index.record_search_documents (id, published, source, category, subject, division, all_tsv, au_tsv)
select id, published, source, category, subject, division, all_tsv, au_tsv
from open_index.records
on conflict (id) do nothing;
