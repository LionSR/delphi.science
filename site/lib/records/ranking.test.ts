// The order of a text search.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { load, type Item } from './load.ts';
import { search, SORTS, topMatches } from './query.ts';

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

const response = (n: number) => ({ url: `https://example.org/${n}`, title: `Response ${n}`, added: '2026-01-05' });

test('the order of a text search is that of its points, computed from every matching record', async () => {
	const db = await migratedDb();
	try {
		await load(db, [
			item(1, 'Lattice paths'),
			item(2, 'Lattice paths in a strip and the count of their returns'),
			item(3, 'Walks', { summary: 'Lattice paths, and lattice paths again.', discussion: [response(1), response(2)] }),
			item(4, 'Walks in a cone', { summary: 'A lattice. '.repeat(9), published: '2026-01-04' }),
			item(5, 'Walks in a cone', { summary: 'A lattice. '.repeat(9), published: '2026-01-03' }),
			item(6, 'Prime gaps', { authors: ['Lattice Paths'], discussion: [response(3)] }),
			item(7, 'Paths', { authors: ['Ada Lattice'], summary: 'Paths.' }),
			item(8, 'Unrelated'),
		]);
		await db.query(`UPDATE open_index.records SET citations_count = 3 WHERE id = 'arxiv/2601.00005'`);
		await db.query(`UPDATE open_index.records SET citations_count = 1 WHERE id = 'arxiv/2601.00006'`);
		// [search, its terms, the condition it puts on a record]
		for (const [q, terms, where] of [
			['lattice', ['lattice'], '(r.all_tsv @@ e1 OR r.au_tsv @@ s1)'],
			['lattice paths', ['lattice', 'paths'], '(r.all_tsv @@ e1 OR r.au_tsv @@ s1) AND (r.all_tsv @@ e2 OR r.au_tsv @@ s2)'],
			['title:lattice', ['lattice'], 'r.ti_tsv @@ e1'],
		] as const) {
			const two = [terms[0], terms[1] ?? terms[0]];
			const { rows } = await db.query<{ id: string }>(
				`SELECT r.id FROM open_index.records r,
				   (SELECT plainto_tsquery('english', $1) AS e1, plainto_tsquery('english', $2) AS e2,
				           plainto_tsquery('simple', $1) AS s1, plainto_tsquery('simple', $2) AS s2) t,
				   LATERAL (SELECT ts_rank_cd(r.all_tsv, ${terms.length > 1 ? 'e1 || e2' : 'e1'}) AS rank) k
				 WHERE ${where}
				 ORDER BY rank / (rank + 1)
				          + CASE WHEN r.ti_tsv @@ (e1 && e2) THEN 1 + 1.0 / length(r.ti_tsv) WHEN r.au_tsv @@ (s1 && s2) THEN 1 ELSE 0 END
				          + 0.4 * ln(1 + r.citations_count + r.discussed) DESC, r.published DESC NULLS LAST, r.id`,
				two,
			);
			const ids = rows.map((r) => r.id);
			assert.ok(ids.length > 1, `${q} finds several records`);
			assert.deepEqual((await search(db, q)).results.map((r) => r.id), ids, q);
			let total = 0;
			const shared = await search(db, q, {}, async (query) => {
				const hits = await topMatches(db, query);
				total = hits.total;
				return hits;
			});
			assert.deepEqual(shared.results.map((r) => r.id), ids, `${q}: the shared ranking is the same`);
			assert.equal(total, ids.length);
		}
	} finally {
		await db.close();
	}
});

test('a text search in any other order lists every match, and reads no record without the words', async () => {
	const db = await migratedDb();
	try {
		// Newer records without the word, enough of them that an index in date order looks cheap to the planner. The
		// statistics are from before the matches: production has none for a rare word either.
		await db.query(`INSERT INTO open_index.records (id, source, url, title, published, record, content_hash)
			SELECT 'arxiv/2602.' || n, 'arxiv', 'https://arxiv.org/abs/2602.' || n, 'Prime gaps ' || n, date '2026-02-01', '{}', ''
			FROM generate_series(10001, 13000) n`);
		await db.query('ANALYZE open_index.records');
		await load(db, [
			item(1, 'Lattice paths', { discussion: [response(1)] }),
			item(2, 'Walks', { summary: 'A lattice.', published: '2026-01-04' }),
			item(3, 'A lattice of subgroups', { published: undefined }),
			item(4, 'Prime gaps', { authors: ['Ada Lattice'], published: '2025-12-30', discussion: [response(2), response(3)] }),
			item(5, 'Lattice walks', { published: '2026-01-03' }),
		]);
		await db.query(`UPDATE open_index.records SET citations_count = 7, stars = 2, score = -1 WHERE id = 'arxiv/2601.00002'`);
		await db.query(`UPDATE open_index.records SET citations_count = 2, stars = 5, mentions_count = 4 WHERE id = 'arxiv/2601.00005'`);
		const newest = [2, 5, 1, 4, 3];
		const orders: Record<string, number[]> = {
			newest, oldest: [4, 1, 5, 2, 3], title: [3, 1, 5, 4, 2], cited: [2, 5, 1, 4, 3], stars: [5, 2, 1, 4, 3], mentions: [5, 2, 1, 4, 3],
		};
		let most = 0;
		const watched = { ...db, query: async (sql: string, params: unknown[]) => {
			const { rows } = await db.query<Record<string, string>>(`EXPLAIN ANALYZE ${sql}`, params);
			for (const row of rows) most = Math.max(most, Number(/Rows Removed by Filter: (\d+)/.exec(row['QUERY PLAN'])?.[1] ?? 0));
			return db.query(sql, params);
		} } as unknown as typeof db;
		for (const sort of SORTS.filter((s) => s !== 'relevance')) {
			for (const q of ['lattice', 'lattice source:arxiv', 'lattice NOT is:gone']) {
				most = 0;
				const all = await search(watched, q, { sort });
				const ids = all.results.map((r) => Number(String(r.id).slice(-1)));
				assert.deepEqual([...ids].sort(), [1, 2, 3, 4, 5], `${sort}: ${q} finds every match`);
				assert.equal(all.total, 5);
				if (orders[sort]) assert.deepEqual(ids, orders[sort], `${sort}: ${q}`);
				const pages = [];
				for (const page of [1, 2, 3]) pages.push(...(await search(watched, q, { sort, limit: 2, page })).results.map((r) => r.id));
				assert.deepEqual(pages, all.results.map((r) => r.id), `${sort}: ${q}, page by page`);
				assert.ok(most < 100, `${sort}: ${q} read ${most} records without the word`);
			}
		}
	} finally {
		await db.close();
	}
});
