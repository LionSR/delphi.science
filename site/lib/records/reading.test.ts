// What a reader sees first: the latest responses, the response timeline and printed references.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { parseBibtex } from './bibtex.ts';
import { load, type Item } from './load.ts';
import { latestResponses } from './responses.ts';
import { placeOnTimeline } from './timeline.ts';

const item = (n: number, title: string, more: Partial<Item> = {}): Item => ({
	id: `arxiv/2601.0000${n}`, source: 'arxiv', category: 'research', url: `https://arxiv.org/abs/2601.0000${n}`, title, published: '2026-01-02', ...more,
});

test('latest responses: technical claims only, each response and each work once, newest first', async () => {
	const db = await migratedDb();
	try {
		const link = (url: string, stance: string | undefined, date: string) => ({ kind: 'web', url: `https://example.org/${url}`, title: url, date, ...(stance ? { stance } : {}) });
		await load(db, [
			item(1, 'First', { discussion: [link('old', 'confirms', '2026-01-03'), link('new', 'questions', '2026-01-09'), link('chat', 'reacts', '2026-01-20')] } as Partial<Item>),
			item(2, 'Second', { discussion: [link('both', 'extends', '2026-01-10'), link('plain', undefined, '2026-01-21')] } as Partial<Item>),
			item(3, 'Third', { discussion: [link('both', 'extends', '2026-01-10')] } as Partial<Item>),
		]);
		await db.query('UPDATE open_index.records SET citations_count = 5 WHERE id = $1', ['arxiv/2601.00003']);
		assert.deepEqual((await latestResponses(db)).map((r) => [r.title, r.work, r.stance]), [['both', 'Third', 'extends'], ['new', 'First', 'questions']]);
	} finally {
		await db.close();
	}
});

test('timeline: events fall in equal spans, stack in order, and undated or future ones are left out', () => {
	const events = ['2026-01-01', '2026-01-01', '2026-01-11', '2026', undefined, '2026-02-01'].map((date, i) => ({ date, i }));
	const { start, placed, rows } = placeOnTimeline(events, '2026-01-01', '2026-01-11', 10);
	assert.equal(start, '2026-01-01');
	assert.deepEqual(placed.map((p) => [p.event.i, p.column, p.row]), [[0, 0, 0], [1, 0, 1], [2, 9, 0]]);
	assert.equal(rows, 2);
	assert.equal(placeOnTimeline(events, '2026-01-05', '2026-01-11', 10).start, '2026-01-01', 'a response before publication starts the axis');
	assert.deepEqual(placeOnTimeline([], null, '2026-01-11', 10), { start: '2026-01-11', placed: [], rows: 0 });
});

test('references: a BibTeX entry prints as title, authors, venue and year', () => {
	assert.deepEqual(
		parseBibtex('@Article{ k2003, author = {Baker, Matthew H. and Ribet, Kenneth A.}, title = {{G}alois theory and $x_{1}$}, journal = "J. {T}h{\\\'e}or", pages = {11--32}, year = 2003 }'),
		{ title: 'Galois theory and $x_{1}$', authors: 'Matthew H. Baker, Kenneth A. Ribet', venue: "J. Th\\'eor", year: '2003' },
	);
	assert.equal(parseBibtex('@misc{a, author = {A and B and C and D}, title={T}}')?.authors, 'A, B, C et al.');
	assert.equal(parseBibtex('A. Weil, Sur les courbes, 1948.'), null);
	assert.equal(parseBibtex('@misc{a, note = {no title}}'), null);
});
