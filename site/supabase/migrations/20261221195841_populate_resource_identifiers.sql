-- The trigger is already active. Lock matching source rows only while copying
-- them and preserve the existing links on records that also have a repository.
set local lock_timeout = '2s';

insert into
  open_index.record_resources as resources
  (id, repo, formalizations, formalizes, formalized_by, doi, same_as, repo_owner, pdf)
select
  id, record ->> 'repo', record -> 'formalizations', record -> 'formalizes', record -> 'formalized_by',
  record ->> 'doi', record -> 'same_as', record ->> 'repo_owner', record ->> 'pdf'
from open_index.records
where record ?| array['doi', 'same_as', 'repo_owner', 'pdf']
for share
on conflict (id) do update set
  doi = excluded.doi, same_as = excluded.same_as, repo_owner = excluded.repo_owner, pdf = excluded.pdf
where (resources.doi, resources.same_as, resources.repo_owner, resources.pdf)
is distinct from (excluded.doi, excluded.same_as, excluded.repo_owner, excluded.pdf);

analyze open_index.record_resources;
