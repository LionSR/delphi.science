import assert from 'node:assert/strict';
import { test } from 'node:test';
import { blogAtom, postPath, POSTS } from './blog.ts';
import { PAGES } from './records/sitemap.ts';

test('the feed carries every post in full, newest first', () => {
	const feed = blogAtom(POSTS);
	const order = POSTS.map((p) => [p.published, p.volume, p.issue].join());
	assert.deepEqual(order, [...new Set(order)].sort().reverse());
	for (const post of POSTS) {
		assert.ok(feed.includes(`${postPath(post)}</id>`));
		for (const card of Object.values(post.cards)) assert.ok(feed.includes(card.title));
	}
	assert.doesNotMatch(feed, /<content[^>]*>[^<]*<(?!\/content>)/, 'the HTML inside content is escaped');
});

test('the sitemap lists every post', () => {
	for (const path of ['/blog', ...POSTS.map(postPath)]) assert.ok(PAGES.includes(path));
});

test('a card has at most 45 words (docs/blog.md)', () => {
	for (const post of POSTS) for (const card of Object.values(post.cards)) assert.ok(card.text.split(/\s+/).length <= 45, card.title);
});
