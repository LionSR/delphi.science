// Rebuilding the author directory (open_index.refresh_author_directory). The whole citation graph is read each time,
// which can take a minute or more, so pages show the last complete directory and only ask for a rebuild.
import type { Db } from '#lib/db.ts';
import { AI_RESEARCH_SOURCE_LIST } from './citations.ts';

const SOURCES = [...AI_RESEARCH_SOURCE_LIST];

/** A rebuild gives up after this. Below Vercel's limit of 300 seconds, so that the failure is still logged. */
const TIME_LIMIT = '240s';

/** SQL on author_directory_state: a rebuild may start. After a success it rests for five minutes, or four times as long
 * as the rebuild took, so that a long import does not keep the database rebuilding. With a rest of one minute it took
 * more than ten seconds 51 times in a day (1 January 2027), and the slowest pages took twice as long meanwhile. After a
 * failure it rests ten minutes.
 * `sources` is the parameter that holds the source list; another list means that the site has a new source. */
export const rebuildDue = (sources: string) => `(
	(sources <> ${sources}::text[]
	  OR refreshed_at < now() - greatest(interval '5 minutes', 4 * (refreshed_at - coalesce(attempted_at, refreshed_at))))
	AND (attempted_at IS NULL OR attempted_at <= refreshed_at OR attempted_at < now() - interval '10 minutes'))`;

/** Rebuild now, whenever the last one was. False when nothing changed or another connection is rebuilding.
 * A failed rebuild leaves the previous complete directory in place. */
export async function refreshAuthorDirectory(d: Db) {
	const { rows } = await d.query<{ refreshed: boolean }>('SELECT open_index.refresh_author_directory($1::text[]) AS refreshed', [
		SOURCES,
	]);
	return rows[0].refreshed;
}

/** Rebuild if one is due. The start is stored first, in a statement of its own, so that a failure cannot undo it. */
export async function rebuildAuthorDirectory(d: Db): Promise<boolean> {
	const { rows } = await d.query<{ start: boolean }>(
		`WITH started AS (
		   UPDATE open_index.author_directory_state SET attempted_at = now() WHERE ${rebuildDue('$1')} RETURNING 1
		 )
		 SELECT EXISTS (SELECT FROM started) OR NOT EXISTS (SELECT FROM open_index.author_directory_state) AS start`,
		[SOURCES],
	);
	if (!rows[0].start) return false;
	const rebuild = async (tx: Db) => {
		// For this transaction only: a plain SET would stay on the pooler's connection.
		await tx.query("SELECT set_config('statement_timeout', $1, true), set_config('lock_timeout', '10s', true)", [TIME_LIMIT]);
		return refreshAuthorDirectory(tx);
	};
	return d.transaction ? d.transaction(rebuild) : rebuild(d);
}
