import type { Metadata } from 'next';
import { notFound, permanentRedirect } from 'next/navigation';
import { Suspense } from 'react';
import { ProviderLogoDefinitions, hasRepeatedLogos } from '#app/provider-logos.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { authorWorkScopeLinks } from '#lib/records/author-pages.ts';
import { authorKey, authorPath, authorProvider, parseAuthorWorkScope, type AuthorProfileScope } from '#lib/records/authors.ts';
import { isAiResearchSource } from '#lib/records/citations.ts';
import { providerInfo } from '#lib/records/ai-models-catalog.ts';
import { publicAuthorProfile, publicAuthorProfileWithSources, publicModelAnalytics } from '#lib/records/public.ts';
import { authorProfileJsonLd, breadcrumbJsonLd, organizationProfileJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { decodeSegment, recordPath, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { AuthorBreadcrumbs, groupWorksByFamily, n, one, PublicationCard, PublicationSortForm, sortAndPageWorks } from '../profile-parts.tsx';
import { aiWorksLabel, AUTHOR_WORK_SCOPE_LABELS } from '../scope-labels.ts';
import { Define } from '#app/define.tsx';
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
	const sourceLabel = citingSource ? ` from ${source(citingSource).name}` : '';
	const worksLabel = aiWorksLabel(works);
	const description = profile.citations > 0 || profile.kind === 'person'
		? `${profile.name}: ${n(profile.citations)} AI citations${sourceLabel} to ${n(profile.workCount)} works, AI h-index ${profile.hIndex}.`
		: `${profile.name}: ${n(profile.aiWorks)} ${worksLabel}, ${n(profile.references)} references, ${n(profile.citedAuthorCount)} cited authors.`;
	return pageMetadata({
		title: profile.name,
		description,
		path: authorPath(profile.key),
		type: 'profile',
		ownImage: true,
		noIndex: Boolean(citingSource || works || release || family || field || (sort && sort !== 'cited') || page > 1),
	});
}

function avatarText(name: string, kind: 'person' | 'organization' | 'software-agent'): string {
	if (kind !== 'person') return Array.from(name)[0]?.toUpperCase() ?? '?';
	const initials = name.split(/\s+/).filter((part) => /[\p{L}\p{N}]/u.test(part));
	const parts = initials.length > 1 ? [initials[0], initials.at(-1)] : initials.slice(0, 1);
	return parts.filter(Boolean).map((part) => Array.from(part!)[0]).join('').toUpperCase() || '?';
}

/** An AI lab's figures from the works that declare its models, which it did not necessarily write. */
async function DeclaredImpact({ provider }: { provider: string }) {
	const { impact } = await publicModelAnalytics();
	const row = impact.providers.find((item) => item.id === provider);
	if (!row) return null;
	return (
		<p className="count">
			<a href="/models/h-index?by=providers">Works that declare {providerInfo(provider).name} models</a>: AI h-index {n(row.all.h)}, {count(row.all.citations, 'AI citation')}
		</p>
	);
}

export default async function Author({ params, searchParams }: Context) {
	const [{ name: rawName }, query] = await Promise.all([params, searchParams]);
	const key = authorKey(decodeSegment(rawName));
	const citingSource = one(query.source);
	const works = parseAuthorWorkScope(one(query.works));
	const release = one(query.release), family = one(query.family), field = one(query.field);
	const scope: AuthorProfileScope = { source: citingSource, works, release, family, field };
	const bundle = await publicAuthorProfileWithSources(key, scope);
	if (!bundle) notFound();
	if (bundle.profile.key !== key) permanentRedirect(authorPath(bundle.profile.key, scope));
	const { profile, allCitingSources, monthlyBySource, scopeCounts } = bundle;
	const { sort, page, pages, shown } = sortAndPageWorks(profile.works, one(query.sort), pageParam(one(query.page)));
	const publicationGroups = groupWorksByFamily(shown);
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
	const provider = Object.values(scope).some(Boolean) ? '' : authorProvider(profile.key);
	const worksMetricLabel = aiWorksLabel(works);
	const logos = shown.flatMap((work) => work.aiProviders ?? []);
	const sharedLogos = hasRepeatedLogos(logos);
	const scopeLinks = authorWorkScopeLinks(profile.key, scope, scopeCounts);
	const leadParts = [
		works ? AUTHOR_WORK_SCOPE_LABELS[works] : '',
		activeTag ? `${works ? 'cited' : 'Cited'} by ${activeTag.name}` : '',
	].filter(Boolean);

	return (
		<article className="author-profile">
			{sharedLogos && <ProviderLogoDefinitions providers={logos} />}
			<JsonLd data={profile.kind === 'person' ? authorProfileJsonLd(profile) : organizationProfileJsonLd(profile)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Stats', path: '/activity' }, { name: 'Authors', path: '/authors' }, { name: profile.name, path: authorPath(profile.key) }])} />
			<AuthorBreadcrumbs name={profile.name} citingSource={citingSource} works={works} />
			<header className="author-header">
				<div className="author-avatar" aria-hidden="true">{avatarText(profile.name, profile.kind)}</div>
				<div>
					{kicker && <p className="author-kicker">{kicker}</p>}
					<h1>{profile.name}</h1>
					{leadParts.length > 0 && <p className="lead">{leadParts.join(', ')}</p>}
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
					<h2 id="impact-heading">AI citations <Define term="ai-citation" /></h2>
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
				{provider && <Suspense><DeclaredImpact provider={provider} /></Suspense>}
				<CitationChart
					monthly={profile.monthly}
					total={profile.citations}
					registries={registries}
					active={citingSource}
					allHref={authorPath(profile.key, '', works)}
					current={current}
				/>
				<CitingModels {...bundle.citingModels} total={profile.citations} />
				{scopeLinks.length > 0 && (
					<nav className="author-source-filter" aria-label="Filter by work scope">
						{scopeLinks.map((pill) => (
							<a key={pill.works || 'all'} className="pill" href={pill.href} aria-current={pill.active ? 'page' : undefined}>
								{pill.label} <span className="n">{n(pill.count)}</span>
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
						<h2 id="cited-authors-heading">Authors cited by {profile.name}</h2>
						<p className="count">
							{count(profile.citedAuthorCount, 'author')}, from {count(profile.references, 'citation')} of works in the index
							{directorySource && <>. <a href={`/authors?source=${encodeURIComponent(directorySource)}`}>View all</a></>}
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
											<span className="author-tag">organization</span>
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
				<div className="publications-heading">
					<h2 id="publications-heading">Publications</h2>
				</div>
				<PublicationSortForm
					action={authorPath(profile.key)}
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
				{shown.length ? (
					publicationGroups.length > 0 ? (
						<div className="publication-groups">
							<p className="count">Grouped as in OpenAI’s <a href="https://github.com/openai/math/blob/main/CONTENTS.md" rel="external">list of results</a>.</p>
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
