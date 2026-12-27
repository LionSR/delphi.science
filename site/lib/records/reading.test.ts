// The response timeline and printed references.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { parseBibtex } from './bibtex.ts';
import { monthTicks, noteBox, placeOnTimeline, timelineStart } from './timeline.ts';

test('timeline: events fall in equal spans and stack in order; early ones sit at the start, undated or future ones are left out', () => {
	const events = ['2026-01-01', '2025-03-01', '2026-01-11', '2026', undefined, '2026-02-01'].map((date, i) => ({ date, i }));
	const { placed, rows } = placeOnTimeline(events, '2026-01-01', '2026-01-11', 10);
	assert.deepEqual(placed.map((p) => [p.event.i, p.column, p.row]), [[0, 0, 0], [1, 0, 1], [2, 9, 0]]);
	assert.equal(rows, 2);
	assert.equal(timelineStart('2026-01-05', [{ date: '2026-01-03' }, { date: '2026' }], '2026-01-11'), '2026-01-03', 'a response before publication starts the axis');
	assert.equal(timelineStart(null, [], '2026-01-11'), null);
	assert.equal(timelineStart('2014-01-01', [], '2026-12-22', [{ date: '2026-08-27' }]), '2026-08-27', 'years without an event are left out');
	assert.equal(timelineStart('2026-01-01', [], '2026-01-11', [{ date: '2026-01-03' }]), '2026-01-01');
	assert.deepEqual(monthTicks('2026-09-08', '2026-12-21').map((t) => t.month), ['2026-10', '2026-11'], 'December is too close to the end');
	assert.ok(monthTicks('2020-01-15', '2026-12-21').length <= 6);
	assert.deepEqual(monthTicks('2026-12-20', '2026-12-21'), []);
});

test('timeline: the label beside a dot has only the room between the dot and the end of the axis', () => {
	assert.deepEqual(noteBox(0, 10), { left: '5%', maxWidth: '95%' });
	assert.deepEqual(noteBox(4, 10), { left: '45%', maxWidth: '55%' });
	assert.deepEqual(noteBox(5, 10), { right: '45%', maxWidth: '55%' }, 'from the middle on it ends at the dot');
	assert.deepEqual(noteBox(9, 10), { right: '5%', maxWidth: '95%' });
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
