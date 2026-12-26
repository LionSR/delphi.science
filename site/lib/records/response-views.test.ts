import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { load } from './load.ts';
import { indexedResponseViews, LEAST_RESPONSES, responseView } from './response-views.ts';
import { RESPONSE_COLLECTIONS } from './response-collections.ts';
import { RESPONSE_TYPES, responseEntries } from './responses.ts';
import { sitemapCollections } from './sitemap.ts';

test('a view has exactly one known filter, and one address however the filter is written', () => {
	assert.equal(responseView({ type: 'talks' })?.path, '/responses?type=talk');
	assert.equal(responseView({ cat: 'math.nt' })?.path, '/responses?cat=math.NT');
	assert.equal(responseView({ cat: 'math.NT' })?.title, 'Responses to Number Theory (math.NT) papers');
	assert.equal(responseView({ collection: 'terence-tao', type: '' })?.path, '/responses?collection=terence-tao');
	assert.equal(responseView({ stance: 'priority' }), undefined, 'priority claims have a page of their own');
	for (const none of [{}, { type: 'talk', cat: 'math' }, { type: 'nonsense' }, { stance: 'toString' }, { collection: 'nobody' }, { cat: 'nonsense' }]) assert.equal(responseView(none), undefined, JSON.stringify(none));

	const all = [...RESPONSE_TYPES.map((type) => responseView({ type })), ...RESPONSE_COLLECTIONS.map((c) => responseView({ collection: c.slug })),
		...['disputed', 'confirms', 'simplifies', 'extends', 'reacts'].map((stance) => responseView({ stance }))];
	assert.ok(all.every(Boolean));
	assert.equal(new Set(all.map((view) => view!.title)).size, all.length, 'each view has its own title');
});

test('the sitemap lists a view once it has enough responses', async () => {
	const db = await migratedDb();
	try {
		const paper = (n: number, subject: string, responses: number) => ({
			id: `arxiv/2612.0000${n}`, source: 'arxiv', title: `Paper ${n}`, authors: ['Ada Lovelace'], url: `https://arxiv.org/abs/2612.0000${n}`, published: '2026-12-01', category: 'research' as const, subject, division: 'math',
			discussion: Array.from({ length: responses }, (_, i) => ({ kind: 'web' as const, type: 'blog' as const, url: `https://example.org/${n}/${i}`, author: `Reader ${n} ${i}`, date: '2026-12-02', stance: 'reacts' as const })),
		});
		await load(db, [paper(1, 'math.NT', LEAST_RESPONSES), paper(2, 'math.CO', LEAST_RESPONSES - 1)]);
		const paths = indexedResponseViews(await responseEntries(db)).map((view) => view.path);
		assert.deepEqual(paths, ['/responses?type=blog', '/responses?stance=reacts', '/responses?cat=math', '/responses?cat=math.NT']);
		const listed = (await sitemapCollections(db, 'https://delphi.science')).map((url) => url.loc);
		for (const path of paths) assert.ok(listed.includes(`https://delphi.science${path}`), path);
		assert.equal(new Set(listed).size, listed.length);
	} finally {
		await db.close();
	}
});
