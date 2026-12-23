// The AI-generated works that the most teams cite.
import type { Db } from '#lib/db.ts';
import { toIsoDay } from './ai-models-aggregate.ts';

export const LEADERBOARD_SORTS = ['all', 'month'] as const;
export type LeaderboardSort = (typeof LEADERBOARD_SORTS)[number];
export type LeaderboardRow = { id: string; title: string; source: string; published: string; teams: number; works: number; month: number };

/** A team is one list of authors, so many papers by the same authors count once. Citations by the work's own group are left out.
 *  `month` counts the teams whose citing work is from the last 30 days. */
export async function leaderboard(db: Db, sort: LeaderboardSort = 'all', limit = 50): Promise<LeaderboardRow[]> {
	const { rows } = await db.query<Omit<LeaderboardRow, 'published'> & { published: string | Date | null }>(
		`WITH ranked AS (
		   SELECT c.cited_work_id, min(c.cited_id) AS any_id,
		          count(DISTINCT coalesce(k.authors::text, c.citing_authors, c.citing_work_id))::int AS teams,
		          count(DISTINCT c.citing_work_id)::int AS works,
		          count(DISTINCT coalesce(k.authors::text, c.citing_authors, c.citing_work_id))
		            FILTER (WHERE coalesce(k.published, c.cited_at) > current_date - 30)::int AS month
		   FROM open_index.work_citations c
		   JOIN open_index.records r ON r.id = c.cited_id AND r.origin = 'ai-generated' AND NOT r.gone AND NOT r.withdrawn
		   LEFT JOIN open_index.records k ON k.id = c.citing_id
		   WHERE c.eligible AND NOT c.same_group
		   GROUP BY c.cited_work_id
		 )
		 SELECT r.id, r.title, r.source, r.published, ranked.teams, ranked.works, ranked.month
		 FROM ranked
		 JOIN open_index.records r ON r.id = coalesce((SELECT id FROM open_index.records WHERE id = ranked.cited_work_id AND NOT gone), ranked.any_id)
		 WHERE ${sort === 'month' ? 'ranked.month' : 'ranked.teams'} > 0
		 ORDER BY ${sort === 'month' ? 'ranked.month DESC, ranked.teams DESC' : 'ranked.teams DESC'}, ranked.works DESC, r.id
		 LIMIT $1`,
		[limit],
	);
	return rows.map((row) => ({ ...row, published: toIsoDay(row.published) }));
}
