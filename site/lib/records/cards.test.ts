import assert from 'node:assert/strict';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { feedCards } from './cards.ts';
import { load, type Item } from './load.ts';
import { search } from './query.ts';

const item = (id: string) => ({ id, source: 'arxiv', title: id, authors: [], url: '', published: '2026-10-05' }) as unknown as Item;

test('cards: citing works are counted by month, once per work, without the same group or ineligible ones', async () => {
	const db = await migratedDb();
	try {
		await load(db, ['arxiv/1', 'arxiv/2', 'arxiv/3', 'arxiv/4', 'arxiv/5'].map(item));
		await db.exec(`INSERT INTO open_index.citations (citing_key, citing_id, cited_id, relation, same_group, eligible, extractor, cited_at) VALUES
			('arxiv/2', 'arxiv/2', 'arxiv/1', 'cites', false, true, 'test', '2026-11-02'),
			('arxiv/2', 'arxiv/2', 'arxiv/1', 'uses', false, true, 'test', '2026-11-02'),
			('arxiv/3', 'arxiv/3', 'arxiv/1', 'cites', false, true, 'test', NULL),
			('arxiv/4', 'arxiv/4', 'arxiv/1', 'cites', true, true, 'test', '2026-11-02'),
			('arxiv/5', 'arxiv/5', 'arxiv/1', 'cites', false, false, 'test', '2026-11-02')`);
		const cards = new Map(await feedCards(db, ['arxiv/1', 'arxiv/2']));
		assert.deepEqual(cards.get('arxiv/1')?.citedMonths, { '2026-10': 1, '2026-11': 1 }, 'an undated citation takes the citing work\u2019s date');
		assert.equal(cards.get('arxiv/2')?.citedMonths, undefined);
	} finally {
		await db.close();
	}
});

test('is:paper leaves out repositories and problems', async () => {
	const db = await migratedDb();
	try {
		await load(db, [
			{ ...item('arxiv/1'), category: 'research' },
			{ ...item('github/a__b'), source: 'github', category: 'library' },
			{ ...item('unsolvedmath/1'), source: 'unsolvedmath', category: 'research', problem: { status: 'open' } },
		] as unknown as Item[]);
		assert.deepEqual((await search(db, 'is:paper')).results.map((r) => r.id), ['arxiv/1']);
	} finally {
		await db.close();
	}
});
