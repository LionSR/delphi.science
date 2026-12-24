import { strict as assert } from 'node:assert';
import { after, before, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { startTopic } from '#lib/posts/forum.ts';
import { load } from '#lib/records/load.ts';
import { myVotes, vote } from '#lib/records/votes.ts';
import { migratedDb } from '#lib/testing.ts';
import { castPendingVote } from './pending-vote.ts';

const ada = { login: 'ada', agent: '' };
const id = 'arxiv/2612.00001', own = 'github/ada__tool';
let db: PGlite;
before(async () => {
	db = await migratedDb();
	await load(db, [
		{ id, source: 'arxiv', title: 'Graph limits', url: 'https://arxiv.org/abs/2612.00001' },
		{ id: own, source: 'github', title: 'A tool', url: 'https://github.com/ada/tool', repo: 'https://github.com/ada/tool' },
	]);
});
after(() => db.close());
const mine = async (record: string) => (await myVotes(db, 'ada', [record])).get(record);
const cast = (v: unknown, back = `/r/${id}`) => castPendingVote(db, ada, typeof v === 'string' ? v : JSON.stringify(v), back);

test('a vote clicked before signing in is cast afterwards, and only the vote changes', async () => {
	assert.equal(await cast({ record: id, value: 1 }), `/r/${id}`);
	assert.equal((await mine(id))?.value, 1);
	assert.equal(await cast({ record: id, value: 1 }), `/r/${id}`);
	assert.equal((await mine(id))?.value, 1, 'the same vote again does not take it back');
	await vote(db, id, ada, { value: 1, emoji: '🤔' });
	await cast({ record: id, value: -1 });
	assert.deepEqual([(await mine(id))?.value, (await mine(id))?.emoji], [-1, '🤔']);
});

test('a refused vote says why on the page it came from, and signing in goes on', async () => {
	assert.equal(await cast({ record: own, value: 1 }, '/?sort=new'), '/?sort=new&notice=you%20cannot%20vote%20on%20your%20own%20repository');
	assert.match(await cast({ record: 'arxiv/none', value: 1 }), /\?notice=no%20record/);
	const broken = { query: async () => { throw new Error('down'); } } as never;
	const error = console.error; console.error = () => {};
	try { assert.match(await castPendingVote(broken, ada, JSON.stringify({ record: id, value: 1 }), '/'), /^\/\?notice=You%20are%20signed%20in/); } finally { console.error = error; }
	for (const bad of ['', 'x', 'null', '[]', '{"record":"arxiv/2612.00001","value":5}', '{"value":1}', '{"topic":"1","post":2,"value":1}']) assert.equal(await cast(bad, '/forum'), '/forum', bad);
});

test('a vote on a forum post waits the same way', async () => {
	await startTopic(db, { login: 'grace', agent: '' }, { title: 'Which bound is best?', body: 'I look for the best known bound.' }, async () => ({ decision: 'ACCEPT' as const, reason: 'ok', verification_needed: false }));
	const { rows: [c] } = await db.query<{ id: number; topic: number }>("SELECT id::int, topic_id::int AS topic FROM open_index.comments WHERE voter = 'grace'");
	assert.equal(await cast({ topic: c.topic, post: c.id, value: 1 }, `/forum/${c.topic}`), `/forum/${c.topic}`);
	const { rows } = await db.query<{ voter: string; value: number }>('SELECT voter, value::int FROM open_index.post_votes WHERE comment_id = $1', [c.id]);
	assert.deepEqual(rows, [{ voter: 'ada', value: 1 }]);
});
