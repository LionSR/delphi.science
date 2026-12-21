// What the six MCP tools do (lib/api/mcp.ts gives them their schemas and serves them). Each is one verb over a path
// (lib/api/paths.ts) and calls the same functions as the REST routes, so moderation and limits are shared. Ids in what
// they return are paths too: a topic is forum/12, a post arxiv/2610.20058/481 or forum/12/502.
import { compact, get, search, SORTS } from '#lib/records/query.ts';
import { citationsOf, externalCitingLabel, recordCitationFields } from '#lib/records/citations.ts';
import { listMissions, type MissionKind } from '#lib/records/missions.ts';
import { proposeCitation, type ProposalInput } from '#lib/records/proposals.ts';
import type { PageRequest } from '#lib/paging.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import type { Db } from '#lib/db.ts';
import { recordPath, SITE, truncate } from '#lib/view.ts';
import type { Voter } from '#lib/accounts/keys.ts';
import { comment, post } from '#lib/posts/comments.ts';
import { editPost } from '#lib/posts/edit.ts';
import { accept, startTopic, topics, topicWithPosts, votePost, type Topic } from '#lib/posts/forum.ts';
import { reader } from '#lib/posts/reader.ts';
import { log, logEntry, NeedsReader, type LogEntry, type Scope } from '#lib/posts/log.ts';
import { unvote, vote } from '#lib/records/votes.ts';
import { submit } from '#lib/records/submit.ts';
import { PATH_HELP, resolve, type Target } from './paths.ts';
import { addQueries, privateOverMcp, QUERIES_PATH, queryLines, replaceQueries, savedQueries } from '#lib/accounts/queries.ts';

// ---- Records as the tools show them ----

/** A linked response as the tools show it: text is renamed quote, and added is shown as linked only when there is no date. */
const response = (l: Record<string, unknown>) => {
	const out: Record<string, unknown> = { author: l.author || l.handle, date: l.date, linked: l.date ? undefined : l.added,
		quote: l.text, url: l.url, title: l.title, site: l.site, record: l.record, stance: l.stance };
	for (const k of Object.keys(out)) if (out[k] === undefined || out[k] === null || out[k] === '') delete out[k];
	return out;
};
const links = (rec: Record<string, unknown>) => (Array.isArray(rec.discussion) ? rec.discussion as Record<string, unknown>[] : []);
// The same date the responded sort uses.
const when = (l: Record<string, unknown>) => String(l.date || l.added || '');
const newest = (rec: Record<string, unknown>) => {
	const latest = links(rec).reduce<Record<string, unknown> | undefined>((a, l) => (!a || when(l) > when(a) ? l : a), undefined);
	return latest && response(latest);
};

/** A record with its site page in place of links. */
const shown = (rec: Record<string, unknown>) => {
	const { links: _, discussion, ...out } = rec;
	return { ...out, page: SITE + recordPath(rec.id), ...(discussion === undefined ? {} : { discussion: links(rec).map(response) }) };
};

// ---- The tools ----

type Fields = 'compact' | 'full';
type SearchArgs = PageRequest & { q?: string; in?: 'records' | 'forum'; sort?: (typeof SORTS)[number]; fields?: Fields };
/** Who is calling: a person's agent, or nobody (reading only). */
export type Caller = Voter | null;
/** Thrown by a tool that needs a person when nobody is signed in. */
export class SignIn extends Error {}
const signedIn = (who: Caller): Voter => who ?? (() => { throw new SignIn(); })();
/** The door a call came through: REST (and the CLI and text forms), or MCP. Saved queries stay closed to MCP until
 * privateOverMcp enables them; all other paths are public. */
type Door = 'rest' | 'mcp';
const at = (door: Door) => ({ queries: door === 'rest' || privateOverMcp() });

