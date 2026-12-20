-- Remove unvetted records pulled by the unfiltered Zenodo publication firehose
-- (`harvest:zenodo-publications`) as well as Russian/Cyrillic or suspicious uncited Zenodo uploads,
-- while preserving cited, voted, commented, discussed, zenodo-citers, and manually submitted Zenodo records.
with unwanted as (
  select e.id
  from open_index.entries e
  left join open_index.records r on r.id = e.id
  where e.source = 'zenodo'
    and coalesce(r.citations_count, 0) = 0
    and coalesce(r.total_citations_count, 0) = 0
    and coalesce(r.discussed, 0) = 0
    and coalesce(r.comments_count, 0) = 0
    and coalesce(r.reviews_count, 0) = 0
    and not exists (select 1 from open_index.votes v where v.record_id = e.id)
    and not exists (select 1 from open_index.comments cm where cm.record_id = e.id)
    and (
      e.entry->>'added_by' = 'harvest:zenodo-publications'
      or coalesce(r.title, e.entry->>'title', '') ~ '[Ѐ-ӿ]'
      or coalesce(r.authors, '') ~ '[Ѐ-ӿ]'
      or coalesce(r.title, e.entry->>'title', '') ~* '(^p\s*=\s*np$|prime harmonics and the riemann hypothesis|causal field theory of interaction geometry|1155[- ]?d(imensional)?\y|prelocal (quantum|ot[-– ]gksl)|homeopathy for|fundamental science of the matrix|metric limit mechanics|post[- ]darwinian\y|100 (new )?conjectures across)'
    )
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
