-- Lock only matching records during the initial copy so a problem cannot be
-- removed by an import between the snapshot and the insert. Readers can continue.
set local lock_timeout = '2s';
insert into open_index.record_problems (id, source, category, subject, division, published, formalized, verified, gone, status)
select id, source, category, subject, division, published, formalized, verified, gone, record -> 'problem' ->> 'status'
from open_index.records
where record ? 'problem'
for share
on conflict (id) do nothing;
analyze open_index.record_problems;
