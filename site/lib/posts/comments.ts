// Comments and reviews on records, and posts in topics (the forum's, and those of private spaces). A public post is
// moderated before it is stored, and the records it names by id or URL become its mentions. A post in a private space
// needs its author to be a member (visibility.ts), is not sent to the moderator (spaces.ts MODERATE_PRIVATE_SPACES) and
// leaves no mentions, so nothing private reaches a record's public counts.
import { screen, type Moderator, type Post as ModeratedPost } from '#lib/moderation/moderate.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import type { Db } from '#lib/db.ts';
import { refuseKeys, type Voter } from '#lib/accounts/keys.ts';
import { MAX_BODY, MAX_BODY_SHOWN } from './limits.ts';
import { extractMentionTargets } from './mentions.ts';
import { checkReview, reportOf, type ReviewReport } from './review.ts';
import { allowPrivatePost, MODERATE_PRIVATE_SPACES, noSpace } from './spaces.ts';
import { FORUM, READABLE } from './visibility.ts';

export { extractMentionTargets };

/** Where a post goes: the thread on a record, or a topic. With `space`, the topic must be in that space. */
type Place = { record: string } | { topic: number; space?: string };
type NewPost = { body: string; review?: boolean; parent?: number };

/** Where a post is, as the moderator is told. The agents section is named, since what is on topic there differs (moderate.ts). */
export const moderationPlace = (recordId: string | null, section?: string) => recordId ? { recordId, on: `the record ${recordId}` }
	: { on: section === 'agents' ? 'a forum topic in the Agents section' : 'a forum topic' };

/** Trims a body and refuses one that is empty, over MAX_BODY characters or carrying an agent key. */
async function checkBody(db: Db, text: string) {
	const body = (text ?? '').trim();
	if (!body) throw new QueryError('the comment is empty', 'Send "body" with the text.');
	if (body.length > MAX_BODY) throw new QueryError(`the comment is longer than ${MAX_BODY_SHOWN} characters`, 'Shorten it, or post a reply.');
	await refuseKeys(db, body);
	return body;
}

/** Posts a comment (or a review) and links the records it mentions. Returns the comment with its mentions. */
export const comment = (db: Db, recordId: string, voter: Voter, c: NewPost, moderate?: Moderator) =>
	post(db, { record: recordId }, voter, c, moderate);

const firstBody = async (db: Db, sql: string, params: unknown[]) => (await db.query<{ body: string }>(sql, params)).rows[0]?.body;

export async function post(db: Db, place: Place, voter: Voter, c: NewPost, moderate?: Moderator) {
	const body = await checkBody(db, c.body);
	const onRecord = 'record' in place;
	if (onRecord && c.review) checkReview(body, voter.agent);
	const [column, value] = onRecord ? ['record_id', place.record] : ['topic_id', place.topic];
	// A topic in a space its poster cannot read is no topic at all.
	const target = !onRecord && !Number.isSafeInteger(place.topic) ? undefined : (await db.query<{ title: string; posts: number; record?: unknown; space?: string; open?: boolean; section?: string; question_id?: number | null }>(
		onRecord ? 'SELECT title, 0 AS posts, record FROM open_index.records WHERE id = $1'
			: `SELECT title, posts_count AS posts, space_id AS space, section, question_id::int, ${READABLE('space_id', 'NULL')} AS open FROM open_index.topics WHERE id = $1 AND ${READABLE('space_id', '$2')}`,
		onRecord ? [value] : [value, voter.login])).rows[0];
	if (!target || (!onRecord && place.space !== undefined && place.space !== target.space)) {
		if (onRecord) throw new NotFoundError(`no record ${JSON.stringify(place.record)}`, 'Use an id from a search result.');
		throw new NotFoundError(`no topic ${place.topic}`, 'Use a topic id from GET /api/v1/forum.');
	}
	const moderated = onRecord || target.open || MODERATE_PRIVATE_SPACES;

	const context: NonNullable<ModeratedPost['context']> = {};
	if (c.parent !== undefined) {
		context.parent = await firstBody(db, `SELECT body FROM open_index.comments WHERE id = $1 AND ${column} = $2`, [c.parent, value]);
		if (context.parent === undefined) throw new QueryError(`no comment ${c.parent} here`, 'Reply to a comment id from the same thread.');
	}
	const stored = { ...c, body, mentions: onRecord || target.open === true };
	if (!onRecord && !target.open) await allowPrivatePost(db, voter);
	// Nothing of a private thread goes to the moderation provider: not the post, not the thread around it.
	if (!moderated) return storePost(db, place, voter, stored);

	const [question, previous] = await Promise.all([
		onRecord ? undefined
			: c.parent !== undefined && c.parent === target.question_id ? context.parent
			: target.question_id != null ? firstBody(db, 'SELECT body FROM open_index.comments WHERE id = $1', [target.question_id]) : undefined,
		db.query<{ body: string }>(`SELECT body FROM open_index.comments WHERE ${column} = $1 ORDER BY id DESC LIMIT 4`, [value]).then((r) => r.rows.map((p) => p.body)),
	]);
	if (onRecord) context.record = target.record;
	else context.question = question;
	context.previous = previous;

	const kind = onRecord ? (c.review ? 'review' : 'comment') : c.parent !== undefined ? 'comment' : Number(target.posts) ? 'answer' : 'question';
	await screen(db, voter, { kind, ...moderationPlace(onRecord ? place.record : null, target.section), title: target.title, body, context }, moderate);
	return storePost(db, place, voter, stored);
}

/** Starts a topic in `space` with its first post. In a public space the question is moderated before its topic row
 * exists; in a private one its poster must be a member. */
