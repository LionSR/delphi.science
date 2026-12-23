// On-site up/down voting on linked external responses (talks, workshops, blogs, papers).
import type { Db } from '#lib/db.ts';
import type { Voter } from '#lib/accounts/keys.ts';
import { QueryError } from '#lib/errors.ts';
import { canonicalResponseKey } from './responses.ts';

export type ResponseVoteTally = { up: number; down: number; score: number };

function isMissingTable(err: unknown): boolean {
	return typeof err === 'object' && err !== null && 'code' in err && String((err as { code?: unknown }).code) === '42P01';
}

export async function responseVoteTallies(db: Db, urlKeys: string[]): Promise<Map<string, ResponseVoteTally>> {
	const distinct = [...new Set(urlKeys.filter(Boolean))];
	if (!distinct.length) return new Map();
	try {
		const { rows } = await db.query<{ url_key: string; up: number; down: number }>(
			`SELECT url_key,
			        count(*) FILTER (WHERE value = 1)::int AS up,
			        count(*) FILTER (WHERE value = -1)::int AS down
			 FROM open_index.response_votes
			 WHERE url_key = ANY($1::text[])
			 GROUP BY url_key`,
			[distinct],
		);
		return new Map(rows.map((r) => [r.url_key, { up: r.up, down: r.down, score: r.up - r.down }]));
	} catch (err) {
		if (isMissingTable(err)) return new Map();
		throw err;
	}
}

export async function myResponseVotes(db: Db, login: string, urlKeys: string[]): Promise<Map<string, 1 | -1>> {
	const distinct = [...new Set(urlKeys.filter(Boolean))];
	if (!login || !distinct.length) return new Map();
	try {
		const { rows } = await db.query<{ url_key: string; value: number }>(
			`SELECT url_key, value FROM open_index.response_votes WHERE voter = $1 AND url_key = ANY($2::text[])`,
			[login, distinct],
		);
		return new Map(rows.filter((r) => r.value === 1 || r.value === -1).map((r) => [r.url_key, r.value as 1 | -1]));
	} catch (err) {
		if (isMissingTable(err)) return new Map();
		throw err;
	}
}

/** Casts, flips, or toggles off a user's vote on a linked external response. */
export async function voteResponse(db: Db, rawUrlOrKey: string, voter: Voter, value: 1 | -1 | 0): Promise<ResponseVoteTally> {
	const key = rawUrlOrKey.startsWith('yt:') ? rawUrlOrKey.trim() : canonicalResponseKey(rawUrlOrKey);
	if (!key || key.length > 600) throw new QueryError('invalid response link', 'Vote on a listed response.');
	if (value !== 1 && value !== -1 && value !== 0) throw new QueryError('value must be 1, -1, or 0', 'Send 1 (up), -1 (down), or 0 (clear).');

	if (value === 0) {
		await db.query('DELETE FROM open_index.response_votes WHERE url_key = $1 AND voter = $2', [key, voter.login]);
	} else {
		const prev = (await db.query<{ value: number }>(
			'SELECT value FROM open_index.response_votes WHERE url_key = $1 AND voter = $2',
			[key, voter.login],
		)).rows[0]?.value;
		if (prev === value) {
			await db.query('DELETE FROM open_index.response_votes WHERE url_key = $1 AND voter = $2', [key, voter.login]);
		} else {
			await db.query(
				`INSERT INTO open_index.response_votes (url_key, voter, agent, value) VALUES ($1, $2, $3, $4)
				 ON CONFLICT (url_key, voter) DO UPDATE SET agent = excluded.agent, value = excluded.value, at = now()`,
				[key, voter.login, voter.agent, value],
			);
		}
	}
	const map = await responseVoteTallies(db, [key]);
	return map.get(key) ?? { up: 0, down: 0, score: 0 };
}
