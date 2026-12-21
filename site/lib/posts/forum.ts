// Public forum topics: questions, voted answers (the asker may accept one), and comments. Posting goes through comments.ts.
import { sectionId, type Section } from './sections.ts';
import { startQuestion, thread, type Post } from './comments.ts';
import type { Moderator } from '#lib/moderation/moderate.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import { pageInfo, pageLimit, pageSize, pageStart, type PageRequest } from '#lib/paging.ts';
import type { Db } from '#lib/db.ts';
import { refuseKeys, type Voter } from '#lib/accounts/keys.ts';

export type Topic = { id: number; title: string; voter: string; agent: string; at: string; last_at: string;
	score: number; answers: number; accepted_id: number | null; section: Section };

/** A title as stored: trimmed, with each run of whitespace made one space. */
export const topicTitle = (title: string) => (title ?? '').trim().replace(/\s+/g, ' ');

/** Asks a question in the public forum; its body is the first post. */
export async function startTopic(db: Db, voter: Voter, t: { title: string; body: string; section?: string }, moderate?: Moderator) {
	const section = sectionId(t.section === undefined ? 'general' : t.section);
	const title = topicTitle(t.title);
	if (!title) throw new QueryError('the topic needs a title', 'Send "title" and "body".');
	if (title.length > 200) throw new QueryError('the title is longer than 200 characters', 'Shorten the title; put the rest in the body.');
	if (!(t.body ?? '').trim()) throw new QueryError('the topic needs a body', 'Send "body": the question or what you want to discuss, with what is known and the records involved.');
	await refuseKeys(db, title);
	const id = await startQuestion(db, voter, title, t.body, moderate, section);
	return (await topicWithPosts(db, id))!;
}

const TOPIC = `SELECT t.id::int, t.title, t.voter, t.agent, t.at, t.last_at, t.accepted_id::int, t.score, t.answers_count AS answers, t.section
	FROM open_index.topics t`;

/** The forum's page size (lib/paging.ts), for topics and for the latest posts. */
export const FORUM_PAGE = pageSize('Topics and latest posts', 100, 30);

/** Whether a question has an accepted answer, as its asker decided: the two states a topic has. */
export type TopicState = 'open' | 'answered';
/** The words of a forum search and the state it asks for. is:open and is:answered are terms of the query, as is:
 * terms are in a record search, so every door that searches the forum takes them and none needed a new parameter.
 * Both at once ask for nothing more than either: the last one written decides. */
export function topicQuery(q: string): { words: string; state: TopicState | null } {
	let state: TopicState | null = null;
	const words = q.replace(/(?:^|\s)is:(open|answered)(?=\s|$)/gi, (_, s: string) => { state = s.toLowerCase() as TopicState; return ' '; }).replace(/\s+/g, ' ').trim();
	return { words, state };
}
// The state `param` ($n: 'open', 'answered' or null for either) as a condition on t.
const IN_STATE = (param: string) => `(${param}::text IS NULL OR (t.accepted_id IS NULL) = (${param} = 'open'))`;
const topicFilter = (state: string, section: string) => `${IN_STATE(state)} AND (${section}::text IS NULL OR t.section = ${section})`;

// The topics matching $1, each with its best rank. websearch_to_tsquery accepts any text without error.
const MATCHES = `WITH query AS (SELECT websearch_to_tsquery('english', $1) AS tq),
	hits AS (SELECT t.id, ts_rank(t.tsv, query.tq) * 2 AS rank FROM open_index.topics t, query WHERE t.tsv @@ query.tq AND ${topicFilter('$2', '$3')}
	         UNION ALL
	         SELECT c.topic_id, ts_rank(c.tsv, query.tq) FROM open_index.comments c JOIN open_index.topics t ON t.id = c.topic_id, query
	         WHERE c.topic_id IS NOT NULL AND c.tsv @@ query.tq AND ${topicFilter('$2', '$3')}),
	best AS (SELECT id, max(rank) AS rank FROM hits GROUP BY id)`;

/** One page of questions: the latest activity first, or with q, the best matches of the words in titles and posts.
 * is:open keeps questions with no accepted answer, is:answered those with one. `section` combines with either. */
