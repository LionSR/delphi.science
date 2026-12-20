import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { authorPath, type AuthorDirectoryKind } from '#lib/records/authors.ts';
import { publicAuthorDirectory, publicAuthorSources } from '#lib/records/public.ts';
import { authorDirectoryJsonLd, breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { n, one } from './profile-parts.tsx';

export const dynamic = 'force-dynamic';

type Params = Promise<{
	q?: string | string[];
	source?: string | string[];
	kind?: string | string[];
	sort?: string | string[];
	self?: string | string[];
	page?: string | string[];
}>;

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const params = await searchParams;
	const q = one(params.q).trim();
	const src = one(params.source);
	const kind = one(params.kind);
	const sort = one(params.sort);
	const includeSelf = one(params.self) === '1';
	const page = pageParam(one(params.page));
	const filtered = Boolean(q || src || kind || includeSelf || (sort && sort !== 'citations') || page > 1);
	return pageMetadata({
		title: 'Authors',
		description: 'People and organizations cited by indexed AI research, with AI citation counts, AI h-index, and AI i10-index.',
		path: '/authors',
		noIndex: filtered,
	});
}

const SORTS = ['citations', 'hindex', 'works', 'name'];

export default async function Authors({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const q = one(params.q).trim();
	const requestedSource = one(params.source);
	const availableSources = await publicAuthorSources();
	const activeSource = availableSources.includes(requestedSource) ? requestedSource : '';
	const requestedKind = one(params.kind);
	const kind: AuthorDirectoryKind = requestedKind === 'ai' || requestedKind === 'person' || requestedKind === 'organization' ? requestedKind : '';
	const requestedSort = one(params.sort);
	const sort = SORTS.includes(requestedSort) ? requestedSort : 'citations';
	const includeSelf = one(params.self) === '1';
	const { profiles: shown, total, page, pages } = await publicAuthorDirectory({
		q, source: activeSource, kind, sort, includeSelf, page: pageParam(one(params.page)), limit: PAGE_SIZE,
	});
	const activeTag = activeSource ? source(activeSource) : null;

	return (
		<article className="authors-directory">
			<JsonLd data={authorDirectoryJsonLd(shown)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Authors', path: '/authors' }])} />
			<h1>Authors</h1>
			<p className="lead">People and organizations cited by indexed AI research.</p>
			<form action="/authors" className="author-controls" method="get">
				<div className="author-search-field">
					<label htmlFor="author-query">Search</label>
					<input id="author-query" name="q" type="search" defaultValue={q} placeholder="Terence Tao, OpenAI" autoComplete="off" />
				</div>
				<div>
					<label htmlFor="author-source">Citing source</label>
					<select id="author-source" name="source" defaultValue={activeSource}>
						<option value="">All sources</option>
						{availableSources.map((src) => <option key={src} value={src}>{source(src).name}</option>)}
					</select>
				</div>
				<div>
					<label htmlFor="author-kind">Type</label>
					<select id="author-kind" name="kind" defaultValue={kind}>
						<option value="">All</option>
						<option value="ai">AI authors</option>
						<option value="person">People</option>
						<option value="organization">Organizations</option>
					</select>
				</div>
				<div>
					<label htmlFor="author-sort">Sort</label>
					<select id="author-sort" name="sort" defaultValue={sort}>
						<option value="citations">AI citations</option>
						<option value="hindex">AI h-index</option>
						<option value="works">Cited works</option>
						<option value="name">Name</option>
					</select>
				</div>
				<button className="btn-primary">Apply</button>
				<div className="author-controls-toggle">
					<input id="author-self" name="self" type="checkbox" value="1" defaultChecked={includeSelf} />
					<label htmlFor="author-self">Include self-citations</label>
				</div>
			</form>
			<div className="results-heading author-results-heading">
				<p className="count" role="status">{n(total)} {total === 1 ? 'author' : 'authors'}{activeTag ? ` cited by ${activeTag.name}` : ''}</p>
				{(q || activeSource || kind || includeSelf) && <a href="/authors">Clear filters</a>}
			</div>
			{shown.length ? (
				<ol className="author-rankings" start={(page - 1) * PAGE_SIZE + 1}>
					{shown.map((person) => {
						const sources = Object.entries(person.citingSources).sort((a, b) => b[1] - a[1]);
						const href = person.kind === 'person'
							? authorPath(person.key, activeSource, includeSelf)
							: authorPath(person.key);
						return (
							<li key={person.key} className="author-ranking">
								<div className="author-ranking-main">
									<div className="author-name-line">
										<a className="author-ranking-name" href={href}>{person.name}</a>
										{person.aiAuthor ? (
											<span className="author-tag accent">AI</span>
										) : person.kind !== 'person' && (
											<span className="author-tag">org</span>
										)}
									</div>
									<p className="author-source-line">
										{sources.slice(0, 4).map(([src, count], index) => <span key={src}>{index > 0 && ' · '}{source(src).name} <span className="n">{n(count)}</span></span>)}
										{!includeSelf && person.selfCitations > 0 && (
											<span> · +{n(person.selfCitations)} same-group</span>
										)}
									</p>
								</div>
								<dl className="author-row-metrics">
									<div><dt>AI citations</dt><dd>{n(person.citations)}</dd></div>
									<div><dt>AI h-index</dt><dd>{n(person.hIndex)}</dd></div>
									<div><dt>AI i10-index</dt><dd>{n(person.i10Index)}</dd></div>
									<div><dt>Works</dt><dd>{n(person.workCount)}</dd></div>
								</dl>
							</li>
						);
					})}
				</ol>
			) : (
				<div className="author-empty">
					<h2>No matching authors</h2>
					<p>Try another name or filter.</p>
				</div>
			)}
			<Pager page={page} pages={pages} path="/authors" params={{ q, source: activeSource, kind, sort, self: includeSelf ? '1' : '' }} />
		</article>
	);
}
