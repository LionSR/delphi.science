import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { authorPath, parseAuthorWorkScope, type AuthorDirectoryKind, type AuthorWorkScope } from '#lib/records/authors.ts';
import { publicAuthorDirectory, publicAuthorSources } from '#lib/records/public.ts';
import { authorDirectoryJsonLd, breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { AuthorControls } from './author-controls.tsx';
import { n, one } from './profile-parts.tsx';
import { monthLabel, yearEnding } from '../activity/months.ts';
import { hasComparison, MonthBars } from '../activity/month-bars.tsx';
import styles from './directory.module.css';

export const dynamic = 'force-dynamic';
function authorMetrics(works: AuthorWorkScope) {
	return [
		['citations', 'AI citations'],
		['hIndex', 'AI h-index'],
		['i10Index', 'AI i10-index'],
		['workCount', 'Cited works'],
		['aiWorks', works === 'ai-generated' ? 'AI-generated works' : 'AI and formal works'],
	] as const;
}

type Params = Promise<{
	q?: string | string[];
	source?: string | string[];
	kind?: string | string[];
	works?: string | string[];
	sort?: string | string[];
	page?: string | string[];
}>;

const WORK_SCOPE_LABELS: Record<Exclude<AuthorWorkScope, ''>, string> = {
	'non-arxiv': 'non-arXiv (AI and formal) works',
	'ai-generated': 'AI-generated works',
};

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const params = await searchParams;
	const q = one(params.q).trim();
	const src = one(params.source);
	const kind = one(params.kind);
	const works = parseAuthorWorkScope(one(params.works));
	const sort = one(params.sort);
	const page = pageParam(one(params.page));
	const filtered = Boolean(q || src || kind || works || (sort && sort !== 'citations') || page > 1);
	return pageMetadata({
		title: 'Authors',
		description: 'People and organizations cited by AI research, with AI citation counts, AI h-index, and AI i10-index.',
		path: '/authors',
		noIndex: filtered,
	});
}

const SORTS = ['citations', 'hindex', 'works', 'cited-works', 'name'];

export default async function Authors({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const q = one(params.q).trim();
	const requestedSource = one(params.source);
	const availableSources = await publicAuthorSources();
	const activeSource = availableSources.includes(requestedSource) ? requestedSource : '';
	const requestedKind = one(params.kind);
	const works = parseAuthorWorkScope(one(params.works));
	const metrics = authorMetrics(works);
	const kind: AuthorDirectoryKind =
		requestedKind === 'ai' || requestedKind === 'person' || requestedKind === 'organization' ? requestedKind : '';
	const requestedSort = one(params.sort);
	const sort = SORTS.includes(requestedSort) ? requestedSort : 'citations';
	const {
		profiles: shown,
		total,
		page,
		pages,
	} = await publicAuthorDirectory({
		q,
		source: activeSource,
		kind,
		works,
		sort,
		page: pageParam(one(params.page)),
		limit: PAGE_SIZE,
	});
	const activeTag = activeSource ? source(activeSource) : null;
	const months = yearEnding(new Date().toISOString().slice(0, 7));
	const history = shown.some((person) => hasComparison(months, person.monthly));

	return (
		<article className="authors-directory">
			<JsonLd data={authorDirectoryJsonLd(shown)} />
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'Authors', path: '/authors' },
				])}
			/>
			<h1>Authors</h1>
			<p className="lead">
				People and organizations cited by AI research. <a href="/models#h-index">AI model h-indices →</a>
			</p>
			<AuthorControls
				q={q}
				activeSource={activeSource}
				sources={availableSources.map((src) => ({ value: src, label: source(src).name }))}
				kind={kind}
				works={works}
				sort={sort}
			/>
			<div className={styles.directory}>
				<div className={`results-heading ${styles.heading}`}>
					<p className="count" role="status">
						{n(total)} {total === 1 ? 'author' : 'authors'}
						{works ? ` · ${WORK_SCOPE_LABELS[works]}` : ''}
						{activeTag ? ` · cited by ${activeTag.name}` : ''}
						{(q || activeSource || kind || works) && (
							<>
								{' '}
								· <a href="/authors">Clear filters</a>
							</>
						)}
					</p>
					{history && <span title="Monthly AI citations on each author’s own scale, ending this month">12 months</span>}
					{shown.length > 0 &&
						metrics.map(([key, label]) => (
							<span className={styles.column} key={key} aria-hidden="true">
								{label}
							</span>
						))}
				</div>
				{shown.length ? (
					<ol className="author-rankings" start={(page - 1) * PAGE_SIZE + 1}>
						{shown.map((person) => {
							const sources = Object.entries(person.citingSources).sort((a, b) => b[1] - a[1]);
							const href = authorPath(person.key, activeSource, works);
							const activeMonths = months.filter((month) => person.monthly[month]);
							return (
								<li key={person.key} className="author-ranking">
									<div className={styles.identity}>
										<div className="author-name-line">
											<a className="author-ranking-name" href={href}>
												{person.name}
											</a>
											{person.aiAuthor ? (
												<span className="author-tag accent">AI</span>
											) : (
												person.kind !== 'person' && <span className="author-tag">org</span>
											)}
										</div>
										{sources.length > 0 && (
											<p className="author-source-line">
												{sources.map(([src, count], index) => (
													<span key={src}>
														{index === 0 ? 'Cited by ' : ''}
														{source(src).name} <span className="n">{n(count)}</span>
													</span>
												))}
											</p>
										)}
									</div>
									{history && (
										<div className={styles.history}>
											{activeMonths.length > 1 ? (
												<MonthBars months={months} counts={person.monthly} label="AI citations" />
											) : activeMonths.length === 1 ? (
												<time dateTime={activeMonths[0]}>{monthLabel(activeMonths[0])} only</time>
											) : null}
										</div>
									)}
									<dl className="author-row-metrics">
										{metrics.map(([key, label]) => (
											<div key={key}>
												<dt>{label}</dt>
												<dd>
													{key === 'aiWorks' && !person[key] ? (
														<span aria-label="0">—</span>
													) : (
														n(person[key])
													)}
												</dd>
											</div>
										))}
									</dl>
								</li>
							);
						})}
					</ol>
				) : (
					<div className="author-empty">
						<h2>No matching authors</h2>
						<p>Try another name or filter{(q || activeSource || kind || works) ? <>, or <a href="/authors">clear filters</a></> : ''}.</p>
					</div>
				)}
			</div>
			<Pager page={page} pages={pages} path="/authors" params={{ q, source: activeSource, kind, works, sort }} />
		</article>
	);
}