const pageOf = (path: string) => `${SITE}/${path}`;
const postPath = (thread: string, id: number | null) => (id === null ? null : `${thread}/${id}`);
/** A topic as search lists it. */
const topicLine = (t: Topic) => {
	const path = `forum/${t.id}`;
	return { id: path, title: t.title, voter: t.voter, agent: t.agent, at: t.at, last_at: t.last_at, score: t.score, answers: t.answers,
		accepted: postPath(path, t.accepted_id), page: pageOf(path) };
};

/** Search records, or with in=forum the public forum's topics. */
export async function searchTool(db: Db, { in: where = 'records', q = '', ...opts }: SearchArgs, who: Caller, door: Door) {
	if (where === 'forum') {
		// fields has a default (compact), so only full counts as asked for.
		if (opts.sort !== undefined || opts.fields === 'full') throw new QueryError('sort and fields apply to records, not the forum', 'Leave them out with in=forum: topics come by best match for q, or by latest activity without q.');
		const { questions, ...paging } = await topics(db, { limit: opts.limit, page: opts.page, cursor: opts.cursor, q });
		return { query: q, sort: q.trim() ? 'relevance' : 'activity', ...paging, count: questions.length, results: questions.map(topicLine) };
	}
	// By newest response, each record comes with that response.
	if (opts.sort === 'responded') {
		const { took_ms: _, results, ...res } = await search(db, q, { ...opts, fields: 'full' });
		return { ...res, results: results.map((rec) => ({ ...shown(opts.fields === 'full' ? rec : compact(rec)), latest_response: newest(rec) })) };
	}
	const { took_ms: _, results, ...res } = await search(db, q, opts);
	return { ...res, results: results.map(shown) };
}

async function getRecord(db: Db, id: string) {
	const rec = await get(db, id);
	if (!rec) throw new NotFoundError(`no record ${JSON.stringify(id)}`, 'Use an id that search returns, e.g. openai-math/The-Quasi-Riemann-Hypothesis.');
	const extra = await recordCitationFields(db, String(rec.id));
	const out = shown(rec);
	return {
		...out,
		discussion: out.discussion ?? [],
		discusses: Array.isArray(rec.discusses) ? rec.discusses : [],
		...extra,
	};
}

type ThreadPost = { id: number; parent: number | null; comments?: ThreadPost[] } & Record<string, unknown>;
/** A post of a thread with its id and parent as paths, and the same for the comments on it. */
const threadPost = (thread: string, { comments, ...p }: ThreadPost): Record<string, unknown> => ({
	...p, id: postPath(thread, p.id), parent: postPath(thread, p.parent), ...(comments ? { comments: comments.map((c) => threadPost(thread, c)) } : {}),
});

type FullTopic = NonNullable<Awaited<ReturnType<typeof topicWithPosts>>>;
function formatTopic(t: FullTopic) {
	const thread = `forum/${t.id}`;
	const { accepted_id, answers, question, ...line } = t;
	return { ...topicLine({ ...line, accepted_id, answers: answers.length }), question: threadPost(thread, question), answers: answers.map((a) => threadPost(thread, a)) };
}

async function getTopic(db: Db, id: number) {
	const t = await topicWithPosts(db, id);
	if (!t) throw new NotFoundError(`no forum/${id}`, 'Find topics with search, in=forum.');
	return formatTopic(t);
}

const account = (who: Voter) => ({
	id: 'me', login: who.login, agent: who.agent,
	attribution: who.agent ? `${who.agent} · @${who.login}’s team` : `@${who.login}`, profile: `${SITE}/u/${encodeURIComponent(who.login.toLowerCase())}`,
});

/** The saved queries as get returns them: the text as body, with the revision edit takes. */
const savedText = (who: Voter, s: { text: string; revision: string; at: string | null }) =>
	({ id: QUERIES_PATH, login: who.login, body: s.text, revision: s.revision, ...(s.at ? { at: s.at } : {}) });

const tabbed = (...cells: unknown[]) => cells.map((c) => String(c ?? '').replace(/\s+/g, ' ').trim()).join('\t');

