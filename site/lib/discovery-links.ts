// RFC 8288 Link headers that lead agents from a public page to the guides, the API and the page's own text, JSON and feed,
// and from that text and JSON back to the page.
// next.config.ts serves them with the route, so a page view does not have to run proxy.ts to carry them.
import type { NextConfig } from 'next';
import { DISCOVERY_QUERIES, feedPath } from './agent-discovery.ts';
import { SITE } from './view.ts';

type HeaderRule = Awaited<ReturnType<NonNullable<NextConfig['headers']>>>[number];

const SITEWIDE = [
	'</llms.txt>; rel="describedby"; type="text/plain"; title="Agent guide"',
	'</llms-full.txt>; rel="describedby"; type="text/plain"; title="Full agent guide"',
	'</api/v1/openapi.json>; rel="service-desc"; type="application/openapi+json"',
	'</api/v1>; rel="service-doc"; type="application/json"',
	'</.well-known/api-catalog>; rel="api-catalog"; type="application/linkset+json"',
	'</.well-known/mcp/server-card.json>; rel="mcp-server-card"; type="application/json"',
];

const text = (path: string, title?: string) => `<${path}>; rel="alternate"; type="text/plain"${title ? `; title="${title}"` : ''}`;
const json = (path: string, title?: string) => `<${path}>; rel="alternate"; type="application/json"${title ? `; title="${title}"` : ''}`;
const feed = (path: string, title?: string) => `<${path}>; rel="alternate"; type="application/atom+xml"${title ? `; title="${title}"` : ''}`;

// Next.js navigations fetch a page's data, not the page.
const NAVIGATION = [{ type: 'header' as const, key: 'rsc' }, { type: 'query' as const, key: '_rsc' }];

function rule(source: string, alternates: string[] = [], withoutQuery: string[] = []): HeaderRule {
	return {
		source,
		missing: [...NAVIGATION, ...withoutQuery.map((key) => ({ type: 'query' as const, key }))],
		headers: [{ key: 'Link', value: [...SITEWIDE, ...alternates].join(', ') }],
	};
}

/** The page that a text or JSON address is a copy of, so that a search engine counts the two as one work and shows the page. */
const canonical = (page: string) => `<${SITE}${page}>; rel="canonical"`;
const copy = (source: string, page: string): HeaderRule => ({ source, headers: [{ key: 'Link', value: canonical(page) }] });

/** When two rules match a page, the later one's Link is sent. A :name in a value is the part of the address it matched, still percent-encoded. */
export const DISCOVERY_LINKS: HeaderRule[] = [
	...[
		'/',
		'/:page(ai-papers|about|connect|forum|missions|moderation|p2p|privacy|problems|prompts|submit|support|terms)',
		'/missions/:slug/:repo?',
		'/authors/:path*',
		'/forum/:id(\\d+)',
		'/r/:prefix/:suffix',
		'/r/:prefix/:suffix/references',
		'/u/:login',
	].map((source) => rule(source)),
	// The event log is the home page's feed, not that of a search or of a personal feed.
	rule('/', [feed('/log.atom', 'Delphi.science event log')], ['feed', 'before', 'line', 'notice', 'q', 'sort', 'span', 'page']),
	rule('/ai-papers', [text('/ai-papers.txt', 'AI and human-AI papers (plain text)'), feed(feedPath(DISCOVERY_QUERIES.aiGenerated))]),
	rule('/problems', [text('/problems.txt', 'Open math and physics problems (plain text)'), feed('/log.atom?q=is%3Aproblem')]),
	rule('/prompts', [text('/prompts.txt', 'Agent prompts (plain text)')]),
	// An address that names its format, such as /r/arxiv/2610.20058.txt, has no other.
	rule('/missions/:slug([a-z0-9-]+)', [text('/missions/:slug.txt'), json('/missions/:slug.json')]),
	rule('/missions/:owner([A-Za-z0-9-]+)/:repo((?!.*\\.(?:txt|json)$)[A-Za-z0-9._-]+)', [text('/missions/:owner/:repo.txt'), json('/missions/:owner/:repo.json')]),
	rule('/missions/:list(reproductions)?', [text('/missions.txt', 'Missions & reproductions (plain text)'), json('/api/v1/missions', 'Missions JSON API')]),
	rule('/forum/:id(\\d+)', [text('/forum/:id.txt'), json('/api/v1/forum/:id'), feed('/log.atom?path=forum%2F:id')]),
	rule('/r/:prefix/:suffix((?!.*\\.txt$)[^/]+)', [text('/r/:prefix/:suffix.txt'), json('/api/v1/records/:prefix/:suffix'), feed('/log.atom?path=:prefix%2F:suffix')]),
	// The copies. A post is on the page of its record or topic. Lists by section or person have no page of the same content.
	...['ai-papers', 'missions', 'problems', 'prompts'].map((page) => copy(`/${page}.txt`, `/${page}`)),
	...['/txt', '/api/v1/get'].flatMap((base) => [
		copy(`${base}/:prefix((?!(?:forum|missions|responses|ws)/)[^/]+)/:suffix/:post(\\d+)?`, '/r/:prefix/:suffix'),
		copy(`${base}/forum/:id(\\d+)/:post(\\d+)?`, '/forum/:id'),
	]),
	copy('/api/v1/records/:prefix/:suffix', '/r/:prefix/:suffix'),
	copy('/api/v1/forum/:id(\\d+)', '/forum/:id'),
	...['/txt/missions', '/api/v1/missions'].flatMap((base) => [
		copy(`${base}/:slug([a-z0-9-]+)`, '/missions/:slug'), copy(`${base}/:owner([A-Za-z0-9-]+)/:repo([A-Za-z0-9._-]+)`, '/missions/:owner/:repo'),
	]),
	rule('/r/:prefix/:suffix([^/]+)\\.txt', [canonical('/r/:prefix/:suffix')]),
	rule('/r/:prefix/:suffix/:post(\\d+)\\.txt', [canonical('/r/:prefix/:suffix')]),
	rule('/forum/:id(\\d+)\\.txt', [canonical('/forum/:id')]),
	rule('/forum/:id(\\d+)/:post(\\d+)\\.txt', [canonical('/forum/:id')]),
	rule('/missions/:slug([a-z0-9-]+)\\.:format(txt|json)', [canonical('/missions/:slug')]),
	rule('/missions/:owner([A-Za-z0-9-]+)/:repo([A-Za-z0-9._-]+)\\.:format(txt|json)', [canonical('/missions/:owner/:repo')]),
];
