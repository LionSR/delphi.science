-- Filtered rankings read IDs and publication dates before loading any cards.
-- Limit the covering index to AI declarations, including provider-only papers.
-- Both indexes can be built concurrently before applying this file on a live site.
set local lock_timeout = '2s';
create index if not exists records_declared_browse
on open_index.records (published desc nulls last, id)
include (source, division, subject, citations_count)
where ai_disclosure = 'declared' or cardinality(ai_providers) > 0;

-- A cited_by source filter needs only the eligible target IDs for that source.
create index if not exists citations_eligible_source
on open_index.citations (citing_source, cited_id)
where eligible;
