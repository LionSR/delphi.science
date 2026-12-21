-- On a live installation build this index concurrently before applying this file.
set local lock_timeout = '2s';
create index if not exists record_search_terms on open_index.record_search_documents using gin (all_tsv, au_tsv);
analyze open_index.record_search_documents;