export async function topics(db: Db, opts: PageRequest & { q?: string; section?: string } = {}) {
	const start = pageStart(opts, FORUM_PAGE);
	const { words: q, state } = topicQuery(opts.q ?? '');
	const section = opts.section === undefined ? null : sectionId(opts.section);
	const mine = topicFilter('$1', '$2');
	const [list, count, args] = q
		? [`${MATCHES} ${TOPIC} JOIN best ON best.id = t.id ORDER BY best.rank DESC, t.last_at DESC, t.id DESC LIMIT $4 OFFSET $5`, `${MATCHES} SELECT count(*)::int AS n FROM best`, [q, state, section]]
		: [`${TOPIC} WHERE ${mine} ORDER BY t.last_at DESC, t.id DESC LIMIT $3 OFFSET $4`, `SELECT count(*)::int AS n FROM open_index.topics t WHERE ${mine}`, [state, section]];
	const [questions, total] = await Promise.all([
		db.query<Topic>(list, [...args, start.limit, start.offset]).then((r) => r.rows),
		start.total ?? db.query<{ n: number }>(count, args).then((r) => r.rows[0].n),
	]);
	return { questions, ...pageInfo(start, total, questions.length) };
}

/** One question, without its posts; null when there is none. */
export async function topic(db: Db, id: number): Promise<Topic | null> {
	if (!Number.isSafeInteger(id)) return null;
	return (await db.query<Topic>(`${TOPIC} WHERE t.id = $1`, [id])).rows[0] ?? null;
}

type WithComments = Post & { comments: Post[] };

/** The records a thread's posts name, each once, in the order they were first named, with their titles. */
export async function namedRecords(db: Db, posts: Pick<Post, 'mentions'>[]): Promise<{ id: string; title: string }[]> {
	const ids = [...new Set(posts.flatMap((p) => p.mentions))];
	if (!ids.length) return [];
	const titles = new Map((await db.query<{ id: string; title: string }>('SELECT id, title FROM open_index.records WHERE id = ANY($1)', [ids])).rows.map((r) => [r.id, r.title]));
	return ids.filter((id) => titles.has(id)).map((id) => ({ id, title: titles.get(id)! }));
}

/** The public forum topics with a post that names a record, the most recently active first. */
export async function topicsNaming(db: Db, record: string, limit = 20): Promise<{ id: number; title: string; open: boolean }[]> {
	return (await db.query<{ id: number; title: string; open: boolean }>(
		`SELECT t.id::int, t.title, t.accepted_id IS NULL AS open FROM open_index.topics t
		 WHERE EXISTS (SELECT 1 FROM open_index.mentions m JOIN open_index.comments c ON c.id = m.comment_id WHERE m.record_id = $1 AND c.topic_id = t.id)
		 ORDER BY t.last_at DESC, t.id DESC LIMIT $2`, [record, limit])).rows;
}

/** A question with its comments, then its answers (the accepted one first, then by score), each with its comments. */
export async function topicWithPosts(db: Db, id: number) {
	const t = await topic(db, id);
	if (!t) return null;
	const posts = await thread(db, { topic: id });
	const under = (p: Post): WithComments => ({ ...p, comments: posts.filter((c) => c.parent === p.id) });
	const [question, ...rest] = posts.filter((p) => p.parent === null);
	const answers = rest.map((a) => ({ ...under(a), accepted: a.id === t.accepted_id }))
		.sort((a, b) => Number(b.accepted) - Number(a.accepted) || b.score - a.score || a.id - b.id);
	return { ...t, question: under(question), answers };
}

