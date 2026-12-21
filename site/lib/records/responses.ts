// The newest outside responses that make a technical claim about a work: what changed in the index since a reader's last visit.
import type { Db } from '#lib/db.ts';

export type LatestResponse = {
	id: string; // the work the response is about
	work: string;
	title: string;
	url: string;
	record: string | null; // the response's own record, when it is in the index
	author: string | null;
	stance: string;
	date: string | null;
};

/** The newest claims, each response once and each work once, so one paper that answers many works, or a work with
 * many answers, does not fill the list. A plain reaction makes no claim. */
export async function latestResponses(db: Db, limit = 5): Promise<LatestResponse[]> {
	const { rows } = await db.query<LatestResponse>(
		`WITH claims AS (
		   SELECT DISTINCT ON (d->>'url') r.id, r.title AS work, r.citations_count, d->>'title' AS title, d->>'url' AS url,
		          d->>'record' AS record, d->>'author' AS author, d->>'stance' AS stance, d->>'date' AS date
		   FROM open_index.records r CROSS JOIN LATERAL jsonb_array_elements(r.record->'discussion') d
		   WHERE r.discussed > 0 AND NOT r.gone AND d->>'stance' <> 'reacts' AND d->>'title' <> '' AND d->>'date' <> ''
		   ORDER BY d->>'url', r.citations_count DESC, r.id
		 ), latest AS (SELECT DISTINCT ON (id) * FROM claims ORDER BY id, date DESC, url)
		 SELECT id, work, title, url, record, author, stance, date FROM latest ORDER BY date DESC, citations_count DESC, id LIMIT $1`,
		[limit],
	);
	return rows;
}
