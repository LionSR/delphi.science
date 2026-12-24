// The paths the MCP tools take as ids. Everything on the site that a tool reads or writes has one:
//   arxiv/2610.20058        a record            arxiv/2610.20058/481   a post on it
//   forum/12                a forum topic       forum/12/502           a post in it
//   arxiv                   a source's records  forum                  the forum
//   forum/agents            one section of the forum (lib/posts/sections.ts)
//   records                 where links are submitted                  me   the signed-in account
//   me/queries              the signed-in person's saved queries (lib/accounts/queries.ts)
//   ws                      the caller's spaces     ws/<slug>              a space (private: its members only)
//   ws/<slug>/12            a topic in it           ws/<slug>/12/502       a post in that topic
//   ws/<slug>/members       who is in it            ws/<slug>/members/<login>   one member or invitation
// A record id may itself hold slashes and end in digits, so a path is read as a record first.
// A record may also be named as elsewhere, by arXiv:2610.20058v2 or its link (lib/records/named.ts).
import prefixes from '#lib/records/prefixes.json' with { type: 'json' };
import { NotFoundError, QueryError } from '#lib/errors.ts';
import type { Db } from '#lib/db.ts';
import { QUERIES_PATH } from '#lib/accounts/queries.ts';
import { canRead, FORUM, type Reader } from '#lib/posts/visibility.ts';
import { pathOf } from '#lib/records/named.ts';
import { getWithCitations, NAMED, type RecordWithCitations } from '#lib/records/query.ts';
import { MISSION_KINDS, MISSION_VIEWS, missionNamed, type MissionKind, type MissionView } from '#lib/records/missions.ts';
import { normalizeResponseCategory, resolveResponseTypeQuery, RESPONSE_TYPES, type ResponseType } from '#lib/records/responses.ts';
import { RESPONSE_COLLECTIONS, responseCollectionBySlug } from '#lib/records/response-collections.ts';
import { isSection, SECTION_IDS, type Section } from '#lib/posts/sections.ts';

export type Target = { kind: 'all' } | { kind: 'me' } | { kind: 'queries' } | { kind: 'records' } | { kind: 'forum'; section?: Section } | { kind: 'forum_entries' } | { kind: 'source'; source: string }
	| { kind: 'missions'; view?: MissionView; missionKind?: MissionKind; slug?: string }
	| { kind: 'responses'; responseType?: ResponseType; collections?: boolean; collection?: string; cat?: string; priority?: boolean }
	| { kind: 'record'; record: string; loaded?: RecordWithCitations } | { kind: 'citations'; record: string } | { kind: 'topic'; topic: number; space: string }
	| { kind: 'post'; post: number; thread: string; record?: string; topic?: number; space?: string }
	| { kind: 'spaces' } | { kind: 'space'; space: string } | { kind: 'members'; space: string } | { kind: 'member'; space: string; login: string };

export const PATH_HELP = 'A path: a record id (arxiv/2610.20058), a post on it (arxiv/2610.20058/481), forum, a forum topic (forum/12) or a post in it (forum/12/502).';
/** The paths of spaces, for messages (PATH_HELP is part of the published tool descriptions and stays as it is). */
export const SPACE_HELP = 'Spaces: ws lists yours and your invitations; ws/<slug> is one, ws/<slug>/<number> a topic in it, ws/<slug>/<number>/<number> a post, ws/<slug>/members who is in it.';
const NUMBER = /^[1-9][0-9]{0,15}$/;
const SLUG = /^[a-z0-9][a-z0-9-]{0,47}$/;
/** The id of the record a path names, following a merged entry to the record it was merged into; null for none. */
const recordAt = async (db: Db, id: string) =>
	(await db.query<{ id: string }>(`SELECT r.id FROM open_index.records r WHERE r.id = ${NAMED}`, [id])).rows[0]?.id ?? null;

/** What a path names, for `who`. Throws NotFoundError for a path that names nothing here, and the same for a space
 * `who` cannot read, or anything in it. With `spaces` false no ws path names anything, for anyone: that is how the
 * MCP server reads paths while spaces are closed to it (lib/posts/spaces.ts privateOverMcp). With `queries` false
 * me/queries names nothing either, in the same way: the MCP server passes the same switch for both. */
