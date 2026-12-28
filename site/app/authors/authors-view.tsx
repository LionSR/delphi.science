import type { Metadata } from 'next';
import { Define } from '#app/define.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { StatsSide } from '#app/stats-side.tsx';
import { authorPath, parseAuthorWorkScope, type AuthorWorkScope } from '#lib/records/authors.ts';
import { directoryFilters } from '#lib/records/author-pages.ts';
import { publicAuthorDirectory, publicAuthorSources } from '#lib/records/public.ts';
import { authorDirectoryJsonLd, breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { AuthorControls } from './author-controls.tsx';
import { one } from './profile-parts.tsx';
import { count as plural, n } from '../activity/format.ts';
import { monthLabel, recentMonths } from '../activity/months.ts';
import { hasComparison, MonthBars } from '../activity/month-bars.tsx';
import { aiWorksLabel, AUTHOR_WORK_SCOPE_LABELS } from './scope-labels.ts';
import styles from './directory.module.css';

function authorMetrics(works: AuthorWorkScope) {
	return [
		['citations', 'AI citations'],
		['hIndex', 'AI h-index'],
		['i10Index', 'AI i10-index'],
		['workCount', 'Cited works'],
		['aiWorks', aiWorksLabel(works)],
	] as const;
}

export type AuthorsSearchParams = Promise<{
	q?: string | string[];
	source?: string | string[];
	kind?: string | string[];
	works?: string | string[];
	sort?: string | string[];
	page?: string | string[];
}>;

export async function authorsMetadata(searchParams: AuthorsSearchParams): Promise<Metadata> {
	const params = await searchParams;
	const q = one(params.q).trim();
	const src = one(params.source);
	const kind = one(params.kind);
	const works = parseAuthorWorkScope(one(params.works));
	const sort = one(params.sort);
	const page = pageParam(one(params.page));
	const filtered = Boolean(q || src || kind || works || (sort && sort !== 'citations') || page > 1);
	return pageMetadata({
		title: 'Authors cited by AI research',
		description: 'People and organizations cited by AI research, with AI citation counts, AI h-index, and AI i10-index.',
		path: '/authors',
		noIndex: filtered,
	});
}

export async function AuthorsView({ searchParams, basePath = '/authors' }: { searchParams: AuthorsSearchParams; basePath?: string }) {
	const params = await searchParams;
	const availableSources = await publicAuthorSources();
	const { q, source: activeSource, kind, works, sort } = directoryFilters(params, availableSources);
	const metrics = authorMetrics(works);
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
	const months = recentMonths();
	const history = shown.some((person) => hasComparison(months, person.monthly));

	return (
		<article className="page-grid authors-directory">
			<JsonLd data={authorDirectoryJsonLd(shown)} />
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'Stats', path: '/activity' },
					{ name: 'Authors', path: basePath },
				])}
			/>
			<header className="page-head">
				<h1>Authors <Define term="ai-citation">cited by AI research</Define></h1>
			</header>
			<StatsSide current="authors" />
			<div className="page-main">
				<AuthorControls
					action={basePath}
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
							{plural(total, 'author')}
							{works ? `, ${AUTHOR_WORK_SCOPE_LABELS[works]}` : ''}
							{activeTag ? `, cited by ${activeTag.name}` : ''}
							{(q || activeSource || kind || works) && (
								<>
									{' '}
									<a href={basePath}>Clear filters</a>
								</>
							)}
						</p>
						{history && <span title="Monthly AI citations on each author’s own scale, ending this month">Last 6 months</span>}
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
													person.kind !== 'person' && <span className="author-tag">organization</span>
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
							<p>Try another name or filter{(q || activeSource || kind || works) ? <>, or <a href={basePath}>clear filters</a></> : ''}.</p>
						</div>
					)}
				</div>
				<Pager page={page} pages={pages} path={basePath} params={{ q, source: activeSource, kind, works, sort }} />
			</div>
		</article>
	);
}
