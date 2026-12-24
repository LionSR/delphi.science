-- The page of a mission looks for the reports on its tasks: records with a `task_report` field, a few among all of them.
-- Apply this before the code that reads them. Without the index each view of a mission page reads the JSON of every
-- record: 0.5 s against 2 ms on 150,000 records on a local disk, and much longer in production.
-- Building the index reads every record once and holds back writes to the table meanwhile, but no reads. It gives up after
-- waiting two seconds for the lock. If it fails with a lock timeout, nothing has changed: run it again a little later.
do $$ begin
  perform set_config('lock_timeout', '2s', true);
  create index if not exists records_report on open_index.records (id) where record ? 'task_report';
end $$;
