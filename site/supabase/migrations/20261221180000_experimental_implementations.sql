-- Experimental realizations of theory proposals: add 'implements' citation relation,
-- a stored generated `kind` column on open_index.reproductions ('numerical' | 'formal' | 'experimental'),
-- and indexes for source-paper lookup and mode/platform filtering.

alter table open_index.record_references
  drop constraint if exists record_references_relation_check,
  add constraint record_references_relation_check
    check (relation in ('cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background'));

alter table open_index.citations
  drop constraint if exists citations_relation_check,
  add constraint citations_relation_check
    check (relation in ('cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background'));

alter table open_index.citation_proposals
  drop constraint if exists citation_proposals_relation_check,
  add constraint citation_proposals_relation_check
    check (relation in ('cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background'));

alter table open_index.reproductions
  add column if not exists kind text
  generated always as (
    case
      when metrics->>'kind' in ('formal', 'experimental') then metrics->>'kind'
      else 'numerical'
    end
  ) stored;

create index if not exists reproductions_kind_target
  on open_index.reproductions (kind, target_id);

create index if not exists reproductions_source_record
  on open_index.reproductions (source_record_id, verified desc, updated_at desc)
  where source_record_id is not null;

create index if not exists reproductions_experimental_platform
  on open_index.reproductions ((metrics->>'platform'), target_id)
  where metrics->>'kind' = 'experimental';
