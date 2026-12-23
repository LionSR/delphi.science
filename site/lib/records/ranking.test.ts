// The order of a text search.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { load, type Item } from './load.ts';
import { search, topMatches } from './query.ts';

const item = (n: number, title: string, more: Partial<Item> = {}): Item => ({
	id: `arxiv/2601.0000${n}`, source: 'arxiv', category: 'research', url: `https://arxiv.org/abs/2601.0000${n}`, title, published: '2026-01-02', ...more,
});

test('a text search puts the work it names and the works people cite above repeated words', async () => {
	const db = await migratedDb();
	try {
		const repeats = item(1, 'Notes on a lattice', { summary: 'The Example conjecture. '.repeat(12) });
		const named = item(2, 'The Example conjecture');
		const cited = item(3, 'Proof of the Example conjecture and its generalizations');
		const dash = item(4, 'On the Navier–Stokes problem');
		const hyphen = item(5, 'Navier-Stokes flows');
		const author = item(6, 'Prime gaps', { authors: ['Ada Exampleson'] });
		const about = item(7, 'A bound for a constant', { summary: 'We improve a bound of Ada Exampleson. '.repeat(6) });
		await load(db, [repeats, named, cited, dash, hyphen, author, about]);
		await db.query('UPDATE open_index.records SET citations_count = 40 WHERE id = $1', [cited.id]);
		const ids = async (q: string) => {
			const direct = (await search(db, q)).results.map((r) => r.id);
			assert.deepEqual((await search(db, q, {}, (k) => topMatches(db, k))).results.map((r) => r.id), direct, `${q}: the shared ranking is the same`);
			return direct;
		};
		assert.deepEqual(await ids('example conjecture'), [cited.id, named.id, repeats.id]);
		assert.deepEqual((await ids('navier-stokes')).sort(), [dash.id, hyphen.id], 'a hyphen finds a dash');
		assert.deepEqual((await ids('"navier-stokes"')).sort(), [dash.id, hyphen.id]);
		assert.deepEqual(await ids('Ada Exampleson'), [author.id, about.id]);
	} finally {
		await db.close();
	}
});
