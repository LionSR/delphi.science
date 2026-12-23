// Content negotiation and RFC 8288 Link discovery headers for public HTML pages.
// Lets AI agents requesting Accept: text/markdown, text/plain, or application/json receive clean machine-readable
// alternates directly from canonical page URLs without affecting browsers or Next.js RSC requests.
import { apiSearchPath, DISCOVERY_QUERIES, feedPath } from './agent-discovery.ts';
import { PAGE_SIZE, pageParam } from './pager.ts';
import { resolveHomeParams } from './records/home-sort.ts';
import { decodeSegment, joinId } from './view.ts';

export type Format = 'html' | 'text' | 'json';

const SITEWIDE_LINKS = [
	'</llms.txt>; rel="describedby"; type="text/plain"; title="Agent guide"',
	'</llms-full.txt>; rel="describedby"; type="text/plain"; title="Full agent guide"',
	'</api/v1/openapi.json>; rel="service-desc"; type="application/openapi+json"',
	'</api/v1>; rel="service-doc"; type="application/json"',
	'</.well-known/api-catalog>; rel="api-catalog"; type="application/linkset+json"',
	'</.well-known/mcp/server-card.json>; rel="mcp-server-card"; type="application/json"',
];

type Range = { type: string; q: number; order: number };

function parseAccept(header: string | null | undefined): Range[] {
	if (!header) return [];
	const ranges: Range[] = [];
	for (const [order, raw] of header.split(',').entries()) {
		const parts = raw.split(';').map((p) => p.trim()).filter(Boolean);
		const type = (parts[0] ?? '').toLowerCase();
		if (!type) continue;
		let q = 1;
		for (const param of parts.slice(1)) {
			const m = param.match(/^q\s*=\s*([0-9.]+)$/i);
			if (m) {
				const parsed = Number(m[1]);
				q = Number.isFinite(parsed) ? Math.max(0, Math.min(1, parsed)) : 0;
			}
		}
		ranges.push({ type, q, order });
	}
	return ranges;
}

/**
 * Selects an alternate response format only when the client explicitly asks for text/markdown, text/plain,
 * or application/json with strictly higher priority than text/html (or without accepting text/html).
 * Wildcards (*\/* or text\/*) always stay on HTML so browsers, curl defaults, and RSC requests are unaffected.
 */
export function negotiateFormat(accept: string | null | undefined): Format {
	const ranges = parseAccept(accept);
	if (!ranges.length) return 'html';

	const bestOf = (types: readonly string[]) => {
		let best: { q: number; order: number } | null = null;
		for (const r of ranges) {
			if (!types.includes(r.type) || r.q <= 0) continue;
			if (!best || r.q > best.q || (r.q === best.q && r.order < best.order)) best = { q: r.q, order: r.order };
		}
		return best;
	};

	const htmlQ = bestOf(['text/html', 'application/xhtml+xml'])?.q ?? 0;
	const text = bestOf(['text/markdown', 'text/plain']);
	const json = bestOf(['application/json']);

	const candidates: { format: Format; q: number; order: number }[] = [];
	if (text && text.q > htmlQ) candidates.push({ format: 'text', ...text });
	if (json && json.q > htmlQ) candidates.push({ format: 'json', ...json });
	if (!candidates.length) return 'html';

	candidates.sort((a, b) => b.q - a.q || a.order - b.order);
	return candidates[0].format;
}

export type NegotiatedRoute = {
	text?: string;
	json?: string;
	links: string[];
};

const RECORD_RE = /^\/r\/([^/]+)\/([^/]+)$/;
const FORUM_TOPIC_RE = /^\/forum\/(\d+)$/;

// Unknown filters and Next.js navigations stay on the original page.
// A repeated filter is unset, as on the HTML page.
function listViews(params: URLSearchParams, fields: string[], view: Record<string, string>): NegotiatedRoute {
	const query = new URLSearchParams(view);
	for (const key of params.keys()) {
		if (!fields.includes(key)) return { links: SITEWIDE_LINKS };
		if (params.getAll(key).length === 1) query.set(key, params.get(key)!);
	}
	return { json: '/read?' + query + '&format=json', text: '/read?' + query + '&format=text', links: SITEWIDE_LINKS };
}