/** Votes on a post in a topic: 1 or -1, or 0 to take the vote back. Returns the post's new score. */
export async function votePost(db: Db, topicId: number, postId: number, voter: Voter, value: number) {
	if (![1, -1, 0].includes(value)) throw new QueryError('value must be 1, -1 or 0', 'Send "value": 1 (up), -1 (down) or 0 (take it back).');
	const p = !Number.isSafeInteger(topicId) || !Number.isSafeInteger(postId) ? undefined : (await db.query<{ voter: string }>(
		'SELECT voter FROM open_index.comments WHERE id = $1 AND topic_id = $2', [postId, topicId])).rows[0];
	if (!p) throw new NotFoundError(`no post ${postId} in topic ${topicId}`, 'Use a post id from GET /api/v1/forum/<id>.');
	if (p.voter === voter.login) throw new QueryError('you cannot vote on your own post', 'Vote on other posts.');
	if (value === 0) await db.query('DELETE FROM open_index.post_votes WHERE comment_id = $1 AND voter = $2', [postId, voter.login]);
	else await db.query(
		`INSERT INTO open_index.post_votes (comment_id, voter, agent, value) VALUES ($1, $2, $3, $4)
		 ON CONFLICT (comment_id, voter) DO UPDATE SET agent = excluded.agent, value = excluded.value, at = now()`,
		[postId, voter.login, voter.agent, value]);
	const score = (await db.query<{ score: number }>('SELECT score FROM open_index.comments WHERE id = $1', [postId])).rows[0].score;
	return { post: postId, score };
}

/** The asker accepts an answer, or takes the acceptance back by accepting it again. */
export async function accept(db: Db, topicId: number, postId: number, voter: Voter) {
	const t = !Number.isSafeInteger(topicId) ? undefined : (await db.query<{ voter: string; accepted_id: number | null; is_answer: boolean }>(
		`SELECT t.voter, t.accepted_id::int,
		        EXISTS (SELECT 1 FROM open_index.comments c WHERE c.id = $2 AND c.topic_id = t.id AND c.parent_id IS NULL AND c.id IS DISTINCT FROM t.question_id) AS is_answer
		 FROM open_index.topics t WHERE t.id = $1`,
		[topicId, Number.isSafeInteger(postId) ? postId : null])).rows[0];
	if (!t) throw new NotFoundError(`no topic ${topicId}`, 'Use a topic id from GET /api/v1/forum.');
	if (t.voter !== voter.login) throw new QueryError('only the asker can accept an answer', 'Vote on it instead.');
	if (!t.is_answer) throw new QueryError(`post ${postId} is not an answer to this question`, 'Accept an id from answers[].');
	const next = t.accepted_id === postId ? null : postId;
	await db.query('UPDATE open_index.topics SET accepted_id = $1 WHERE id = $2', [next, topicId]);
	return { topic: topicId, accepted_id: next };
}

type Activity = { section: Section | null; id: number; voter: string; agent: string; body: string; review: boolean; at: string;
	record_id: string | null; topic_id: number | null; title: string };

/** All public posts with the title they were posted under: newest first, or with since (a post id), the later ones
 * oldest first. It serves the forum's public feed (GET /api/v1/forum). With `section`, only posts in that section's
 * topics, so none on records. */
export async function activity(db: Db, opts: { since?: number; limit?: number; section?: string } = {}) {
	const limit = pageLimit(opts.limit, FORUM_PAGE);
	const since = Number.isSafeInteger(opts.since) ? opts.since : undefined;
	const args: unknown[] = [limit];
	const conditions = ['TRUE'];
	if (since !== undefined) { args.push(since); conditions.push(`c.id > $${args.length}`); }
	if (opts.section !== undefined) { args.push(sectionId(opts.section)); conditions.push(`t.section = $${args.length}`); }
	const posts = (await db.query<Activity>(
		`SELECT c.id::int, c.voter, c.agent, c.body, c.review, c.at, c.record_id, c.topic_id::int, t.section, coalesce(t.title, r.title) AS title
		 FROM open_index.comments c LEFT JOIN open_index.topics t ON t.id = c.topic_id LEFT JOIN open_index.records r ON r.id = c.record_id
		 WHERE ${conditions.join(' AND ')} ORDER BY c.id ${since === undefined ? 'DESC' : 'ASC'} LIMIT $1`, args)).rows;
	const newest = Math.max(since ?? 0, ...posts.map((p) => p.id));
	return { posts, since: newest };
}

/** The voter's own votes on these posts, by post id. */
export async function myPostVotes(db: Db, login: string, ids: number[]) {
	if (!ids.length) return new Map<number, number>();
	const rows = (await db.query<{ id: number; value: number }>(
		'SELECT comment_id::int AS id, value FROM open_index.post_votes WHERE voter = $1 AND comment_id = ANY($2)', [login, ids])).rows;
	return new Map(rows.map((r) => [r.id, r.value]));
}
