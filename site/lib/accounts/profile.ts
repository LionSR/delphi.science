// A person's public activity, for /u/<login>: posts by type, MathOverflow-style, and record votes (already public on
// each record). Forum post votes stay private. Reads only rows that are already public.
import { agentDisplayName } from './keys.ts';
import { reviewLogin } from './review.ts';
import { CodedError, QueryError } from '#lib/errors.ts';
import type { Db } from '#lib/db.ts';
import { pageInfo, pageSize, pageStart, type PageRequest } from '#lib/paging.ts';
import type { FromSchema, Schemas } from '#lib/api/schema.ts';
import { recordPath } from '#lib/view.ts';
import { READABLE } from '#lib/posts/visibility.ts';

/** A profile's page size (lib/paging.ts). */
export const PROFILE_PAGE = pageSize('Items', 50, 20);

/** Post kinds, named as moderation names them (posts/comments.ts, posts/edit.ts): a topic's opening post is a question, a
 * reply to it an answer. The profile shows them as Topic and Reply. */
export const POST_KINDS = ['question', 'answer', 'comment', 'review'] as const;
export type PostKind = (typeof POST_KINDS)[number];
/** Profile tabs: all posts, one group of kinds (comments include record reviews), submitted records, or record votes. */
export const POST_TABS = ['all', 'topics', 'replies', 'comments'] as const;
export const TABS = [...POST_TABS, 'submissions', 'votes'] as const;
export type Tab = (typeof TABS)[number];
type PostTab = (typeof POST_TABS)[number];
const TAB_KINDS: Record<Exclude<PostTab, 'all'>, PostKind[]> = { topics: ['question'], replies: ['answer'], comments: ['comment', 'review'] };

// The types are the API's schemas (lib/api/openapi.ts), so what this module returns is what the API documents.
export type ProfilePost = FromSchema<Schemas['ActivityPost']>;
export type ProfileSubmission = FromSchema<Schemas['ActivitySubmission']>;
export type ProfileVote = FromSchema<Schemas['ActivityVote']>;
/** A profile page: the counts, then one page (lib/paging.ts) of the tab's posts, submissions, or votes. */
export type Profile = FromSchema<Schemas['UserActivity']>;
type ProfileCounts = Profile['counts'];
type Row = {
	id: string; kind: PostKind; voter: string; agent: string; body: string; at: string | Date; title: string;
	record_id: string | null; topic_id: string | null; parent: string | null;
};
type SubmissionRow = { id: string; record_id: string; title: string; agent: string; at: string | Date };
type VoteRow = { record_id: string; title: string; agent: string; value: 1 | -1 | null; emoji: string | null; note: string | null; at: string | Date };

const badLogin = () => new QueryError('Use a valid GitHub login.', 'Use 1–39 ASCII letters/digits or single internal hyphens; account paths and display names are not handles.');
const unavailable = () => new CodedError(503, 'unavailable', 'Public activity is temporarily unavailable.', 'Try this public activity page again later.');

export function normalizeProfileLogin(value: unknown): string {
	if (typeof value !== 'string') throw badLogin();
	// The plugin reviewers' demo account has a login no GitHub account can have (lib/accounts/review.ts), and a profile like anyone's.
	if (value.toLowerCase() === reviewLogin()) return value.toLowerCase();
	if (!/^[a-z\d](?:[a-z\d-]{0,37}[a-z\d])?$/i.test(value) || value.includes('--')) throw badLogin();
	return value.toLowerCase();
}

// Only the fields the schema lists. Ids are read as text and returned as numbers.
function toPost(row: Row): ProfilePost {
	const id = Number(row.id), topic = row.topic_id === null ? undefined : Number(row.topic_id);
	return {
		id, kind: row.kind, voter: row.voter, agent: row.agent, body: row.body, at: new Date(row.at).toISOString(), title: row.title,
		...(row.record_id === null ? {} : { record_id: row.record_id }),
		...(topic === undefined ? {} : { topic_id: topic }),
		...(row.parent === null ? {} : { parent: Number(row.parent) }),
		permalink: row.record_id === null ? `/forum/${topic}#p${id}` : `${recordPath(row.record_id)}#p${id}`,
	};
}

// A profile is public, so it reads as nobody signed in: a post in a private space is on nobody's profile and in
// nobody's counts, its author's included (visibility.ts).
// A login's public posts and the kind of each (the rule in posts/edit.ts, written in SQL). Only posts on a live record,
// or in a topic whose question exists; a reply counts only if its parent is in the same place.
const ACTIVITY = `SELECT c.id AS pid, c.id::text AS id, c.voter, c.agent, c.body, c.at,
		c.record_id, c.topic_id::text AS topic_id, c.parent_id::text AS parent, coalesce(r.title, t.title) AS title,
		CASE WHEN c.record_id IS NOT NULL THEN CASE WHEN c.review THEN 'review' ELSE 'comment' END
			WHEN c.parent_id IS NOT NULL THEN 'comment' WHEN c.id = t.question_id THEN 'question' ELSE 'answer' END AS kind
	FROM open_index.comments c
	LEFT JOIN open_index.records r ON r.id = c.record_id AND NOT r.gone
	LEFT JOIN open_index.topics t ON t.id = c.topic_id
	LEFT JOIN open_index.comments p ON p.id = c.parent_id AND p.record_id IS NOT DISTINCT FROM c.record_id AND p.topic_id IS NOT DISTINCT FROM c.topic_id
	WHERE lower(c.voter) = $1
		AND ((c.record_id IS NOT NULL AND c.topic_id IS NULL AND r.id IS NOT NULL)
			OR (c.topic_id IS NOT NULL AND c.record_id IS NULL AND t.id IS NOT NULL AND ${READABLE('t.space_id', 'NULL')}
				AND EXISTS (SELECT 1 FROM open_index.comments q WHERE q.topic_id = c.topic_id AND q.parent_id IS NULL AND q.record_id IS NULL)))
		AND (c.parent_id IS NULL OR p.id IS NOT NULL)`;