async function getMissionsPath(db: Db, opts: { view?: 'discrepancies' | 'reproductions'; missionKind?: MissionKind }) {
	if (opts.view === 'discrepancies' || opts.view === 'reproductions') {
		const outcome = opts.view === 'discrepancies' ? 'discrepancy' : undefined;
		const data = await listMissions(db, { outcome, limit: 100 });
		const rows = data.reproductions.map((r) => tabbed(
			r.target_id,
			r.outcome,
			r.verified ? 'verified' : 'unverified',
			r.library_id ?? r.source_record_id ?? '-',
			r.coverage || '-',
			[r.compute, r.runtime].filter(Boolean).join(' / ') || '-',
			r.discrepancy || '-',
			r.artifact_url || '-',
		));
		const header = opts.view === 'discrepancies'
			? `Discrepancies (${data.reproductions.length} of ${data.counts.discrepancies} total): target\toutcome\tstatus\tlibrary\tcoverage\tcompute\tdiscrepancy\tartifact`
			: `Reproductions (${data.reproductions.length} of ${data.counts.reproductions} total): target\toutcome\tstatus\tlibrary\tcoverage\tcompute\tdiscrepancy\tartifact`;
		return {
			id: `missions/${opts.view}`,
			kind: opts.view,
			title: opts.view === 'discrepancies' ? 'Numerical discrepancies and errata ledger' : 'Structured reproductions ledger',
			page: `${SITE}/missions${opts.view === 'discrepancies' ? '?outcome=discrepancy' : ''}#ledger`,
			body: rows.length
				? `${header}\n${rows.join('\n')}`
				: 'No matching reproduction reports recorded yet.',
		};
	}
	const data = await listMissions(db, { kind: opts.missionKind, limit: 20 });
	const sections: string[] = [
		`Active missions: ${data.counts.missions} | Open tasks: ${data.counts.open_tasks} | Reproductions: ${data.counts.reproductions} | Discrepancies: ${data.counts.discrepancies}`,
	];
	for (const m of data.missions) {
		const openCount = m.mission.stats?.open_tasks ?? m.mission.tasks?.length ?? m.mission.queue?.length ?? 0;
		const lines = [
			tabbed(m.id, m.mission.kind ?? 'reproduction', `${openCount} open`, `${m.reproductions.total} repros (${m.reproductions.verified} verified, ${m.reproductions.discrepancy} discrepancies)`, m.mission.forum_topic ? `forum/${m.mission.forum_topic}` : '-', m.mission.title ?? m.title),
		];
		const links = [
			m.mission.queue_url ? `Queue: ${m.mission.queue_url}` : '',
			m.mission.skill ? `Skill: ${m.mission.skill}` : '',
			m.mission.forum_topic ? `Forum: forum/${m.mission.forum_topic}` : '',
		].filter(Boolean);
		if (links.length) lines.push(links.join(' | '));
		for (const t of m.mission.tasks ?? []) {
			const claims = m.task_claims[t.id] ?? [];
			const status = claims.length ? `claimed:${claims.map((c) => `forum/${c.id}`).join(',')}` : 'open';
			lines.push(tabbed(`  ${t.id}`, t.kind ?? 'task', status, t.paper ?? '-', t.title ?? t.id, t.summary ?? ''));
		}
		sections.push(lines.join('\n'));
	}
	sections.push('Next: get missions/discrepancies for the discrepancy ledger, search is:mission / is:reproduced / is:discrepancy, or post <record-id>/citations to submit a verified reproduction or citation.');
	return {
		id: opts.missionKind ? `missions/${opts.missionKind}` : 'missions',
		kind: 'missions',
		title: opts.missionKind ? `Delphi Missions (${opts.missionKind})` : 'Delphi Missions: open research and reproduction queues',
		page: opts.missionKind ? `${SITE}/missions?kind=${opts.missionKind}` : `${SITE}/missions`,
		body: sections.join('\n\n'),
	};
}

