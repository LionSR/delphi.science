import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { boardKey, citedLabs, labRanking, rank, shareRange, type RankingGroup } from './lab-ranking.ts';

const group = (g: Partial<RankingGroup>): RankingGroup => ({ recent: true, labs: ['openai'], models: [], uses: [], division: 'physics', subject: 'quant-ph', n: 1, ...g });

test('labs and models are ranked in every use and field, with the 30 days before', () => {
	const ranking = rank([
		group({ n: 5, uses: ['code'], models: ['gpt-6-astra'] }),
		group({ n: 4, labs: ['anthropic', 'openai'], uses: ['reasoning'], subject: 'gr-qc' }),
		group({ n: 3, labs: ['other'], division: 'math', subject: 'math.CO' }),
		group({ n: 7, labs: ['anthropic'], recent: false }),
	]);
	const labs = (use: Parameters<typeof boardKey>[0], field: Parameters<typeof boardKey>[1]) => {
		const { total, before, rows } = ranking.labs[boardKey(use, field)];
		return [total, before, rows.map((r) => [r.id, r.n, r.before])];
	};
	assert.deepEqual(labs('all', 'all'), [12, 7, [['openai', 9, 0], ['anthropic', 4, 7]]]);
	assert.deepEqual(labs('code', 'all'), [5, 0, [['openai', 5, 0]]]);
	assert.deepEqual(labs('all', 'physics'), [4, 0, [['anthropic', 4, 0], ['openai', 4, 0]]]);
	assert.deepEqual(labs('all', 'math'), [3, 0, []]);
	assert.deepEqual(ranking.models[boardKey('all', 'all')], { total: 5, before: 0, rows: [{ id: 'gpt-6-astra', name: 'GPT-6 Astra', lab: 'openai', n: 5, before: 0 }] });
});

test('the range of a share is wide for few papers and stays between 0 and 1', () => {
	const [low, high] = shareRange(50, 100);
	assert.ok(Math.abs(low - 0.404) < 0.001 && Math.abs(high - 0.596) < 0.001);
	assert.ok(shareRange(0, 30)[0] === 0 && shareRange(30, 30)[1] <= 1);
});

test('the queries run on the schema', async () => {
	const db = await migratedDb();
	assert.deepEqual((await labRanking(db)).labs[boardKey('all', 'all')], { total: 0, before: 0, rows: [] });
	assert.deepEqual(await citedLabs(db), []);
	await db.close();
});
