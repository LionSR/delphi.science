import { JsonLd } from '#app/json-ld.tsx';
import { authorPath, type OrganizationProfile } from '#lib/records/authors.ts';
import { isAiResearchSource } from '#lib/records/citations.ts';
import { breadcrumbJsonLd, organizationProfileJsonLd } from '#lib/records/seo.ts';
import { recordPath, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE } from '#lib/pager.ts';
import { AuthorBreadcrumbs, n, PublicationCard, PublicationSortForm, sortAndPageWorks } from '../profile-parts.tsx';

export function OrganizationView({ profile, requestedSort, requestedPage }: { profile: OrganizationProfile; requestedSort: string; requestedPage: number }) {
	const { sort, page, pages, shown } = sortAndPageWorks(profile.works, requestedSort, 'newest', requestedPage);
	const directorySource = profile.sources.length === 1 && isAiResearchSource(profile.sources[0]) ? profile.sources[0] : '';
	const kind = profile.aiAuthor ? 'AI author' : 'Organization';
	const avatar = Array.from(profile.name)[0]?.toUpperCase() ?? '?';
	const citationSubs = [
		profile.aiCitations > 0 ? `${n(profile.aiCitations)} from AI` : '',
		profile.selfCitations > 0 ? `+${n(profile.selfCitations)} same-group` : '',
	].filter(Boolean);

	return (
		<article className="author-profile organization-profile">
			<JsonLd data={organizationProfileJsonLd(profile)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Authors', path: '/authors' }, { name: profile.name, path: authorPath(profile.key) }])} />
			<AuthorBreadcrumbs name={profile.name} />
			<header className="author-header">
				<div className="author-avatar" aria-hidden="true">{avatar}</div>
				<div>
					<p className="author-kicker">{kind}</p>
					<h1>{profile.name}</h1>
				</div>
			</header>
			<nav className="author-source-filter" aria-label="Sources">
				{profile.sources.map((src) => {
					const tag = source(src);
					return <a className="pill" href={tag.href} key={src}>{tag.name}</a>;
				})}
			</nav>

			<section aria-labelledby="organization-impact-heading">
				<div className="author-section-heading">
					<h2 id="organization-impact-heading">Metrics</h2>
				</div>
				<dl className="author-metrics">
					<div>
						<dt>Works</dt>
						<dd>
							{n(profile.workCount)}
							{profile.aiCitedWorkCount > 0 && <span className="author-metric-sub">{n(profile.aiCitedWorkCount)} AI-cited</span>}
						</dd>
					</div>
					<div>
						<dt>Citations</dt>
						<dd>
							{n(profile.citations)}
							{citationSubs.length > 0 && <span className="author-metric-sub">{citationSubs.join(' · ')}</span>}
						</dd>
					</div>
					<div>
						<dt>References</dt>
						<dd>
							{n(profile.references)}
							{profile.selfReferences > 0 && <span className="author-metric-sub">+{n(profile.selfReferences)} same-group</span>}
						</dd>
					</div>
					<div>
						<dt>Cited authors</dt>
						<dd>
							{n(profile.citedAuthorCount)}
							{profile.selfCitedAuthorCount > 0 && <span className="author-metric-sub">+{n(profile.selfCitedAuthorCount)} same-group</span>}
						</dd>
					</div>
				</dl>
			</section>

			{profile.citedAuthors.length > 0 && (
				<section aria-labelledby="organization-cited-authors">
					<div className="author-section-heading publications-heading">
						<h2 id="organization-cited-authors">Cited by {profile.name}</h2>
						{directorySource && <a href={`/authors?source=${encodeURIComponent(directorySource)}&self=1`}>View all</a>}
					</div>
					<ol className="author-rankings">
						{profile.citedAuthors.map((author) => {
							const href = author.kind === 'person'
								? authorPath(author.key, directorySource, author.sameGroup)
								: authorPath(author.key);
							return (
								<li className="author-ranking" key={author.key}>
									<div className="author-ranking-main">
										<div className="author-name-line">
											<a className="author-ranking-name" href={href}>{author.name}</a>
											{author.aiAuthor ? (
												<span className="author-tag accent">AI</span>
											) : author.kind !== 'person' && (
												<span className="author-tag">org</span>
											)}
											{author.sameGroup && <span className="author-tag">same-group</span>}
										</div>
									</div>
									<dl className="author-row-metrics">
										<div><dt>Citations</dt><dd>{n(author.citations)}</dd></div>
										<div><dt>Cited works</dt><dd>{n(author.works)}</dd></div>
									</dl>
								</li>
							);
						})}
					</ol>
				</section>
			)}

			<section aria-labelledby="organization-publications-heading">
				<div className="author-section-heading publications-heading">
					<h2 id="organization-publications-heading">Works</h2>
					<PublicationSortForm action={authorPath(profile.key)} id="organization-publication-sort" sort={sort} defaultOrder="newest" />
				</div>
				{shown.length ? (
					<ol className="author-publications" start={(page - 1) * PAGE_SIZE + 1}>
						{shown.map((work) => (
							<PublicationCard
								key={work.id}
								work={work}
								impact={(work.citations > 0 || work.selfCitations > 0) ? (
									<p className="author-work-impact">
										<a className="cite-metric" href={`${recordPath(work.id)}#citations`}>
											{work.citations > 0
												? <>Cited by <strong>{n(work.citations)}</strong></>
												: <><strong>{n(work.selfCitations)}</strong> same-group</>}
										</a>
										{work.citations > 0 && work.selfCitations > 0 && (
											<span className="author-source-line">+{n(work.selfCitations)} same-group</span>
										)}
									</p>
								) : null}
							/>
						))}
					</ol>
				) : <p className="count">No indexed works yet.</p>}
				<Pager page={page} pages={pages} path={authorPath(profile.key)} params={{ sort }} />
			</section>
		</article>
	);
}
