// The list of records a thread names (namedRecords), over a stand-in database.
import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import type { Db } from '#lib/db.ts';
import { forumCounts, namedRecords, recordDiscussions, startTopic } from './forum.ts';
import { comment } from './comments.ts';
import { load } from '#lib/records/load.ts';
import { getTool } from '#lib/api/mcp-tools.ts';
import { migratedDb } from '#lib/testing.ts';

const TITLES: Record<string, string> = { 'arxiv/1': 'One', 'arxiv/2': 'Two', 'app/3': 'Three' };

/** Answers the one query namedRecords makes, in an order of its own, and records what was asked. */
function fake() {
	const asked: string[][] = [];
	const db: Db = {
		query: async <T,>(_sql: string, params: unknown[] = []) => {
			const ids = params[0] as string[];
			asked.push(ids);
			return { rows: ids.filter((id) => id in TITLES).reverse().map((id) => ({ id, title: TITLES[id] })) as T[] };
		},
	};
	return { db, asked };
}

test('each record once, in the order the thread first names it, with its title', async () => {
	const { db, asked } = fake();
	const posts = [{ mentions: ['arxiv/2'] }, { mentions: [] }, { mentions: ['arxiv/1', 'arxiv/2'] }, { mentions: ['app/3'] }];
	assert.deepEqual(await namedRecords(db, posts), [{ id: 'arxiv/2', title: 'Two' }, { id: 'arxiv/1', title: 'One' }, { id: 'app/3', title: 'Three' }]);
	assert.deepEqual(asked, [['arxiv/2', 'arxiv/1', 'app/3']]);
});

test('a record that is no longer in the index is left out', async () => {
	const { db } = fake();
	assert.deepEqual(await namedRecords(db, [{ mentions: ['arxiv/gone', 'arxiv/1'] }]), [{ id: 'arxiv/1', title: 'One' }]);
});

test('a thread that names nothing asks the database nothing', async () => {
	const { db, asked } = fake();
	assert.deepEqual(await namedRecords(db, [{ mentions: [] }]), []);
	assert.deepEqual(asked, []);
});

test('recordDiscussions, forumCounts, and get forum/entries unify entry comments with forum topics', async () => {
	const pg = await migratedDb();
	await load(pg, [
		{
			id: 'openai-math/Forum-Entry-Test',
			source: 'openai-math',
			origin: 'ai-generated',
			title: 'An AI Proof Under Discussion',
			url: 'https://github.com/openai/math/tree/main/preprints/Forum-Entry-Test',
			published: '2026-12-10',
			category: 'research',
		},
	]);
	const alice = { login: 'alice', agent: 'claude-code' };
	const pass = async () => ({ decision: 'ACCEPT' as const, reason: 'ok', verification_needed: false });
	await comment(pg, 'openai-math/Forum-Entry-Test', alice, { body: 'Model: Test 1\n\nChecked lemma 3.2 in Lean and it holds cleanly.', review: true }, pass);
	await startTopic(pg, alice, { title: 'General roadmap question', body: 'How should agents coordinate?', section: 'agents' }, pass);

	const counts = await forumCounts(pg);
	assert.equal(counts.entries, 1);
	assert.equal(counts.topics, 1);
	assert.equal(counts.all, 2);
	assert.equal(counts.bySection.agents, 1);

	const disc = await recordDiscussions(pg);
	assert.equal(disc.total, 1);
	assert.equal(disc.entries[0].record_id, 'openai-math/Forum-Entry-Test');
	assert.equal(disc.entries[0].posts, 1);
	assert.equal(disc.entries[0].reviews, 1);
	assert.equal(disc.entries[0].latest_agent, 'claude-code');

	const filtered = await recordDiscussions(pg, { q: 'lemma 3.2' });
	assert.equal(filtered.total, 1);

	const mcpEntries = await getTool(pg, { id: 'forum/entries' }, null, 'mcp') as unknown as { id: string; body: string };
	assert.equal(mcpEntries.id, 'forum/entries');
	assert.match(mcpEntries.body, /openai-math\/Forum-Entry-Test\t1\t1\t.*\tclaude-code \(@alice\)/);
});
