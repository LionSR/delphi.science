// A search for problems reads the problem table instead of the JSON of every record. It must find the same records in the
// same order: the list of all records in that order, filtered by what each record's own JSON says.
import { strict as assert } from 'node:assert';
import { after, before, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { migratedDb } from '#lib/testing.ts';
import { load } from './load.ts';
import { compile, SORTS } from './query-compiler.ts';
import { flagCounts, search } from './query.ts';

type Entry = Parameters<typeof load>[1][number];
type Problem = NonNullable<Entry['problem']>;
const pick = <T>(list: T[], i: number) => list[i % list.length];
const day = (ago: number) => new Date(Date.now() - ago * 86_400_000).toISOString().slice(0, 10);
const records = Array.from({ length: 72 }, (_, i): Entry & { id: string } => {
	const problem: Problem | undefined = i % 3 === 0 ? undefined : {
		status: pick(['open', 'partial', 'solved', 'open', 'open'] as const, i),
		...(i % 4 ? { collection: pick(['Kourovka', 'millennium', 'kourovka'], i) } : {}),
		...(i % 5 ? {} : { verification: 'checker' as const }),
		...(i % 7 ? {} : { prize: '$100' }),
		...(i % 8 ? {} : { claimed_solved: true }),
		...(i % 11 ? {} : { disputed: true }),
	};
	return {
		id: `src${i % 4}/item-${String((i * 37) % 72).padStart(2, '0')}`, source: `src${i % 4}`, title: `Title ${pick(['b', 'A', 'c', 'd'], i)} ${i % 9}`,
		url: `https://example.org/${i}`, published: day(3 * (i % 20)), division: 'math', subject: pick(['math.GR', 'math.NT'], i),
		...(i % 6 ? {} : { discussion: [{ url: `https://example.org/reply/${i}`, title: 'Reply', stance: pick(['confirms', 'refutes', 'extends'] as const, i / 6), date: day(i % 40) }] }),
		...(problem ? { problem } : {}),
	};
});
const problemOf = new Map(records.map((r) => [r.id, r.problem]));
const QUERIES: Record<string, (p: Problem) => boolean> = {
	'is:problem': () => true,
	'is:open': (p) => p.status === 'open',
	'is:partial': (p) => p.status === 'partial',
	'is:solved': (p) => p.status === 'solved',
	'is:checker': (p) => p.verification === 'checker',
	'is:prize': (p) => Boolean(p.prize),
	'is:claimed-solved': (p) => p.claimed_solved === true,
	'collection:KOUROVKA': (p) => p.collection?.toLowerCase() === 'kourovka',
	'is:open collection:kourovka': (p) => p.status === 'open' && p.collection?.toLowerCase() === 'kourovka',
	'is:problem ANDNOT is:open': (p) => p.status !== 'open',
	'(is:prize OR collection:millennium)': (p) => Boolean(p.prize) || p.collection === 'millennium',
};
const ids = (page: Awaited<ReturnType<typeof search>>) => page.results.map((r) => String(r.id));
let pg: PGlite;

before(async () => {
	pg = await migratedDb();
	await load(pg, records);
	await pg.query(`UPDATE open_index.records r SET stars = n % 5, mentions_count = n % 4, citations_count = n % 6, score = n % 3 - 1
		FROM (SELECT id, row_number() OVER (ORDER BY md5(id))::int AS n FROM open_index.records) x WHERE x.id = r.id`);
});
after(() => pg.close());

for (const sort of SORTS) {
	test(`problems sorted by ${sort} are the list of all records, filtered`, async () => {
		const all = ids(await search(pg, '', { sort, limit: 100 }));
		assert.equal(all.length, records.length);
		for (const [q, matches] of Object.entries(QUERIES)) {
			const expected = all.filter((id) => { const p = problemOf.get(id); return p !== undefined && matches(p); });
			assert.ok(expected.length > 1, `${q} has something to order`);
			const found = await search(pg, q, { sort, limit: 100 });
			assert.deepEqual([ids(found), found.total], [expected, expected.length], `${q} by ${sort}`);
			const second = await search(pg, q, { sort, limit: 3, page: 2 });
			assert.deepEqual(ids(second), expected.slice(3, 6), `page 2 of ${q} by ${sort}`);
		}
	});
}

test('a problem filter next to one that the problem table lacks still finds the same records', async () => {
	const every = ids(await search(pg, 'is:discussed', { sort: 'newest', limit: 100 }));
	for (const [q, matches] of Object.entries(QUERIES)) {
		const expected = every.filter((id) => { const p = problemOf.get(id); return p !== undefined && matches(p); });
		assert.deepEqual(ids(await search(pg, `is:discussed ${q}`, { sort: 'newest', limit: 100 })), expected, q);
	}
	const others = ids(await search(pg, 'NOT collection:kourovka', { limit: 100 }));
	assert.equal(others.length, records.filter((r) => r.problem?.collection?.toLowerCase() !== 'kourovka').length);
});

test('a debated record is one that a response refutes or a problem marked as disputed', async () => {
	const debated = (r: Entry) => Boolean(r.problem?.disputed || r.discussion?.some((d) => d.stance === 'refutes' || d.stance === 'questions'));
	for (const [q, matches] of [
		['is:disputed', debated], ['is:debated is:problem', (r: Entry) => debated(r) && Boolean(r.problem)], ['NOT is:disputed', (r: Entry) => !debated(r)],
	] as const) {
		const expected = records.filter(matches).map((r) => r.id).sort();
		assert.ok(expected.length > 1, q);
		assert.deepEqual(ids(await search(pg, q, { limit: 100 })).sort(), expected, q);
	}
	assert.deepEqual(await flagCounts(pg, ['disputed']), { disputed: records.filter(debated).length });
});

test('no problem filter unpacks the JSON of the records', () => {
	for (const q of [...Object.keys(QUERIES), 'is:disputed'])
		for (const allowProblems of [true, false]) assert.doesNotMatch(compile(q, allowProblems).where, /r\.record\b/, q);
});
