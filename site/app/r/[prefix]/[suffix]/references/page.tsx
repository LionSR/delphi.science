import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { cache } from 'react';
import { db } from '#lib/db.ts';
import { referencePage, referenceStatus, type ReferenceStatus } from '#lib/records/references.ts';
import { recordId, recordPath, source, tex, type IdParams } from '#lib/view.ts';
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
	const tag = source(record.source);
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
			<p className="lead">Bibliography extracted from <a href={back}>{tex(record.title)}</a>, including entries that have not resolved into Delphi’s citation graph.</p>
			<p className="meta"><a className="tag" href={tag.href}>{tag.name}</a><code>{id}</code><span>{total.toLocaleString('en')} entries</span><span>{resolved.toLocaleString('en')} resolved</span></p>
			<form method="get" className="author-publication-sort">
				<label htmlFor="reference-status">Resolution</label>
				<select id="reference-status" name="status" defaultValue={status}>
					<option value="">All entries</option>
					<option value="resolved">Resolved into the index</option>
					<option value="unresolved">Unresolved</option>
				</select>
				<button>Apply</button>
			</form>
			<div className="results-heading">
				<p className="count" role="status">Showing {matching.toLocaleString('en')} {matching === 1 ? 'entry' : 'entries'}</p>
				<a href={`${back}#citations`}>Resolved citation graph</a>
			</div>
			{shown.length ? (
				<ol className="reference-list" start={(page - 1) * PAGE_SIZE + 1}>
					{shown.map((entry, index) => {
						const resolvedTitle = entry.resolved_title || entry.parsed_title || entry.target_id || 'Unresolved reference';
						const href = entry.resolved_id ? recordPath(entry.resolved_id) : entry.target_url;
						return (
							<li key={`${entry.citing_id}:${entry.ref_index}`} id={`reference-${entry.ref_index}`}>
								<div className="reference-number">{(page - 1) * PAGE_SIZE + index + 1}.</div>
								<div className="reference-body">
									<p className="reference-raw">{entry.raw_text}</p>
									<p className="meta">
										{href ? <a href={href} rel={entry.resolved_id ? undefined : 'external'}>{tex(resolvedTitle)}</a> : <span>{tex(resolvedTitle)}</span>}
										<span className={`pill ${entry.resolved_id ? 'accent' : 'muted'}`}>{entry.resolved_id ? 'resolved' : 'unresolved'}</span>
										{entry.relation !== 'cites' && <span className="pill muted">{entry.relation}</span>}
									</p>
									<p className="meta reference-provenance">
										<span>Extractor: <code>{entry.extractor}</code></span>
										{entry.match_method && <span>Match: <code>{entry.match_method}</code></span>}
										<span>Confidence: {Number(entry.confidence).toFixed(2)}</span>
										<span>Reference index: {entry.ref_index}</span>
									</p>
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
