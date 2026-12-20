import { authorPath } from '#lib/records/authors.ts';
import { publicAuthorDirectory, publicAuthorSources } from '#lib/records/public.ts';
import { NAME, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { n, one } from './profile-parts.tsx';

export const dynamic = 'force-dynamic';
export const metadata = {
	title: `Authors cited by AI research · ${NAME}`,
	description: 'Searchable citation profiles for identifiable authors whose works are cited by OpenAI Math and other indexed AI research.',
	alternates: { canonical: '/authors' },
};

type Params = Promise<{ q?: string | string[]; source?: string | string[]; sort?: string | string[]; page?: string | string[] }>;

const SORTS = ['citations', 'hindex', 'works', 'name'];

export default async function Authors({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const q = one(params.q).trim();
	const requestedSource = one(params.source);
	const availableSources = await publicAuthorSources();
	const activeSource = availableSources.includes(requestedSource) ? requestedSource : '';
	const requestedSort = one(params.sort);
	const sort = SORTS.includes(requestedSort) ? requestedSort : 'citations';
	const { profiles: shown, total, page, pages } = await publicAuthorDirectory({
		q, source: activeSource, sort, page: pageParam(one(params.page)), limit: PAGE_SIZE,
	});
	const activeTag = activeSource ? source(activeSource) : null;

	return (
		<article className="authors-directory">
			<h1>Authors cited by AI research</h1>
			<p className="lead">Citation profiles for people whose indexed works are cited by OpenAI Math, Hexagon, Palomar, and other AI research sources. Organization-only bylines are excluded.</p>
			<form action="/authors" className="author-controls" method="get">
				<div className="author-search-field">
					<label htmlFor="author-query">Find an author</label>
					<input id="author-query" name="q" type="search" defaultValue={q} placeholder="e.g. Ada Lovelace" autoComplete="off" />
				</div>
				<div>
					<label htmlFor="author-source">Citing source</label>
					<select id="author-source" name="source" defaultValue={activeSource}>
						<option value="">All AI sources</option>
						{availableSources.map((src) => <option key={src} value={src}>{source(src).name}</option>)}
					</select>
				</div>
				<div>
					<label htmlFor="author-sort">Sort by</label>
					<select id="author-sort" name="sort" defaultValue={sort}>
						<option value="citations">Citations</option>
						<option value="hindex">h-index</option>
						<option value="works">Cited works</option>
						<option value="name">Name</option>
					</select>
				</div>
				<button className="btn-primary">Apply</button>
			</form>
			<div className="results-heading author-results-heading">
				<p className="count" role="status">{n(total)} identifiable {total === 1 ? 'author' : 'authors'}{activeTag ? ` cited by ${activeTag.name}` : ''}</p>
				{(q || activeSource) && <a href="/authors">Clear filters</a>}
			</div>
			{shown.length ? (
				<ol className="author-rankings" start={(page - 1) * PAGE_SIZE + 1}>
					{shown.map((person) => {
						const sources = Object.entries(person.citingSources).sort((a, b) => b[1] - a[1]);
						return (
							<li key={person.key} className="author-ranking">
								<div className="author-ranking-main">
									<a className="author-ranking-name" href={authorPath(person.key, activeSource)}>{person.name}</a>
									<p className="author-source-line">
										{sources.slice(0, 4).map(([src, count], index) => <span key={src}>{index > 0 && ' · '}{source(src).name} <span className="n">{n(count)}</span></span>)}
									</p>
								</div>
								<dl className="author-row-metrics">
									<div><dt>Citations</dt><dd>{n(person.citations)}</dd></div>
									<div><dt>h-index</dt><dd>{n(person.hIndex)}</dd></div>
									<div><dt>i10-index</dt><dd>{n(person.i10Index)}</dd></div>
									<div><dt>Works</dt><dd>{n(person.workCount)}</dd></div>
								</dl>
							</li>
						);
					})}
				</ol>
			) : (
				<div className="author-empty">
					<h2>No matching author profiles</h2>
					<p>Try another name or citing source. An author appears after an eligible, independent AI citation to one of their indexed works.</p>
				</div>
			)}
			<Pager page={page} pages={pages} path="/authors" params={{ q, source: activeSource, sort }} />
			<p className="count">Metrics count distinct, independent citing works in Delphi’s citation graph. Exact normalized bylines are grouped together; different initials or name forms remain separate.</p>
		</article>
	);
}
