import { authorPath, type OrganizationProfile } from '#lib/records/authors.ts';
import { isAiResearchSource } from '#lib/records/citations.ts';
import { recordPath, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE } from '#lib/pager.ts';
import { AuthorBreadcrumbs, n, PublicationCard, PublicationSortForm, sortAndPageWorks } from '../profile-parts.tsx';

export function OrganizationView({ profile, requestedSort, requestedPage }: { profile: OrganizationProfile; requestedSort: string; requestedPage: number }) {
	const { sort, page, pages, shown } = sortAndPageWorks(profile.works, requestedSort, 'newest', requestedPage);
	const directorySource = profile.sources.length === 1 && isAiResearchSource(profile.sources[0]) ? profile.sources[0] : '';
	const kind = profile.kind === 'software-agent' ? 'Software agent' : 'Research organization';
	const avatar = Array.from(profile.name)[0]?.toUpperCase() ?? '?';

	return (
		<article className="author-profile organization-profile">
			<AuthorBreadcrumbs name={profile.name} />
			<header className="author-header">
				<div className="author-avatar" aria-hidden="true">{avatar}</div>
				<div>
					<p className="author-kicker">{kind}</p>
					<h1>{profile.name}</h1>
					<p className="lead">
						{n(profile.workCount)} indexed {profile.workCount === 1 ? 'work' : 'works'} with {profile.name} in the byline, receiving {n(profile.citations)} independent citations in Delphi’s open graph.
					</p>
				</div>
			</header>
			<nav className="author-source-filter" aria-label="Research sources">
				{profile.sources.map((src) => {
					const tag = source(src);
					return <a className="pill" href={tag.href} key={src}>{tag.name}</a>;
				})}
			</nav>

			<section aria-labelledby="organization-impact-heading">
				<div className="author-section-heading">
					<h2 id="organization-impact-heading">Research impact</h2>
					<span className="count">Computed locally from indexed records</span>
				</div>
				<dl className="author-metrics">
					<div><dt>Authored works</dt><dd>{n(profile.workCount)}</dd></div>
					<div><dt>Citations</dt><dd>{n(profile.citations)}</dd></div>
					<div><dt>References</dt><dd>{n(profile.references)}</dd></div>
					<div><dt>Authors cited</dt><dd>{n(profile.citedAuthorCount)}</dd></div>
				</dl>
			</section>

			{profile.citedAuthors.length > 0 && (
				<section aria-labelledby="organization-cited-authors">
					<div className="author-section-heading publications-heading">
						<div>
							<h2 id="organization-cited-authors">Authors cited by {profile.name}</h2>
							<p className="count">Ranked by distinct {profile.name} works citing each person’s publications.</p>
						</div>
						{directorySource && <a href={`/authors?source=${encodeURIComponent(directorySource)}`}>Full author directory</a>}
					</div>
					<ol className="author-rankings">
						{profile.citedAuthors.map((author) => (
							<li className="author-ranking" key={author.key}>
								<div className="author-ranking-main">
									<a className="author-ranking-name" href={authorPath(author.key, directorySource)}>{author.name}</a>
								</div>
								<dl className="author-row-metrics">
									<div><dt>Citations</dt><dd>{n(author.citations)}</dd></div>
									<div><dt>Works</dt><dd>{n(author.works)}</dd></div>
								</dl>
							</li>
						))}
					</ol>
				</section>
			)}

			<section aria-labelledby="organization-publications-heading">
				<div className="author-section-heading publications-heading">
					<div>
						<h2 id="organization-publications-heading">Research by {profile.name}</h2>
						<p className="count">Indexed works carrying this organization’s byline.</p>
					</div>
					<PublicationSortForm action={authorPath(profile.key)} id="organization-publication-sort" sort={sort} defaultOrder="newest" />
				</div>
				{shown.length ? (
					<ol className="author-publications" start={(page - 1) * PAGE_SIZE + 1}>
						{shown.map((work) => (
							<PublicationCard
								key={work.id}
								work={work}
								impact={work.citations > 0 ? (
									<p className="author-work-impact">
										<a className="cite-metric" href={`${recordPath(work.id)}#citations`}>
											Cited by <strong>{n(work.citations)}</strong> independent {work.citations === 1 ? 'work' : 'works'}
										</a>
									</p>
								) : null}
							/>
						))}
					</ol>
				) : <p className="count">No indexed works carry this byline yet.</p>}
				<Pager page={page} pages={pages} path={authorPath(profile.key)} params={{ sort }} />
			</section>
			<p className="count author-method">All metrics are computed from Delphi’s local citation graph. Citations count distinct eligible, independent works; references deduplicate multiple relations between the same pair of works.</p>
		</article>
	);
}