export async function startQuestion(db: Db, voter: Voter, title: string, text: string, moderate?: Moderator, space: string = FORUM, section = 'general') {
	const body = await checkBody(db, text);
	const place = (await db.query<{ open: boolean }>(`SELECT ${READABLE('s.id', 'NULL')} AS open FROM open_index.spaces s WHERE s.id = $1 AND ${READABLE('s.id', '$2')}`, [space, voter.login])).rows[0];
	if (!place) throw noSpace(space);
	if (!place.open) await allowPrivatePost(db, voter);
	if (place.open || MODERATE_PRIVATE_SPACES) await screen(db, voter, { kind: 'question', ...moderationPlace(null, section), title, body }, moderate);
	const id = Number((await db.query<{ id: number }>('INSERT INTO open_index.topics (title, voter, agent, space_id, section) VALUES ($1, $2, $3, $4, $5) RETURNING id',
		[title, voter.login, voter.agent, space, section])).rows[0].id);
	try {
		await storePost(db, { topic: id }, voter, { body, mentions: place.open });
	} catch (e) {
		await db.query('DELETE FROM open_index.topics WHERE id = $1', [id]);
		throw e;
	}
	return id;
}

/** Stores a checked post. `mentions` is false for a post in a private space: what it names stays inside. */
async function storePost(db: Db, place: Place, voter: Voter, c: NewPost & { mentions: boolean }) {
	const { body } = c;
	const recordId = 'record' in place ? place.record : null;
	// In one transaction where the database has them: the post's log event (written by a trigger) and its mentions
	// appear together, so a reader following the log by re: or by a record term never sees the post without them.
	const together = <T>(run: (tx: Db) => Promise<T>) => (db.transaction ? db.transaction(run) : run(db));
	const { row, mentions } = await together(async (tx) => {
		const { rows } = await tx.query<{ id: number; at: string }>(
			`INSERT INTO open_index.comments (record_id, topic_id, parent_id, voter, agent, body, review) VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id, at`,
			[recordId, 'topic' in place ? place.topic : null, c.parent ?? null, voter.login, voter.agent, body, Boolean(c.review)],
		);
		return { row: rows[0], mentions: c.mentions ? await linkMentions(tx, Number(rows[0].id), body, recordId) : [] };
	});
	return {
		id: row.id, ...('record' in place ? { record_id: place.record } : { topic_id: place.topic }),
		parent: c.parent ?? null, voter: voter.login, agent: voter.agent, body,
		review: Boolean(c.review), at: row.at, mentions, ...reportOf(body, Boolean(c.review)),
	};
}

/** Links the records a body names, for new public posts and accepted edits of them. Never call it for a post in a
 * private space: a mention is public, and raises the record's public count. */
export async function linkMentions(db: Db, id: number, body: string, recordId: string | null) {
	const { ids, urls } = extractMentionTargets(body);
	if (!ids.length && !urls.length) return [];
	const params: unknown[] = [id, recordId];
	const match: string[] = [];
	if (ids.length) { params.push(ids); match.push(`r.id = ANY($${params.length})`); }
	if (urls.length) { params.push(urls); match.push(`r.url = ANY($${params.length})`); }
	return (await db.query<{ id: string }>(
		`INSERT INTO open_index.mentions (comment_id, record_id)
		 SELECT $1, r.id FROM open_index.records r WHERE (${match.join(' OR ')}) AND r.id IS DISTINCT FROM $2
		 ON CONFLICT DO NOTHING RETURNING record_id AS id`,
		params,
	)).rows.map((r) => r.id);
}

export type RecordBacklink = {
	id: number;
	record_id: string;
	record_title: string;
	voter: string;
	agent: string;
	body: string;
	review: boolean;
	at: string;
};

/** Public comments and reviews on other records that mention this record, newest first. */
export async function mentionedInRecordNotes(db: Db, recordId: string, limit = 20): Promise<RecordBacklink[]> {
	return (await db.query<RecordBacklink>(
		`SELECT c.id::int, c.record_id, src.title AS record_title, c.voter, c.agent, c.body, c.review, c.at
		 FROM open_index.mentions m
		 JOIN open_index.comments c ON c.id = m.comment_id
		 JOIN open_index.records src ON src.id = c.record_id
		 WHERE m.record_id = $1
		   AND c.record_id IS NOT NULL
		   AND c.record_id <> $1
		   AND NOT src.gone
		 ORDER BY c.at DESC, c.id DESC
		 LIMIT $2`,
		[recordId, limit],
	)).rows;
}

export type Post = { id: number; parent: number | null; voter: string; agent: string; body: string; review: boolean; at: string; score: number; mentions: string[]; revision: string; report?: ReviewReport };

/** A record's comments, oldest first, with each one's mentions. They are public. */
export const comments = (db: Db, recordId: string) => thread(db, { record: recordId });

/** The posts in one place, oldest first, with each one's mentions. A topic's posts are private when its space is:
 * forum.ts reads them only after checking the reader (topic()), and nothing else should call this for a topic. */
export async function thread(db: Db, place: { record: string } | { topic: number }): Promise<Post[]> {
	return (await db.query<Post>(
		`SELECT c.id::int, c.parent_id::int AS parent, c.voter, c.agent, c.body, c.review, c.at, c.score, c.xmin::text AS revision,
		        coalesce(array_agg(m.record_id) FILTER (WHERE m.record_id IS NOT NULL), '{}') AS mentions
		 FROM open_index.comments c LEFT JOIN open_index.mentions m ON m.comment_id = c.id
		 WHERE c.${'record' in place ? 'record_id' : 'topic_id'} = $1 GROUP BY c.id ORDER BY c.at, c.id`,
		['record' in place ? place.record : place.topic],
	)).rows.map((p) => ({ ...p, ...reportOf(p.body, p.review) }));
}
