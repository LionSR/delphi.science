-- A work has one to a few records. Without this Postgres plans for 1000, and the record page's citation query then
-- reads the whole records table instead of looking up the few rows it needs (118 ms against 1.3 ms on 150,000 records).
alter function open_index.work_member_ids(text) rows 4;

-- When the last rebuild of the author directory started. Later than refreshed_at: it is running, or it failed.
-- The site waits after a failure, on every instance, instead of starting the same rebuild with the next page view.
-- A running rebuild holds this table for minutes, and every record page would queue behind the waiting change. So give up
-- after two seconds. If this fails with a lock timeout, the table is unchanged: run the migration again a little later.
do $$ begin
  perform set_config('lock_timeout', '2s', true);
  alter table open_index.author_directory_state add column if not exists attempted_at timestamptz;
end $$;
