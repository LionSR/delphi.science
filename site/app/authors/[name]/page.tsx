import type { Metadata } from 'next';
import { notFound, permanentRedirect } from 'next/navigation';
import { ProviderLogoDefinitions, hasRepeatedLogos } from '#app/provider-logos.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { authorKey, authorPath, parseAuthorWorkScope, type AuthorWorkScope } from '#lib/records/authors.ts';
import { isAiResearchSource } from '#lib/records/citations.ts';
import { publicAuthorProfile, publicAuthorProfileWithSources } from '#lib/records/public.ts';
import { authorProfileJsonLd, breadcrumbJsonLd, organizationProfileJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { decodeSegment, recordPath, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { AuthorBreadcrumbs, n, one, PublicationCard, PublicationSortForm, sortAndPageWorks } from '../profile-parts.tsx';
import { aiWorksLabel, AUTHOR_WORK_SCOPE_LABELS } from '../scope-labels.ts';
import { CitationChart } from '../citation-chart.tsx';
import { count } from '../../activity/format.ts';
import { yearEnding } from '../../activity/months.ts';
import { hasComparison, MonthBars } from '../../activity/month-bars.tsx';
import { CitingModels } from '../../models/version-table.tsx';

export const dynamic = 'force-dynamic';
type Context = {
	params: Promise<{ name: string }>;
	searchParams: Promise<{ source?: string | string[]; works?: string | string[]; sort?: string | string[]; page?: string | string[]; release?: string | string[]; family?: string | string[]; field?: string | string[] }>;
};

export async function generateMetadata({ params, searchParams }: Context): Promise<Metadata> {
	const [{ name }, query] = await Promise.all([params, searchParams]);
	const citingSource = one(query.source);
	const works = parseAuthorWorkScope(one(query.works));
	const release = one(query.release), family = one(query.family), field = one(query.field);
	const sort = one(query.sort);
	const page = pageParam(one(query.page));
	const profile = await publicAuthorProfile(authorKey(decodeSegment(name)), { source: citingSource, works, release, family, field });
	if (!profile) return {};
	const sourceLabel = citingSource ? source(citingSource).name : 'AI research';
	const worksLabel = aiWorksLabel(works);
	const description = profile.citations > 0 || profile.kind === 'person'
		? `${profile.name}: ${n(profile.citations)} AI citations from ${sourceLabel}, AI h-index ${profile.hIndex}, across ${n(profile.workCount)} cited works.`
		: `${profile.name}: ${n(profile.aiWorks)} ${worksLabel}, ${n(profile.references)} references, ${n(profile.citedAuthorCount)} cited authors.`;
	return pageMetadata({
		title: profile.name,
		description,
		path: authorPath(profile.key),
		type: 'profile',
		noIndex: Boolean(citingSource || works || release || family || field || (sort && sort !== 'cited') || page > 1),
	});
}

function avatarText(name: string, kind: 'person' | 'organization' | 'software-agent'): string {
	if (kind !== 'person') return Array.from(name)[0]?.toUpperCase() ?? '?';
	const initials = name.split(/\s+/).filter((part) => /[\p{L}\p{N}]/u.test(part));
	const parts = initials.length > 1 ? [initials[0], initials.at(-1)] : initials.slice(0, 1);
	return parts.filter(Boolean).map((part) => Array.from(part!)[0]).join('').toUpperCase() || '?';
}

export default async function Author({ params, searchParams }: Context) {
	const [{ name: rawName }, query] = await Promise.all([params, searchParams]);
	const key = authorKey(decodeSegment(rawName));
	const citingSource = one(query.source);
	const works = parseAuthorWorkScope(one(query.works));
	const release = one(query.release), family = one(query.family), field = one(query.field);
	const bundle = await publicAuthorProfileWithSources(key, { source: citingSource, works, release, family, field });
	if (!bundle) notFound();
	if (bundle.profile.key !== key) permanentRedirect(authorPath(bundle.profile.key, citingSource, works));
	const { profile, allCitingSources, monthlyBySource, scopeCounts } = bundle;
	const { sort, page, pages, shown } = sortAndPageWorks(profile.works, one(query.sort), pageParam(one(query.page)));
	const hasFamilies = shown.some((work) => Boolean(work.family));
	const publicationGroups: { key: string; label: string; works: typeof shown }[] = [];
	if (hasFamilies) {
		for (const work of shown) {
			const groupKey = work.family || 'independent';
			let group = publicationGroups.find((item) => item.key === groupKey);
			if (!group) {
				group = { key: groupKey, label: work.familyTitle || (work.family ? `Family ${work.family}` : 'Independent results'), works: [] };
				publicationGroups.push(group);
			}
			group.works.push(work);
		}
	}
	const activeTag = citingSource ? source(citingSource) : null;
	const registries = Object.entries(allCitingSources)
		.sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
		.map(([key, total]) => ({
			key,
			name: source(key).name,
			href: authorPath(profile.key, key, works),
			total,
			months: monthlyBySource[key] ?? {},
		}));
	const current = new Date().toISOString().slice(0, 7);
	const months = yearEnding(current);
	const directorySource = profile.sources.length === 1 && isAiResearchSource(profile.sources[0]) ? profile.sources[0] : '';
	const kicker = profile.kind === 'person' ? '' : (profile.aiAuthor ? 'AI author' : 'Organization');
	const worksMetricLabel = aiWorksLabel(works);
	const sharedLogos = hasRepeatedLogos(shown.flatMap((work) => work.aiProviders ?? []));
	const showScopeFilter = works !== '' || scopeCounts.nonArxiv > 0 || scopeCounts.aiGenerated > 0;
	const leadParts = [
		works ? AUTHOR_WORK_SCOPE_LABELS[works] : '',
		activeTag ? `Cited by ${activeTag.name}` : '',
	].filter(Boolean);

	return (
		<article className="author-profile">
			{sharedLogos && <ProviderLogoDefinitions />}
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
				<dl className="author-metrics citation-metrics">
					<div><dt>AI citations</dt><dd>{n(profile.citations)}</dd></div>
					<div><dt>AI h-index</dt><dd>{n(profile.hIndex)}</dd></div>
					<div><dt>AI i10-index</dt><dd>{n(profile.i10Index)}</dd></div>
					<div><dt>Cited works</dt><dd>{n(profile.workCount)}</dd></div>
					{profile.aiWorks > 0 && (
						<div><dt>{worksMetricLabel}</dt><dd>{n(profile.aiWorks)}</dd></div>
					)}
				</dl>
				<CitationChart
					monthly={profile.monthly}
					total={profile.citations}
					registries={registries}
					active={citingSource}
					allHref={authorPath(profile.key, '', works)}
					current={current}
				/>
				<CitingModels {...bundle.citingModels} total={profile.citations} />
				{showScopeFilter && (
					<nav className="author-source-filter" aria-label="Filter by work scope">
						<a className="pill" href={authorPath(profile.key, citingSource)} aria-current={!works ? 'page' : undefined}>
							All works <span className="n">{n(scopeCounts.all)}</span>
						</a>
						{(scopeCounts.nonArxiv > 0 || works === 'non-arxiv') && (
							<a className="pill" href={authorPath(profile.key, citingSource, 'non-arxiv')} aria-current={works === 'non-arxiv' ? 'page' : undefined}>
								Non-arXiv (AI and formal) <span className="n">{n(scopeCounts.nonArxiv)}</span>
							</a>
						)}
						{(scopeCounts.aiGenerated > 0 || works === 'ai-generated') && (
							<a className="pill" href={authorPath(profile.key, citingSource, 'ai-generated')} aria-current={works === 'ai-generated' ? 'page' : undefined}>
								AI-generated <span className="n">{n(scopeCounts.aiGenerated)}</span>
							</a>
						)}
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
							{n(profile.references)} resolved {profile.references === 1 ? 'citation' : 'citations'}
							{profile.bibliographyReferences > 0 ? ` · ${n(profile.bibliographyReferences)} raw bibliography ${profile.bibliographyReferences === 1 ? 'entry' : 'entries'}` : ''}
							{' · '}{n(profile.citedAuthorCount)} {profile.citedAuthorCount === 1 ? 'author' : 'authors'}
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
					<PublicationSortForm
						action={authorPath(profile.key)}
						id="publication-sort"
						sort={sort}
						citingSource={citingSource}
						works={works}
						releaseOptions={profile.releaseOptions}
						familyOptions={profile.familyOptions}
						fieldOptions={profile.fieldOptions}
						activeRelease={release}
						activeFamily={family}
						activeField={field}
					/>
				</div>
				{shown.length ? (
					hasFamilies ? (
						<div className="publication-groups">
							{publicationGroups.map((group, groupIndex) => (
								<section key={group.key} className="publication-family" aria-label={group.label}>
									<h3 className="publication-family-title">{group.label}</h3>
									<ol className="author-publications" start={(page - 1) * PAGE_SIZE + 1 + publicationGroups.slice(0, groupIndex).reduce((sum, item) => sum + item.works.length, 0)}>
										{group.works.map((work) => (
											<PublicationCard
												sharedLogos={sharedLogos}
												key={work.id}
												work={work}
												impact={work.citations > 0 ? (
													<p className="author-work-impact">
														<a
															className="cite-metric"
															href={`${recordPath(work.id)}#citations`}
															aria-label={`Cited by ${count(work.citations, 'AI research work')} · ${work.title}`}
														>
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
								</section>
							))}
						</div>
					) : (
						<ol className="author-publications" start={(page - 1) * PAGE_SIZE + 1}>
							{shown.map((work) => (
								<PublicationCard
									sharedLogos={sharedLogos}
									key={work.id}
									work={work}
									impact={work.citations > 0 ? (
										<p className="author-work-impact">
											<a
												className="cite-metric"
												href={`${recordPath(work.id)}#citations`}
												aria-label={`Cited by ${count(work.citations, 'AI research work')} · ${work.title}`}
											>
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
					)
				) : <p className="count">No works yet.</p>}
				<Pager page={page} pages={pages} path={authorPath(profile.key)} params={{ source: citingSource, works, sort, release, family, field }} />
			</section>
		</article>
	);
}
