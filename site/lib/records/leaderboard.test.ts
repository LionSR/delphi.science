import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { leaderboard } from './leaderboard.ts';
import { load } from './load.ts';

test('the leaderboard counts teams once, leaves out the own group, and can rank the last 30 days', async () => {
	const db = await migratedDb();
	const day = (ago: number) => new Date(Date.now() - ago * 86_400_000).toISOString().slice(0, 10);
	const work = (id: string, authors: string[], ago: number) => ({ id, source: id.split('/')[0], title: id, url: `https://example.org/${id}`, authors, published: day(ago) });
	await load(db, [
		work('openai-math/Old', ['OpenAI'], 200), work('openai-math/New', ['OpenAI'], 20), work('arxiv/2601.00001', ['Human'], 200),
		work('arxiv/2601.00002', ['Ada', 'Ben'], 100), work('arxiv/2601.00003', ['Ada', 'Ben'], 90), work('arxiv/2601.00004', ['Cleo'], 80), work('arxiv/2601.00005', ['Dan'], 5),
	]);
	await db.query(`UPDATE open_index.records SET origin = 'ai-generated' WHERE source = 'openai-math'`);
	const cite = (citing: string, cited: string, own = false) =>
		db.query(`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, eligible, same_group, extractor) VALUES ($1,$1,split_part($1,'/',1),$2,'cites',true,$3,'test')`, [citing, cited, own]);
	for (const n of [2, 3, 4]) await cite(`arxiv/2601.0000${n}`, 'openai-math/Old');
	await cite('arxiv/2601.00005', 'openai-math/New');
	await cite('openai-math/Old', 'openai-math/New', true);
	await cite('arxiv/2601.00005', 'arxiv/2601.00001');
	const short = (rows: Awaited<ReturnType<typeof leaderboard>>) => rows.map((r) => [r.id, r.teams, r.works, r.month]);
	assert.deepEqual(short(await leaderboard(db)), [['openai-math/Old', 2, 3, 0], ['openai-math/New', 1, 1, 1]]);
	assert.deepEqual(short(await leaderboard(db, 'month')), [['openai-math/New', 1, 1, 1]]);
	await db.close();
});
