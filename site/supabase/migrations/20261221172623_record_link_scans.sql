-- Only a small fraction of records have these links. Keep the JSON arrays on the record
-- and let the indexer expand just the live rows that can contain each kind of evidence.
-- On a populated instance build these indexes concurrently before applying the migration.
set local lock_timeout = '2s';

create index if not exists records_same_as on open_index.records (id)
  where not gone and record ? 'same_as';

create index if not exists records_formalized_by on open_index.records (id)
  where not gone and record ? 'formalized_by';

create index if not exists records_formalizations on open_index.records (id)
  where not gone and record ? 'formalizations';
