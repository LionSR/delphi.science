-- Run after the trigger commits. Hold only matching rows during the initial copy.
set local lock_timeout = '2s';

insert into open_index.record_resources (id, repo, formalizations, formalizes, formalized_by)
select id, record ->> 'repo', record -> 'formalizations', record -> 'formalizes', record -> 'formalized_by'
from open_index.records
where record ?| array['repo', 'formalizations', 'formalizes', 'formalized_by']
for share
on conflict (id) do nothing;
analyze open_index.record_resources;

-- These lookups only use equality. A hash index accepts long URLs as well.
-- Build concurrently before applying this migration to a populated project.
create index if not exists records_lower_url on open_index.records using hash (lower(url));
create index if not exists entries_live_url on open_index.entries using hash ((entry ->> 'url'))
where entry ->> 'merged_into' is null;
