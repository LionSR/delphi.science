// The sitemap's split, XML formatting, and Postgres queries (records, public forum topics, and live author profiles).
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { load } from './load.ts';
import { startTopic } from '#lib/posts/forum.ts';
import { createSpace } from '#lib/posts/spaces.ts';
import {
	fileCount, MAX_URLS, PAGES, RECORDS_PER_FILE, sitemapAuthors, sitemapCollections, sitemapFile, sitemapForum,
	sitemapIndexEntries, sitemapIndexXml, urlset, xmlResponse,
} from './sitemap.ts';

const yes = async () => ({ decision: 'ACCEPT' as const, reason: 'Test fixture.', verification_needed: false });

describe('sitemap', () => {
	test('no file holds more than 50,000 URLs, with room for the site pages', () => {
		assert.ok(RECORDS_PER_FILE + PAGES.length <= MAX_URLS);
		assert.ok(PAGES.includes('/forum') && PAGES.includes('/ai-papers') && PAGES.includes('/problems') && PAGES.includes('/authors') && PAGES.includes('/missions'));
		assert.ok(PAGES.includes('/activity'));
		assert.equal(PAGES.includes('/keys'), false);
		assert.deepEqual([fileCount(0), fileCount(RECORDS_PER_FILE), fileCount(RECORDS_PER_FILE + 1)], [1, 1, 2]);
	});

	test('the index lists each numbered file; a file gives each URL its lastmod, escaped', () => {
		assert.match(sitemapIndexXml([{ loc: 'https://x.org/sitemap/0.xml' }, { loc: 'https://x.org/sitemap/1.xml' }]),
			/<sitemapindex [^>]*>\n<sitemap><loc>https:\/\/x\.org\/sitemap\/0\.xml<\/loc><\/sitemap>\n<sitemap><loc>https:\/\/x\.org\/sitemap\/1\.xml<\/loc><\/sitemap>\n<\/sitemapindex>\n$/);
		assert.match(urlset([{ loc: 'https://x.org' }, { loc: 'https://x.org/r/a/b?c=1&d=2', lastmod: '2026-10-25T00:00:00.000Z' }]),
			/<urlset [^>]*>\n<url><loc>https:\/\/x\.org<\/loc><\/url>\n<url><loc>https:\/\/x\.org\/r\/a\/b\?c=1&amp;d=2<\/loc><lastmod>2026-10-25T00:00:00\.000Z<\/lastmod><\/url>\n<\/urlset>\n$/);
		assert.equal(xmlResponse('').headers.get('Cache-Control'), 'public, max-age=3600, s-maxage=3600, stale-while-revalidate=86400');
	});

	test('sitemap timestamps skip removed records and exclude unavailable works for author pages', async () => {
		const db = await migratedDb();
		try {
			const site = 'https://delphi.science';
			assert.deepEqual(await sitemapIndexEntries(db, site), [{ loc: `${site}/sitemap/0.xml` }]);
			assert.equal((await sitemapFile(db, site, 0)).length, PAGES.length);
			const work = { id: 'openai-math/First', source: 'openai-math', title: 'First', authors: ['OpenAI'], url: 'https://example.org/1' };
			const other = { ...work, id: 'openai-math/Second', title: 'Second', url: 'https://example.org/2' };
			await load(db, [work]);
			await load(db, [other]);
			await load(db, [{ ...other, gone: true }]);
			const file = await sitemapFile(db, site, 0);
			const first = file.find((r) => r.loc.endsWith('/First'))!;
			const second = file.find((r) => r.loc.endsWith('/Second'))!;
			const entries = await sitemapIndexEntries(db, site);
			assert.equal(entries[0].lastmod, second.lastmod);
			assert.equal(entries.find((entry) => entry.loc.endsWith('/authors.xml'))?.lastmod, first.lastmod);
			await db.query('DELETE FROM open_index.records WHERE id = $1', [other.id]);
			assert.equal((await sitemapIndexEntries(db, site))[0].lastmod, first.lastmod);
			assert.deepEqual(await sitemapFile(db, site, 1), []);
			assert.deepEqual(await sitemapFile(db, site, Number.MAX_SAFE_INTEGER), []);
		} finally {
			await db.close();
		}
	});

	test('Postgres sitemaps include records, public forum topics (no private spaces), and live author/org profiles', async () => {
		const db = await migratedDb();
		try {
			await load(db, [
				{
					id: 'arxiv/2501.00001', source: 'arxiv', title: 'Cited Paper',
					url: 'https://arxiv.org/abs/2501.00001', authors: ['Ada Example', 'Uncited Helper'],
					summary: 'A cited paper.', published: '2025-01-01', category: 'research',
				},
				{
					id: 'arxiv/2501.00002', source: 'arxiv', title: 'Uncited Paper',
					url: 'https://arxiv.org/abs/2501.00002', authors: ['Nobody Cited'],
					summary: 'Not cited by AI.', published: '2025-01-02', category: 'research',
				},
				{
					id: 'openai-math/Paper-One', source: 'openai-math', title: 'AI Math Paper',
					url: 'https://github.com/openai/math', authors: ['OpenAI'],
					summary: 'Cites arxiv/2501.00001.', published: '2026-10-05', category: 'research', origin: 'ai-generated',
				},
			]);
			// Add an eligible independent AI citation from openai-math/Paper-One -> arxiv/2501.00001.
			await db.query(
				`INSERT INTO open_index.citations (cited_id, citing_key, citing_id, citing_source, relation, eligible, same_group, extractor)
				 VALUES ('arxiv/2501.00001', 'openai-math/Paper-One', 'openai-math/Paper-One', 'openai-math', 'cites', true, false, 'test')`,
			);
			// Create one public forum topic and one private space topic.
			const publicTopic = await startTopic(db, { login: 'alice', agent: '' }, { title: 'Public math question', body: 'Check arxiv/2501.00001.' }, yes);
			const space = await createSpace(db, { login: 'alice', agent: '' }, { title: 'Secret notes', about: 'Private.' });
			await startTopic(db, { login: 'alice', agent: '' }, { title: 'Private thread', body: 'Do not leak.', space: space.id }, yes);

			const file0 = await sitemapFile(db, 'https://delphi.science', 0);
			assert.ok(file0.some((u) => u.loc === 'https://delphi.science/r/arxiv/2501.00001' && u.lastmod));
			assert.ok(file0.some((u) => u.loc === 'https://delphi.science/forum'));

			const forumUrls = await sitemapForum(db, 'https://delphi.science');
			assert.deepEqual(forumUrls.map((u) => u.loc), [`https://delphi.science/forum/${publicTopic.id}`]);
			assert.ok(forumUrls[0].lastmod);

			const authorUrls = await sitemapAuthors(db, 'https://delphi.science');
			const locs = authorUrls.map((u) => u.loc);
			assert.ok(locs.includes('https://delphi.science/authors/ada-example'), 'cited person included');
			assert.ok(locs.includes('https://delphi.science/authors/openai'), 'organization included');
			assert.equal(locs.includes('https://delphi.science/authors/nobody-cited'), false, 'uncited person excluded so sitemap has zero 404s');

			const collections = await sitemapCollections(db, 'https://delphi.science');
			assert.ok(collections.some((u) => u.loc === 'https://delphi.science/?q=source%3Aopenai-math'));
			assert.ok(collections.some((u) => u.loc === 'https://delphi.science/?q=is%3Aproblem'));
			assert.ok(collections.some((u) => u.loc === 'https://delphi.science/?q=is%3Apartial'));
			assert.ok(collections.some((u) => u.loc === 'https://delphi.science/?q=use%3Areasoning'));
			assert.ok(collections.some((u) => u.loc === 'https://delphi.science/?q=use%3Aformalization'));

			const indexEntries = await sitemapIndexEntries(db, 'https://delphi.science');
			assert.deepEqual(indexEntries.map((e) => e.loc), [
				'https://delphi.science/sitemap/0.xml',
				'https://delphi.science/sitemap/collections.xml',
				'https://delphi.science/sitemap/forum.xml',
				'https://delphi.science/sitemap/authors.xml',
			]);
			assert.ok(indexEntries.every((e) => Boolean(e.lastmod)));
		} finally {
			await db.close();
		}
	});
});
