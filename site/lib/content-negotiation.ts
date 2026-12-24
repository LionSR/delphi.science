// Content negotiation for public HTML pages.
// Lets AI agents requesting Accept: text/markdown, text/plain, or application/json receive clean machine-readable
// alternates directly from canonical page URLs without affecting browsers or Next.js RSC requests.
// The Link headers that announce the same alternates are in lib/discovery-links.ts.
import { apiSearchPath, DISCOVERY_QUERIES } from './agent-discovery.ts';
import { PAGE_SIZE, pageParam } from './pager.ts';
import { resolveHomeParams } from './records/home-sort.ts';
import { decodeSegment, joinId } from './view.ts';

export type Format = 'html' | 'text' | 'json';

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
};

const RECORD_RE = /^\/r\/([^/]+)\/([^/]+)$/;
const FORUM_TOPIC_RE = /^\/forum\/(\d+)$/;

// Unknown filters and Next.js navigations stay on the original page.
// A repeated filter is unset, as on the HTML page.
function listViews(params: URLSearchParams, fields: string[], view: Record<string, string>): NegotiatedRoute {
	const query = new URLSearchParams(view);
	for (const key of params.keys()) {
		if (!fields.includes(key)) return {};
		if (params.getAll(key).length === 1) query.set(key, params.get(key)!);
	}
	return { json: '/read?' + query + '&format=json', text: '/read?' + query + '&format=text' };
}

/** Resolves the machine-readable alternates of a public page URL. */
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
		if (['feed', 'before', 'line', 'notice', '_rsc'].some((key) => params.has(key))) return {};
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
			return { json, text: `${json}&format=md` };
		}
		return { text: '/llms.txt', json: '/api/v1' };
	}

	if (pathname === '/ai-papers') {
		return {
			text: '/ai-papers.txt',
			json: apiSearchPath(DISCOVERY_QUERIES.aiGenerated),
		};
	}

	if (pathname === '/problems') {
		return {
			text: '/problems.txt',
			json: apiSearchPath(DISCOVERY_QUERIES.openProblems),
		};
	}

	if (pathname === '/missions' || pathname === '/missions/reproductions') {
		return {
			text: '/missions.txt',
			json: `/api/v1/missions${search}`,
		};
	}

	// A mission by its slug or its repository, /missions/<owner>/<repo>. With .txt or .json the address names its format already (next.config.ts).
	const mission = pathname.match(/^\/missions\/([a-z0-9-]+|[A-Za-z0-9-]+\/(?!.*\.(?:txt|json)$)[A-Za-z0-9._-]+)$/);
	if (mission) {
		return {
			text: `/txt/missions/${mission[1]}`,
			json: `/api/v1/missions/${mission[1]}`,
		};
	}

	if (pathname === '/prompts') {
		return { text: '/prompts.txt' };
	}

	const rec = pathname.match(RECORD_RE);
	if (rec && !rec[2].endsWith('.txt')) {
		const [prefix, suffix] = rec.slice(1).map((segment) => encodeURIComponent(decodeSegment(segment)));
		return {
			text: `/txt/${prefix}/${suffix}`,
			json: `/api/v1/records/${prefix}/${suffix}`,
		};
	}

	const topic = pathname.match(FORUM_TOPIC_RE);
	if (topic) {
		const id = topic[1];
		return {
			text: `/txt/forum/${id}`,
			json: `/api/v1/forum/${id}`,
		};
	}

	return {};
}
