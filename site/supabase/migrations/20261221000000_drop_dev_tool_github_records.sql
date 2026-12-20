-- Drop general developer-tooling, packaging, sandbox, Lean build-infra, DB/HTTP/Redis driver,
-- Advent-of-Code, toy-demo, and personal-website GitHub repositories from the research index.
-- Deleting from both open_index.entries and open_index.records prevents the daily build from
-- re-publishing them, and removing record_references prevents github-cited from re-harvesting them.
with candidates(id) as (
  values
    ('github/astral-sh__uv'),
    ('github/casey__just'),
    ('github/containers__bubblewrap'),
    ('github/Zouuup__landrun'),
    ('github/ulfjack__ryu'),
    ('github/leanprover-community__aesop'),
    ('github/leanprover__lake'),
    ('github/leanprover-community__intentions'),
    ('github/jongwony__epistemic-protocols'),
    ('github/kmill__lean4-raytracer'),
    ('github/dwrensha__Chess.lean'),
    ('github/avigad__LeanSudoku'),
    ('github/0art0__lean-slides'),
    ('github/arthurpaulino__LeanMySQL'),
    ('github/FWuermse__lean-postgres'),
    ('github/BRonen__sqlite-lean'),
    ('github/schergen-org__Leansi'),
    ('github/jcreinhold__lean-fmt'),
    ('github/paulbutcher__lean-markdown'),
    ('github/duckki__leanfmt'),
    ('github/ecyrbe__lean-redis'),
    ('github/gmntl__lapis'),
    ('github/proofinity-it__redis-lean'),
    ('github/hargup__lean-http-client'),
    ('github/anurudhp__aoc2022'),
    ('github/algebraic-dev__colorized'),
    ('github/hargoniX__mini-redis'),
    ('github/varosi__Bitmap'),
    ('github/chantakan__lean4-devcontainer-template'),
    ('github/adomani__advents'),
    ('github/LucaBlanchi__lucablanchi.it'),
    ('github/madvorak__leanters')
),
unwanted as (
  select c.id
  from candidates c
  where not exists (select 1 from open_index.votes v where v.record_id = c.id)
    and not exists (select 1 from open_index.comments cm where cm.record_id = c.id)
),
drop_citations as (
  delete from open_index.citations
  where citing_id in (select id from unwanted)
     or citing_key in (select id from unwanted)
),
drop_refs as (
  delete from open_index.record_references
  where citing_id in (select id from unwanted)
     or target_id in (select id from unwanted)
     or resolved_id in (select id from unwanted)
),
drop_entries as (
  delete from open_index.entries
  where id in (select id from unwanted)
)
delete from open_index.records
where id in (select id from unwanted);
