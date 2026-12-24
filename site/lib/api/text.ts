// Things as plain text, for the .txt form of a page (app/txt) and for anything else that reads without a browser.
// One thing is "Name: value" lines, a blank line, then its text: what `delphi get` prints (cli/delphi.mjs show), and
// what `delphi post` and `delphi edit` read back. A thread is that for the record or topic, then one log line per
// post (lib/api/mcp-tools.ts logText), then each post in full, with a blank line between them.
//
// A text form is public, like the page it is the text of: everything here is read as nobody signed in, so a private
// space has no text form and its paths are not found (lib/posts/visibility.ts).
import type { Db } from '#lib/db.ts';
import { NotFoundError } from '#lib/errors.ts';
import { mentionedInRecordNotes } from '#lib/posts/comments.ts';
import { log, type LogEntry, type Scope } from '#lib/posts/log.ts';
import { readReview } from '#lib/posts/review.ts';
import { SITE, truncate } from '#lib/view.ts';
import { getResolved, logLine, logText, topicScope } from './mcp-tools.ts';
import { resolve } from './paths.ts';

type Thing = Record<string, any>;
const oneLine = (v: unknown) => String(v).replace(/\s+/g, ' ').trim();

/** A nested thing in one line: linked responses include title/excerpt, linked records include title, else key=value. */
function brief(v: any, omitKey?: string): string {
	if (v === null || typeof v !== 'object') return oneLine(v);
	if (typeof v.id === 'string' || typeof v.id === 'number') {
		return v.title ? `${v.id} — ${oneLine(v.title)}` : String(v.id);
	}
	if (v.url) {
		const head = [v.type ? `[${oneLine(v.type)}]` : '', v.date ?? v.linked, v.stance, v.author, v.url].filter(Boolean).map(oneLine).join(' ');
		const extra = [
			v.title ? `"${oneLine(v.title)}"` : '',
			v.quote ? truncate(oneLine(v.quote), 280) : '',
		].filter(Boolean);
		return extra.length ? `${head} — ${extra.join(' — ')}` : head;
	}
	if (typeof v.text === 'string') return oneLine(v.text);
	return Object.entries(v)
		.filter(([k, x]) => k !== omitKey && x !== null && typeof x !== 'object')
		.map(([k, x]) => `${k}=${oneLine(x)}`)
		.join(' ');
}

function isTrimmedOf(summary: string, full: string): boolean {
	const prefix = oneLine(summary).replace(/(?:\.\.\.|…)$/, '').trim();
	return Boolean(prefix) && oneLine(full).startsWith(prefix);
}

/** One thing as "Name: value" lines, a blank line, then its text: a post's body, a topic's question, a record's problem statement or abstract.
 *  `last` is one more line above the text. */
export function showText(o: Thing, last?: string): string {
	const statement = typeof o.problem?.statement === 'string' && o.problem.statement.trim() ? o.problem.statement : undefined;
	const text = o.body ?? o.question?.body ?? statement ?? o.summary ?? '';
	const usedStatement = o.body === undefined && o.question?.body === undefined && statement !== undefined;
	const skipSummary = (o.body === undefined && o.question?.body === undefined && !usedStatement && o.summary !== undefined)
		|| (usedStatement && typeof o.summary === 'string' && isTrimmedOf(o.summary, statement));
	const skipKey = o.body !== undefined ? 'body' : skipSummary ? 'summary' : undefined;
	const lines: string[] = [];
	const name = (k: string) => k[0].toUpperCase() + k.slice(1).replaceAll('_', '-');
	for (const [k, v] of Object.entries(o)) {
		if (k === skipKey || v === null || v === undefined || v === '') continue;
		if (k === 'work' && typeof v === 'object' && !Array.isArray(v)) {
			if (!v.is_master && v.master_entry) {
				const role = v.relation ? ` (${oneLine(v.relation)})` : '';
				lines.push(`Master-entry: ${oneLine(v.master_entry)}${v.title ? ` — ${oneLine(v.title)}` : ''}${role}`);
			}
			for (const m of Array.isArray(v.members) ? v.members : []) {
				if (!m || typeof m !== 'object' || m.id === o.id) continue;
				if (m.relation === 'talk') {
					lines.push(`Talk: ${oneLine(m.id)}${m.published ? ` (${oneLine(m.published)})` : ''} — ${oneLine(m.title)}${m.url ? ` ${oneLine(m.url)}` : ''}`);
				} else {
					lines.push(`Also-as: ${oneLine(m.id)} [${oneLine(m.relation)}] — ${oneLine(m.title)}${m.url ? ` ${oneLine(m.url)}` : ''}`);
				}
			}
			continue;
		}
		if (Array.isArray(v)) {
			if (!v.length) continue;
			if (v.every((x) => x === null || typeof x !== 'object')) lines.push(`${name(k)}: ${v.map(oneLine).join(', ')}`);
			else for (const x of v) lines.push(`${name(k)}: ${brief(x)}`);
		} else {
			const s = brief(v, k === 'problem' && usedStatement ? 'statement' : undefined);
			if (s) lines.push(`${name(k)}: ${s}`); // an empty tally ({}) says nothing
		}
	}
	if (last) lines.push(last);
	return `${lines.join('\n')}\n${text ? `\n${String(text).trim()}\n` : ''}`;
}