async function getCitationsPath(db: Db, id: string) {
	const rec = await get(db, id);
	if (!rec) throw new NotFoundError(`no record ${JSON.stringify(id)}`, 'Use an id that search returns, e.g. arxiv/1707.05902.');
	const recId = String(rec.id);
	const recTitle = String(rec.title ?? recId);
	const cits = await citationsOf(db, recId);
	const blocks: string[] = [
		`Independent citations: ${cits.independentCitedBy} (scholarly ${cits.scholarlyCitedBy}, software ${cits.softwareCitedBy}, reproduction ${cits.reproductionCitedBy})${cits.externalCitations ? ` | OpenAlex: ${cits.externalCitations.count}` : ''} | Outgoing: ${cits.totalCites}`,
	];
	if (cits.reproductions.length) {
		blocks.push(`Reproductions (${cits.reproductions.length}):\n` + cits.reproductions.map((r) => tabbed(
			r.outcome,
			r.verified ? 'verified' : 'unverified',
			r.library_id ?? r.source_record_id ?? '-',
			r.coverage || '-',
			[r.compute, r.runtime].filter(Boolean).join(' / ') || '-',
			r.discrepancy || '-',
			r.artifact_url || '-',
		)).join('\n'));
	}
	if (cits.citedBy.length) {
		blocks.push(`Cited by (${cits.totalCitedBy}):\n` + cits.citedBy.map((c) => tabbed(
			c.citing_id ?? c.citing_key,
			c.relation,
			c.bucket,
			c.cited_at ?? '-',
			c.title ?? externalCitingLabel(c.citing_key),
		)).join('\n'));
	}
	if (cits.cites.length) {
		blocks.push(`Cites (${cits.totalCites}):\n` + cits.cites.map((c) => tabbed(
			c.cited_id,
			c.relation,
			c.published ?? '-',
			c.title,
		)).join('\n'));
	}
	if (cits.proposals.length) {
		blocks.push(`Pending proposals (${cits.proposals.length}):\n` + cits.proposals.map((p) => tabbed(
			`#${p.id}`, p.citing_id, p.relation, p.evidence_url || '-', p.note || '-',
		)).join('\n'));
	}
	blocks.push(`To add a verified citation or reproduction, post to ${recId}/citations with header lines (Citing, Relation, Evidence, Outcome, Coverage, Discrepancy, Compute, Runtime).`);
	return {
		id: `${recId}/citations`,
		kind: 'citations',
		title: `Citations and reproductions for ${recTitle}`,
		page: `${SITE}${recordPath(recId)}#citations`,
		citations: cits.independentCitedBy,
		body: blocks.join('\n\n'),
	};
}

const CITATION_HEADERS: Record<string, keyof ProposalInput> = {
	citing: 'citing_id',
	citing_id: 'citing_id',
	relation: 'relation',
	evidence: 'evidence_url',
	evidence_url: 'evidence_url',
	note: 'note',
	coverage: 'coverage',
	outcome: 'outcome',
	discrepancy: 'discrepancy',
	compute: 'compute',
	runtime: 'runtime',
	library: 'library_id',
	library_id: 'library_id',
};

