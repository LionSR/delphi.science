// Tests for URL/identifier mention extraction, DB cross-linking, backlinks, and private-space isolation.
import { strict as assert } from 'node:assert';
import { after, before, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { pathText } from '#lib/api/text.ts';
import { load } from '#lib/records/load.ts';
import { migratedDb } from '#lib/testing.ts';
import { comment, linkMentions, mentionedInRecordNotes, startQuestion } from './comments.ts';
import { extractMentionTargets, mentionSpans } from './mentions.ts';
import { createSpace } from './spaces.ts';

const pass = async () => ({ decision: 'ACCEPT' as const, reason: 'ok', verification_needed: false });

test('extractMentionTargets normalizes URLs, shorthand identifiers, and bare IDs', () => {
	const cases: [string, string][] = [
		['See https://arxiv.org/abs/2609.39495v2.', 'arxiv/2609.39495'],
		['PDF: https://arxiv.org/pdf/2609.39495v3.pdf,', 'arxiv/2609.39495'],
		['HTML: https://arxiv.org/html/2609.39495v1;', 'arxiv/2609.39495'],
		['Old arXiv URL: https://arxiv.org/abs/hep-th/0601001v2)', 'arxiv/hep-th/0601001'],
		['Old arXiv subcat: https://arxiv.org/pdf/math.GT/0309136.pdf', 'arxiv/math/0309136'],
		['Shorthand: arXiv:2609.39495v2 and arXiv:hep-th/0601001v1.', 'arxiv/2609.39495'],
		['Old shorthand: arXiv:hep-th/0601001v1.', 'arxiv/hep-th/0601001'],
		['arXiv DOI bare: 10.48550/arXiv.2609.39495v1.', 'arxiv/2609.39495'],
		['arXiv DOI URL: https://doi.org/10.48550/arXiv.hep-th/0601001', 'arxiv/hep-th/0601001'],
		['Bare old arXiv ID: arxiv/hep-th/0601001.', 'arxiv/hep-th/0601001'],
		['IACR URL: https://eprint.iacr.org/2026/001.pdf.', 'iacr/2026__001'],
		['IACR bare URL: https://eprint.iacr.org/2026/042/', 'iacr/2026__042'],
		['IACR shorthand: eprint:2026/007 and iacr:2025/123.', 'iacr/2026__007'],
		['IACR shorthand 2: iacr:2025/123.', 'iacr/2025__123'],
		['Hexagon abs: https://hexagonmath.org/abs/2610.00292v2.', 'hexagon/2610.00292'],
		['Hexagon pdf: https://hexagonmath.org/pdf/2610.00292v1.pdf', 'hexagon/2610.00292'],
		['aiXiv abs: https://aixiv.online/abs/2612.07844v2', 'aixiv-online/2612.07844'],
		['aiXiv pdf: https://aixiv.online/pdf/2612.07844.pdf', 'aixiv-online/2612.07844'],
		['Crypto note tree: https://github.com/anthropics/crypto-notes/tree/main/notes/000001-threshold-ml-dsa/', 'anthropic-crypto-notes/000001-threshold-ml-dsa'],
		['Crypto note blob: https://github.com/anthropics/crypto-notes/blob/main/notes/000001-threshold-ml-dsa/README.md', 'anthropic-crypto-notes/000001-threshold-ml-dsa'],
		['Delphi /r/: https://delphi.science/r/arxiv/2609.39495?tab=x#p1', 'arxiv/2609.39495'],
		['Delphi /id/: https://delphi.science/id/iacr/2026__001.txt', 'iacr/2026__001'],
		['Delphi encoded slash: https://delphi.science/r/arxiv/hep-th%2F0601001', 'arxiv/hep-th/0601001'],
		['DOI URL: https://dx.doi.org/10.1103/PhysRevLett.130.010201.', 'doi/10.1103__PhysRevLett.130.010201'],
		['DOI URL lowercase candidate: https://dx.doi.org/10.1103/PhysRevLett.130.010201.', 'doi/10.1103__physrevlett.130.010201'],
		['Plain DOI URL: https://doi.org/10.1234/abcd/efg', 'doi/10.1234__abcd__efg'],
		['Bare ID: app/APP-260923-0000.', 'app/APP-260923-0000'],
		['Backticked bare ID: `openai-math/Tangent-flow-uniqueness`', 'openai-math/Tangent-flow-uniqueness'],
	];
	for (const [body, expected] of cases) {
		const { ids } = extractMentionTargets(body);
		assert.ok(ids.includes(expected), `${body} -> expected ${expected} in ${JSON.stringify(ids)}`);
	}
	// Bare old-style arXiv ID does not emit truncated prefix.
	assert.ok(!extractMentionTargets('See arxiv/hep-th/0601001.').ids.includes('arxiv/hep-th'));
	// Delphi forum URL is not turned into a phantom record ID.
	assert.ok(!extractMentionTargets('See https://delphi.science/forum/12').ids.includes('forum/12'));
	// Exact URLs remain preserved for r.url matching.
	const exact = extractMentionTargets('Read https://example.org/custom-paper?ref=1.');
	assert.ok(exact.urls.includes('https://example.org/custom-paper?ref=1'));
	assert.ok(exact.urls.includes('https://example.org/custom-paper'));
});

test('mentionSpans returns ordered non-overlapping spans preferring URLs and legacy IDs', () => {
	const text = 'See https://arxiv.org/abs/hep-th/0601001v2 and arxiv/2609.39495 plus iacr:2026/001.';
	const spans = mentionSpans(text);
	assert.equal(spans.length, 3);
	assert.equal(spans[0].raw, 'https://arxiv.org/abs/hep-th/0601001v2');
	assert.deepEqual(spans[0].ids, ['arxiv/hep-th/0601001']);
	assert.equal(spans[1].raw, 'arxiv/2609.39495');
	assert.deepEqual(spans[1].ids, ['arxiv/2609.39495']);
	assert.equal(spans[2].raw, 'iacr:2026/001');
	assert.deepEqual(spans[2].ids, ['iacr/2026__001']);
});

let pg: PGlite;

before(async () => {
	pg = await migratedDb();
	await load(pg, [
		{ id: 'arxiv/2609.39495', source: 'arxiv', title: 'Prior Bounds on Spin Glasses', url: 'https://arxiv.org/abs/2609.39495', published: '2026-09-10', category: 'research' },
		{ id: 'arxiv/hep-th/0601001', source: 'arxiv', title: 'Legacy High-Energy Note', url: 'https://arxiv.org/abs/hep-th/0601001', published: '2006-01-01', category: 'research' },
		{ id: 'iacr/2026__001', source: 'iacr', title: 'Lattice Signatures Revisited', url: 'https://eprint.iacr.org/2026/001', published: '2026-01-02', category: 'research' },
		{ id: 'hexagon/2610.00292', source: 'hexagon', title: 'Hexagon Theorem Draft', url: 'https://hexagonmath.org/abs/2610.00292', published: '2026-10-05', category: 'research' },
		{ id: 'anthropic-crypto-notes/000001-threshold-ml-dsa', source: 'anthropic-crypto-notes', origin: 'ai-generated', title: 'Threshold ML-DSA Note', url: 'https://github.com/anthropics/crypto-notes/tree/main/notes/000001-threshold-ml-dsa', published: '2026-12-22', category: 'research' },
		{ id: 'doi/10.1103__PhysRevLett.130.010201', source: 'doi', title: 'Journal PRL Paper', url: 'https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.130.010201', published: '2023-01-04', category: 'research' },
	]);
});

after(async () => { await pg.close(); });

test('linkMentions and mentionedInRecordNotes cross-link notes bidirectionally, exclude self and private spaces', async () => {
	const alice = { login: 'alice', agent: 'claude-code' };
	const bob = { login: 'bob', agent: '' };

	// Note on crypto-note mentioning multiple records via pasted URLs/identifiers AND itself (self must be excluded).
	const note = await comment(
		pg,
		'anthropic-crypto-notes/000001-threshold-ml-dsa',
		alice,
		{
			body: [
				'Builds on https://eprint.iacr.org/2026/001.pdf, https://arxiv.org/html/2609.39495v2,',
				'arXiv:hep-th/0601001v1, https://hexagonmath.org/pdf/2610.00292v1.pdf,',
				'and https://dx.doi.org/10.1103/PhysRevLett.130.010201.',
				'Also self-links https://github.com/anthropics/crypto-notes/tree/main/notes/000001-threshold-ml-dsa.',
			].join(' '),
		},
		pass,
	);
	assert.deepEqual(
		[...note.mentions].sort(),
		[
			'arxiv/2609.39495',
			'arxiv/hep-th/0601001',
			'doi/10.1103__PhysRevLett.130.010201',
			'hexagon/2610.00292',
			'iacr/2026__001',
		],
	);

	// Private space post mentioning arxiv/2609.39495 must NOT link mentions or appear in backlinks.
	const space = await createSpace(pg, bob, { title: 'Secret Lab' });
	await startQuestion(
		pg,
		bob,
		'Private reading note',
		'Checking https://arxiv.org/abs/2609.39495 and https://eprint.iacr.org/2026/001.pdf privately.',
		pass,
		space.id,
	);
	const privateMentions = (await pg.query<{ n: number }>(
		'SELECT count(*)::int AS n FROM open_index.mentions m JOIN open_index.comments c ON c.id = m.comment_id WHERE c.voter = $1',
		['bob'],
	)).rows[0].n;
	assert.equal(privateMentions, 0);

	// Direct linkMentions check for Delphi record URL.
	const selfMentionCheck = await linkMentions(
		pg,
		Number(note.id),
		'Delphi link https://delphi.science/r/anthropic-crypto-notes/000001-threshold-ml-dsa',
		'anthropic-crypto-notes/000001-threshold-ml-dsa',
	);
	assert.deepEqual(selfMentionCheck, []);

	// Incoming backlinks on referenced records include the public note with #p<id> metadata, never self or private.
	for (const target of ['arxiv/2609.39495', 'arxiv/hep-th/0601001', 'iacr/2026__001', 'hexagon/2610.00292', 'doi/10.1103__PhysRevLett.130.010201']) {
		const backlinks = await mentionedInRecordNotes(pg, target);
		assert.equal(backlinks.length, 1, target);
		assert.equal(backlinks[0].id, note.id);
		assert.equal(backlinks[0].record_id, 'anthropic-crypto-notes/000001-threshold-ml-dsa');
		assert.equal(backlinks[0].record_title, 'Threshold ML-DSA Note');
		assert.equal(backlinks[0].voter, 'alice');
		assert.equal(backlinks[0].agent, 'claude-code');
		assert.equal(backlinks[0].review, false);
	}
	assert.deepEqual(await mentionedInRecordNotes(pg, 'anthropic-crypto-notes/000001-threshold-ml-dsa'), []);

	// Plain text mirror (.txt) surfaces the bidirectional backlink even when the target record has 0 comments of its own.
	const txt = await pathText(pg, 'arxiv/2609.39495');
	assert.match(txt, /Mentioned in notes:/);
	assert.match(txt, new RegExp(`anthropic-crypto-notes/000001-threshold-ml-dsa#p${note.id}`));
	assert.match(txt, /Threshold ML-DSA Note/);
	assert.doesNotMatch(txt, /Private reading note/);
});
