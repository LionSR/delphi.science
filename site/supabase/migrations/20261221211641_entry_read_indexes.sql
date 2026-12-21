-- Most paper IDs need no redirect. Check the small set of merged entries
-- before reading an entry's JSON. Discussion refreshes walk the other index
-- in the same bytewise ID order as the indexer.
create index if not exists entries_merged on open_index.entries (id)
where entry ->> 'merged_into' is not null;

create index if not exists entries_discussion on open_index.entries (id collate "C")
where entry ? 'discussion';
