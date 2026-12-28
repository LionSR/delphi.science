// Page helpers: where a record stands, its source tag, and where to read the original.
import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { formatSameAsLabel, isoDay, oneLine, original, reception, source, tally } from './view.ts';

test('tally uses singular and plural nouns for responses, reviews, comments, and mentions', () => {
	assert.equal(tally({ score: 2, discussed: 1, reviews: 1, comments: 1, mentions: 1 }), 'score 2 · 1 response · 1 review · 1 comment · mentioned by 1 person');
	assert.equal(tally({ discussed: 3, reviews: 2, comments: 4, citations: 5, mentions: 2 }), '3 responses · 2 reviews · 4 comments · cited by 5 · mentioned by 2 people');
});

test('a record with a reviewed or AI-generated reception shows it; anything else shows none', () => {
	const stands = { text: 'Withdrawn after a sign error.', written: '2026-10-07', links: ['https://e.org/a'], reviewed_by: 'LionSR' };
	assert.deepEqual(reception({ reception: stands }), stands);
	const auto = { text: 'Independent Lean checks passed.', written: '2026-12-23', links: ['https://e.org/b'], drafted_by: 'helium' };
	assert.deepEqual(reception({ reception: auto }), auto);
	for (const r of [{}, { reception: {} }, { reception: { text: '' } }, { reception: 'text' }]) assert.equal(reception(r), null);
});

test('a source tag links to the index filtered by source, never to the work itself', () => {
	const tag = source('arxiv');
	assert.equal(tag.name, 'arXiv');
	assert.equal(tag.href, '/?q=source:arxiv');
	assert.match(tag.title, /^All arXiv works on /);
	assert.equal(source('unknown').name, 'unknown');
});

test('the original is the record url, shown without scheme or www. and with its host; records without a url have none', () => {
	assert.deepEqual(original({ url: 'https://arxiv.org/abs/2610.31580' }),
		{ href: 'https://arxiv.org/abs/2610.31580', host: 'arxiv.org', label: 'arxiv.org/abs/2610.31580' });
	assert.deepEqual(original({ url: 'https://www.anthropic.com/research/agents-in-biology/' }),
		{ href: 'https://www.anthropic.com/research/agents-in-biology/', host: 'anthropic.com', label: 'anthropic.com/research/agents-in-biology' });
	const long = `https://example.org/${'a'.repeat(80)}`;
	const shown = original({ url: long })!;
	assert.equal(shown.href, long);
	assert.equal(shown.label.length, 60);
	assert.ok(shown.label.endsWith('…'));
	for (const r of [{}, { url: '' }, { url: 'ftp://x.org/a' }, { url: 42 }]) assert.equal(original(r), null);
});

test('formatSameAsLabel formats cross-listed record IDs consistently in full and compact forms', () => {
	assert.equal(formatSameAsLabel('arxiv/2610.20058'), 'arXiv:2610.20058');
	assert.equal(formatSameAsLabel('palomar/PALOMAR-1'), 'PALOMAR-1 (Palomar)');
	assert.equal(formatSameAsLabel('palomar/PALOMAR-1', true), 'Palomar');
	assert.equal(formatSameAsLabel('app/APP-1'), 'APP-1 (APP)');
	assert.equal(formatSameAsLabel('app/APP-1', true), 'APP');
	assert.equal(formatSameAsLabel('github/org__repo'), 'GitHub: org/repo');
	assert.equal(formatSameAsLabel('lean/a__b'), 'Lean: a/b');
});

test('isoDay takes a Date or an ISO string, and gives nothing for none', () => {
	assert.equal(isoDay(new Date('2026-12-10T15:30:00Z')), '2026-12-10');
	assert.equal(isoDay('2026-11-05T00:00:00Z'), '2026-11-05');
	assert.equal(isoDay('2026-09-01'), '2026-09-01');
	assert.equal(isoDay(null), '');
	assert.equal(isoDay(undefined), '');
});

test('oneLine trims and makes each run of whitespace one space', () => {
	assert.equal(oneLine('  A title\n over\ttwo   lines '), 'A title over two lines');
	assert.equal(oneLine(null), '');
	assert.equal(oneLine(12), '12');
});
