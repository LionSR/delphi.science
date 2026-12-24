// What the six MCP tools do (lib/api/mcp.ts gives them their schemas and serves them). Each is one verb over a path
// (lib/api/paths.ts) and calls the same functions as the REST routes, so moderation and limits are shared. Ids in what
// they return are paths too: a topic is forum/12, a post arxiv/2610.20058/481 or forum/12/502.
//
// Spaces (lib/posts/spaces.ts) are the same verbs over ws paths. Every tool is given who is calling and passes it to
// whatever it reads, so a private space's topics and posts reach its members and nobody else; to anyone else its
// paths answer as paths that name nothing.
import { compact, get, getWithCitations, search, SORTS, type RecordWithCitations, type SearchOptions } from '#lib/records/query.ts';
import { citationsOf, externalCitingLabel, type ReproductionReport } from '#lib/records/citations.ts';
import {
	defaultMissionPrompt, discrepancyEntries, experimentalRealizationInfo, formalOutcome, formalVerificationInfo, listMissions, missionBySlug, missionPath, missionSection, missionTaskGroups, openTasks, scoreCode,
	type MissionKind, type MissionView,
} from '#lib/records/missions.ts';
import { firstTasks, isDone, nextStep, PROTOCOL_REPO, sizeText, taskStates, type TaskAnswer } from '#lib/records/reports.ts';
import { formatDuration, inferResponseType, listResponses, priorityClaims, responseStream, responseTypeInfo, type ResponseType } from '#lib/records/responses.ts';
import { RESPONSE_COLLECTIONS, responseCollectionBySlug } from '#lib/records/response-collections.ts';
import { proposeCitation, type ProposalInput } from '#lib/records/proposals.ts';
import type { PageRequest } from '#lib/paging.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import type { Db } from '#lib/db.ts';
import { recordPath, SITE, truncate } from '#lib/view.ts';
import type { Voter } from '#lib/accounts/keys.ts';
import { comment, post } from '#lib/posts/comments.ts';
import { editPost } from '#lib/posts/edit.ts';
import { accept, recordDiscussions, startTopic, topics, topicWithPosts, votePost, type Topic } from '#lib/posts/forum.ts';
import { addMember, createSpace, members, mySpaces, noSpace, removeMember, space as spaceOf, privateOverMcp, topicPath, type Member } from '#lib/posts/spaces.ts';
import { FORUM, READABLE, reader } from '#lib/posts/visibility.ts';
import { log, logEntry, NeedsReader, type LogEntry, type Scope } from '#lib/posts/log.ts';
import { unvote, vote } from '#lib/records/votes.ts';
import { submit } from '#lib/records/submit.ts';
import { PATH_HELP, resolve, SPACE_HELP, type Target } from './paths.ts';
import { addQueries, QUERIES_PATH, queryLines, replaceQueries, savedQueries } from '#lib/accounts/queries.ts';

// ---- Records as the tools show them ----

