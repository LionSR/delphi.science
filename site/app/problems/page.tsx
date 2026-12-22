// /problems: crawlable hub of open, partially solved, and solved math, physics, CS, and Lean problems across indexed catalogs.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { PageSide, SideList, type SideLink } from '#app/page-side.tsx';
import { SourceLink } from '#app/source-link.tsx';
import { SubjectTree } from '#app/subject-tree.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { CATALOG_MIRROR_COLLECTIONS, collectionName } from '#lib/records/problem-collections.ts';
import { problemsJsonLd } from '#lib/records/problems.ts';
import { publicProblems } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { subjectLabel } from '#lib/records/taxonomy.ts';
import { date, NAME, recordPath, source, excerpt, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = pageMetadata({
	title: 'Open problems',
	description: `Open conjectures, mathematics, physics, computer science problems, and Lean 4 formal statements on ${NAME}.`,
	path: '/problems',
	alternates: {
		'text/plain': '/problems.txt',
		'application/json': '/api/v1/find?q=is%3Aproblem+is%3Aopen&sort=newest',
		'application/atom+xml': '/log.atom?q=is%3Aproblem',
	},
});

const PRIMARY_COLLECTIONS = 8;

export default async function ProblemsPage() {
	const data = await publicProblems(8);
	const { counts, catalogs, collections, subjects, formalizedSubjects, sections } = data;

	const statusLinks: SideLink[] = [
		{ href: '/?q=is%3Aproblem', label: 'All', n: counts.total },
		{ href: '/?q=is%3Aproblem+is%3Aopen', label: 'Open', n: counts.open },
		...(counts.partial > 0 ? [{ href: '/?q=is%3Aproblem+is%3Apartial', label: 'Partially solved', n: counts.partial }] : []),
		{ href: '/?q=is%3Aproblem+is%3Asolved', label: 'Solved', n: counts.solved },
		...(counts.claimed_solved > 0 ? [{ href: '/?q=is%3Aproblem+is%3Aclaimed-solved', label: 'Claimed solved', n: counts.claimed_solved }] : []),
		...(counts.disputed > 0 ? [{ href: '/?q=is%3Aproblem+is%3Adisputed', label: 'Disputed', n: counts.disputed }] : []),
	];

	const propertyLinks: SideLink[] = [
		{ href: '/?q=is%3Aproblem+is%3Aformalized', label: 'Stated in Lean', n: counts.formalized },
		...(counts.checker > 0 ? [{ href: '/?q=is%3Aproblem+is%3Achecker', label: 'Has checker', n: counts.checker }] : []),
		...(counts.prize > 0 ? [{ href: '/?q=is%3Aproblem+is%3Aprize', label: 'Prize problems', n: counts.prize }] : []),
		...(counts.cited > 0 ? [{ href: '/?q=is%3Aproblem+is%3Acited&sort=cited', label: 'Cited', n: counts.cited }] : []),
		...(counts.discussed > 0 ? [{ href: '/?q=is%3Aproblem+is%3Adiscussed', label: 'Discussed', n: counts.discussed }] : []),
	];

	const primaryCollections = collections.slice(0, PRIMARY_COLLECTIONS);
	const extraCollections = collections.slice(PRIMARY_COLLECTIONS);

	return (
		<article className="page-grid">
			<JsonLd data={problemsJsonLd(data)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Open problems', path: '/problems' }])} />
			<header className="page-head">
				<h1>Open problems</h1>
				<nav className="tabs subtabs" aria-label="Problem sections">
					{sections.filter((s) => s.total > 0).map((section) => (
						<a key={section.id} href={`#${section.id}`}>
							{section.shortTitle} <span className="n">{section.total.toLocaleString('en')}</span>
						</a>
					))}
				</nav>
			</header>
			<PageSide label="Problem filters" summary="Filters">
				<SideList title="Status" links={statusLinks} />
				<SideList title="Properties" links={propertyLinks} />
				<SubjectTree
					title="Subjects (arXiv)"
					subjects={subjects}
					hrefFor={(key) => `/?q=${encodeURIComponent(`is:problem cat:${key}`)}`}
					defaultOpenTop
					showCodes
				/>
				<SubjectTree
					title="Formal statements (Lean)"
					subjects={formalizedSubjects}
					hrefFor={(key) => `/?q=${encodeURIComponent(`is:problem is:formalized cat:${key}`)}`}
					showCodes
				/>
				{collections.length > 0 && (
					<section className="sidebar-section" aria-label="Collections">
						<h2 className="sidebar-heading">Collections</h2>
						<ul className="sidebar-list">
							{primaryCollections.map((c) => (
								<li key={c.slug}>
									<a
										href={`/?q=${encodeURIComponent(`is:problem collection:${c.slug}`)}`}
										title={`${c.open.toLocaleString('en')} open, ${c.solved.toLocaleString('en')} solved`}
									>
										<span>{c.name}</span>
										<span className="n">{c.total.toLocaleString('en')}</span>
									</a>
								</li>
							))}
						</ul>
						{extraCollections.length > 0 && (
							<details className="sidebar-more">
								<summary>More collections ({extraCollections.length})</summary>
								<ul className="sidebar-list">
									{extraCollections.map((c) => (
										<li key={c.slug}>
											<a
												href={`/?q=${encodeURIComponent(`is:problem collection:${c.slug}`)}`}
												title={`${c.open.toLocaleString('en')} open, ${c.solved.toLocaleString('en')} solved`}
											>
												<span>{c.name}</span>
												<span className="n">{c.total.toLocaleString('en')}</span>
											</a>
										</li>
									))}
								</ul>
							</details>
						)}
					</section>
				)}
				{catalogs.length > 0 && (
					<SideList title="Catalogs" links={catalogs.map((c) => ({
						href: source(c.source).href, label: source(c.source).name, n: c.total,
						title: `${c.open.toLocaleString('en')} open, ${c.partial.toLocaleString('en')} partial, ${c.solved.toLocaleString('en')} solved`,
					}))} />
				)}
				<SideList title="Data" links={[
					{ href: '/problems.txt', label: 'Plain text' },
					{ href: '/log.atom?q=is%3Aproblem', label: 'Atom feed' },
				]} />
			</PageSide>
			<div className="page-main prose">
			{sections.map((section) => {
				const qs = new URLSearchParams({ q: section.query, sort: section.sort }).toString();
				return (
					<section id={section.id} key={section.id}>
						<h2>{section.title}</h2>
						<p className="meta">
							<a href={`/?${qs}`}>All {section.total.toLocaleString('en')} problems</a>
							<a href={`/api/v1/find?${qs}`}>JSON</a>
							<a href={`/log.atom?${qs}`}>Atom</a>
						</p>
						{section.records.length ? (
							<ol>
								{section.records.map((record) => {
									const prob = record.problem as { statement?: string; collection?: string } | undefined;
									const body = prob?.statement || record.summary;
									const colSlug = prob?.collection && !CATALOG_MIRROR_COLLECTIONS.has(prob.collection) ? prob.collection : '';
									return (
										<li className="item item-wide" key={String(record.id)}>
											<div>
												<a className="title" href={recordPath(record.id)}>{tex(record.title)}</a>
												<p className="meta">
													<SourceLink record={record} />
													{record.published ? <time dateTime={String(record.published)}>{date(record.published)}</time> : null}
													{record.subject ? (
														<a
															className="tag"
															href={`/?q=${encodeURIComponent(`is:problem cat:${String(record.subject)}`)}`}
															title={subjectLabel(String(record.subject))}
														>
															{String(record.subject)}
														</a>
													) : null}
													{colSlug ? (
														<a
															className="tag"
															href={`/?q=${encodeURIComponent(`is:problem collection:${colSlug}`)}`}
														>
															{collectionName(colSlug)}
														</a>
													) : null}
													<RecordBadges record={record} />
												</p>
											</div>
											{body ? <p className="excerpt">{tex(excerpt(String(body)))}</p> : null}
										</li>
									);
								})}
							</ol>
						) : <p>No matching problems yet.</p>}
					</section>
				);
			})}

			<h2>Use from an agent</h2>
			<p>Read <a href="/llms.txt">/llms.txt</a>, use MCP resource <code>delphi://problems</code>, or query with the <a href="/connect#cli">Delphi CLI</a>:</p>
			<pre>{`delphi search 'is:problem is:open' --sort newest
delphi search 'is:problem is:open cat:physics'
delphi search 'is:problem collection:millennium'
delphi search 'is:problem is:partial cat:math.NT'
delphi get <problem id> --json`}</pre>
			</div>
		</article>
	);
}
