import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { authorKey, authorPath } from '#lib/records/authors.ts';
import { publicAuthorProfile, publicAuthorProfileWithSources, publicOrganizationProfile } from '#lib/records/public.ts';
import { recordPath, source } from '#lib/view.ts';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';
import { AuthorBreadcrumbs, n, one, PublicationCard, PublicationSortForm, sortAndPageWorks } from '../profile-parts.tsx';
import { OrganizationView } from './organization-profile.tsx';

export const dynamic = 'force-dynamic';
type Context = {
	params: Promise<{ name: string }>;
	searchParams: Promise<{ source?: string | string[]; sort?: string | string[]; page?: string | string[] }>;
};

export async function generateMetadata({ params, searchParams }: Context): Promise<Metadata> {
	const [{ name }, query] = await Promise.all([params, searchParams]);
	const organization = await publicOrganizationProfile(authorKey(name));
	if (organization) return {
		title: `${organization.name} — Research organization`,
		description: `${organization.name}: ${n(organization.workCount)} indexed works, ${n(organization.citations)} independent citations, and ${n(organization.citedAuthorCount)} cited authors in Delphi’s open citation graph.`,
		alternates: { canonical: authorPath(organization.key) },
	};
	const person = await publicAuthorProfile(authorKey(name), one(query.source));
	if (!person) return {};
	const citingSource = one(query.source) ? source(one(query.source)).name : 'indexed AI research';
	return {
		title: `${person.name} — AI citation profile`,
		description: `${person.name}: ${n(person.citations)} independent citations from ${citingSource}, h-index ${person.hIndex}, across ${person.workCount} cited works.`,
		alternates: { canonical: authorPath(person.key, one(query.source)) },
	};
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;

function CitationChart({ monthly }: { monthly: Record<string, number> }) {
	const parsed = Object.entries(monthly)
		.map(([ym, count]) => {
			const m = /^(\d{4})-(\d{2})$/.exec(ym);
			if (!m) return null;
			const year = Number(m[1]), month = Number(m[2]) - 1;
			if (month < 0 || month > 11) return null;
			return { ym, idx: year * 12 + month, year, month, count };
		})
		.filter((x): x is NonNullable<typeof x> => x !== null)
		.sort((a, b) => a.idx - b.idx);
	if (!parsed.length) return <p className="count">The independent AI citations to these works do not have citation dates yet.</p>;

	const lastIdx = parsed.at(-1)!.idx;
	const firstIdx = Math.max(parsed[0].idx, lastIdx - 11);
	const earlierCount = parsed.filter((item) => item.idx < firstIdx).reduce((sum, item) => sum + item.count, 0);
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
	const max = Math.max(...months.map((item) => item.count), 1);
	return (
		<figure className="citation-chart">
			<ul className="citation-bars" aria-label="Independent AI citations by month">
				{months.map((item) => (
					<li key={item.ym} title={`${item.fullLabel}: ${n(item.count)} ${item.count === 1 ? 'citation' : 'citations'}`}>
						<span className={`citation-bar-value${item.count ? '' : ' is-zero'}`}>{n(item.count)}</span>
						<span className="citation-bar-track" aria-hidden="true">
							<span className="citation-bar" style={{ height: `${item.count ? Math.max(8, item.count / max * 100) : 0}%` }} />
						</span>
						<span className="citation-bar-label">{item.label}</span>
					</li>
				))}
			</ul>
			<figcaption>
				Independent AI citations by citing work’s publication month
				{earlierCount > 0 ? ` (last ${months.length} months; ${n(earlierCount)} earlier).` : '.'}
			</figcaption>
		</figure>
	);
}

export default async function Author({ params, searchParams }: Context) {
	const [{ name: rawName }, query] = await Promise.all([params, searchParams]);
	const key = authorKey(rawName);
	const organization = await publicOrganizationProfile(key);
	if (organization) return <OrganizationView profile={organization} requestedSort={one(query.sort)} requestedPage={pageParam(one(query.page))} />;
	const citingSource = one(query.source);
	const bundle = await publicAuthorProfileWithSources(key, citingSource);
	if (!bundle) notFound();
	const { profile: person, allCitingSources } = bundle;
	const { sort, page, pages, shown } = sortAndPageWorks(person.works, one(query.sort), 'cited', pageParam(one(query.page)));
	const path = authorPath(person.key, citingSource);
	const activeTag = citingSource ? source(citingSource) : null;
	const impactSources = Object.entries(allCitingSources).sort((a, b) => b[1] - a[1]);
	const initials = person.name.split(/\s+/).filter((part) => /[\p{L}\p{N}]/u.test(part));
	const avatarParts = initials.length > 1 ? [initials[0], initials.at(-1)] : initials.slice(0, 1);
	const avatar = avatarParts.filter(Boolean).map((part) => Array.from(part!)[0]).join('').toUpperCase();

	return (
		<article className="author-profile">
			<AuthorBreadcrumbs name={person.name} citingSource={citingSource} />
			<header className="author-header">
				<div className="author-avatar" aria-hidden="true">{avatar}</div>
				<div>
					<p className="author-kicker">AI citation profile</p>
					<h1>{person.name}</h1>
					<p className="lead">
						{n(person.citations)} independent {person.citations === 1 ? 'citation' : 'citations'} from {activeTag?.name ?? 'indexed AI research'} across {n(person.workCount)} {person.workCount === 1 ? 'work' : 'works'}.
					</p>
				</div>
			</header>

			<section aria-labelledby="impact-heading">
				<div className="author-section-heading">
					<h2 id="impact-heading">Citation metrics</h2>
					<span className="count">All time</span>
				</div>
				<dl className="author-metrics">
					<div><dt>Citations</dt><dd>{n(person.citations)}</dd></div>
					<div><dt>h-index</dt><dd>{n(person.hIndex)}</dd></div>
					<div><dt>i10-index</dt><dd>{n(person.i10Index)}</dd></div>
					<div><dt>Cited works</dt><dd>{n(person.workCount)}</dd></div>
				</dl>
				<CitationChart monthly={person.monthly} />
				<nav className="author-source-filter" aria-label="Filter profile by citing source">
					<a className="pill" href={authorPath(person.key)} aria-current={!citingSource ? 'page' : undefined}>All AI sources</a>
					{impactSources.map(([src, count]) => (
						<a className="pill" href={authorPath(person.key, src)} aria-current={citingSource === src ? 'page' : undefined} key={src}>
							{source(src).name} <span className="n">{n(count)}</span>
						</a>
					))}
				</nav>
			</section>

			{person.coauthors.length > 0 && (
				<section className="author-coauthors" aria-labelledby="coauthors-heading">
					<h2 id="coauthors-heading">Co-authors</h2>
					<ul>
						{person.coauthors.slice(0, 12).map((coauthor) => (
							<li key={coauthor.key}>
								<a href={authorPath(coauthor.key, citingSource)}>{coauthor.name}</a>
								<span className="n"> {n(coauthor.works)} shared {coauthor.works === 1 ? 'work' : 'works'}</span>
							</li>
						))}
					</ul>
				</section>
			)}

			<section aria-labelledby="publications-heading">
				<div className="author-section-heading publications-heading">
					<div>
						<h2 id="publications-heading">Cited publications</h2>
						<p className="count">Works cited by {activeTag?.name ?? 'AI research sources'}.</p>
					</div>
					<PublicationSortForm action={path.split('?')[0]} id="publication-sort" sort={sort} citingSource={citingSource} />
				</div>
				<ol className="author-publications" start={(page - 1) * PAGE_SIZE + 1}>
					{shown.map((work) => (
						<PublicationCard
							key={work.id}
							work={work}
							impact={(
								<p className="author-work-impact">
									<a className="cite-metric" href={`${recordPath(work.id)}#citations`} aria-label={`${work.citations} independent AI citations to ${work.title}`}>
										Cited by <strong>{n(work.citations)}</strong> AI {work.citations === 1 ? 'work' : 'works'}
									</a>
									<span className="author-source-line">
										{Object.entries(work.citingSources).sort((a, b) => b[1] - a[1]).map(([src, count]) => <span key={src}>{source(src).name} <span className="n">{n(count)}</span></span>)}
									</span>
								</p>
							)}
						/>
					))}
				</ol>
				<Pager page={page} pages={pages} path={authorPath(person.key)} params={{ source: citingSource, sort }} />
			</section>
			<p className="count author-method">Profiles group exact normalized bylines; different initials or name forms remain separate. Metrics count each eligible, independent AI citing work once, even when it has multiple citation relations to the same publication.</p>
		</article>
	);
}
