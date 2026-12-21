import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { db } from '#lib/db.ts';
import { referencesOf } from '#lib/records/citations.ts';
import { get } from '#lib/records/query.ts';
import { idPath, recordId, recordPath, source, tex, type IdParams } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';

export const dynamic = 'force-dynamic';
type Context = IdParams & { searchParams: Promise<{ status?: string | string[]; page?: string | string[] }> };
const one = (value: string | string[] | undefined) => typeof value === 'string' ? value : '';

export async function generateMetadata(ctx: IdParams): Promise<Metadata> {
	const id = await recordId(ctx);
	const record = await get(await db(), id);
	if (!record) return {};
	return { title: `References — ${record.title}`, robots: { index: false, follow: true } };
}

export default async function References(ctx: Context) {
	const [id, query] = await Promise.all([recordId(ctx), ctx.searchParams]);
	const d = await db();
	const [record, entries] = await Promise.all([get(d, id), referencesOf(d, id)]);
	if (!record) notFound();
	const status = ['resolved', 'unresolved'].includes(one(query.status)) ? one(query.status) : '';
	const filtered = entries.filter((entry) => status === 'resolved' ? entry.resolved_id : status === 'unresolved' ? !entry.resolved_id : true);
	const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
	const page = Math.min(pageParam(one(query.page)), pages);
	const shown = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
	const resolvedCount = entries.filter((entry) => entry.resolved_id).length;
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
			<p className="meta"><a className="tag" href={tag.href}>{tag.name}</a><code>{id}</code><span>{entries.length.toLocaleString('en')} entries</span><span>{resolvedCount.toLocaleString('en')} resolved</span></p>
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
				<p className="count" role="status">Showing {filtered.length.toLocaleString('en')} {filtered.length === 1 ? 'entry' : 'entries'}</p>
				<a href={`${back}#citations`}>Resolved citation graph</a>
			</div>
			{shown.length ? (
				<ol className="reference-list" start={(page - 1) * PAGE_SIZE + 1}>
					{shown.map((entry, index) => {
						const parsedTitle = typeof entry.parsed.title === 'string' ? entry.parsed.title : '';
						const resolvedTitle = entry.resolved_title || parsedTitle || entry.target_id || 'Unresolved reference';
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
			<p className="count"><a href={`/txt/${idPath(id)}`}>Plain-text record</a></p>
		</article>
	);
}