/** A linked response as the tools show it: text is renamed quote, and added is shown as linked only when there is no date. */
const response = (l: Record<string, unknown>) => {
	const out: Record<string, unknown> = { type: inferResponseType(l), author: l.author || l.handle, date: l.date, linked: l.date ? undefined : l.added,
		quote: l.text, url: l.url, title: l.title, site: l.site, record: l.record, stance: l.stance,
		duration: l.duration, views: l.views, likes: l.likes, series: l.series };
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

type SearchArgs = PageRequest & { q?: string; in?: 'records' | 'forum'; sort?: (typeof SORTS)[number]; fields?: SearchOptions['fields'] };
/** Who is calling: a person's agent, or nobody (reading only). */
export type Caller = Voter | null;
/** Thrown by a tool that needs a person when nobody is signed in. */
export class SignIn extends Error {}
const signedIn = (who: Caller): Voter => who ?? (() => { throw new SignIn(); })();
/** The door a call came through: the REST API (and with it the command line and the site's own text forms), or the MCP
 * server. They do the same things, but for one: while spaces are closed to MCP (privateOverMcp), an MCP caller finds
 * no ws path and reads public things only, whoever they are. */
type Door = 'rest' | 'mcp';
const open = (door: Door) => door === 'rest' || privateOverMcp();
/** How a path is read through this door. The saved queries (me/queries) are closed to MCP with spaces, by the same
 * switch: the reviewed descriptions of post and edit say public and moderated, and of get and log name neither path,
 * so both open in the one release that rewords them. */
const at = (door: Door) => ({ spaces: open(door), queries: open(door) });
/** Who reads through this door: the caller, or nobody while spaces are closed to it. */
const sees = (who: Caller, door: Door) => (open(door) ? reader(who) : null);

const pageOf = (path: string) => `${SITE}/${path}`;
const postPath = (thread: string, id: number | null) => (id === null ? null : `${thread}/${id}`);
/** A topic as search lists it. */
const topicLine = (t: Topic) => {
	const path = topicPath(t.space, t.id);
	return { id: path, title: t.title, voter: t.voter, agent: t.agent, at: t.at, last_at: t.last_at, score: t.score, answers: t.answers,
		accepted: postPath(path, t.accepted_id), page: pageOf(path) };
};

/** Search records, or with in=forum the topics the caller can read: the forum's, and for a member their spaces'. */
export async function searchTool(db: Db, { in: where = 'records', q = '', ...opts }: SearchArgs, who: Caller, door: Door) {
	if (where === 'forum') {
		if (opts.sort !== undefined || (opts.fields && opts.fields !== 'compact'))
			throw new QueryError(
				'sort and fields apply to records, not the forum',
				'Leave them out with in=forum: topics come by best match for q, or by latest activity without q.',
			);
		const { questions, ...paging } = await topics(db, sees(who, door), { limit: opts.limit, page: opts.page, cursor: opts.cursor, q });
		return { query: q, sort: q.trim() ? 'relevance' : 'activity', ...paging, count: questions.length, results: questions.map(topicLine) };
	}
	// Brief lists keep the response count and leave excerpts in get.
	if (opts.sort === 'responded' && opts.fields !== 'brief') {
		const { took_ms: _, results, ...res } = await search(db, q, { ...opts, fields: 'full' });
		return {
			...res,
			results: results.map((rec) => ({ ...shown(opts.fields === 'full' ? rec : compact(rec)), latest_response: newest(rec) })),
		};
	}
	// Only public record searches share ranking work across the site, REST and MCP.
	const find = process.env.NEXT_RUNTIME ? (await import('#lib/records/public.ts')).publicSearch : search.bind(null, db);
	const { took_ms: _, results, ...res } = await find(q, opts);
	return { ...res, results: results.map(shown) };
}

async function getRecord(db: Db, id: string, loaded?: RecordWithCitations) {
	const result = loaded ?? (await getWithCitations(db, id));
	if (!result)
		throw new NotFoundError(
			`no record ${JSON.stringify(id)}`,
			'Use an id that search returns, e.g. openai-math/The-Quasi-Riemann-Hypothesis.',
		);
	const { record: rec, extra } = result;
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
function formatTopic(t: FullTopic, space: string) {
	const thread = topicPath(space, t.id);
	const { accepted_id, answers, question, ...line } = t;
	return { ...topicLine({ ...line, accepted_id, answers: answers.length }), question: threadPost(thread, question), answers: answers.map((a) => threadPost(thread, a)) };
}

async function getTopic(db: Db, id: number, space: string, who: Caller) {
	const t = await topicWithPosts(db, id, reader(who), space);
	if (!t) throw new NotFoundError(`no ${topicPath(space, id)}`, 'Find topics with search, in=forum.');
	return formatTopic(t, space);
}

const account = (who: Voter) => ({
	id: 'me', login: who.login, agent: who.agent,
	attribution: who.agent ? `${who.agent} · @${who.login}’s team` : `@${who.login}`, profile: `${SITE}/u/${encodeURIComponent(who.login.toLowerCase())}`,
});

/** The saved queries as get returns them: the text as body, with the revision edit takes. */
const savedText = (who: Voter, s: { text: string; revision: string; at: string | null }) =>
	({ id: QUERIES_PATH, login: who.login, body: s.text, revision: s.revision, ...(s.at ? { at: s.at } : {}) });

// ---- Spaces as the tools show them ----
// The replies' schemas are fixed, so a space is shown with the fields a topic and a post already have, and its lists
// (your spaces, a space's topics, its members) are lines of text in body, tab-separated, one thing each.

const tabbed = (...cells: unknown[]) => cells.map((c) => String(c ?? '').replace(/\s+/g, ' ').trim()).join('\t');
const day = (at: unknown) => new Date(at as string).toISOString().slice(0, 10);
const memberLine = (space: string, m: Member) => tabbed(`ws/${space}/members/${m.login}`,
	m.creator ? 'creator' : m.accepted_at ? 'member' : 'invited', m.creator ? '' : `by @${m.invited_by}`, day(m.accepted_at ?? m.at), m.note);

async function getSpaces(db: Db, who: Voter) {
	const mine = await mySpaces(db, who.login);
	return { id: 'ws', kind: 'spaces', title: 'Your spaces and invitations', page: pageOf('ws'),
		body: mine.map((s) => tabbed(`ws/${s.id}`, s.accepted_at ? 'member' : `invited by @${s.invited_by}`, day(s.last_at), s.title, s.accepted_at ? '' : s.note)).join('\n')
			|| 'None yet. Post a title to ws to open one.' };
}

async function getSpace(db: Db, id: string, who: Caller) {
	const [s, people, list] = await Promise.all([spaceOf(db, id, reader(who)), members(db, id, reader(who)), topics(db, reader(who), { space: id, limit: 50 })]);
	if (!s || !people) throw noSpace(id);
	const lines = list.questions.map((t) => tabbed(topicPath(id, t.id), day(t.last_at), `${t.answers} ${t.answers === 1 ? 'reply' : 'replies'}`, t.title));
	return { id: `ws/${id}`, kind: 'space', title: s.title, voter: s.creator, agent: s.agent, at: s.at, last_at: s.last_at, page: pageOf(`ws/${id}`),
		authors: people.filter((m) => m.accepted_at).map((m) => m.login),
		body: [s.about, lines.length ? `Topics, the latest activity first (${list.total}):\n${lines.join('\n')}` : 'No topics yet. Post a title and text here to start one.'].filter(Boolean).join('\n\n') };
}

async function getMembers(db: Db, id: string, who: Caller, login?: string) {
	const [s, people] = await Promise.all([spaceOf(db, id, reader(who)), members(db, id, reader(who))]);
	if (!s || !people) {
		// A person invited reads their own invitation, and nothing else of the space.
		if (login === undefined || !who || login.toLowerCase() !== who.login.toLowerCase()) throw noSpace(id);
		const own = (await mySpaces(db, who.login)).find((m) => m.id === id);
		if (!own) throw noSpace(id);
		const path = `ws/${id}/members/${who.login.toLowerCase()}`;
		return { id: path, kind: 'invitation', title: own.title, voter: own.invited_by, agent: own.agent, at: own.at,
			body: `${tabbed(path, 'invited', `by @${own.invited_by}`, day(own.at), own.note)}\n\nTo accept, post your login to ws/${id}/members. To decline, vote 0 on this path.` };
	}
	if (login === undefined) {
		return { id: `ws/${id}/members`, kind: 'members', title: `Members of ${s.title}`, page: pageOf(`ws/${id}`),
			authors: people.filter((m) => m.accepted_at).map((m) => m.login), body: people.map((m) => memberLine(id, m)).join('\n') };
	}
	const m = people.find((x) => x.login === login.toLowerCase());
	if (!m) throw new NotFoundError(`no ws/${id}/members/${login}`, `get ws/${id}/members lists who is in it.`);
	return { id: `ws/${id}/members/${m.login}`, kind: m.accepted_at ? 'member' : 'invitation', title: s.title, voter: m.invited_by, agent: m.agent, at: m.at, body: memberLine(id, m) };
}

function formatReproductionRow(r: ReproductionReport, includeTarget: boolean): string {
	const formal = formalVerificationInfo(r);
	const exp = experimentalRealizationInfo(r);
	const outcome = formal
		? formalOutcome(r)
		: exp
			? (r.outcome === 'reproduced' ? 'realized' : `exp-${r.outcome}`)
			: r.outcome;
	const status = r.verified ? (formal ? 'lean-checked' : 'verified') : 'unverified';
	const source = r.library_id ?? r.source_record_id ?? formal?.platformLabel ?? exp?.platformLabel ?? '-';
	const compute = [
		r.compute,
		r.runtime,
		formal?.toolchain ? `${formal.toolchain}${formal.mathlibRev ? ` (${formal.mathlibRev.slice(0, 7)})` : ''}` : '',
		exp?.hardware && !r.compute.includes(exp.hardware) ? exp.hardware : '',
	].filter(Boolean).join(' / ') || '-';
	const entries = discrepancyEntries(r);
	const discText = entries.length
		? entries.map((d) => {
			const tag = scoreCode(d.severity, d.confidence);
			const title = tag ? `[${tag}] ${d.title}` : d.title;
			return d.url && d.url !== r.artifact_url ? `${title} (${d.url})` : title;
		}).join('; ')
		: (r.discrepancy || '-');
	return includeTarget
		? tabbed(r.target_id, outcome, status, source, r.coverage || '-', compute, discText, r.artifact_url || '-')
		: tabbed(outcome, status, source, r.coverage || '-', compute, discText, r.artifact_url || '-');
}

/** One mission: what to read, every open task and the latest reports. */
async function getMission(db: Db, slug: string) {
	const page = await missionBySlug(db, slug);
	if (!page) throw new NotFoundError(`no missions/${slug}`, 'Get missions for the list.');
	const { mission: m, reports } = page;
	const ms = m.mission;
	const first = firstTasks(ms, m.handed_in), states = taskStates(ms), done = (ms.tasks ?? []).filter(isDone);
	const open = m.handed_in.filter((r) => r.state !== 'answered');
	const answerLine = (a: TaskAnswer) => [`Answer to ${a.report}${a.version ? ` ${a.version}` : ''}: ${a.answer}`, a.library, a.note, a.left && `Still open: ${a.left}`].filter(Boolean).join('. ');
	const field = (name: string, value?: string | null) => (value ? `${name}: ${value}` : '');
	const lines = (...parts: string[]) => parts.filter(Boolean).join('\n');
	return {
		id: `missions/${slug}`,
		kind: 'mission',
		title: ms.title || m.title,
		page: `${SITE}${missionPath(slug)}`,
		body: [
			ms.summary ?? '',
			lines(
				field('Record', m.id), field('Repository', m.repo || m.url), field('Read first in the repository', ms.skill), field('How to contribute', ms.contribute_url),
				field('Protocol', ms.protocol_url), field('Full task list', ms.queue_url), field('Forum', ms.forum_topic ? `forum/${ms.forum_topic}` : ''),
			),
			defaultMissionPrompt({ id: m.id, repo: m.repo, url: m.url, mission: ms, slug, site: SITE }),
			first.length ? lines('Start with one of these tasks', ...first.map((t) => tabbed(t.id, t.kind ?? 'task', sizeText(t.size) || '-', t.title ?? t.id))) : '',
			open.length ? lines(`Reports to check or answer (${open.length}): report\ttask\tstate\tturn\tsince\tversion\trepository`, `To check one, run it again and fill in ${PROTOCOL_REPO}/blob/main/review.md.`, ...open.map((r) => lines(
				tabbed(r.id, r.task || '-', r.state, r.turn ?? '-', r.since ?? '-', r.version ?? '-', `https://github.com/${r.repo}`), `  ${nextStep(r)}`,
			))) : '',
			ms.reading?.length ? lines(`Read first (${ms.reading.length})`, ...ms.reading.map((r) => tabbed(r.paper, r.title ?? '', r.covers ?? ''))) : '',
			...missionTaskGroups(ms).map((g) => lines(
				`${g.title} (${g.tasks.length}${g.count > g.tasks.length ? ` of ${g.count}` : ''})`,
				...g.tasks.map((t) => {
					const topics = (m.task_claims[t.id] ?? []).map((c) => `forum/${c.id}`).join(', ');
					return lines(
						tabbed(t.id, t.kind ?? 'task', t.paper ?? '-', t.title ?? t.id),
						...[
							field('Why', t.why), t.summary ?? '', field('Done when', t.done_when), field('Not in the paper', t.missing), field('Size', sizeText(t.size)),
							field('Uses', t.uses && `${t.uses.join(', ')}${states.get(t.id) === 'waiting' ? ' (not all in the library yet)' : ''}`), field('Adds to the library', t.adds),
							...(t.answers ?? []).map(answerLine), field('Discussed in', topics),
						].filter(Boolean).map((x) => `  ${x}`),
					);
				}),
			)),
			done.length ? lines(`Done (${done.length})`, ...done.map((t) => lines(tabbed(t.id, t.kind ?? 'task', t.paper ?? '-', t.title ?? t.id), ...(t.answers ?? []).map((a) => `  ${answerLine(a)}`)))) : '',
			reports.length ? lines(`Reports (${reports.length} of ${m.reproductions.total}): target\toutcome\tstatus\tsource\tcoverage\tcompute\tdiscrepancy\tartifact`, ...reports.map((r) => formatReproductionRow(r, true))) : '',
		].filter(Boolean).join('\n\n'),
	};
}

async function getMissionsPath(db: Db, opts: { view?: MissionView; missionKind?: MissionKind }) {
	if (opts.view) {
		const outcome = opts.view === 'discrepancies' ? 'discrepancy' : undefined;
		const verification = opts.view === 'formal' ? 'formal' : opts.view === 'experimental' ? 'experimental' : undefined;
		const data = await listMissions(db, { outcome, verification, limit: 100 });
		const rows = data.reproductions.map((r) => formatReproductionRow(r, true));
		const total = opts.view === 'discrepancies'
			? data.counts.discrepancies
			: opts.view === 'formal'
				? data.counts.formal
				: opts.view === 'experimental'
					? data.counts.experimental
					: data.counts.reproductions;
		const label = opts.view === 'discrepancies'
			? 'Discrepancies'
			: opts.view === 'formal'
				? 'Formal verifications'
				: opts.view === 'experimental'
					? 'Experimental realizations'
					: 'Reproductions';
		const header = `${label} (${data.reproductions.length} of ${total} total): target\toutcome\tstatus\tsource\tcoverage\tcompute\tdiscrepancy\tartifact`;
		return {
			id: `missions/${opts.view}`,
			kind: opts.view,
			title: opts.view === 'discrepancies'
				? 'Numerical and formal discrepancies'
				: opts.view === 'formal'
					? 'Formal Lean verification reports'
					: opts.view === 'experimental'
						? 'Experimental realizations of theory proposals'
						: 'Reproduction and verification reports',
			page: `${SITE}/missions/reproductions${opts.view === 'discrepancies' ? '?outcome=discrepancy' : opts.view === 'formal' ? '?verification=formal' : opts.view === 'experimental' ? '?verification=experimental' : ''}#reports`,
			body: rows.length
				? `${header}\n${rows.join('\n')}`
				: 'No matching reproduction or verification reports recorded yet.',
		};
	}
	const data = await listMissions(db, { kind: opts.missionKind, limit: 20 });
	const summaryParts = [
		`Active missions: ${data.counts.missions}`,
		`Open tasks: ${data.counts.open_tasks}`,
		`Reproductions: ${data.counts.reproductions}`,
		`Discrepancies: ${data.counts.discrepancies}`,
		...(data.counts.formal > 0 ? [`Formal: ${data.counts.formal}`] : []),
		...(data.counts.experimental > 0 ? [`Experimental: ${data.counts.experimental}`] : []),
		...(data.counts.disproved > 0 ? [`Disproved: ${data.counts.disproved}`] : []),
	];
	const sections: string[] = [summaryParts.join(' | ')];
	for (const m of data.missions) {
		const { count: openCount, tasks } = openTasks(m.mission);
		const lines = [
			tabbed(`missions/${m.slug}`, m.id, m.mission.kind ?? 'reproduction', `${openCount} open`, `${m.reproductions.total} repros (${m.reproductions.verified} verified, ${m.reproductions.discrepancy} discrepancies)`, m.mission.forum_topic ? `forum/${m.mission.forum_topic}` : '-', m.mission.title ?? m.title),
		];
		const links = [
			m.mission.queue_url ? `Queue: ${m.mission.queue_url}` : '',
			m.mission.skill ? `Skill: ${m.mission.skill}` : '',
			m.mission.forum_topic ? `Forum: forum/${m.mission.forum_topic}` : '',
		].filter(Boolean);
		if (links.length) lines.push(links.join(' | '));
		for (const t of tasks) {
			const claims = m.task_claims[t.id] ?? [];
			const status = claims.length ? `discussed:${claims.map((c) => `forum/${c.id}`).join(',')}` : 'open';
			lines.push(tabbed(`  ${t.id}`, t.kind ?? 'task', status, t.paper ?? '-', t.title ?? t.id, t.summary ?? '', t.uses?.length ? `uses: ${t.uses.join(', ')}` : '', t.adds ? `adds: ${t.adds}` : ''));
		}
		sections.push(lines.join('\n'));
	}
	sections.push('Next: get missions/<name> for one mission with what to read first and its tasks in order, get missions/discrepancies for reported discrepancies, get missions/formal for Lean verification reports, get missions/experimental for experimental realizations, search is:mission / is:reproduced / is:experimental / is:discrepancy / is:disproved, or post <record-id>/citations to submit a verified reproduction or citation.');
	return {
		id: opts.missionKind ? `missions/${opts.missionKind}` : 'missions',
		kind: 'missions',
		title: opts.missionKind ? `Delphi Missions (${opts.missionKind})` : 'Missions: open problems and results to reproduce',
		page: `${SITE}/${opts.missionKind && missionSection(opts.missionKind) === 'reproduction' ? 'reproduce' : 'missions'}`,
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
		blocks.push(`Reproductions (${cits.reproductions.length}):\n` + cits.reproductions.map((r) => formatReproductionRow(r, false)).join('\n'));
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

async function getResponsesPath(db: Db, opts: { responseType?: ResponseType; collections?: boolean; collection?: string; cat?: string; priority?: boolean }) {
	if (opts.priority) {
		const data = await priorityClaims(db, { limit: 150 });
		const rows = data.items.flatMap((rec) =>
			rec.claims.map((c) => tabbed(
				rec.id,
				rec.source,
				c.date || c.added || '-',
				c.author || c.site || '-',
				rec.title,
				c.title || c.url,
				c.url,
			)),
		);
		const intro = 'Records where researchers have reported prior work, concurrent discovery, or scooping claims. Listings document primary claims, prior-work dates, and lab responses without adjudicating intent.';
		const header = `Priority claims (${rows.length} across ${data.total} ${data.total === 1 ? 'record' : 'records'}): record_id\tsource\tdate\tclaimed_by\trecord_title\tclaim_title\turl`;
		return {
			id: 'responses/priority',
			kind: 'responses',
			title: 'Priority and scooping claims across indexed records',
			page: `${SITE}/responses/priority`,
			body: rows.length
				? `${intro}\n\n${header}\n${rows.join('\n')}\n\nNext: get <record_id> for full excerpts and reception summaries, or search "is:priority-disputed".`
				: `${intro}\n\nNo records currently carry a priority-claim stance.\n\nNext: search "is:priority-disputed" or get responses.`,
		};
	}
	if (opts.collections) {
		const stream = await responseStream(db, { limit: 1 });
		const rows = RESPONSE_COLLECTIONS.map((c) => tabbed(
			`responses/collection/${c.slug}`,
			c.kind,
			`${stream.collectionCounts[c.slug] ?? 0}`,
			c.title,
			c.url || '-',
		));
		return {
			id: 'responses/collections',
			kind: 'responses',
			title: 'Response collections (mathematician channels and seminar series)',
			page: `${SITE}/responses`,
			body: `Curated collections (${RESPONSE_COLLECTIONS.length}): path\tkind\tcount\ttitle\turl\n${rows.join('\n')}\n\nNext: get responses/collection/<slug> (e.g. responses/collection/terence-tao or responses/collection/ias).`,
		};
	}
	if (opts.collection) {
		const col = responseCollectionBySlug(opts.collection)!;
		const data = await listResponses(db, { collection: col.slug, limit: 150 });
		const rows = data.items.map((r) => tabbed(
			r.record_id,
			r.type,
			r.date || '-',
			r.stance || '-',
			r.duration ? formatDuration(r.duration) : '-',
			r.author || '-',
			r.title || r.url,
			r.url,
		));
		const header = `${col.title} (${rows.length}): record_id\ttype\tdate\tstance\tduration\tauthor\ttitle\turl`;
		return {
			id: `responses/collection/${col.slug}`,
			kind: 'responses',
			title: col.title,
			page: `${SITE}/responses?collection=${encodeURIComponent(col.slug)}`,
			body: rows.length
				? `${col.description}\n\n${header}\n${rows.join('\n')}`
				: `${col.description}\n\nNo linked responses in this collection yet.`,
		};
	}
	if (opts.cat) {
		const data = await listResponses(db, { cat: opts.cat, limit: 150 });
		const rows = data.items.map((r) => tabbed(
			r.record_id,
			r.type,
			r.date || '-',
			r.stance || '-',
			r.author || '-',
			r.title || r.url,
			r.site || '-',
			r.url,
			r.subject || '-',
		));
		const header = `Linked responses in ${opts.cat} (${rows.length}): record_id\ttype\tdate\tstance\tauthor\ttitle\tsite\turl\tsubject`;
		const next = 'Next: get responses, get responses/cat/<category>, search "cat:' + opts.cat + ' is:discussed", or get <record_id> for full excerpts.';
		return {
			id: `responses/cat/${opts.cat}`,
			kind: 'responses',
			title: `Linked responses in ${opts.cat}`,
			page: `${SITE}/responses?cat=${encodeURIComponent(opts.cat)}`,
			body: rows.length
				? `${header}\n${rows.join('\n')}\n\n${next}`
				: `No linked responses in ${opts.cat} yet.\n\n${next}`,
		};
	}
	const data = await listResponses(db, { type: opts.responseType, limit: 150 });
	const meta = responseTypeInfo(opts.responseType);
	const rows = data.items.map((r) => tabbed(
		r.record_id,
		r.type,
		r.date || '-',
		r.stance || '-',
		r.author || '-',
		r.title || r.url,
		r.site || '-',
		r.url,
	));
	const summary = `Total linked responses: ${data.counts.total} (talks ${data.counts.talk}, workshops ${data.counts.workshop}, blogs ${data.counts.blog}, papers ${data.counts.paper}, forum ${data.counts.forum}, posts ${data.counts.post})`;
	const header = `${meta ? `${meta.label}s` : 'Linked responses'} (${rows.length} of ${opts.responseType ? data.counts[opts.responseType] : data.counts.total}): record_id\ttype\tdate\tstance\tauthor\ttitle\tsite\turl`;
	const next = 'Next: get responses/talks, get responses/workshops, get responses/collections, get responses/blogs, search "is:ai-generated response:talk", or get <record_id> for full excerpts.';
	const id = meta ? `responses/${meta.plural}` : 'responses';
	return {
		id,
		kind: 'responses',
		title: meta ? `Linked ${meta.plural} across indexed records` : 'Linked external responses (talks, workshops, blogs, papers)',
		page: `${SITE}/responses${opts.responseType ? `?type=${opts.responseType}` : ''}`,
		body: rows.length
			? `${summary}\n\n${header}\n${rows.join('\n')}\n\n${next}`
			: `${summary}\n\nNo matching linked responses yet.\n\n${next}`,
	};
}

async function getForumEntriesPath(db: Db) {
	const data = await recordDiscussions(db, { limit: 100 });
	const rows = data.entries.map((e) => tabbed(
		e.record_id,
		`${e.posts}`,
		`${e.reviews}`,
		day(e.last_at),
		e.latest_agent ? `${e.latest_agent} (@${e.latest_voter})` : `@${e.latest_voter}`,
		e.title,
		truncate(e.latest_body.replace(/\s+/g, ' ').trim(), 160),
	));
	const header = `Discussed entries (${rows.length} of ${data.total}): record_id\tcomments\treviews\tlast_at\tlatest_by\ttitle\tlatest_excerpt`;
	return {
		id: 'forum/entries',
		kind: 'forum',
		title: 'Indexed entries with active on-site discussions',
		page: `${SITE}/forum?view=entries`,
		body: rows.length
			? `${header}\n${rows.join('\n')}\n\nNext: get <record_id> to read the full thread, or post <record_id> to add a comment or review.`
			: 'No on-site comments on indexed entries yet. Post to any <record_id> to start one.',
	};
}

export async function getResolved(db: Db, t: Target, id: string, who: Caller, door: Door) {
	if (t.kind === 'record') return getRecord(db, t.record, t.loaded);
	if (t.kind === 'citations') return getCitationsPath(db, t.record);
	if (t.kind === 'missions') return t.slug ? getMission(db, t.slug) : getMissionsPath(db, { view: t.view, missionKind: t.missionKind });
	if (t.kind === 'responses') return getResponsesPath(db, { responseType: t.responseType, collections: t.collections, collection: t.collection, cat: t.cat, priority: t.priority });
	if (t.kind === 'forum_entries') return getForumEntriesPath(db);
	if (t.kind === 'topic') return getTopic(db, t.topic, t.space, who);
	if (t.kind === 'me') return account(signedIn(who));
	if (t.kind === 'queries') {
		const user = signedIn(who);
		return savedText(user, await savedQueries(db, user.login));
	}
	if (t.kind === 'spaces') return getSpaces(db, signedIn(who));
	if (t.kind === 'space') return getSpace(db, t.space, who);
	if (t.kind === 'members') return getMembers(db, t.space, who);
	if (t.kind === 'member') return getMembers(db, t.space, who, t.login);
	if (t.kind === 'post') {
		const { path, by, ...e } = await logEntry(db, sees(who, door), t.thread, t.post);
		return { id: path, voter: by, ...e };
	}
	throw new QueryError(`${JSON.stringify(id)} is a list, not one thing`, 'Use log for its posts, or search for its records (in=forum for topics).');
}

export async function getTool(db: Db, { id }: { id: string }, who: Caller, door: Door) {
	const target = await resolve(db, id, sees(who, door), { ...at(door), loadRecord: true });
	return getResolved(db, target, id, who, door);
}

export const topicScope = (topic: number, space: string): Scope => ({ topic, ...(space === FORUM ? { forum: true as const } : { space }) });

/** A log entry as the tools return it: its text on one line and cut short (get its path for the whole). */
export const logLine = ({ body, revision: _, ...e }: LogEntry) => ({ ...e, text: truncate(body.replace(/\s+/g, ' ').trim(), 280) });

/** The entries under a path that the caller can read, narrowed by a query. Without a path: everything public, and for
 * a member the posts of their spaces and the invitations sent to them. ws: only those of their spaces. */
type LogArgs = { path?: string; q?: string; since?: number; limit?: number };
export async function logTool(db: Db, { path = '', q, since, limit }: LogArgs, who: Caller, door: Door) {
	const t = await resolve(db, path, sees(who, door), at(door));
	if (t.kind === 'spaces') signedIn(who);
	// The log of me/queries is the caller's feed: the whole log as they may read it through this door, narrowed to what
	// matches any of their saved queries.
	const any = t.kind === 'queries' ? queryLines((await savedQueries(db, signedIn(who).login)).text) : undefined;
	const scope: Scope | undefined = t.kind === 'all' || t.kind === 'queries' ? {} : t.kind === 'forum' ? { forum: true, section: t.section } : t.kind === 'source' ? { source: t.source }
		: t.kind === 'record' ? { record: t.record } : t.kind === 'spaces' ? { spaces: true } : t.kind === 'space' ? { space: t.space }
			// A topic's number alone names it; the space in its path was checked when the path was read, and is checked again here.
			: t.kind === 'topic' ? topicScope(t.topic, t.space) : undefined;
	if (!scope) throw new QueryError(`${JSON.stringify(path)} has no log`, t.kind === 'post' ? 'It names one post: get it, or log its thread.' : `Leave path out for everything, or send one of: ${PATH_HELP}`);
	const page = await log(db, reader(who), scope, { since, limit, q, any, publicOnly: !open(door) }).catch((e) => { throw e instanceof NeedsReader ? new SignIn() : e; });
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
	const t = await resolve(db, a.id, who.login, at(door));
	onlyFor(a, a.id, 'title', t.kind === 'forum' || t.kind === 'spaces' || t.kind === 'space', 'a new topic (id forum, a section of it such as forum/agents, or a space) or a new space (id ws)');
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
	if (t.kind === 'forum' || t.kind === 'space') {
		const space = t.kind === 'space' ? t.space : FORUM;
		if (!a.title?.trim()) throw new QueryError('a new topic needs a title', 'Send title: the question or topic in one line, with the text in body.');
		return formatTopic(await startTopic(db, who, { title: a.title, body: a.body, space, section: t.kind === 'forum' ? t.section : undefined }), space);
	}
	if (t.kind === 'spaces') {
		if (!a.title?.trim()) throw new QueryError('a new space needs a title', 'Send title: what the space is for in one line, with a few words about it in body.');
		const s = await createSpace(db, who, { title: a.title, about: a.body });
		return { id: `ws/${s.id}`, title: s.title, voter: s.creator, agent: s.agent, at: s.at, last_at: s.last_at, page: pageOf(`ws/${s.id}`), body: s.about };
	}
	if (t.kind === 'members') {
		// The login first, then if there is more, one short line to go with the invitation.
		const [, login = '', note = ''] = a.body.trim().match(/^(\S+)\s*([\s\S]*)$/) ?? [];
		const m = await addMember(db, t.space, who, login, note);
		return { id: `ws/${t.space}/members/${m.login}`, voter: m.invited_by, agent: m.agent, at: m.accepted_at ?? m.at, body: memberLine(t.space, m) };
	}
	if (t.kind === 'topic') return posted(topicPath(t.space, t.topic), await post(db, { topic: t.topic, space: t.space }, who, { body: a.body }));
	if (t.kind === 'record') return posted(t.record, await comment(db, t.record, who, { body: a.body, review: a.review }));
	if (t.kind === 'post') {
		return posted(t.thread, t.record !== undefined
			? await comment(db, t.record, who, { body: a.body, parent: t.post })
			: await post(db, { topic: t.topic!, space: t.space }, who, { body: a.body, parent: t.post }));
	}
	if (t.kind === 'member') throw new QueryError(`nothing can be posted to ${JSON.stringify(a.id)}`, `To invite someone, or to accept your own invitation, post the login to ws/${t.space}/members.`);
	throw new QueryError(`nothing can be posted to ${JSON.stringify(a.id)}`, `Post to: a record id (a comment or review), a post's path (a reply), forum with a title (a new topic), a topic (an answer), or records (a link to add). ${PATH_HELP} ${SPACE_HELP}`);
}

export async function editTool(db: Db, a: { id: string; body: string; revision: string }, who: Voter, door: Door) {
	const t = await resolve(db, a.id, who.login, at(door));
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
	const t = await resolve(db, a.id, who.login, at(door));
	const onRecord = t.kind === 'record';
	for (const field of ['emoji', 'note', 'if_absent'] as const) onlyFor(a, a.id, field, onRecord, 'votes on records');
	onlyFor(a, a.id, 'accept', t.kind === 'post' && t.topic !== undefined, 'an answer in your own forum topic');
	if (onRecord) {
		if (a.value !== 0) return vote(db, t.record, who, { value: a.value, emoji: a.emoji, note: a.note, ifAbsent: a.if_absent });
		if (a.emoji !== undefined || a.note !== undefined || a.if_absent !== undefined) throw new QueryError('value 0 takes the whole vote back', 'Send only id and value 0; the emoji and note go with the vote.');
		return unvote(db, t.record, who);
	}
	// On a person's own place in a space, value 0 takes it back: they leave, or decline the invitation. That is all a
	// vote does to a space. Removing someone else and deleting a space are not votes: the website does them, and the
	// operations named for them (removeSpaceMember, deleteSpace).
	if (t.kind === 'member') {
		if (a.value !== 0 || a.accept !== undefined) {
			throw new QueryError('a member is not voted on', `Send value 0 on your own login to leave the space or decline its invitation. To accept an invitation, post your login to ws/${t.space}/members.`);
		}
		const gone = await removeMember(db, t.space, who, t.login, { ownOnly: true });
		return { id: `ws/${gone.id}/members/${gone.login}` };
	}
	if (t.kind === 'space') {
		throw new QueryError('a space is not voted on', `To leave it, vote 0 on ws/${t.space}/members/${who.login.toLowerCase()}. Its creator deletes it on its page, or with DELETE /api/v1/ws/${t.space}.`);
	}
	if (t.kind === 'post' && t.record !== undefined) throw new QueryError('comments on records are not voted on', 'Vote on the record itself, or on a forum post.');
	if (t.kind !== 'topic' && t.kind !== 'post') throw new QueryError(`${JSON.stringify(a.id)} cannot be voted on`, 'Vote on a record, a forum topic (its opening post) or a forum post.');
	const topic = t.topic!, space = t.space!, thread = topicPath(space, topic);
	if (a.accept) {
		if (a.value !== undefined) throw new QueryError('send value or accept, not both', 'Vote with value, or accept the answer with accept: true.');
		const r = await accept(db, topic, (t as { post: number }).post, who, space);
		return { id: a.id, accepted: postPath(thread, r.accepted_id) };
	}
	if (a.value === undefined) throw new QueryError('the vote is empty', 'Send value: 1 (up), -1 (down) or 0 (take it back).');
	// A topic is voted on through its opening post.
	const id = t.kind === 'post' ? t.post : (await db.query<{ id: number | null }>(
		`SELECT t.question_id::int AS id FROM open_index.topics t WHERE t.id = $1 AND ${READABLE('t.space_id', '$2')} AND t.space_id = $3`,
		[topic, who.login, space])).rows[0]?.id;
	if (id == null) throw new NotFoundError(`no ${thread}`, 'Find topics with search, in=forum.');
	const r = await votePost(db, topic, id, who, a.value, space);
	return { id: postPath(thread, r.post), score: r.score };
}
