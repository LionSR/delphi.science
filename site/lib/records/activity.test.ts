import { strict as assert } from 'node:assert';
import { after, before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { flowDiagram } from '#app/activity/flow.ts';
import { publishedHref } from '#app/activity/format.ts';
import { monthlyValues, yearEnding } from '#app/activity/months.ts';
import { weeklySlopes } from '#app/activity/slopes.ts';
import { migratedDb } from '#lib/testing.ts';
import { citationNetwork, directCounts, sourceHistory, submissions } from './activity.ts';
import { load, type Item } from './load.ts';
import { search, sourceCounts } from './query.ts';

function work(id: string, published?: string): Item {
	return { id, source: id.split('/')[0], title: id, url: 'https://example.org/' + id, ...(published ? { published } : {}) };
}

test('weekly comparisons preserve both totals and a common linear scale when labels and ranks collide', () => {
	const row = (source: string, a: number, b: number) => ({ source, weeks: [a, b], days: [] });
	const totals = row('', 1013, 1705);
	const lines = weeklySlopes([totals, row('a', 1000, 800), row('b', 10, 801), row('c', 3, 104), row('d', 0, 0), row('e', 0, 0)]);
	assert.equal(lines.length, 3);
	assert.deepEqual(weeklySlopes([row('a', 0, 1), row('b', 0, 1)]), []);
	const many = weeklySlopes([totals, row('a', 1000, 800), row('b', 10, 801), row('c', 3, 100), row('d', 0, 1), row('e', 0, 3)]);
	assert.ok(many.some((line) => !line.source && line.latest.count === 4));
	for (const rows of [lines, many]) {
		for (const side of ['prior', 'latest'] as const) {
			const points = rows.map((line) => line[side]).sort((a, b) => a.label - b.label);
			assert.equal(
				points.reduce((sum, p) => sum + p.count, 0),
				totals.weeks[side === 'prior' ? 0 : 1],
			);
			for (const [i, p] of points.entries()) {
				assert.ok(Math.abs((100 - p.y) * 10 - p.count) < 1e-8);
				assert.ok(p.label >= 0 && p.label <= 100);
				if (i) {
					assert.ok(points[i - 1].y <= p.y);
					assert.ok(points[i - 1].label < p.label);
				}
			}
		}
	}
});

describe('public activity figures', () => {
	let db: PGlite;
	before(async () => {
		db = await migratedDb();
		await load(db, [
			work('arxiv/2612.00001', '2026-12-31'),
			work('arxiv/2612.00002', '2026-12-21'),
			work('openai-math/A', '2027-01-03'),
			work('hexagon/2612.00001', '2026-12-28'),
			work('openai-math/B', '2027-01-04'),
			work('formal-conjectures/A'),
			work('zenodo/42', '2027-02-01'),
			work('github/qa__repo', '2025-03-16'),
			work('web/earliest', '2026-11-09'),
			work('web/earlier', '2026-11-08'),
		]);
	});
	after(async () => db.close());

	test('counts eligible directed work pairs, including external and same-group citations, once across relations', async () => {
		assert.deepEqual(await citationNetwork(db), {
			citations: 0,
			citingWorks: 0,
			citedWorks: 0,
			sameGroup: 0,
			external: 0,
			pairs: [],
		});
		await db.query(`INSERT INTO open_index.citations
			(citing_key, citing_id, citing_source, cited_id, relation, eligible, same_group, extractor) VALUES
			('openai-math/A','openai-math/A','openai-math','arxiv/2612.00001','cites',true,false,'test'),
			('openai-math/A','openai-math/A','openai-math','arxiv/2612.00001','extends',true,true,'test'),
			('openai-math/A','openai-math/A','openai-math','arxiv/2612.00002','cites',true,false,'test'),
			('openai-math/A','openai-math/A','openai-math','openai-math/B','uses',true,true,'test'),
			('arxiv/2612.00001','arxiv/2612.00001','arxiv','openai-math/A','cites',true,false,'test'),
			('github/qa__fork',NULL,'github','arxiv/2612.00002','uses',false,false,'test'),
			('github/qa__external',NULL,'github','arxiv/2612.00001','reproduces',true,false,'test')`);
		const { pairs, ...totals } = await citationNetwork(db);
		assert.deepEqual(totals, { citations: 5, citingWorks: 3, citedWorks: 4, sameGroup: 2, external: 1 });
		assert.equal(pairs.length, 4);
		assert.deepEqual(pairs[0], {
			citing: 'openai-math',
			cited: 'arxiv',
			citations: 2,
			citingWorks: 1,
			citedWorks: 2,
			records: 2,
			sameGroup: 1,
			external: 0,
		});
		for (const pair of pairs) {
			const results = await search(db, `source:${pair.cited} cited_by:${pair.citing}`);
			assert.equal(results.total, pair.records);
		}
	});

	test('calendar months reconcile with the sidebar, including earlier years and records without dates', async () => {
		const { sources } = await sourceHistory(db, '2027-01-04');
		const totals = await sourceCounts(db);
		assert.deepEqual(new Map(sources.map((r) => [r.source, r.n])), new Map(totals.map((r) => [r.source, r.n])));
		for (const row of sources) {
			assert.equal(row.undated + Object.values(row.months).reduce((a, b) => a + b, 0), row.n);
		}
		const window = yearEnding('2027-01');
		const openai = sources.find((row) => row.source === 'openai-math')!;
		const github = sources.find((row) => row.source === 'github')!;
		assert.deepEqual(monthlyValues(openai, window).slice(-2), [0, 2]);
		assert.deepEqual(
			monthlyValues(
				sources.find((r) => r.source === 'arxiv')!,
				window,
			).slice(-2),
			[2, 0],
		);
		assert.deepEqual(monthlyValues(github, window), Array(12).fill(0));
		assert.deepEqual(monthlyValues(github, window, true), Array(12).fill(1));
		for (const cumulative of [false, true]) {
			const period = cumulative ? '[* TO 2027-01]' : '2027-01';
			const query = new URL(publishedHref('', period), 'https://example.org').searchParams.get('q')!;
			const displayed = sources.reduce((sum, row) => sum + monthlyValues(row, window, cumulative).at(-1)!, 0);
			assert.equal((await search(db, query)).total, displayed);
		}
	});

	test('a backfill keeps its original publication week, apart from direct submissions and undated records', async () => {
		await db.exec(`SET TIME ZONE 'America/Los_Angeles';
			UPDATE open_index.records SET added_at = '2027-01-03T23:59:59Z';
			INSERT INTO open_index.submissions (url,record_id,voter,at) VALUES
			('https://example.org/1','github/qa__repo','qa','2026-12-29T04:00:00Z'),
			('https://example.org/2','zenodo/42','qa','2027-01-04T00:00:00Z'),
			('https://example.org/3','web/earlier','qa','2027-01-02T00:00:00Z');
			UPDATE open_index.records SET gone = true WHERE id='web/earlier'`);
		const until = '2027-01-04';
		const history = await sourceHistory(db, until);
		const { published, direct, missingDates, undated } = submissions(history, await directCounts(db, until));
		assert.deepEqual(published[0].weeks, [1, 0, 0, 0, 0, 0, 1, 3]);
		assert.deepEqual(published[0].days, [1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 1]);
		assert.deepEqual(direct[0].days, [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0]);
		assert.equal(published.find((row) => row.source === 'github')?.weeks.at(-1), 0);
		assert.equal(direct.find((row) => row.source === 'github')?.weeks.at(-1), 1);
		assert.equal(undated, 1);
		assert.deepEqual(missingDates, ['formal-conjectures']);
		assert.equal(
			published.find((row) => row.source === 'formal-conjectures'),
			undefined,
		);
		assert.equal(published.find((row) => row.source === 'zenodo')?.weeks.at(-1), 0);
		for (const rows of [published, direct]) {
			for (const field of ['weeks', 'days'] as const) {
				rows[0][field].forEach((value, i) =>
					assert.equal(
						value,
						rows.slice(1).reduce((sum, r) => sum + r[field][i], 0),
					),
				);
			}
		}
	});
});

test('both margins and the grouped ribbons conserve citations, including long tails and a single pair', () => {
	for (const size of [1, 6, 7, 8, 15]) {
		const pairs = Array.from({ length: size }, (_, i) => ({ citing: 'a' + i, cited: 'b' + (size - i), citations: i + 1 }));
		if (size > 1) pairs.push({ citing: 'a0', cited: 'b0', citations: 5 });
		const graph = flowDiagram(pairs);
		const total = pairs.reduce((sum, p) => sum + p.citations, 0);
		assert.equal(
			graph.bands.reduce((sum, b) => sum + b.count, 0),
			total,
		);
		for (const side of ['citing', 'cited'] as const) {
			const nodes = graph[side];
			assert.ok(nodes.length <= 7);
			assert.deepEqual(new Set(nodes.flatMap((node) => node.sources)), new Set(pairs.map((p) => p[side])));
			assert.equal(
				nodes.reduce((sum, node) => sum + node.total, 0),
				total,
			);
			for (const node of nodes) {
				const bands = graph.bands.filter((b) => b[side] === node);
				assert.equal(
					bands.reduce((sum, b) => sum + b.count, 0),
					node.total,
				);
				assert.ok(Math.abs(bands.reduce((sum, b) => sum + b.height, 0) - node.height) < 1e-8);
				assert.ok(node.top >= 0 && node.top + node.height <= graph.height);
				assert.ok(bands.every((b) => !b.path.includes('NaN')));
			}
		}
	}
});
