import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { blogAtom, blogPostJsonLd, noteParts, postImage, postPages, postPath, POSTS } from './blog.ts';
import { PAGES } from './records/sitemap.ts';

test('the feed carries every post in full, newest first', () => {
	const feed = blogAtom(POSTS);
	const order = POSTS.map((p) => [p.published, p.volume, String(p.issue).padStart(3, '0')].join());
	assert.deepEqual(order, [...new Set(order)].sort().reverse());
	for (const post of POSTS) {
		assert.ok(feed.includes(`${postPath(post)}</id>`));
		for (const card of Object.values(post.cards)) assert.ok(feed.includes(card.title));
	}
	assert.doesNotMatch(feed, /<content[^>]*>[^<]*<(?!\/content>)/, 'the HTML inside content is escaped');
});

test('an issue tells search engines its title, day and picture', () => {
	for (const post of POSTS) {
		const data = blogPostJsonLd(post);
		assert.deepEqual([data['@type'], data.headline, data.datePublished], ['BlogPosting', post.title, post.published]);
		assert.ok(data.image.endsWith(postImage(post, 'share')) && data.url.endsWith(postPath(post)));
	}
});

test('pages run on through a volume without gaps', () => {
	for (const volume of new Set(POSTS.map((p) => p.volume))) {
		let next = 1;
		for (const post of POSTS.filter((p) => p.volume === volume).reverse()) {
			const [first, last] = postPages(post);
			assert.equal(first, next);
			assert.equal(last - first, Object.keys(post.cards).length);
			next = last + 1;
		}
	}
});

test('every page and link preview has its picture, all in one shape (npm run blog-cards)', () => {
	for (const post of POSTS) {
		const [first, last] = postPages(post);
		for (const page of ['share' as const, ...Array.from({ length: last - first + 1 }, (_, i) => first + i)]) {
			const png = readFileSync(new URL(`../public${postImage(post, page)}`, import.meta.url));
			assert.deepEqual([png.readUInt32BE(16), png.readUInt32BE(20)], page === 'share' ? [1200, 630] : [1080, 1350], postImage(post, page));
		}
	}
});

test('every note is named in the cards once, in order', () => {
	for (const post of POSTS) {
		const named = Object.values(post.cards).flatMap((card) => noteParts(card.text)).filter((part) => typeof part === 'number');
		assert.deepEqual(named, (post.notes ?? []).map((_, i) => i + 1), post.title);
		for (const { url } of post.notes ?? []) assert.ok(url.startsWith('https://') && blogAtom([post]).includes(url), url);
	}
});

test('the sitemap lists every post', () => {
	for (const path of ['/blog', ...POSTS.map(postPath)]) assert.ok(PAGES.includes(path));
});

test('a method has at most 80 words, and a card at most 45 (docs/blog.md)', () => {
	for (const post of POSTS) assert.ok(post.method.split(/\s+/).length <= 80, post.title);
	for (const post of POSTS) for (const card of Object.values(post.cards)) assert.ok(card.text.split(/\s+/).length <= 45, card.title);
});
