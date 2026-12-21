// /problems: crawlable hub of open and solved math, quantum, and physics problems across indexed catalogs.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { SourceLink } from '#app/source-link.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { problemsJsonLd } from '#lib/records/problems.ts';
import { publicProblems } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, idPath, NAME, recordPath, source, excerpt, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = pageMetadata({
	title: 'Open problems',
	description: `Open conjectures, physics problems, and Lean 4 formal statements on ${NAME}.`,
	path: '/problems',
	alternates: {
		'text/plain': '/problems.txt',
		'application/json': '/api/v1/find?q=is%3Aproblem+is%3Aopen&sort=newest',
		'application/atom+xml': '/log.atom?q=is%3Aproblem',
	},
});

export default async function ProblemsPage() {
	const data = await publicProblems(12);
	const { counts, catalogs, sections } = data;
	return (
		<article className="page-grid">
			<JsonLd data={problemsJsonLd(data)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Open problems', path: '/problems' }])} />
			<header className="page-head">
				<h1>Open problems</h1>
				<p className="lead">Open conjectures, physics problems and Lean 4 statements, with partial results and discussion.</p>
			</header>
			<PageSide label="Problem catalogs" summary="Catalogs">
				<SideList title="Problems" links={[
					{ href: '/?q=is%3Aproblem', label: 'All', n: counts.total },
					{ href: '/?q=is%3Aproblem+is%3Aopen', label: 'Open', n: counts.open },
					{ href: '/?q=is%3Aproblem+is%3Asolved', label: 'Solved', n: counts.solved },
					{ href: '/?q=is%3Aproblem+is%3Aformalized', label: 'In Lean', n: counts.formalized },
				]} />
				{catalogs.length > 0 && (
					<SideList title="Catalogs" links={catalogs.map((c) => ({
						href: source(c.source).href, label: source(c.source).name, n: c.total,
						title: `${c.open.toLocaleString('en')} open, ${c.solved.toLocaleString('en')} solved`,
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
						<p className="count">{section.description}</p>
						<p className="meta">
							<a href={`/?${qs}`}>All {section.total.toLocaleString('en')} matches</a>
						<a href={`/api/v1/find?${qs}`}>JSON</a>
						<a href={`/log.atom?${qs}`}>Atom</a>
						</p>
						{section.records.length ? (
							<ol>
								{section.records.map((record) => {
									const prob = record.problem as { statement?: string } | undefined;
									const body = prob?.statement || record.summary;
									return (
										<li className="item item-wide" key={String(record.id)}>
											<div>
											<a className="title" href={recordPath(record.id)}>{tex(record.title)}</a>
											<p className="meta">
												<SourceLink record={record} />
												{record.published ? <time dateTime={String(record.published)}>{date(record.published)}</time> : null}
												{record.subject ? <span>{String(record.subject)}</span> : null}
												<RecordBadges record={record} />
											</p>
											</div>
											{body ? <p className="excerpt">{excerpt(String(body))}</p> : null}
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
delphi get <problem id> --json`}</pre>
			</div>
		</article>
	);
}