/** Resolves machine-readable alternates and RFC 8288 Link headers for a public page URL. */
export function resolvePublicRoute(pathname: string, search = ''): NegotiatedRoute {
	const params = new URLSearchParams(search);
	if (pathname === '/authors') {
		return listViews(params, ['q', 'source', 'kind', 'works', 'sort', 'page'], { view: 'authors' });
	}
	const author = pathname.match(/^\/authors\/([^/]+)$/);
	if (author) {
		return listViews(params, ['source', 'works', 'sort', 'page', 'release', 'family', 'field'], {
			view: 'profile',
			name: decodeSegment(author[1]),
		});
	}
	const refs = pathname.match(/^\/r\/([^/]+)\/([^/]+)\/references$/);
	if (refs) {
		return listViews(params, ['status', 'page'], { view: 'references', id: joinId({ prefix: refs[1], suffix: refs[2] }) });
	}
	if (pathname === '/') {
		// Personal feeds, saved-query cursors and Next.js navigations have no public alternate.
		if (['feed', 'before', 'line', 'notice', '_rsc'].some((key) => params.has(key))) return { links: SITEWIDE_LINKS };
		if (['q', 'sort', 'span', 'page'].some((key) => params.has(key))) {
			const resolved = resolveHomeParams({
				q: params.get('q') ?? undefined,
				sort: params.get('sort') ?? undefined,
				span: params.get('span') ?? undefined,
			});
			const query = new URLSearchParams({
				q: resolved.q,
				sort: resolved.sort,
				page: String(pageParam(params.get('page') ?? undefined)),
				limit: String(PAGE_SIZE),
				fields: 'brief',
			});
			if (resolved.span) query.set('span', resolved.span);
			const json = `/api/v1/search?${query}`;
			return { json, text: `${json}&format=md`, links: SITEWIDE_LINKS };
		}
		return {
			text: '/llms.txt',
			json: '/api/v1',
			links: [...SITEWIDE_LINKS, '</log.atom>; rel="alternate"; type="application/atom+xml"; title="Delphi.science event log"'],
		};
	}

	if (pathname === '/ai-papers') {
		return {
			text: '/ai-papers.txt',
			json: apiSearchPath(DISCOVERY_QUERIES.aiGenerated),
			links: [
				...SITEWIDE_LINKS,
				'</ai-papers.txt>; rel="alternate"; type="text/plain"; title="AI and human-AI papers (plain text)"',
				`<${feedPath(DISCOVERY_QUERIES.aiGenerated)}>; rel="alternate"; type="application/atom+xml"`,
			],
		};
	}

	if (pathname === '/problems') {
		return {
			text: '/problems.txt',
			json: apiSearchPath(DISCOVERY_QUERIES.openProblems),
			links: [
				...SITEWIDE_LINKS,
				'</problems.txt>; rel="alternate"; type="text/plain"; title="Open math and physics problems (plain text)"',
				'</log.atom?q=is%3Aproblem>; rel="alternate"; type="application/atom+xml"',
			],
		};
	}

	if (pathname === '/missions' || pathname === '/missions/reproductions') {
		return {
			text: '/missions.txt',
			json: `/api/v1/missions${search}`,
			links: [
				...SITEWIDE_LINKS,
				'</missions.txt>; rel="alternate"; type="text/plain"; title="Missions & reproductions (plain text)"',
				'</api/v1/missions>; rel="alternate"; type="application/json"; title="Missions JSON API"',
			],
		};
	}

	// A mission by its slug or its repository, /missions/<owner>/<repo>. With .txt or .json the address names its format already (next.config.ts).
	const mission = pathname.match(/^\/missions\/([a-z0-9-]+|[A-Za-z0-9-]+\/(?!.*\.(?:txt|json)$)[A-Za-z0-9._-]+)$/);
	if (mission) {
		return {
			text: `/txt/missions/${mission[1]}`,
			json: `/api/v1/missions/${mission[1]}`,
			links: [
				...SITEWIDE_LINKS,
				`</missions/${mission[1]}.txt>; rel="alternate"; type="text/plain"`,
				`</missions/${mission[1]}.json>; rel="alternate"; type="application/json"`,
			],
		};
	}

	if (pathname === '/prompts') {
		return {
			text: '/prompts.txt',
			links: [
				...SITEWIDE_LINKS,
				'</prompts.txt>; rel="alternate"; type="text/plain"; title="Agent prompts (plain text)"',
			],
		};
	}

	const rec = pathname.match(RECORD_RE);
	if (rec && !rec[2].endsWith('.txt')) {
		const [, rawPrefix, rawSuffix] = rec;
		const decPrefix = decodeSegment(rawPrefix);
		const decSuffix = decodeSegment(rawSuffix);
		const prefix = encodeURIComponent(decPrefix);
		const suffix = encodeURIComponent(decSuffix);
		const id = `${decPrefix}/${decSuffix}`;
		return {
			text: `/txt/${prefix}/${suffix}`,
			json: `/api/v1/records/${prefix}/${suffix}`,
			links: [
				...SITEWIDE_LINKS,
				`</r/${prefix}/${suffix}.txt>; rel="alternate"; type="text/plain"`,
				`</api/v1/records/${prefix}/${suffix}>; rel="alternate"; type="application/json"`,
				`</log.atom?path=${encodeURIComponent(id)}>; rel="alternate"; type="application/atom+xml"`,
			],
		};
	}

	const topic = pathname.match(FORUM_TOPIC_RE);
	if (topic) {
		const id = topic[1];
		return {
			text: `/txt/forum/${id}`,
			json: `/api/v1/forum/${id}`,
			links: [
				...SITEWIDE_LINKS,
				`</forum/${id}.txt>; rel="alternate"; type="text/plain"`,
				`</api/v1/forum/${id}>; rel="alternate"; type="application/json"`,
				`</log.atom?path=${encodeURIComponent(`forum/${id}`)}>; rel="alternate"; type="application/atom+xml"`,
			],
		};
	}

	return { links: SITEWIDE_LINKS };
}