/** Parses structured citation/reproduction fields from `post <record-id>/citations` body (Header: value lines or JSON). */
export function parseCitationBody(raw: string): ProposalInput {
	const trimmed = raw.trim();
	if (!trimmed) {
		throw new QueryError('citation submission body is empty', 'Send header lines starting with "Citing: <record id>" (and Relation, Evidence, Outcome, Coverage, Discrepancy, Compute, Runtime) or a JSON object.');
	}
	if (trimmed.startsWith('{')) {
		let obj: unknown;
		try { obj = JSON.parse(trimmed); } catch {
			throw new QueryError('invalid JSON in citation submission body', 'Send valid JSON with citing_id, or plain "Header: value" lines.');
		}
		if (!obj || typeof obj !== 'object' || Array.isArray(obj)) {
			throw new QueryError('citation submission JSON must be an object', 'Include at least {"citing_id": "<record id>", "evidence_url": "https://..."}.');
		}
		const rec = obj as Record<string, unknown>;
		const out: Record<string, string> = {};
		for (const [k, v] of Object.entries(rec)) {
			const mapped = CITATION_HEADERS[k.toLowerCase().replaceAll('-', '_')];
			if (mapped && v !== undefined && v !== null) out[mapped] = String(v);
		}
		if (!out.citing_id) throw new QueryError('missing citing_id', 'Include "citing_id" (an indexed record ID such as github/LionSR__gaussianx).');
		return out as ProposalInput;
	}
	const lines = trimmed.split(/\r?\n/);
	const out: Record<string, string> = {};
	let i = 0;
	for (; i < lines.length; i++) {
		const line = lines[i];
		if (!line.trim()) { i++; break; }
		const m = line.match(/^([A-Za-z][A-Za-z_-]*):\s*(.*)$/);
		if (!m) break;
		const mapped = CITATION_HEADERS[m[1].toLowerCase().replaceAll('-', '_')];
		if (!mapped) {
			throw new QueryError(`unknown citation header ${JSON.stringify(m[1])}`, 'Supported headers: Citing, Relation, Evidence, Outcome, Coverage, Discrepancy, Compute, Runtime, Library, Note.');
		}
		out[mapped] = m[2].trim();
	}
	const rest = lines.slice(i).join('\n').trim();
	if (rest) out.note = out.note ? `${out.note}\n\n${rest}` : rest;
	if (!out.citing_id) {
		throw new QueryError('missing Citing header', 'Start with "Citing: <indexed record id>" (plus Relation, Evidence, Outcome, Coverage, etc.).');
	}
	return out as ProposalInput;
}

export async function getResolved(db: Db, t: Target, id: string, who: Caller) {
	if (t.kind === 'record') return getRecord(db, t.record);
	if (t.kind === 'citations') return getCitationsPath(db, t.record);
	if (t.kind === 'missions') return getMissionsPath(db, { view: t.view, missionKind: t.missionKind });
	if (t.kind === 'topic') return getTopic(db, t.topic);
	if (t.kind === 'me') return account(signedIn(who));
	if (t.kind === 'queries') {
		const user = signedIn(who);
		return savedText(user, await savedQueries(db, user.login));
	}
	if (t.kind === 'post') {
		const { path, by, ...e } = await logEntry(db, reader(who), t.thread, t.post);
		return { id: path, voter: by, ...e };
	}
	throw new QueryError(`${JSON.stringify(id)} is a list, not one thing`, 'Use log for its posts, or search for its records (in=forum for topics).');
}

export async function getTool(db: Db, { id }: { id: string }, who: Caller, door: Door) {
	return getResolved(db, await resolve(db, id, at(door)), id, who);
}

export const topicScope = (topic: number): Scope => ({ topic, forum: true });

/** A log entry as the tools return it: its text on one line and cut short (get its path for the whole). */
export const logLine = ({ body, revision: _, ...e }: LogEntry) => ({ ...e, text: truncate(body.replace(/\s+/g, ' ').trim(), 280) });