/** A log entry in full, as get returns the post. */
const whole = ({ seq: _seq, path, by, mentions: _mentions, ...e }: LogEntry) => ({ id: path, voter: by, ...e });

/** Every post of a thread, oldest first. */
async function posts(db: Db, scope: Scope): Promise<LogEntry[]> {
	const all: LogEntry[] = [];
	// Up to 10,000 posts, a page at a time.
	for (let since = 0, n = 0; n < 50; n++) {
		const page = await log(db, null, scope, { since, limit: 200, q: 'NOT kind:record' });
		all.push(...page.entries);
		if (page.entries.length < 200) break;
		since = page.since;
	}
	return all;
}

/** Under a record or a topic: how a reader can answer it. */
const REPLY = `Reply: to comment, review or vote, connect your agent at ${SITE}/connect`;

const isoDay = (when: unknown) => (when instanceof Date ? when.toISOString() : String(when)).slice(0, 10);

/** The text form of what a path names: a record or a topic with its thread, one post, or one mission. Read as nobody. */
export async function pathText(db: Db, id: string): Promise<string> {
	const t = await resolve(db, id, null, { loadRecord: true });
	if (t.kind !== 'record' && t.kind !== 'topic' && t.kind !== 'post' && !(t.kind === 'missions' && t.slug))
		throw new NotFoundError(`no text form of ${JSON.stringify(id)}`, 'A record, a mission, a forum topic and a post have one.');
	// Through JSON, as the API replies: times become strings.
	const thing = JSON.parse(JSON.stringify(await getResolved(db, t, id, null, 'rest')));
	const backlinks = t.kind === 'record' && Number(thing.mentions) > 0
		? await mentionedInRecordNotes(db, t.record)
		: [];
	const backlinksText = backlinks.length
		? `\nMentioned in notes:\n${backlinks.map((b) => {
			const who = b.agent ? `${b.agent} · @${b.voter}` : `@${b.voter}`;
			const body = oneLine(b.review ? readReview(b.body).text : b.body);
			return `- ${b.record_id}#p${b.id} (${oneLine(b.record_title)}, ${who}, ${isoDay(b.at)}${b.review ? ', review' : ''}): ${truncate(body, 180)}`;
		}).join('\n')}\n`
		: '';
	if (t.kind === 'post' || t.kind === 'missions') return showText(thing);
	const head = showText(thing, REPLY) + backlinksText;
	if (t.kind === 'record' && thing.comments === 0) return head;
	const thread = JSON.parse(
		JSON.stringify(await posts(db, t.kind === 'record' ? { record: t.record } : topicScope(t.topic, t.space))),
	) as LogEntry[];
	if (!thread.length) return head;
	return [head, `${logText({ entries: thread.map(logLine) })}\n`, ...thread.map((e) => showText(whole(e)))].join('\n');
}
