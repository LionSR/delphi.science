import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { negotiateFormat, resolvePublicRoute } from './content-negotiation.ts';
import { authorKey, authorPath } from './records/authors.ts';
import { decodeSegment, joinId, recordPath } from './view.ts';

describe('Accept header content negotiation', () => {
	test('keeps browsers, curl wildcards, and Next.js RSC requests on HTML', () => {
		assert.equal(negotiateFormat(null), 'html');
		assert.equal(negotiateFormat(''), 'html');
		assert.equal(negotiateFormat('*/*'), 'html');
		assert.equal(negotiateFormat('text/*'), 'html');
		assert.equal(negotiateFormat('text/x-component'), 'html');
		assert.equal(negotiateFormat('text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'), 'html');
		assert.equal(negotiateFormat('text/html, text/markdown;q=0.9, application/json;q=0.8'), 'html');
		assert.equal(negotiateFormat('text/markdown;q=0.8, text/html;q=0.8'), 'html');
		assert.equal(negotiateFormat('text/markdown;q=0'), 'html');
	});

	test('selects text or json when explicitly preferred over HTML', () => {
		assert.equal(negotiateFormat('text/markdown'), 'text');
		assert.equal(negotiateFormat('text/plain; charset=utf-8'), 'text');
		assert.equal(negotiateFormat('text/markdown, text/html;q=0.5'), 'text');
		assert.equal(negotiateFormat('text/html;q=0.4, text/plain;q=0.9'), 'text');
		assert.equal(negotiateFormat('application/json'), 'json');
		assert.equal(negotiateFormat('application/json, text/html;q=0.2'), 'json');
		assert.equal(negotiateFormat('application/json;q=0.9, text/markdown;q=0.8'), 'json');
		assert.equal(negotiateFormat('text/markdown;q=0.9, application/json;q=0.8'), 'text');
	});
});

describe('public route alternate resolution & Link headers', () => {
	test('a legacy arXiv suffix and a Unicode author key round-trip through their public URLs', () => {
		const id = 'arxiv/math/0503014';
		const path = recordPath(id);
		const [, , prefix, suffix] = path.split('/');
		assert.equal(joinId({ prefix, suffix }), id);
		const alternate = resolvePublicRoute(path);
		assert.equal(alternate.text, '/txt/arxiv/math%2F0503014');
		assert.equal(alternate.json, '/api/v1/records/arxiv/math%2F0503014');
		const key = authorKey('Møller 王');
		assert.equal(authorKey(decodeSegment(authorPath(key).split('/')[2])), key);
	});

	test('resolves homepage, collections, records, and forum topics', () => {
		const home = resolvePublicRoute('/');
		assert.equal(home.text, '/llms.txt');
		assert.equal(home.json, '/api/v1');
		assert.ok(home.links.some((l) => l.includes('rel="api-catalog"')));
		assert.ok(home.links.some((l) => l.includes('rel="mcp-server-card"')));

		const searchHome = resolvePublicRoute('/', '?q=spin+glass&page=2&span=7d');
		const text = new URL(searchHome.text!, 'https://example.org');
		assert.equal(text.pathname, '/api/v1/search');
		assert.deepEqual(Object.fromEntries(text.searchParams), {
			q: 'spin glass',
			sort: 'relevance',
			page: '2',
			span: '7d',
			limit: '50',
			fields: 'brief',
			format: 'md',
		});
		const filtered = resolvePublicRoute('/', '?q=model%3Aopenai');
		assert.equal(new URL(filtered.json!, 'https://example.org').searchParams.get('sort'), 'cited');
		const pagedDefault = resolvePublicRoute('/', '?page=2');
		assert.deepEqual(Object.fromEntries(new URL(pagedDefault.json!, 'https://example.org').searchParams), {
			q: 'is:paper',
			sort: 'cited',
			page: '2',
			limit: '50',
			fields: 'brief',
			span: '30d',
		});
		for (const params of ['?feed=mine&q=spin', '?line=1', '?before=2', '?_rsc=abc&q=spin']) {
			const page = resolvePublicRoute('/', params);
			assert.equal(page.text, undefined);
			assert.equal(page.json, undefined);
		}

		const aiPapers = resolvePublicRoute('/ai-papers');
		assert.equal(aiPapers.text, '/ai-papers.txt');
		assert.ok(aiPapers.links.some((l) => l.includes('</ai-papers.txt>')));

		const problems = resolvePublicRoute('/problems');
		assert.equal(problems.text, '/problems.txt');
		assert.match(problems.json!, /is%3Aproblem/);
		assert.ok(problems.links.some((l) => l.includes('</problems.txt>')));

		const missions = resolvePublicRoute('/missions', '?kind=reproduction');
		assert.equal(missions.text, '/missions.txt');
		assert.equal(missions.json, '/api/v1/missions?kind=reproduction');
		const mission = resolvePublicRoute('/missions/LionSR/gaussianx');
		assert.equal(mission.text, '/txt/missions/LionSR/gaussianx');
		assert.equal(mission.json, '/api/v1/missions/LionSR/gaussianx');
		// An address that names its format is served by the rewrites of next.config.ts, whatever Accept says.
		for (const ext of ['txt', 'json']) {
			const file = resolvePublicRoute(`/missions/LionSR/gaussianx.${ext}`);
			assert.deepEqual([file.text, file.json], [undefined, undefined]);
		}

		const rec = resolvePublicRoute('/r/arxiv/2610.20058');
		assert.equal(rec.text, '/txt/arxiv/2610.20058');
		assert.equal(rec.json, '/api/v1/records/arxiv/2610.20058');
		assert.ok(rec.links.some((l) => l.includes('</r/arxiv/2610.20058.txt>; rel="alternate"')));
		assert.ok(rec.links.some((l) => l.includes('/log.atom?path=arxiv%2F2610.20058')));

		// Already a .txt alternate: do not double-rewrite.
		const recTxt = resolvePublicRoute('/r/arxiv/2610.20058.txt');
		assert.equal(recTxt.text, undefined);
		assert.equal(recTxt.json, undefined);

		// Malformed percent encoding does not throw.
		const malformed = resolvePublicRoute('/r/arxiv/%ZZ');
		assert.equal(malformed.text, '/txt/arxiv/%25ZZ');

		const topic = resolvePublicRoute('/forum/42');
		assert.equal(topic.text, '/txt/forum/42');
		assert.equal(topic.json, '/api/v1/forum/42');
		assert.ok(topic.links.some((l) => l.includes('</forum/42.txt>; rel="alternate"')));

		// Every emitted Link header value must be valid ASCII ByteString for Web Headers (guards against en-dash/Unicode 500s).
		for (const sample of ['/', '/ai-papers', '/problems', '/missions', '/missions/reproductions', '/prompts', '/forum/42', '/r/arxiv/2610.20058', '/r/arxiv/human–AI']) {
			const joined = resolvePublicRoute(sample).links.join(', ');
			assert.doesNotThrow(() => new Headers({ Link: joined }), `Link header invalid for ${sample}`);
		}
	});
});
