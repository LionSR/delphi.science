import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { cachedResponsePage, RESPONSE_SORTS, RESPONSE_TYPES, responsePage, type ResponseEntries, type ResponseStreamOptions, type StreamEntry } from './responses.ts';
import { cachedIndexedResponseViews, indexedResponseViews } from './response-views.ts';

function snapshot(n: number): ResponseEntries {
	const all: StreamEntry[] = Array.from({ length: n }, (_, i) => ({
		url: `https://example.org/${i}`, urlKey: `${i}`, type: RESPONSE_TYPES[i % RESPONSE_TYPES.length],
		title: i % 3 ? `Response ${i}` : '', author: '', handle: '', site: '', date: i % 9 ? `2026-12-${String(1 + i % 24).padStart(2, '0')}` : '', stance: '', quote: '',
		collections: i % 4 === 0 ? ['terence-tao'] : [], qualityScore: i % 11, views: i % 12, duration: i % 13, likes: i % 14,
		targets: [{ id: `arxiv/${i}`, title: '', origin: i % 2 ? 'ai-generated' : '', source: 'arxiv', subject: i % 3 ? 'math.NT' : 'math.CO', division: 'math', formalized: false, verified: false, disputed: false, discussed: 1, stance: i % 2 ? 'questions' : 'confirms' }],
	}));
	return { all, ai: all.filter((entry) => entry.targets[0].origin === 'ai-generated') };
}

test('cached public responses agree with fresh pages across scopes, orders, filters and new snapshots', () => {
	const filters: ResponseStreamOptions[] = [{}, { type: 'talk' }, { stance: 'disputed' }, { collection: 'terence-tao' }, { cat: 'math.NT' }, { span: '7d', now: new Date('2026-12-24') }, { type: 'post', cat: 'math.CO', stance: 'confirms' }];
	for (const entries of [snapshot(0), snapshot(137), snapshot(42)]) {
		for (const aiOnly of [false, true]) for (const sort of RESPONSE_SORTS) for (const filter of filters) for (const page of [1, 2, 99]) for (const limit of [1, 30, 60]) {
			const opts = { ...filter, aiOnly, sort, page, limit };
			assert.deepEqual(cachedResponsePage(entries, opts), responsePage(entries, opts));
		}
		assert.deepEqual(cachedIndexedResponseViews(entries), indexedResponseViews(entries));
	}
});

test('cached facets and view lists cannot be changed by a caller, and refresh at the five-response threshold', () => {
	const first = snapshot(15), next = snapshot(5);
	const page = cachedResponsePage(first, { sort: 'top' });
	page.counts.total = -1;
	page.divisionCounts.math = -1;
	page.subjectCounts['math.NT'] = -1;
	page.stanceCounts.total = -1;
	page.collectionCounts['terence-tao'] = -1;
	page.items.reverse();
	assert.deepEqual(cachedResponsePage(first, { sort: 'top' }), responsePage(first, { sort: 'top' }));
	const views = cachedIndexedResponseViews(first);
	assert.ok(views.some(v => v.path === '/responses?cat=math.NT'));
	views[0].path = '/wrong';
	views.pop();
	assert.deepEqual(cachedIndexedResponseViews(first), indexedResponseViews(first));
	assert.ok(!cachedIndexedResponseViews(next).some(v => v.path === '/responses?cat=math.NT'));
	assert.deepEqual(cachedIndexedResponseViews(next), indexedResponseViews(next));
});
