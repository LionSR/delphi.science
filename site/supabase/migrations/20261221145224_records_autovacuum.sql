-- Citation and metadata updates clear the visibility map across the feed.
-- Vacuum sooner so counts and pagination can keep using index-only scans.
set local lock_timeout = '2s';
alter table open_index.records set (autovacuum_vacuum_scale_factor = 0.05);