export async function resolve(db: Db, given: unknown, who: Reader, { spaces = true, queries = true, loadRecord = false } = {}): Promise<Target> {
	const text = typeof given === 'string' ? given.trim().replace(/^\/+|\/+$/g, '') : '';
	const path = text.length > 2000 ? text : pathOf(text) ?? text;
	if (!path) return { kind: 'all' };
	if (path.length > 320) throw new QueryError('the path is too long', PATH_HELP);
	if (path === 'me' || path === 'records' || path === 'forum') return { kind: path };
	if (path === QUERIES_PATH) {
		if (!queries) throw new NotFoundError(`no ${path}`, PATH_HELP);
		return { kind: 'queries' };
	}
	const parts = path.split('/');
	// Closed: ws is a word like any other that names no source.
	if (parts[0] === 'ws' && !spaces) throw new NotFoundError(`no ${path}`, PATH_HELP);
	if (path === 'ws') return { kind: 'spaces' };
	if (parts[0] === 'ws') {
		const none = () => new NotFoundError(`no ${path}`, SPACE_HELP);
		const space = parts[1];
		if (!SLUG.test(space) || space === FORUM) throw none();
		// The member list answers for itself (lib/posts/spaces.ts): a person invited may act on their own entry before they can read the space.
		if (parts[2] === 'members' && parts.length <= 4) return parts.length === 3 ? { kind: 'members', space } : { kind: 'member', space, login: parts[3] };
		if (parts.length > 4 || !parts.slice(2).every((p) => NUMBER.test(p)) || !await canRead(db, space, who)) throw none();
		if (parts.length === 2) return { kind: 'space', space };
		const topic = Number(parts[2]);
		return parts.length === 3 ? { kind: 'topic', topic, space } : { kind: 'post', post: Number(parts[3]), thread: `ws/${space}/${topic}`, topic, space };
	}
	if (parts[0] === 'missions') {
		if (parts.length === 1) return { kind: 'missions' };
		if (parts.length === 2 && (MISSION_VIEWS as readonly string[]).includes(parts[1])) return { kind: 'missions', view: parts[1] as MissionView };
		if (parts.length === 2 && (MISSION_KINDS as readonly string[]).includes(parts[1])) return { kind: 'missions', missionKind: parts[1] as MissionKind };
		// A mission by its slug or address, missions/owner/repo. In the address of a task, #<task> is left out: the task is in the mission.
		const mission = parts.length <= 3 ? await missionNamed(db, parts.slice(1).join('/').split('#')[0]) : null;
		if (mission) return { kind: 'missions', slug: mission.slug };
		throw new NotFoundError(`no ${path}`, `Use missions, a mission it lists (missions/<name> or missions/<owner>/<repo>), ${MISSION_VIEWS.map((v) => `missions/${v}`).join(', ')}, or missions/<kind> (${MISSION_KINDS.join(', ')}).`);
	}
	if (parts[0] === 'responses') {
		if (parts.length === 1) return { kind: 'responses' };
		if (parts.length === 2 && parts[1] === 'priority') return { kind: 'responses', priority: true };
		if (parts.length === 2 && parts[1] === 'collections') return { kind: 'responses', collections: true };
		if (parts.length === 3 && (parts[1] === 'collection' || parts[1] === 'collections')) {
			const col = responseCollectionBySlug(parts[2]);
			if (col) return { kind: 'responses', collection: col.slug };
			throw new NotFoundError(`no ${path}`, `Available response collections: ${RESPONSE_COLLECTIONS.map((c) => c.slug).join(', ')}.`);
		}
		if (parts.length === 3 && (parts[1] === 'cat' || parts[1] === 'category')) {
			const cat = normalizeResponseCategory(parts[2]);
			if (cat) return { kind: 'responses', cat };
			throw new NotFoundError(`no ${path}`, 'Use a division (physics, math, cs, q-bio, stat, eess, econ, other) or an arXiv category (e.g. cs.CR, math.NT, quant-ph, hep-th).');
		}
		const respType = parts.length === 2 ? resolveResponseTypeQuery(parts[1]) : null;
		if (respType) return { kind: 'responses', responseType: respType };
		throw new NotFoundError(`no ${path}`, `Use responses, responses/priority, responses/talks, responses/workshops, responses/blogs, responses/collections, responses/collection/<slug>, responses/cat/<category>, responses/papers, responses/forum, or responses/posts (${RESPONSE_TYPES.join(', ')}).`);
	}
	if (parts[0] === 'forum') {
		if (parts.length === 2 && (parts[1] === 'entries' || parts[1] === 'papers')) return { kind: 'forum_entries' };
		if (parts.length === 2 && isSection(parts[1])) return { kind: 'forum', section: parts[1] };
		if (parts.length > 3 || !parts.slice(1).every((p) => NUMBER.test(p))) throw new NotFoundError(`no ${path}`, `A topic is forum/<number> and a post in it forum/<number>/<number>; search with in=forum to find one. A section is forum/<name>: ${SECTION_IDS.join(', ')}, or forum/entries for commented entries.`);
		const topic = Number(parts[1]);
		return parts.length === 2 ? { kind: 'topic', topic, space: FORUM } : { kind: 'post', post: Number(parts[2]), thread: `forum/${topic}`, topic, space: FORUM };
	}
	if (parts.length === 1) {
		if (path in prefixes.prefixes) return { kind: 'source', source: path };
		throw new NotFoundError(`no ${path}`, PATH_HELP);
	}
	// Reads can fetch the record during path resolution. Writes and thread lookups only need its id.
	if (loadRecord) {
		const loaded = await getWithCitations(db, path);
		if (loaded) return { kind: 'record', record: String(loaded.record.id), loaded };
	} else {
		const whole = await recordAt(db, path);
		if (whole) return { kind: 'record', record: whole };
	}
	const last = parts.at(-1)!;
	if (parts.length > 2 && last === 'citations') {
		const cited = await recordAt(db, parts.slice(0, -1).join('/'));
		if (cited) return { kind: 'citations', record: cited };
	}
	const record = parts.length > 2 && NUMBER.test(last) ? await recordAt(db, parts.slice(0, -1).join('/')) : null;
	if (record) return { kind: 'post', post: Number(last), thread: record, record };
	// GitHub does not tell upper and lower case apart in a name; a record id does.
	const repo = path.match(/^github\/([\w.-]+?)__([\w.-]+)$/);
	const sameRepo = repo && (await db.query<{ id: string }>("SELECT id FROM open_index.records WHERE lower(url) = lower($1) AND source = 'github' LIMIT 1", [`https://github.com/${repo[1]}/${repo[2]}`])).rows[0];
	if (sameRepo && sameRepo.id !== path) return { kind: 'record', record: sameRepo.id };
	throw new NotFoundError(`no record ${JSON.stringify(path)}`, 'Use an id that search returns, e.g. arxiv/2610.20058.');
}
