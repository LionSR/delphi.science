-- Preserve externally enriched record_authors rows (e.g. Crossref ORCID/affiliations), populate raw_byline,
-- and keep software-agent entity classifications when open_index.records.authors is updated.
create or replace function open_index.sync_record_authors() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'UPDATE' and old.authors is not distinct from new.authors then
    return null;
  end if;
  if exists (
    select 1 from open_index.record_authors
    where record_id = new.id and evidence_source <> ''
  ) then
    return null;
  end if;

  delete from open_index.record_authors where record_id = new.id;
  with parsed as (
    select s.ordinality::integer as position,
           trim(s.name) as raw_byline,
           open_index.normalize_author_name(s.name) as byline,
           open_index.author_key(s.name) as key,
           open_index.author_kind(s.name) as kind
    from regexp_split_to_table(coalesce(new.authors, ''), ';') with ordinality as s(name, ordinality)
  ), cleaned as (
    select min(position) as position, max(raw_byline) as raw_byline, max(byline) as byline, key, max(kind) as kind
    from parsed
    where byline <> '' and key is not null and kind <> 'unknown'
    group by key
  ), upserted as (
    insert into open_index.authors (key, name, kind)
    select key, byline, kind from cleaned
    on conflict (key) do update set
      kind = case when open_index.authors.kind = 'software-agent' then open_index.authors.kind else excluded.kind end
    returning id, key
  )
  insert into open_index.record_authors (record_id, author_id, position, byline, raw_byline)
  select new.id, u.id, c.position, c.byline, c.raw_byline
  from cleaned c join upserted u on u.key = c.key
  order by c.position;
  return null;
end
$$;
