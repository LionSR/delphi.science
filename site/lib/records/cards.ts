import type { Db } from '#lib/db.ts';
import { AI_CITATIONS_SOURCES, CURRENT_CARD_BYLINES, groupAuthorLinks, recordAuthorLinks, type RecordAuthorLink } from './authors.ts';
import { REPRODUCTION_SUMMARY_SQL, reproductionSummaries, type ReproductionSummaryRow } from './missions.ts';

type CardRows = {
	bylines: RecordAuthorLink[] | null;
	missions: string[];
	reports: ReproductionSummaryRow[];
	cited: { id: string; months: Record<string, number> }[];
};

/** Independent citing works per month for each record of $1, counted once per work as on the record page. */
const CITED_MONTHS_SQL = `
	SELECT id, jsonb_object_agg(month, n) AS months FROM (
	  SELECT id, month, count(*)::int AS n FROM (
	    SELECT w.id, to_char(max(coalesce(c.cited_at, (SELECT published FROM open_index.records WHERE id = coalesce(cw.work_id, c.citing_id)))), 'YYYY-MM') AS month
	    FROM unnest($1::text[]) w(id)
	    CROSS JOIN LATERAL open_index.work_member_ids(w.id) m(record_id)
	    JOIN open_index.citations c ON c.cited_id = m.record_id AND c.eligible
	    LEFT JOIN open_index.work_records cw ON cw.record_id = coalesce(c.citing_id, c.citing_key)
	    WHERE coalesce(cw.work_id, c.citing_id, c.citing_key) <> open_index.canonical_work_id(w.id)
	    GROUP BY w.id, coalesce(cw.work_id, c.citing_id, c.citing_key)
	    HAVING NOT bool_or(c.same_group)
	  ) works WHERE month IS NOT NULL GROUP BY id, month
	) monthly GROUP BY id`;

/** Fetch a page's public badges and visible authors in one snapshot. When an
 * import is pending, check profile eligibility against live citations. */
export async function feedCards(db: Db, ids: string[]) {
	if (!ids.length) return [];
	const distinct = [...new Set(ids)];
	const {
		rows: [page],
	} = await db.query<CardRows>(
		`SELECT ${CURRENT_CARD_BYLINES} AS bylines,
		        ARRAY(SELECT id FROM open_index.records WHERE id = ANY($1) AND record ? 'mission') AS missions,
		        coalesce((SELECT json_agg(r) FROM (${REPRODUCTION_SUMMARY_SQL}) r), '[]'::json) AS reports,
		        coalesce((SELECT json_agg(m) FROM (${CITED_MONTHS_SQL}) m), '[]'::json) AS cited`,
		[distinct, AI_CITATIONS_SOURCES],
	);
	const links = page.bylines === null ? await recordAuthorLinks(db, distinct, 'card') : groupAuthorLinks(page.bylines);
	const missions = new Set(page.missions);
	const summaries = reproductionSummaries(page.reports);
	const cited = new Map(page.cited.map((c) => [c.id, c.months]));
	return distinct.map(
		(id) =>
			[
				id,
				{
					byline: links.get(id),
					repro: summaries.get(id),
					isMission: missions.has(id),
					citedMonths: cited.get(id),
				},
			] as const,
	);
}
