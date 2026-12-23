import type { Db } from '#lib/db.ts';
import { NAMED } from './query.ts';

type ExtractedReference = {
	citing_id: string;
	ref_index: number;
	raw_text: string;
	parsed_title: string | null;
	target_id: string | null;
	target_url: string | null;
	resolved_id: string | null;
	relation: string;
	extractor: string;
	match_method: string | null;
	confidence: number;
	resolved_title: string | null;
};

export type ReferenceStatus = '' | 'resolved' | 'unresolved';
export const referenceStatus = (value: string): ReferenceStatus => (value === 'resolved' || value === 'unresolved' ? value : '');

type Bibliography = {
	title: string;
	source: string;
	total: number;
	resolved: number;
	matching: number;
	page: number;
	entries: ExtractedReference[];
};

/** Count and paginate narrow reference keys first. The evidence and target titles can be
 * several MB for a single work, so only fetch them for the selected page. */
export async function referencePage(db: Db, id: string, status: ReferenceStatus, requested: number, limit: number) {
	const filter = status === 'resolved' ? 'resolved' : status === 'unresolved' ? 'NOT resolved' : 'true';
	const {
		rows: [result],
	} = await db.query<Bibliography>(
		`WITH refs AS MATERIALIZED (
			SELECT citing_id, ref_index, resolved_id IS NOT NULL AS resolved
			FROM open_index.record_references
			WHERE citing_id = ANY(ARRAY(SELECT open_index.work_member_ids($1)))
		), counts AS (
			SELECT count(*)::int AS total, count(*) FILTER (WHERE resolved)::int AS resolved,
			       count(*) FILTER (WHERE ${filter})::int AS matching FROM refs
		), bounds AS (
			SELECT counts.*, least($2::int, 1 + greatest(matching - 1, 0) / $3::int) AS page FROM counts
		), shown AS (
			SELECT citing_id, ref_index FROM refs WHERE ${filter}
			ORDER BY (citing_id = $1) DESC, citing_id, ref_index
			LIMIT $3 OFFSET (SELECT (page - 1) * $3 FROM bounds)
		)
		SELECT r.title, r.source, bounds.*, coalesce((
			SELECT json_agg(entry ORDER BY (entry.citing_id = $1) DESC, entry.citing_id, entry.ref_index)
			FROM (
				SELECT rr.citing_id, rr.ref_index, rr.raw_text, rr.target_id, rr.target_url, rr.resolved_id,
				       rr.relation, rr.extractor, rr.match_method, rr.confidence, target.title AS resolved_title,
				       CASE WHEN jsonb_typeof(rr.parsed->'title') = 'string' THEN rr.parsed->>'title' END AS parsed_title
				FROM shown JOIN open_index.record_references rr USING (citing_id, ref_index)
				LEFT JOIN open_index.records target ON target.id = rr.resolved_id
			) entry
		), '[]'::json) AS entries
		FROM open_index.records r CROSS JOIN bounds WHERE r.id = ${NAMED}`,
		[id, requested, limit],
	);
	return result ? { ...result, pages: Math.max(1, Math.ceil(result.matching / limit)) } : null;
}
