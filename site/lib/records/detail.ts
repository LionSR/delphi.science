import type { Item } from '#lib/api/schema.ts';
import type { Db } from '#lib/db.ts';
import { AI_CITATIONS_SOURCES, CURRENT_BYLINE, recordAuthorLinks, refreshAuthorDirectory, type RecordAuthorLink } from './authors.ts';
import type { ExternalCitations, RecordCitationHistory } from './citations.ts';
import { paperMissionSql } from './missions.ts';
import { HAS_CITATIONS, NAMED, SERVED } from './query.ts';

type PageRow = {
	record: Item;
	byline: RecordAuthorLink[] | null;
	can_refresh: boolean;
	has_votes: boolean;
	has_files: boolean;
	has_history: boolean;
	has_tasks: boolean;
	has_implementations: boolean;
};

// Paper traffic can greatly outnumber directory visits. Coalesce pending work
// here and let the database advisory lock handle other server instances.
const refreshing = new WeakSet<Db>();
function refreshAfterResponse(db: Db, defer: (work: () => Promise<void>) => void) {
	if (refreshing.has(db)) return;
	refreshing.add(db);
	defer(async () => {
		try {
			await refreshAuthorDirectory(db);
		} finally {
			refreshing.delete(db);
		}
	});
}

/** Read the page header and check for optional sections in the same snapshot. A paper
 * with no graph edges can still have extracted references or pending proposals. */
export async function getRecordPage(db: Db, id: string, defer?: (work: () => Promise<void>) => void) {
	const {
		rows: [page],
	} = await db.query<PageRow>(
		`SELECT ${SERVED} AS record, ${CURRENT_BYLINE} AS byline,
		        NOT EXISTS (SELECT FROM open_index.author_directory_state
		                    WHERE sources = $2 AND refreshed_at >= now() - interval '1 minute') AS can_refresh,
		        EXISTS (SELECT FROM open_index.votes WHERE record_id = r.id) AS has_votes,
		        EXISTS (SELECT FROM open_index.claims WHERE record_id = r.id AND kind = 'publish') AS has_files,
		        (${HAS_CITATIONS}
		          OR EXISTS (SELECT FROM open_index.record_references WHERE citing_id = r.id)
		          OR EXISTS (SELECT FROM open_index.citation_proposals WHERE cited_id = r.id AND status = 'pending')) AS has_history,
		        EXISTS (SELECT 1 ${paperMissionSql('$3')}) AS has_tasks,
		        EXISTS (SELECT 1 FROM open_index.reproductions WHERE source_record_id = r.id) AS has_implementations
		 FROM open_index.records r WHERE r.id = ${NAMED}`,
		[id, AI_CITATIONS_SOURCES, id.trim().toLowerCase()],
	);
	if (!page) return null;
	if (page.byline === null && page.can_refresh && defer) refreshAfterResponse(db, defer);
	const links = page.byline ?? (await recordAuthorLinks(db, [id])).get(id);
	return { ...page, byline: links?.length ? links : undefined };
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
