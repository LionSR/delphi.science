-- Canonical author normalization, software-agent classification, and canonical author aliasing.
-- Single source of truth for merging author name variants (middle initials, reversed East Asian order,
-- parenthetical handles/affiliations, academic titles, and TeX brace accents) without double-counting.

create or replace function open_index.normalize_author_name(raw text) returns text
language sql immutable set search_path = '' as $$
  with s0 as (
    select regexp_replace(trim(coalesce(raw, '')), '\s+', ' ', 'g') as v
  ),
  -- 1. Strip TeX footnote superscripts (e.g. "$^{1}$") and unwrap simple TeX accent braces ("Buczy{ń}ski" -> "Buczyński").
  s1 as (
    select regexp_replace(
      regexp_replace(v, '\$\^\{?[0-9*†‡,]+\}?\$', '', 'g'),
      '\{([^{}\\]+)\}', '\1', 'g'
    ) as v
    from s0
  ),
  -- 2. Strip leading editorial / AI-assistance clauses.
  s2 as (
    select regexp_replace(
      regexp_replace(v, '^with\s+ai\s+assistance\s+', '', 'i'),
      '^with\s+(?:an?\s+)?(?:appendix|appendices|contributions?)\s+by\s+', '', 'i'
    ) as v
    from s1
  ),
  -- 3. Strip parenthetical handles, roles, affiliations, and nicknames (len >= 2) before comma-flipping,
  --    preserving provider qualifiers on software agents (e.g. "Codex (OpenAI)") and 1-char math notation ("f(n)").
  s3 as (
    select case
      when lower(v) ~ '^(?:codex|claude|gemini|aristotle|gpt|grok|opus|sonnet)(?:[^[:alnum:]]|$)' then v
      else regexp_replace(v, '\s*\([^()]{2,}\)\s*', ' ', 'g')
    end as v
    from s2
  ),
  -- 4. Strip trailing "with Claude / Codex / AI" attributions, academic degree suffixes (before comma-flip),
  --    leading Dr./Prof. titles (only when >= 2 name tokens remain), and trailing stray punctuation.
  s4 as (
    select trim(regexp_replace(
      regexp_replace(
        regexp_replace(
          regexp_replace(
            regexp_replace(trim(v), '\s+with\s+(?:claude|codex|gpt(?:-[0-9a-z.]+)?|gemini|aristotle|ai(?:\s+assistance)?)\s*$', '', 'i'),
            '(?:,\s*|\s+)(?:ph\.?\s*d\.?|m\.?\s*d\.?|sc\.?\s*d\.?|d\.?\s*phil\.?)\s*$', '', 'i'
          ),
          '^(?:(?:prof|dr)\.?\s+)+(?=\S+\s+\S)', '', 'i'
        ),
        '[,;:]+\s*$', ''
      ),
      '\s+', ' ', 'g'
    )) as v
    from s3
  ),
  input as (
    select regexp_split_to_array(v, ',') as parts from s4
  )
  select case
    when cardinality(parts) = 2 and trim(parts[1]) <> '' and trim(parts[2]) <> '' then
      case
        when trim(parts[2]) ~* '^(?:jr\.?|sr\.?|ii|iii|iv|v)$'
          then trim(parts[1]) || ' ' || trim(parts[2])
        else trim(parts[2]) || ' ' || trim(parts[1])
      end
    else array_to_string(parts, ',')
  end
  from input
$$;

create or replace function open_index.author_kind(raw text) returns text
language sql immutable set search_path = '' as $$
  with base as (
    select open_index.normalize_author_name(raw) as cleaned
  ),
  input as (
    select cleaned,
           trim(regexp_replace(lower(cleaned), '[^[:alnum:]]+', ' ', 'g')) as normalized
    from base
  )
  select case
    when normalized = '' or normalized = any(array['unknown', 'anonymous', 'et al', 'the authors', 'the author', 'no author'])
      then 'unknown'
    when normalized = any(array[
      'claude', 'claude code', 'codex', 'codex openai', 'openai codex',
      'aristotle', 'gemini', 'grok', 'grok bot ai', 'aletheia', 'alphaproof', 'alphaevolve', 'axiomprover'
    ])
      or normalized ~ '^(?:claude|codex|openai codex|gpt|opus|sonnet|gemini|grok|o[134])(?: [0-9]+(?: [0-9]+)*)?(?: (?:pro|flash|mini|nano|max|ultra|code|thinking|openai|anthropic|google|ai|bot))?$'
      then 'software-agent'
    when normalized = any(array[
      'openai', 'open ai', 'anthropic', 'google', 'google deepmind', 'deepmind', 'google research',
      'microsoft', 'microsoft research', 'meta', 'meta ai', 'xai', 'mistral', 'mistral ai',
      'epoch ai', 'axiomatic ai'
    ]) then 'organization'
    when cleaned ~ 'https?:|@|[0-9]'
      or normalized ~ '^project '
      or normalized ~ '(^| )(authors?|contributors?|collaboration|consortium|committee|community|collective|initiative|project|research|labs?|team|group|laboratory|laboratories|institute|university|foundation|corporation|inc|llc)$'
      then 'organization'
    when array_length(regexp_split_to_array(normalized, ' '), 1) >= 2 then 'person'
    when char_length(normalized) >= 2 and normalized ~ '^[一-鿿぀-ヿ가-힯]+$' then 'person'
    else 'organization'
  end
  from input
$$;

-- Canonical author identity alias pointer (1-hop pointer to the canonical open_index.authors row).
alter table open_index.authors
  add column if not exists canonical_id bigint references open_index.authors (id) on delete set null;

alter table open_index.authors
  drop constraint if exists authors_canonical_not_self,
  add constraint authors_canonical_not_self check (canonical_id is null or canonical_id <> id);

create index if not exists authors_canonical_id
  on open_index.authors (canonical_id) where canonical_id is not null;

create or replace function open_index.canonical_author_id(aid bigint) returns bigint
language sql stable security invoker set search_path = '' as $$
  select coalesce((select a.canonical_id from open_index.authors a where a.id = aid), aid);
$$;
