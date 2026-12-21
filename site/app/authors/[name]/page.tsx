import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { JsonLd } from '#app/json-ld.tsx';
import { authorKey, authorPath, parseAuthorWorkScope, type AuthorWorkScope } from '#lib/records/authors.ts';
import { isAiResearchSource } from '#lib/records/citations.ts';
import { publicAuthorProfile, publicAuthorProfileWithSources } from '#lib/records/public.ts';
import { authorProfileJsonLd, breadcrumbJsonLd, organizationProfileJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { recordPath, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { AuthorBreadcrumbs, n, one, PublicationCard, PublicationSortForm, sortAndPageWorks } from '../profile-parts.tsx';
import { yearEnding } from '../../activity/months.ts';
import { hasComparison, MonthBars } from '../../activity/month-bars.tsx';

export const dynamic = 'force-dynamic';
type Context = {
	params: Promise<{ name: string }>;
	searchParams: Promise<{ source?: string | string[]; works?: string | string[]; sort?: string | string[]; page?: string | string[] }>;
};

const SCOPE_LABELS: Record<Exclude<AuthorWorkScope, ''>, string> = {
	'non-arxiv': 'Non-arXiv (AI & formal) works',
	'ai-generated': 'AI-generated works',
};

export async function generateMetadata({ params, searchParams }: Context): Promise<Metadata> {
	const [{ name }, query] = await Promise.all([params, searchParams]);
	const citingSource = one(query.source);
	const works = parseAuthorWorkScope(one(query.works));
	const sort = one(query.sort);
	const page = pageParam(one(query.page));
	const profile = await publicAuthorProfile(authorKey(name), citingSource, works);
	if (!profile) return {};
	const sourceLabel = citingSource ? source(citingSource).name : 'indexed AI research';
	const worksLabel = works === 'ai-generated' ? 'AI-generated works' : 'AI & formal works';
	const description = profile.citations > 0 || profile.kind === 'person'
		? `${profile.name}: ${n(profile.citations)} AI citations from ${sourceLabel}, AI h-index ${profile.hIndex}, across ${n(profile.workCount)} cited works.`
		: `${profile.name}: ${n(profile.aiWorks)} ${worksLabel}, ${n(profile.references)} references, ${n(profile.citedAuthorCount)} cited authors.`;
	return pageMetadata({
		title: profile.name,
		description,
		path: authorPath(profile.key),
		type: 'profile',
		noIndex: Boolean(citingSource || works || (sort && sort !== 'cited') || page > 1),
	});
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;

function CitationChart({ monthly, total }: { monthly: Record<string, number>; total: number }) {
	const parsed = Object.entries(monthly)
		.map(([ym, count]) => {
			const m = /^(\d{4})-(\d{2})$/.exec(ym);
			if (!m) return null;
			const year = Number(m[1]),
				month = Number(m[2]) - 1;
			if (month < 0 || month > 11) return null;
			return { ym, idx: year * 12 + month, year, month, count };
		})
		.filter((x): x is NonNullable<typeof x> => x !== null)
		.sort((a, b) => a.idx - b.idx);
	if (!parsed.length) return total ? <p className="count">No citation dates available.</p> : null;

	const lastIdx = parsed.at(-1)!.idx;
	const firstIdx = Math.max(parsed[0].idx, lastIdx - 11);
	const earlierCount = parsed.filter((item) => item.idx < firstIdx).reduce((sum, item) => sum + item.count, 0);
	const undated = total - parsed.reduce((sum, item) => sum + item.count, 0);
	const current = new Date().toISOString().slice(0, 7);
	const months = Array.from({ length: lastIdx - firstIdx + 1 }, (_, offset) => {
		const idx = firstIdx + offset;
		const year = Math.floor(idx / 12);
		const month = idx % 12;
		const ym = `${year}-${String(month + 1).padStart(2, '0')}`;
		const showYear = offset === 0 || month === 0;
		return {
			ym,
			label: showYear ? `${MONTHS[month]} ’${String(year).slice(-2)}` : MONTHS[month],
			fullLabel: `${MONTHS[month]} ${year}`,
			count: monthly[ym] ?? 0,
		};
	});
	const network = <a href="/activity#citations">Delphi citation network</a>;
	if (months.length === 1) {
		const item = months[0];
		return (
			<p className="citation-chart citation-summary">
				<span>
					{n(item.count)} {item.count === 1 ? 'citation' : 'citations'} in <time dateTime={item.ym}>{item.fullLabel}</time>
					{item.ym === current && ' so far'}
					{undated > 0 && ` · ${n(undated)} undated`}
				</span>
				{network}
			</p>
		);
	}
	const max = Math.max(...months.map((item) => item.count), 1);
	return (
		<figure className="citation-chart">
			<ul className="citation-bars" aria-label="Citations by month">
				{months.map((item) => (
					<li
						key={item.ym}
						aria-current={item.ym === current ? 'date' : undefined}
						title={`${item.fullLabel}: ${n(item.count)} ${item.count === 1 ? 'citation' : 'citations'}`}
					>
						<time className="citation-bar-label" dateTime={item.ym}>
							{item.label}
						</time>
						<span className={`citation-bar-value${item.count ? '' : ' is-zero'}`}>{n(item.count)}</span>
						<span className="citation-bar-track" aria-hidden="true">
							<span className="citation-bar" style={{ blockSize: `${(item.count / max) * 100}%` }} />
						</span>
					</li>
				))}
			</ul>
			<figcaption>
				<span>
					Citations by month
					{earlierCount > 0 && ` · ${n(earlierCount)} earlier`}
					{undated > 0 && ` · ${n(undated)} undated`}
					{months.some((item) => item.ym === current) && ` · ${MONTHS[Number(current.slice(-2)) - 1]} in progress`}
				</span>
				{network}
			</figcaption>
		</figure>
	);
}

function avatarText(name: string, kind: 'person' | 'organization' | 'software-agent'): string {
	if (kind !== 'person') return Array.from(name)[0]?.toUpperCase() ?? '?';
	const initials = name.split(/\s+/).filter((part) => /[\p{L}\p{N}]/u.test(part));
	const parts = initials.length > 1 ? [initials[0], initials.at(-1)] : initials.slice(0, 1);
	return parts.filter(Boolean).map((part) => Array.from(part!)[0]).join('').toUpperCase() || '?';
}

export default async function Author({ params, searchParams }: Context) {
	const [{ name: rawName }, query] = await Promise.all([params, searchParams]);
	const key = authorKey(rawName);
	const citingSource = one(query.source);
	const works = parseAuthorWorkScope(one(query.works));
	const bundle = await publicAuthorProfileWithSources(key, citingSource, works);
	if (!bundle) notFound();
	const { profile, allCitingSources, scopeCounts } = bundle;
	const { sort, page, pages, shown } = sortAndPageWorks(profile.works, one(query.sort), pageParam(one(query.page)));
	const activeTag = citingSource ? source(citingSource) : null;
	const impactSources = Object.entries(allCitingSources).sort((a, b) => b[1] - a[1]);
	const months = yearEnding(new Date().toISOString().slice(0, 7));
	const directorySource = profile.sources.length === 1 && isAiResearchSource(profile.sources[0]) ? profile.sources[0] : '';
	const kicker = profile.kind === 'person' ? '' : (profile.aiAuthor ? 'AI author' : 'Organization');
	const worksMetricLabel = works === 'ai-generated' ? 'AI-generated works' : 'AI & formal works';
	const showScopeFilter = works !== '' || scopeCounts.nonArxiv > 0 || scopeCounts.aiGenerated > 0;
	const leadParts = [
		works ? SCOPE_LABELS[works] : '',
		activeTag ? `Cited by ${activeTag.name}` : '',
	].filter(Boolean);

	return (
		<article className="author-profile">
			<JsonLd data={profile.kind === 'person' ? authorProfileJsonLd(profile) : organizationProfileJsonLd(profile)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Authors', path: '/authors' }, { name: profile.name, path: authorPath(profile.key) }])} />
			<AuthorBreadcrumbs name={profile.name} citingSource={citingSource} works={works} />
			<header className="author-header">
				<div className="author-avatar" aria-hidden="true">{avatarText(profile.name, profile.kind)}</div>
				<div>
					{kicker && <p className="author-kicker">{kicker}</p>}
					<h1>{profile.name}</h1>
					{leadParts.length > 0 && <p className="lead">{leadParts.join(' · ')}</p>}
				</div>
			</header>
			{profile.sources.length > 0 && (
				<nav className="author-source-filter" aria-label="Sources">
					{profile.sources.map((src) => {
						const tag = source(src);
						return <a className="pill" href={tag.href} key={src}>{tag.name}</a>;
					})}
				</nav>
			)}

			<section aria-labelledby="impact-heading">
				<div className="author-section-heading">
					<h2 id="impact-heading">AI citations</h2>
				</div>
				<dl className="author-metrics">
					<div><dt>AI citations</dt><dd>{n(profile.citations)}</dd></div>
					<div><dt>AI h-index</dt><dd>{n(profile.hIndex)}</dd></div>
					<div><dt>AI i10-index</dt><dd>{n(profile.i10Index)}</dd></div>
					<div><dt>Cited works</dt><dd>{n(profile.workCount)}</dd></div>
					{profile.aiWorks > 0 && (
						<div><dt>{worksMetricLabel}</dt><dd>{n(profile.aiWorks)}</dd></div>
					)}
				</dl>
				<CitationChart monthly={profile.monthly} total={profile.citations} />
				{showScopeFilter && (
					<nav className="author-source-filter" aria-label="Filter by work scope">
						<a className="pill" href={authorPath(profile.key, citingSource)} aria-current={!works ? 'page' : undefined}>
							All works <span className="n">{n(scopeCounts.all)}</span>
						</a>
						{(scopeCounts.nonArxiv > 0 || works === 'non-arxiv') && (
							<a className="pill" href={authorPath(profile.key, citingSource, 'non-arxiv')} aria-current={works === 'non-arxiv' ? 'page' : undefined}>
								Non-arXiv (AI &amp; formal) <span className="n">{n(scopeCounts.nonArxiv)}</span>
							</a>
						)}
						{(scopeCounts.aiGenerated > 0 || works === 'ai-generated') && (
							<a className="pill" href={authorPath(profile.key, citingSource, 'ai-generated')} aria-current={works === 'ai-generated' ? 'page' : undefined}>
								AI-generated <span className="n">{n(scopeCounts.aiGenerated)}</span>
							</a>
						)}
					</nav>
				)}
				{impactSources.length > 0 && (
					<nav className="author-source-filter" aria-label="Filter by citing source">
						<a className="pill" href={authorPath(profile.key, '', works)} aria-current={!citingSource ? 'page' : undefined}>All sources</a>
						{impactSources.map(([src, count]) => (
							<a className="pill" href={authorPath(profile.key, src, works)} aria-current={citingSource === src ? 'page' : undefined} key={src}>
								{source(src).name} <span className="n">{n(count)}</span>
							</a>
						))}
					</nav>
				)}
			</section>

			{profile.coauthors.length > 0 && (
				<section className="author-coauthors" aria-labelledby="coauthors-heading">
					<h2 id="coauthors-heading">Co-authors</h2>
					<ul>
						{profile.coauthors.slice(0, 12).map((coauthor) => (
							<li key={coauthor.key}>
								<a href={authorPath(coauthor.key, citingSource, works)}>{coauthor.name}</a>
								<span className="n"> ({n(coauthor.works)})</span>
							</li>
						))}
					</ul>
				</section>
			)}

			{profile.citedAuthors.length > 0 && (
				<section aria-labelledby="cited-authors-heading">
					<div className="author-section-heading publications-heading">
						<h2 id="cited-authors-heading">Cited by {profile.name}</h2>
						<p className="count">
							{n(profile.references)} {profile.references === 1 ? 'reference' : 'references'} · {n(profile.citedAuthorCount)} {profile.citedAuthorCount === 1 ? 'author' : 'authors'}
							{directorySource && <> · <a href={`/authors?source=${encodeURIComponent(directorySource)}`}>View all</a></>}
						</p>
					</div>
					<ol className="author-rankings">
						{profile.citedAuthors.map((author) => (
							<li className="author-ranking" key={author.key}>
								<div className="author-ranking-main">
									<div className="author-name-line">
										<a className="author-ranking-name" href={authorPath(author.key, directorySource)}>{author.name}</a>
										{author.aiAuthor ? (
											<span className="author-tag accent">AI</span>
										) : author.kind !== 'person' && (
											<span className="author-tag">org</span>
										)}
									</div>
								</div>
								<dl className="author-row-metrics">
									<div><dt>Citations</dt><dd>{n(author.citations)}</dd></div>
									<div><dt>Cited works</dt><dd>{n(author.works)}</dd></div>
								</dl>
							</li>
						))}
					</ol>
				</section>
			)}

			<section aria-labelledby="publications-heading">
				<div className="author-section-heading publications-heading">
					<h2 id="publications-heading">Publications</h2>
					<PublicationSortForm action={authorPath(profile.key)} id="publication-sort" sort={sort} citingSource={citingSource} works={works} />
				</div>
				{shown.length ? (
					<ol className="author-publications" start={(page - 1) * PAGE_SIZE + 1}>
						{shown.map((work) => (
							<PublicationCard
								key={work.id}
								work={work}
								impact={work.citations > 0 ? (
									<p className="author-work-impact">
										<a className="cite-metric" href={`${recordPath(work.id)}#citations`} aria-label={`${work.citations} AI citations to ${work.title}`}>
											Cited by <strong>{n(work.citations)}</strong>
										</a>
										{hasComparison(months, work.monthly) && <MonthBars months={months} counts={work.monthly} label="AI citations" />}
										<span className="author-source-line">
											{Object.entries(work.citingSources).sort((a, b) => b[1] - a[1]).map(([src, count]) => <span key={src}>{source(src).name} <span className="n">{n(count)}</span></span>)}
										</span>
									</p>
								) : null}
							/>
						))}
					</ol>
				) : <p className="count">No indexed works yet.</p>}
				<Pager page={page} pages={pages} path={authorPath(profile.key)} params={{ source: citingSource, works, sort }} />
			</section>
		</article>
	);
}
