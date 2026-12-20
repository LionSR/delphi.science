-- Precomputed GitHub stars column on open_index.records so sort=stars and star badges never scan JSONB.
alter table open_index.records
  add column if not exists stars integer not null default 0;

update open_index.records
set stars = greatest(0, coalesce((record->>'stars')::int, 0))
where source in ('github', 'palomar', 'app', 'lean')
  and record ? 'stars'
  and stars <> greatest(0, coalesce((record->>'stars')::int, 0));

create index if not exists records_stars
  on open_index.records (stars desc, published desc nulls last, id)
  where stars > 0;
