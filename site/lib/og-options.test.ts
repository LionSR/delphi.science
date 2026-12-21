import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { ImageResponse } from 'next/og.js';
import { createElement } from 'react';
import { forumPreview, recordPreview } from './og-data.ts';
import { ogOptions } from './og-options.ts';
import { post } from './posts/comments.ts';
import { startTopic } from './posts/forum.ts';
import { createSpace } from './posts/spaces.ts';
import { load } from './records/load.ts';
import { migratedDb } from './testing.ts';

test('social cards render mathematical titles without fetching fonts or caching lookup failures', async (t) => {
	// The renderer initializes its WASM from a data URL.
	const local = globalThis.fetch;
	const requests: string[] = [];
	t.mock.method(globalThis, 'fetch', async (input: string | URL | Request, init?: RequestInit) => {
		const url = input instanceof Request ? input.url : String(input);
		if (url.startsWith('data:')) return local(input, init);
		requests.push(url);
		return new Response(null, { status: 400 });
	});
	const title = 'p ∣ n, e⁻¹, Γ ⊠ Δ, x ≡ y, k ≫ 1, A ∩ B, α ∉ ℝ, ∃β, xₙ';
	const image = new ImageResponse(createElement('div', null, title), await ogOptions('records', title));
	assert.ok((await image.arrayBuffer()).byteLength > 0);
	assert.deepEqual(requests, []);
	assert.match(image.headers.get('cache-control') ?? '', /s-maxage=/);
	const missing = await ogOptions(null, 'Unavailable');
	assert.match(missing.headers['Cache-Control'], /no-store/);
});

test('social cards keep author overflow and answer totals but never show a private question', async () => {
	const db = await migratedDb();
	try {
		const id = 'arxiv/2401.00001';
		const authors = Array.from({ length: 10 }, (_, n) => `Researcher ${n}`);
		await load(db, [{ id, title: 'Paper', authors, source: 'arxiv', url: 'https://arxiv.org/abs/2401.00001' }]);
		const card = await recordPreview(db, id);
		assert.deepEqual(card?.authors, authors.slice(0, 6));
		assert.equal(card?.remaining, 4);

		const accept = async () => ({ decision: 'ACCEPT' as const, reason: 'Fixture', verification_needed: false });
		const owner = { login: 'alice', agent: '' };
		const question = { title: 'Can the bound be improved?', body: 'Does the inequality hold for every n?' };
		const topic = await startTopic(db, owner, question, accept);
		await post(db, { topic: topic.id }, owner, { body: 'A new argument settles the odd case.' }, accept);
		const preview = await forumPreview(db, topic.id);
		assert.equal(preview?.body, question.body);
		assert.equal(preview?.answers, 1);
		const space = await createSpace(db, owner, { title: 'Private proof notes' });
		const privateTopic = await startTopic(db, owner, { ...question, space: space.id }, accept);
		assert.equal(await forumPreview(db, privateTopic.id), null);
	} finally {
		await db.close();
	}
});