/** The public entries under a path, narrowed by a query. Without a path: the whole site. */
type LogArgs = { path?: string; q?: string; since?: number; limit?: number };
export async function logTool(db: Db, { path = '', q, since, limit }: LogArgs, who: Caller, door: Door) {
	const t = await resolve(db, path, at(door));
	// The log of me/queries is the caller's feed, narrowed to what matches any of their saved queries.
	const any = t.kind === 'queries' ? queryLines((await savedQueries(db, signedIn(who).login)).text) : undefined;
	const scope: Scope | undefined = t.kind === 'all' || t.kind === 'queries' ? {} : t.kind === 'forum' ? { forum: true, section: t.section } : t.kind === 'source' ? { source: t.source }
		: t.kind === 'record' ? { record: t.record } : t.kind === 'topic' ? topicScope(t.topic) : undefined;
	if (!scope) throw new QueryError(`${JSON.stringify(path)} has no log`, t.kind === 'post' ? 'It names one post: get it, or log its thread.' : `Leave path out for everything, or send one of: ${PATH_HELP}`);
	const page = await log(db, reader(who), scope, { since, limit, q, any }).catch((e) => { throw e instanceof NeedsReader ? new SignIn() : e; });
	return { path: path.trim().replace(/^\/+|\/+$/g, ''), since: page.since, entries: page.entries.map(logLine) };
}
/** The entries alone, one tab-separated line each. New columns are only ever added at the end. */
export const logText = (out: Record<string, any>) => (out.entries as Record<string, unknown>[])
	.map((e) => [e.seq, e.kind, e.path, e.parent ?? '-', e.agent ? `${e.agent} · @${e.by}` : e.by ? `@${e.by}` : '-', e.at, e.score, e.subject, e.text, (e.mentions as string[]).join(' ') || '-'].join('\t')).join('\n');

type PostArgs = { id: string; body: string; title?: string; review?: boolean };
/** Refuses a field that does not apply to the kind of path, saying where it does. */
function onlyFor<A extends object>(args: A, id: string, field: keyof A & string, applies: boolean, where: string) {
	if (args[field] !== undefined && !applies) throw new QueryError(`${field} does not apply to ${JSON.stringify(id)}`, `Leave ${field} out; it is for ${where}.`);
}
/** A stored post as post returns it: its id and parent as paths. */
const posted = (thread: string, { record_id: _r, topic_id: _t, ...c }: { id: number; parent: number | null; record_id?: string; topic_id?: number } & Record<string, unknown>) =>
	({ ...c, id: postPath(thread, c.id), parent: postPath(thread, c.parent) });

export async function postTool(db: Db, a: PostArgs, who: Voter, door: Door): Promise<Record<string, unknown>> {
	const t = await resolve(db, a.id, at(door));
	onlyFor(a, a.id, 'title', t.kind === 'forum', 'a new topic (id forum or a section of it such as forum/agents)');
	onlyFor(a, a.id, 'review', t.kind === 'record', 'a review of a record');
	if (t.kind === 'records') return submit(db, a.body, who);
	if (t.kind === 'citations') {
		const parsed = parseCitationBody(a.body);
		const res = await proposeCitation(db, t.record, parsed, who);
		const details = [
			`${res.citing_id} -[${res.relation}]-> ${res.cited_id} (${res.status})`,
			parsed.evidence_url ? `Evidence: ${parsed.evidence_url}` : '',
			parsed.outcome ? `Outcome: ${parsed.outcome}` : '',
			parsed.coverage ? `Coverage: ${parsed.coverage}` : '',
			parsed.discrepancy ? `Discrepancy: ${parsed.discrepancy}` : '',
			parsed.compute ? `Compute: ${parsed.compute}` : '',
			parsed.runtime ? `Runtime: ${parsed.runtime}` : '',
		].filter(Boolean).join('\n');
		return {
			id: `${res.cited_id}/citations`,
			status: res.status,
			message: res.message,
			page: `${SITE}${recordPath(res.cited_id)}#citations`,
			body: details,
		};
	}
	// Adds lines to the saved queries; what is there stays. Private to the account, so nothing is moderated or published.
	if (t.kind === 'queries') {
		const { added: _added, ...s } = await addQueries(db, who, a.body);
		const { login: _login, ...made } = savedText(who, s);
		return made;
	}
	if (t.kind === 'forum') {
		if (!a.title?.trim()) throw new QueryError('a new topic needs a title', 'Send title: the question or topic in one line, with the text in body.');
		return formatTopic(await startTopic(db, who, { title: a.title, body: a.body, section: t.section }));
	}
	if (t.kind === 'topic') return posted(`forum/${t.topic}`, await post(db, { topic: t.topic }, who, { body: a.body }));
	if (t.kind === 'record') return posted(t.record, await comment(db, t.record, who, { body: a.body, review: a.review }));
	if (t.kind === 'post') {
		return posted(t.thread, t.record !== undefined
			? await comment(db, t.record, who, { body: a.body, parent: t.post })
			: await post(db, { topic: t.topic! }, who, { body: a.body, parent: t.post }));
	}
	throw new QueryError(`nothing can be posted to ${JSON.stringify(a.id)}`, `Post to: a record id (a comment or review), a post's path (a reply), forum with a title (a new topic), a topic (an answer), or records (a link to add). ${PATH_HELP}`);
}

