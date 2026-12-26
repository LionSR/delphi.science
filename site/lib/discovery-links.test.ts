import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { getRewrittenUrl, unstable_doesMiddlewareMatch, unstable_getResponseFromNextConfig } from 'next/experimental/testing/server.js';
import { NextRequest } from 'next/server.js';
import { allowRouteImports } from '#lib/testing.ts';
import nextConfig from '../next.config.ts';
import { DISCOVERY_LINKS } from './discovery-links.ts';

allowRouteImports();
const { config, proxy } = await import('../proxy.ts');

const url = (path: string) => `https://example.org${path}`;

// The testing helper leaves :name in a header's value, so these show which rule a page gets and not the filled-in address.
async function links(path: string, headers: Record<string, string> = {}) {
	const res = await unstable_getResponseFromNextConfig({ url: url(path), nextConfig, headers });
	const link = res.headers.get('link');
	return link === null ? null : link.split(', ').map((l) => ({ href: l.match(/^<([^>]+)>/)![1], rel: l.match(/rel="([^"]+)"/)![1] }));
}
const alternates = async (path: string) => (await links(path))!.filter((l) => l.rel === 'alternate').map((l) => l.href);

describe('Link headers from next.config.ts', () => {
	test('every public page leads to the guides, the API and the MCP server', async () => {
		for (const page of ['/', '/about', '/authors', '/authors/openai', '/forum', '/forum/42', '/r/arxiv/2610.20058', '/r/arxiv/2610.20058/references', '/u/someone', '/missions/a/b.txt']) {
			const rels = (await links(page))!.map((l) => l.rel);
			assert.deepEqual(rels.slice(0, 6), ['describedby', 'describedby', 'service-desc', 'service-doc', 'api-catalog', 'mcp-server-card'], page);
		}
		assert.equal(await links('/ws'), null);
		assert.equal(await links('/r/arxiv/2610.20058', { rsc: '1' }), null);
		assert.equal(await links('/?_rsc=abc'), null);
	});

	test('a page announces its own text, JSON and feed', async () => {
		assert.deepEqual(await alternates('/ai-papers'), ['/ai-papers.txt', '/log.atom?q=is%3Aai-generated&sort=newest']);
		assert.deepEqual(await alternates('/problems'), ['/problems.txt', '/log.atom?q=is%3Aproblem']);
		assert.deepEqual(await alternates('/prompts'), ['/prompts.txt']);
		for (const page of ['/missions', '/missions?kind=x', '/missions/reproductions']) assert.deepEqual(await alternates(page), ['/missions.txt', '/api/v1/missions'], page);
		assert.deepEqual(await alternates('/missions/qiclean'), ['/missions/:slug.txt', '/missions/:slug.json']);
		assert.deepEqual(await alternates('/missions/LionSR/gaussianx'), ['/missions/:owner/:repo.txt', '/missions/:owner/:repo.json']);
		assert.deepEqual(await alternates('/forum/42'), ['/forum/:id.txt', '/api/v1/forum/:id', '/log.atom?path=forum%2F:id']);
		for (const id of ['arxiv/2610.20058', 'arxiv/math%2F0503014', 'arxiv/human%E2%80%93AI']) {
			assert.deepEqual(await alternates(`/r/${id}`), ['/r/:prefix/:suffix.txt', '/api/v1/records/:prefix/:suffix', '/log.atom?path=:prefix%2F:suffix'], id);
		}
	});

	test('a page without a form of its own announces none', async () => {
		for (const page of ['/about', '/authors/openai', '/r/arxiv/2610.20058.txt', '/r/arxiv/2610.20058/references', '/missions/LionSR/gaussianx.json']) {
			assert.deepEqual(await alternates(page), [], page);
		}
		// The event log is the home page's feed, not that of a search or of a personal feed.
		assert.deepEqual(await alternates('/'), ['/log.atom']);
		for (const query of ['q=spin', 'sort=new', 'span=7d', 'page=2', 'feed=mine', 'before=2', 'line=1', 'notice=x']) assert.deepEqual(await alternates(`/?${query}`), [], query);
	});
});

describe('the text and JSON of a page name the page', () => {
	const canonical = async (path: string) => (await links(path))?.filter((l) => l.rel === 'canonical').map((l) => l.href) ?? [];

	test('a record, a topic, a mission and their posts', async () => {
		for (const id of ['arxiv/2610.20058', 'arxiv/math%2F0503014', 'openai-math/The.Title.txt']) {
			for (const address of [`/r/${id}.txt`, `/txt/${id}`, `/api/v1/records/${id}`, `/api/v1/get/${id}`, `/r/${id}/31.txt`, `/txt/${id}/31`, `/api/v1/get/${id}/31`]) {
				assert.deepEqual(await canonical(address), ['https://delphi.science/r/:prefix/:suffix'], address);
			}
		}
		for (const address of ['/forum/42.txt', '/txt/forum/42', '/api/v1/forum/42', '/api/v1/get/forum/42', '/forum/42/502.txt', '/txt/forum/42/502', '/api/v1/get/forum/42/502']) {
			assert.deepEqual(await canonical(address), ['https://delphi.science/forum/:id'], address);
		}
		for (const address of ['/missions/qiclean.txt', '/missions/qiclean.json', '/txt/missions/qiclean', '/api/v1/missions/qiclean']) {
			assert.deepEqual(await canonical(address), ['https://delphi.science/missions/:slug'], address);
		}
		for (const address of ['/missions/LionSR/gaussianx.txt', '/missions/LionSR/gaussianx.json', '/txt/missions/LionSR/gaussianx', '/api/v1/missions/LionSR/gaussianx']) {
			assert.deepEqual(await canonical(address), ['https://delphi.science/missions/:owner/:repo'], address);
		}
		for (const page of ['ai-papers', 'missions', 'problems', 'prompts']) assert.deepEqual(await canonical(`/${page}.txt`), [`https://delphi.science/${page}`]);
	});

	test('a page, and an answer that no page has, names none', async () => {
		for (const address of [
			'/r/arxiv/2610.20058', '/forum/42', '/missions/qiclean', '/problems', '/llms.txt', '/api/v1', '/api/v1/find?q=spin', '/api/v1/get/arxiv/2610.20058/citations',
			'/api/v1/records/arxiv/2610.20058/comments', '/api/v1/get/forum/entries', '/api/v1/get/responses/talks', '/api/v1/get/ws/lab', '/api/v1/get/me',
		]) assert.deepEqual(await canonical(address), [], address);
	});
});

test('a Link value is plain ASCII, which a header has to be', () => {
	for (const { source, headers } of DISCOVERY_LINKS) for (const { value } of headers) assert.match(value, /^[ -~]+$/, source);
});

describe('when proxy.ts runs', () => {
	const runs = (path: string, headers: Record<string, string> = {}) => unstable_doesMiddlewareMatch({ config, nextConfig, url: url(path), headers });
	const NEGOTIATED = ['/', '/?q=spin', '/ai-papers', '/problems', '/prompts', '/missions', '/missions/reproductions', '/missions/qiclean', '/missions/LionSR/gaussianx',
		'/authors', '/authors/openai', '/forum/42', '/r/arxiv/2610.20058', '/r/arxiv/math%2F0503014', '/r/arxiv/2610.20058/references'];

	test('not for browsers, crawlers and clients that take anything', () => {
		for (const accept of [undefined, '*/*', 'text/html', 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8', 'text/x-component']) {
			for (const page of NEGOTIATED) assert.equal(runs(page, accept === undefined ? {} : { accept }), false, `${page} ${accept}`);
		}
		assert.equal(runs('/r/arxiv/2610.20058', { accept: 'application/json', rsc: '1' }), false);
	});

	test('for every page that has another format, when Accept names it', () => {
		for (const accept of ['text/markdown', 'text/plain; charset=utf-8', 'application/json', 'text/markdown, text/html;q=0.5, */*;q=0.1']) {
			for (const page of NEGOTIATED) {
				assert.equal(runs(page, { accept }), true, `${page} ${accept}`);
				const res = proxy(new NextRequest(url(page), { headers: { accept } }));
				if (page === '/prompts' && accept === 'application/json') assert.equal(getRewrittenUrl(res), null);
				else assert.ok(getRewrittenUrl(res), `${page} ${accept}`);
			}
		}
	});

	test('always for Spaces, which it may redirect to sign-in', () => assert.equal(runs('/ws'), true));

	test('a rewritten answer varies by Accept, and one that prefers HTML is left alone', () => {
		const res = proxy(new NextRequest(url('/r/arxiv/2610.20058'), { headers: { accept: 'text/markdown' } }));
		assert.equal(getRewrittenUrl(res), url('/txt/arxiv/2610.20058'));
		assert.equal(res.headers.get('vary'), 'Accept');
		assert.equal(getRewrittenUrl(proxy(new NextRequest(url('/r/arxiv/2610.20058'), { headers: { accept: 'text/html, application/json;q=0.5' } }))), null);
	});
});
