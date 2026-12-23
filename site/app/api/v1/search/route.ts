// GET /api/v1/search?q=…: arXiv-style search (searchRecords). JSON, or a Markdown list with format=md.
import { operation } from '#lib/api/operation.ts';
import { publicSearch } from '#lib/records/public.ts';
import { RECORDS } from '#lib/api/cache.ts';
import { SITE } from '#lib/view.ts';

// This handler also serves the Markdown and JSON alternates of the same public search URL.
const headers = { ...RECORDS, Vary: 'Accept' };

export const GET = operation('searchRecords', async ({ query: { q = '', format, ...opts } }) => {
	const res = await publicSearch(q, format === 'md' ? { ...opts, fields: 'brief' } : opts);
	if (format !== 'md') return Response.json(res, { headers });
	const lines = res.results.map((r) => {
		const flags = ['withdrawn', 'gone', 'disputed'].filter((flag) => r[flag]);
		return `- [${r.title}](${r.url}) ${r.id} · ${r.published ?? ''} · ${r.subject ?? ''} · score ${r.score ?? 0}${flags.length ? ' · ' + flags.join(', ') : ''}`;
	});
	const next = new URLSearchParams({ q, sort: res.sort, format: 'md', limit: String(opts.limit), cursor: res.next_cursor ?? '' });
	if (opts.span) next.set('span', opts.span);
	const more = res.next_cursor ? `\n[Next page](${SITE}/api/v1/search?${next})\n` : '';
	return new Response(`${res.total} results for \`${res.query}\`, page ${res.page} of ${res.pages}\n\n${lines.join('\n')}\n${more}`, {
		headers: { ...headers, 'Content-Type': 'text/markdown; charset=utf-8' },
	});
});