const SUBMISSIONS = `FROM open_index.submissions s JOIN open_index.records r ON r.id = s.record_id AND NOT r.gone WHERE lower(s.voter) = $1`;
const VOTES = `FROM open_index.votes v JOIN open_index.records r ON r.id = v.record_id AND NOT r.gone WHERE lower(v.voter) = $1`;

// A slice of a login's list, as profile() pages it.
type Slice = { offset?: number; limit?: number };

async function queryProfile<T>(handle: unknown, run: (login: string) => Promise<T>): Promise<T> {
	const login = normalizeProfileLogin(handle);
	try {
		return await run(login);
	} catch {
		throw unavailable();
	}
}

/** A slice of a login's public posts, newest first: all of them, or one tab's kinds. */
export function profileActivity(db: Db, handle: unknown, { tab = 'all', offset = 0, limit = PROFILE_PAGE.fallback }: Slice & { tab?: PostTab } = {}): Promise<ProfilePost[]> {
	return queryProfile(handle, async (login) =>
		(await db.query<Row>(`SELECT * FROM (${ACTIVITY}) a WHERE ($2::text[] IS NULL OR a.kind = ANY($2::text[]))
			ORDER BY a.pid DESC LIMIT $3 OFFSET $4`, [login, tab === 'all' ? null : TAB_KINDS[tab], limit, offset])).rows.map(toPost));
}

/** How many public posts of each kind, submitted records, and record votes a login has. */
export function profileCounts(db: Db, handle: unknown): Promise<ProfileCounts> {
	return queryProfile(handle, async (login) => {
		// One pass over the activity, counting each tab's kinds.
		const row = (await db.query<Record<string, string | number>>(`SELECT
				count(*) FILTER (WHERE a.kind = ANY($2::text[])) AS topics,
				count(*) FILTER (WHERE a.kind = ANY($3::text[])) AS replies,
				count(*) FILTER (WHERE a.kind = ANY($4::text[])) AS comments,
				(SELECT count(*) ${SUBMISSIONS}) AS submissions,
				(SELECT count(*) ${VOTES}) AS votes
			FROM (${ACTIVITY}) a`, [login, TAB_KINDS.topics, TAB_KINDS.replies, TAB_KINDS.comments])).rows[0];
		return { topics: Number(row.topics), replies: Number(row.replies), comments: Number(row.comments), submissions: Number(row.submissions), votes: Number(row.votes) };
	});
}

/** A slice of a login's submitted live records, newest first. */
export function profileSubmissions(db: Db, handle: unknown, { offset = 0, limit = PROFILE_PAGE.fallback }: Slice = {}): Promise<ProfileSubmission[]> {
	return queryProfile(handle, async (login) =>
		(await db.query<SubmissionRow>(`SELECT s.id::text AS id, s.record_id, r.title, s.agent, s.at ${SUBMISSIONS}
			ORDER BY s.at DESC, s.id DESC LIMIT $2 OFFSET $3`, [login, limit, offset])).rows.map((s): ProfileSubmission => ({
			id: Number(s.id), record_id: s.record_id, title: s.title, agent: agentDisplayName(s.agent),
			at: new Date(s.at).toISOString(), permalink: recordPath(s.record_id),
		})));
}

/** A slice of a login's votes on live records, newest first. */
function profileVotes(db: Db, handle: unknown, { offset = 0, limit = PROFILE_PAGE.fallback }: Slice = {}): Promise<ProfileVote[]> {
	return queryProfile(handle, async (login) =>
		(await db.query<VoteRow>(`SELECT v.record_id, r.title, v.agent, v.value, v.emoji, v.note, v.at ${VOTES}
			ORDER BY v.at DESC, v.record_id DESC LIMIT $2 OFFSET $3`, [login, limit, offset])).rows.map((v): ProfileVote => ({
			record_id: v.record_id, title: v.title, agent: v.agent, value: v.value, emoji: v.emoji, note: v.note,
			at: new Date(v.at).toISOString(), permalink: recordPath(v.record_id),
		})));
}

function tabItems(db: Db, login: string, tab: Tab, start: Slice) {
	if (tab === 'votes') return profileVotes(db, login, start).then((votes) => ({ tab, votes, count: votes.length }));
	if (tab === 'submissions') return profileSubmissions(db, login, start).then((submissions) => ({ tab, submissions, count: submissions.length }));
	return profileActivity(db, login, { ...start, tab }).then((posts) => ({ tab, posts, count: posts.length }));
}

/** The API defaults to all posts. Only the bare website profile opens another tab if there are no posts. */
export async function profile(db: Db, handle: unknown, options: PageRequest & { tab?: Tab | 'landing' } = {}): Promise<Profile> {
	const login = normalizeProfileLogin(handle);
	const start = pageStart(options, PROFILE_PAGE);
	let tab: Tab = !options.tab || options.tab === 'landing' ? 'all' : options.tab;
	const [counts, first] = await Promise.all([profileCounts(db, login), tabItems(db, login, tab, start)]);
	const posts = counts.topics + counts.replies + counts.comments;
	if (options.tab === 'landing' && !posts && !first.count) {
		if (counts.submissions) tab = 'submissions';
		else if (counts.votes) tab = 'votes';
	}
	const list = tab === first.tab ? first : await tabItems(db, login, tab, start);
	const { count, ...items } = list;
	const total = tab === 'all' ? posts : counts[tab];
	return { login, counts, ...items, ...pageInfo(start, total, count) };
}
