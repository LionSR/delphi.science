-- The page of a mission looks for the reports on its tasks: records with a `task_report` field, a few among all of them.
-- Without the index the page still works and reads every record, so the code may be deployed before or after this.
create index if not exists records_report on open_index.records (id) where record ? 'task_report';