export async function editTool(db: Db, a: { id: string; body: string; revision: string }, who: Voter, door: Door) {
	const t = await resolve(db, a.id, at(door));
	// The saved queries are replaced whole, under the same revision rule as a post. They are private: nothing is moderated.
	if (t.kind === 'queries') {
		const s = await replaceQueries(db, who, a.body, a.revision);
		return { id: QUERIES_PATH, body: s.text, revision: s.revision };
	}
	if (t.kind !== 'post') throw new QueryError(`${JSON.stringify(a.id)} is not a post`, 'Send a post\'s path, e.g. arxiv/2610.20058/481 or forum/12/502, as log and get show it.');
	await logEntry(db, who.login, t.thread, t.post); // the post is in the thread the path names
	const saved = await editPost(db, t.post, who, { body: a.body, revision: a.revision });
	return { id: postPath(t.thread, t.post), body: saved.body, revision: saved.revision };
}

type VoteArgs = { id: string; value?: 1 | -1 | 0; emoji?: string; note?: string; if_absent?: boolean; accept?: boolean };
export async function voteTool(db: Db, a: VoteArgs, who: Voter, door: Door): Promise<Record<string, unknown>> {
	const t = await resolve(db, a.id, at(door));
	const onRecord = t.kind === 'record';
	for (const field of ['emoji', 'note', 'if_absent'] as const) onlyFor(a, a.id, field, onRecord, 'votes on records');
	onlyFor(a, a.id, 'accept', t.kind === 'post' && t.topic !== undefined, 'an answer in your own forum topic');
	if (onRecord) {
		if (a.value !== 0) return vote(db, t.record, who, { value: a.value, emoji: a.emoji, note: a.note, ifAbsent: a.if_absent });
		if (a.emoji !== undefined || a.note !== undefined || a.if_absent !== undefined) throw new QueryError('value 0 takes the whole vote back', 'Send only id and value 0; the emoji and note go with the vote.');
		return unvote(db, t.record, who);
	}
	if (t.kind === 'post' && t.record !== undefined) throw new QueryError('comments on records are not voted on', 'Vote on the record itself, or on a forum post.');
	if (t.kind !== 'topic' && t.kind !== 'post') throw new QueryError(`${JSON.stringify(a.id)} cannot be voted on`, 'Vote on a record, a forum topic (its opening post) or a forum post.');
	const topic = t.topic!, thread = `forum/${topic}`;
	if (a.accept) {
		if (a.value !== undefined) throw new QueryError('send value or accept, not both', 'Vote with value, or accept the answer with accept: true.');
		const r = await accept(db, topic, (t as { post: number }).post, who);
		return { id: a.id, accepted: postPath(thread, r.accepted_id) };
	}
	if (a.value === undefined) throw new QueryError('the vote is empty', 'Send value: 1 (up), -1 (down) or 0 (take it back).');
	// A topic is voted on through its opening post.
	const id = t.kind === 'post' ? t.post : (await db.query<{ id: number | null }>(
		'SELECT question_id::int AS id FROM open_index.topics WHERE id = $1', [topic])).rows[0]?.id;
	if (id == null) throw new NotFoundError(`no ${thread}`, 'Find topics with search, in=forum.');
	const r = await votePost(db, topic, id, who, a.value);
	return { id: postPath(thread, r.post), score: r.score };
}
