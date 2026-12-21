import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { cache } from 'react';
import { db } from '#lib/db.ts';
import { referencePage, referenceStatus, type ReferenceStatus } from '#lib/records/references.ts';
import { parseBibtex } from '#lib/records/bibtex.ts';
import { Icon } from '#app/glyph.tsx';
import { recordId, recordPath, tex, type IdParams } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';

export const dynamic = 'force-dynamic';
type Context = IdParams & { searchParams: Promise<{ status?: string | string[]; page?: string | string[] }> };
const one = (value: string | string[] | undefined) => (typeof value === 'string' ? value : '');

const load = cache(async (id: string, status: ReferenceStatus, page: number) => referencePage(await db(), id, status, page, PAGE_SIZE));

async function bibliography(ctx: Context) {
	const [id, query] = await Promise.all([recordId(ctx), ctx.searchParams]);
	const status = referenceStatus(one(query.status));
	const record = await load(id, status, pageParam(one(query.page)));
	return { id, status, record };
}

export async function generateMetadata(ctx: Context): Promise<Metadata> {
	const { record } = await bibliography(ctx);
	if (!record) return {};
	return { title: `References — ${record.title}`, robots: { index: false, follow: true } };
}

export default async function References(ctx: Context) {
	const { id, status, record } = await bibliography(ctx);
	if (!record) notFound();
	const { entries: shown, page, pages, total, resolved, matching } = record;
	const back = recordPath(id);

	return (
		<article className="references-page">
			<nav className="breadcrumbs" aria-label="Breadcrumb">
				<a href="/">Home</a>
				<span aria-hidden="true">/</span>
				<a href={back}>{tex(record.title)}</a>
				<span aria-hidden="true">/</span>
				<span aria-current="page">References</span>
			</nav>
			<h1>References</h1>
			<p className="lead">Bibliography of <a href={back}>{tex(record.title)}</a>.</p>
			<form method="get" className="author-publication-sort">
				<label htmlFor="reference-status">Show</label>
				<select id="reference-status" name="status" defaultValue={status}>
					<option value="">All {total.toLocaleString('en')}</option>
					<option value="resolved">In Delphi ({resolved.toLocaleString('en')})</option>
					<option value="unresolved">Not in Delphi ({(total - resolved).toLocaleString('en')})</option>
				</select>
				<button>Apply</button>
			</form>
			{status && <p className="count" role="status">{matching.toLocaleString('en')} {matching === 1 ? 'entry' : 'entries'}</p>}
			{shown.length ? (
				<ol className="reference-list" start={(page - 1) * PAGE_SIZE + 1}>
					{shown.map((entry, index) => {
						const bib = parseBibtex(entry.raw_text);
						const title = entry.resolved_title || bib?.title || entry.parsed_title || entry.target_id;
						const href = entry.resolved_id ? recordPath(entry.resolved_id) : entry.target_url;
						// Without a parsed entry the text as extracted is the reference, with the work it names below it.
						const details = bib ? [bib.authors, bib.venue, bib.year].filter(Boolean).join(', ') : entry.raw_text;
						return (
							<li key={`${entry.citing_id}:${entry.ref_index}`} id={`reference-${entry.ref_index}`}>
								<div className="reference-number">{(page - 1) * PAGE_SIZE + index + 1}.</div>
								<div className="reference-body">
									{title && <p className="work-title">{href
										? <a href={href} rel={entry.resolved_id ? undefined : 'external'}>{tex(title)}{!entry.resolved_id && <Icon name="out" />}</a>
										: tex(title)}</p>}
									{details !== title && <p className={title ? 'meta' : undefined}><span>{tex(details)}</span>{entry.relation !== 'cites' && <span>{entry.relation}</span>}</p>}
								</div>
							</li>
						);
					})}
				</ol>
			) : <p className="count">No bibliography entries match this filter.</p>}
			<Pager page={page} pages={pages} path={`${back}/references`} params={{ status }} />
			<p className="count">
				<a href={`${back}.txt`} type="text/plain">
					Plain-text record
				</a>
			</p>
		</article>
	);
}
