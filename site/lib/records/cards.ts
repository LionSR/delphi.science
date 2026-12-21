import type { Db } from '#lib/db.ts';
import { AI_CITATIONS_SOURCES, CURRENT_CARD_BYLINES, groupAuthorLinks, recordAuthorLinks, type RecordAuthorLink } from './authors.ts';
import { REPRODUCTION_SUMMARY_SQL, reproductionSummaries, type ReproductionSummaryRow } from './missions.ts';

type CardRows = {
	bylines: RecordAuthorLink[] | null;
	missions: string[];
	reports: ReproductionSummaryRow[];
};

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
		        coalesce((SELECT json_agg(r) FROM (${REPRODUCTION_SUMMARY_SQL}) r), '[]'::json) AS reports`,
		[distinct, AI_CITATIONS_SOURCES],
	);
	const links = page.bylines === null ? await recordAuthorLinks(db, distinct, 'card') : groupAuthorLinks(page.bylines);
	const missions = new Set(page.missions);
	const summaries = reproductionSummaries(page.reports);
	return distinct.map(
		(id) =>
			[
				id,
				{
					byline: links.get(id),
					repro: summaries.get(id),
					isMission: missions.has(id),
				},
			] as const,
	);
}
