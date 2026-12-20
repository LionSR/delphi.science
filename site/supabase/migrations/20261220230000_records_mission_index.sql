-- Mission records (record ? 'mission') are a small subset of open_index.records, so /missions,
-- /api/v1/missions, and is:mission read them from a partial index instead of scanning every record's JSONB.
create index if not exists records_mission
  on open_index.records (citations_count desc, published desc nulls last, id)
  where record ? 'mission';
