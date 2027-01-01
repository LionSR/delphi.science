import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { load } from '#lib/records/load.ts';
import { migratedDb } from '#lib/testing.ts';
import { unvote, vote, votes } from './votes.ts';

const records = Array.from({ length: 30 }, (_, i) => ({
	id: `arxiv/2611.${12340 + i}`, source: 'arxiv', title: `Test paper ${i}`, url: `https://example.org/${i}`,
}));
const manual = { login: 'owner', agent: '' };
const agent = { login: 'owner', agent: 'daily-picks' };
const created = (result: Awaited<ReturnType<typeof vote>>) => {
	assert.ok('created' in result);
	return result.created;
};

test('an account can upvote any number of records in a day', async () => {
	const db = await migratedDb();
	try {
		await load(db, records);
		for (const [i, record] of records.entries()) assert.equal((await vote(db, record.id, i % 2 ? agent : manual, { value: 1 })).score, 1);
		const triggers = await db.query<{ tgname: string }>("select tgname from pg_trigger where tgrelid = 'open_index.votes'::regclass and not tgisinternal");
		assert.deepEqual(triggers.rows, [{ tgname: 'votes_tally' }], 'a vote is only counted, never checked against a limit');
	} finally { await db.close(); }
});

test('an account has one vote on a record, whichever client casts it', async () => {
	const db = await migratedDb();
	try {
		await load(db, records);
		const id = records[0].id;
		const up = { value: 1, ifAbsent: true } as const;
		assert.equal(created(await vote(db, id, agent, up)), true);
		assert.equal(created(await vote(db, id, manual, up)), false, 'a retry keeps the first vote');
		assert.equal((await votes(db, id))[0].agent, agent.agent);
		assert.equal((await vote(db, id, manual, { value: -1 })).score, -1, 'without ifAbsent the vote is replaced');
		assert.deepEqual((await votes(db, id)).map((v) => [v.voter, v.agent, v.value]), [['owner', '', -1]]);
		assert.equal((await unvote(db, id, manual)).score, 0);
		assert.equal(created(await vote(db, id, agent, up)), true, 'a removed vote can be cast again');
		assert.equal((await vote(db, id, { login: 'someone-else', agent: '' }, { value: 1 })).score, 2);
	} finally { await db.close(); }
});
