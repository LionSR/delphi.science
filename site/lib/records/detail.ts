import type { Item } from '#lib/api/schema.ts';
import type { Db } from '#lib/db.ts';
import { rebuildDue } from './author-refresh.ts';
import { AI_CITATIONS_SOURCES, CURRENT_BYLINE, recordAuthorLinks, type RecordAuthorLink } from './authors.ts';
import type { ExternalCitations, RecordCitationHistory } from './citations.ts';
import { paperMissionSql } from './missions.ts';
import { HAS_CITATIONS, HAS_WORK, NAMED, SERVED } from './query.ts';
import { recordWorkOf } from './work-group.ts';

type PageRow = {
	record: Item;
	byline: RecordAuthorLink[] | null;
	can_refresh: boolean;
	has_votes: boolean;
	has_files: boolean;
	has_history: boolean;
	has_tasks: boolean;
	has_implementations: boolean;
	has_work: boolean;
};

/** Read the page header and check for optional sections in the same snapshot. A paper
 * with no graph edges can still have extracted references or pending proposals. `onStale` is called when the author
 * directory has pending changes and a rebuild is due. */
export async function getRecordPage(db: Db, id: string, onStale?: () => void) {
	const {
		rows: [page],
	} = await db.query<PageRow>(
		`SELECT ${SERVED} AS record, ${CURRENT_BYLINE} AS byline,
		        NOT EXISTS (SELECT FROM open_index.author_directory_state
		                    WHERE NOT ${rebuildDue('$2')}) AS can_refresh,
		        EXISTS (SELECT FROM open_index.votes WHERE record_id = r.id) AS has_votes,
		        EXISTS (SELECT FROM open_index.claims WHERE record_id = r.id AND kind = 'publish') AS has_files,
		        (${HAS_CITATIONS}
		          OR EXISTS (SELECT FROM open_index.record_references WHERE citing_id = r.id)
		          OR EXISTS (SELECT FROM open_index.citation_proposals WHERE cited_id = r.id AND status = 'pending')) AS has_history,
		        EXISTS (SELECT 1 ${paperMissionSql('$3')}) AS has_tasks,
		        EXISTS (SELECT 1 FROM open_index.reproductions WHERE source_record_id = r.id) AS has_implementations,
		        ${HAS_WORK} AS has_work
		 FROM open_index.records r WHERE r.id = ${NAMED}`,
		[id, AI_CITATIONS_SOURCES, id.trim().toLowerCase()],
	);
	if (!page) return null;
	if (page.byline === null && page.can_refresh) onStale?.();
	const [links, work] = await Promise.all([
		page.byline !== null ? Promise.resolve(page.byline) : recordAuthorLinks(db, [id]).then((m) => m.get(id)),
		page.has_work ? recordWorkOf(db, page.record.id) : Promise.resolve(null),
	]);
	return { ...page, byline: links?.length ? links : undefined, work };
}

export function emptyCitationHistory(externalCitations: ExternalCitations | null): RecordCitationHistory {
	return {
		citedBy: [],
		cites: [],
		totalCitedBy: 0,
		independentCitedBy: 0,
		independentByDay: {},
		arxivCitedBy: 0,
		scholarlyCitedBy: 0,
		softwareCitedBy: 0,
		reproductionCitedBy: 0,
		totalCites: 0,
		totalExtractedRefs: 0,
		externalCitations,
		proposals: [],
		reproductions: [],
	};
}
