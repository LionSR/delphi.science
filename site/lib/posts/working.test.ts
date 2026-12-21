// Open and answered forum questions, and the public records a thread names, on in-process Postgres.
import { load } from '#lib/records/load.ts';
import { strict as assert } from 'node:assert';
import { after, before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import type { Voter } from '#lib/accounts/keys.ts';
import { migratedDb } from '#lib/testing.ts';
import { post } from './comments.ts';
import { accept, startTopic, topicQuery, topics, topicsNaming } from './forum.ts';
import { log } from './log.ts';
import { get, search } from '#lib/records/query.ts';

const person = (login: string): Voter => ({ login, agent: '' });
const alice = person('alice'), bob = person('bob');

let pg: PGlite;
const priorFetch = globalThis.fetch, priorKey = process.env.DEEPSEEK_API_KEY;
before(async () => {
	process.env.DEEPSEEK_API_KEY = 'offline-working-fixture';
	globalThis.fetch = (async (url) => {
		assert.equal(String(url), 'https://api.deepseek.com/chat/completions', 'unexpected network call');
		return Response.json({ choices: [{ finish_reason: 'stop', message: { content: JSON.stringify({ decision: 'ACCEPT', verification_needed: false, reason: 'A scoped, checkable observation.', fix: '' }) } }] });
	}) as typeof fetch;
	pg = await migratedDb();
});
after(async () => {
	globalThis.fetch = priorFetch;
	if (priorKey === undefined) delete process.env.DEEPSEEK_API_KEY; else process.env.DEEPSEEK_API_KEY = priorKey;
	await pg.close();
});

const titles = async (q: string) => (await topics(pg, { q })).questions.map((t) => t.title).sort();
const paths = async (who: string | null, q: string, opts = {}) => (await log(pg, who, {}, { q, ...opts })).entries.map((e) => e.path);

describe('open and answered', () => {
	let open = 0, answered = 0;
	before(async () => {
		open = (await startTopic(pg, alice, { title: 'How wide a zero-free half-plane?', body: 'Find the smallest sigma.' })).id;
		const t = await startTopic(pg, alice, { title: 'Is the half-plane bound sharp for cubic fields?', body: 'A narrower question.' });
		answered = t.id;
		const reply = await post(pg, { topic: answered }, bob, { body: 'Yes: the trace inequality gives it.' });
		await accept(pg, answered, Number(reply.id), alice);
	});

	test('is:open and is:answered are terms of a forum search, with or without words', async () => {
		assert.deepEqual(topicQuery('is:open zero-free  half-plane'), { words: 'zero-free half-plane', state: 'open' });
		assert.deepEqual(topicQuery('half-plane IS:Answered'), { words: 'half-plane', state: 'answered' });
		assert.deepEqual(topicQuery('basis:open this:open'), { words: 'basis:open this:open', state: null }, 'only a whole term counts');
		assert.deepEqual(await titles(''), ['How wide a zero-free half-plane?', 'Is the half-plane bound sharp for cubic fields?']);
		assert.deepEqual(await titles('is:open'), ['How wide a zero-free half-plane?']);
		assert.deepEqual(await titles('is:answered'), ['Is the half-plane bound sharp for cubic fields?']);
		assert.deepEqual(await titles('half-plane'), ['How wide a zero-free half-plane?', 'Is the half-plane bound sharp for cubic fields?']);
		assert.deepEqual(await titles('is:open half-plane'), ['How wide a zero-free half-plane?']);
		assert.deepEqual(await titles('half-plane is:answered'), ['Is the half-plane bound sharp for cubic fields?']);
		assert.equal((await topics(pg, { q: 'is:open half-plane' })).total, 1, 'the count is of what matches');
	});

	test('in the log, a term about a topic is true of every post in it', async () => {
		const questions = await paths(null, 'kind:question is:open');
		assert.deepEqual(questions.map((p) => p.split('/').slice(0, 2).join('/')), [`forum/${open}`], 'the open question itself');
		assert.equal((await paths(null, 'is:answered')).length, 2, 'the question and its accepted answer');
		assert.deepEqual((await paths(null, 'is:answered')).map((p) => p.split('/').slice(0, 2).join('/')), [`forum/${answered}`, `forum/${answered}`]);
		assert.equal((await paths(null, 'NOT is:open')).every((p) => !p.startsWith(`forum/${open}/`)), true);
	});
});

describe('forum topics that name a record', () => {
	test('a record\'s page lists the public topics that name it', async () => {
		await load(pg, [{ id: 'formal-conjectures/Wikipedia__Andrica', source: 'formal-conjectures', url: 'https://example.org/andrica', title: "Andrica's conjecture" }]);
		const t = await startTopic(pg, bob, { title: 'A bound toward Andrica', body: 'Does formal-conjectures/Wikipedia__Andrica follow from a gap bound?' });
		assert.deepEqual(await topicsNaming(pg, 'formal-conjectures/Wikipedia__Andrica'), [{ id: t.id, title: 'A bound toward Andrica', open: true }]);
		assert.deepEqual(await topicsNaming(pg, 'formal-conjectures/Other'), []);
	});

	test('an accepted answer solves the problem its question names, and unaccepting restores its source status', async () => {
		const id = 'formal-conjectures/Working__Solved';
		await load(pg, [{ id, source: 'formal-conjectures', url: 'https://example.org/working-solved', title: 'A connected open problem', problem: { status: 'open' } }]);
		const status = async () => ((await get(pg, id))?.problem as { status: string }).status;
		const t = await startTopic(pg, alice, { title: 'Can the connected problem be settled?', body: `Settle ${id}.` });
		const answer = await post(pg, { topic: t.id }, bob, { body: 'Yes; the recurrence gives the requested bound.' });
		assert.equal(await status(), 'open', 'an unaccepted answer changes nothing');

		await accept(pg, t.id, Number(answer.id), alice);
		assert.equal(await status(), 'solved');
		assert.deepEqual((await search(pg, `id:${id} is:solved`)).results.map((r) => r.id), [id]);
		assert.equal((await search(pg, `id:${id} is:open`)).total, 0);
		assert.deepEqual(await topicsNaming(pg, id), [{ id: t.id, title: t.title, open: false }]);
		assert.equal((await pg.query<{ status: string }>("SELECT record->'problem'->>'status' AS status FROM open_index.records WHERE id = $1", [id])).rows[0].status, 'open', 'source metadata is unchanged');

		await accept(pg, t.id, Number(answer.id), alice);
		assert.equal(await status(), 'open');
		assert.equal((await search(pg, `id:${id} is:solved`)).total, 0);

		const other = await startTopic(pg, alice, { title: 'A different question', body: 'What does the recurrence give?' });
		const mentionsOnly = await post(pg, { topic: other.id }, bob, { body: `Compare ${id}.` });
		await accept(pg, other.id, Number(mentionsOnly.id), alice);
		assert.equal(await status(), 'open', 'a mention in an answer alone does not connect the problem being asked');
	});
});
