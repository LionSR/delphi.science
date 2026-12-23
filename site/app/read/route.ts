// Public, paginated alternatives selected by Accept on the canonical page.
// Reuse the HTML page data, sort and filters. No viewer identity or per-user state.
import { PRIVATE } from '#lib/api/cache.ts';
import { counted } from '#lib/api/caller.ts';
import { db } from '#lib/db.ts';
import { pageHref, pageParam, PAGE_SIZE } from '#lib/pager.ts';
import { directoryFilters, sortAndPageWorks } from '#lib/records/author-pages.ts';
import { authorKey, authorPath, parseAuthorWorkScope, type AuthorSummary } from '#lib/records/authors.ts';
import { publicAuthorDirectory, publicAuthorProfile, publicAuthorSources } from '#lib/records/public.ts';
import { referencePage, referenceStatus } from '#lib/records/references.ts';
import { recordPath, SITE } from '#lib/view.ts';

const headers = { ...PRIVATE, Vary: 'Accept', 'X-Robots-Tag': 'noindex' };
const label = (text: string) => text.replace(/\s+/g, ' ').replace(/[\\[\]<>]/g, '\\$&');
const link = (text: string, url: string) => `[${label(text)}](${url.replaceAll('(', '%28').replaceAll(')', '%29')})`;

function metrics({ name, kind, aiAuthor, citations, hIndex, i10Index, workCount, aiWorks }: AuthorSummary) {
	return { name, kind, aiAuthor, citations, hIndex, i10Index, citedWorks: workCount, aiWorks };
}

function pagination(path: string, filters: Record<string, string>, page: number, pages: number, total: number) {
	return {
		total,
		page,
		pages,
		url: SITE + pageHref(path, filters, page),
		next: page < pages ? SITE + pageHref(path, filters, page + 1) : null,
	};
}

export const GET = counted('GET /read', async (request: Request) => {
	const params = new URL(request.url).searchParams;
	const get = (key: string) => params.get(key) ?? '';
	const page = pageParam(get('page'));
	const json = get('format') === 'json';
	const contentType = request.headers.get('accept')?.includes('text/markdown') ? 'text/markdown' : 'text/plain';

	function respond(data: { page: number; pages: number; total: number; next: string | null }, title: string, lines: () => string[]) {
		if (json) return Response.json(data, { headers });
		const more = data.next ? `\n${link('Next page', data.next)}\n` : '';
		return new Response(`# ${title}\n${data.total} results, page ${data.page} of ${data.pages}\n\n${lines().join('\n')}\n${more}`, {
			headers: { ...headers, 'Content-Type': `${contentType}; charset=utf-8` },
		});
	}

	if (get('view') === 'authors') {
		const filters = directoryFilters(Object.fromEntries(params), await publicAuthorSources());
		const list = await publicAuthorDirectory({ ...filters, page, limit: PAGE_SIZE });
		const results = list.profiles.map((author) => ({
			...metrics(author),
			url: SITE + authorPath(author.key, filters.source, filters.works),
		}));
		const data = { ...pagination('/authors', filters, list.page, list.pages, list.total), results };
		return respond(data, 'Authors and AI citations', () =>
			results.map(
				(r) =>
					`- ${link(r.name, r.url)} (${r.kind}) · ${r.citations} citations · h ${r.hIndex} · i10 ${r.i10Index} · ${r.citedWorks} cited works · ${r.aiWorks} AI works`,
			),
		);
	}
	if (get('view') === 'profile' && get('name')) {
		const source = get('source'),
			works = parseAuthorWorkScope(get('works')),
			release = get('release'),
			family = get('family'),
			field = get('field');
		const profile = await publicAuthorProfile(authorKey(get('name')), { source, works, release, family, field });
		if (profile) {
			const list = sortAndPageWorks(profile.works, get('sort'), page);
			const filters = { source, works, sort: list.sort, release, family, field };
			const results = list.shown.map(({ id, title, source, published, subject, citations, referenceCount }) => ({
				id,
				title,
				source,
				published,
				subject,
				citations,
				references: referenceCount,
				url: SITE + recordPath(id),
			}));
			const data = {
				...pagination(authorPath(profile.key), filters, list.page, list.pages, profile.works.length),
				author: metrics(profile),
				results,
			};
			return respond(
				data,
				`${label(profile.name)} · ${profile.citations} AI citations · h ${profile.hIndex} · i10 ${profile.i10Index}`,
				() => results.map((w) => `- ${link(w.title, w.url)} · ${w.published} · ${w.citations} citations`),
			);
		}
	}
	if (get('view') === 'references' && get('id')) {
		const id = get('id'),
			status = referenceStatus(get('status'));
		const record = await referencePage(await db(), id, status, page, PAGE_SIZE);
		if (record) {
			const results = record.entries.map((entry) => ({
				citing_id: entry.citing_id,
				ref_index: entry.ref_index,
				title: entry.resolved_title || entry.parsed_title || entry.raw_text,
				relation: entry.relation,
				resolved_id: entry.resolved_id,
				match_method: entry.match_method,
				confidence: entry.confidence,
				url: entry.resolved_id ? SITE + recordPath(entry.resolved_id) : null,
			}));
			const data = {
				...pagination(recordPath(id) + '/references', { status }, record.page, record.pages, record.matching),
				id,
				title: record.title,
				entries: record.total,
				resolved: record.resolved,
				results,
			};
			return respond(data, `References for ${label(record.title)} · ${record.resolved} of ${record.total} resolved`, () =>
				results.map(
					(r) => `- ${r.ref_index}. ${r.url ? link(r.title, r.url) : label(r.title) + ' (unresolved)'} · ${label(r.relation)}`,
				),
			);
		}
	}
	return json ? Response.json({ error: 'Not found' }, { status: 404, headers }) : new Response('Not found\n', { status: 404, headers });
});
