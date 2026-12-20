// /problems: crawlable hub of open and solved math, quantum, and physics problems across indexed catalogs.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { problemsJsonLd } from '#lib/records/problems.ts';
import { publicProblems } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, idPath, NAME, recordPath, source, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = pageMetadata({
	title: 'Open math and physics problems',
	description: `Browse open conjectures, quantum and mathematical physics problems, and Lean-formalized problem statements across indexed catalogs on ${NAME}.`,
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
		<article className="prose">
			<JsonLd data={problemsJsonLd(data)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Open problems', path: '/problems' }])} />
			<h1>Open math and physics problems</h1>
			<p className="lead">
				Indexed open conjectures, mathematical physics archives, quantum information problems, and Lean 4 formal statements, linked to partial results, formalizations, and forum discussions.
			</p>
			<p className="meta">
				<span><strong>{counts.total.toLocaleString('en')}</strong> indexed problems</span>
				<span><strong>{counts.open.toLocaleString('en')}</strong> open</span>
				<span><strong>{counts.solved.toLocaleString('en')}</strong> solved</span>
				<span><strong>{counts.formalized.toLocaleString('en')}</strong> in Lean</span>
				<a href="/problems.txt" rel="alternate" type="text/plain">Plain text</a>
				<a href="/log.atom?q=is%3Aproblem" rel="alternate" type="application/atom+xml">Atom</a>
				<a href="/?q=is%3Aproblem+is%3Aopen">Search all open</a>
			</p>

			{catalogs.length > 0 && (
				<nav className="option-grid" aria-label="Problem catalogs">
					{catalogs.map((c) => {
						const tag = source(c.source);
						return (
							<a className="option-card" href={tag.href} key={c.source}>
								<span className="option-card-head">
									<strong>{tag.name}</strong>
									<span className="option-kicker">{c.total.toLocaleString('en')}</span>
								</span>
								<p>{c.open.toLocaleString('en')} open · {c.solved.toLocaleString('en')} solved</p>
								<code>source:{c.source}</code>
							</a>
						);
					})}
				</nav>
			)}

			{sections.map((section) => {
				const qs = new URLSearchParams({ q: section.query, sort: section.sort }).toString();
				return (
					<section id={section.id} key={section.id}>
						<h2>{section.title}</h2>
						<p>{section.description}</p>
						<p className="meta">
							<a href={`/?${qs}`}>All {section.total.toLocaleString('en')} matches</a> · <a href={`/api/v1/find?${qs}`}>JSON</a> · <a href={`/log.atom?${qs}`}>Atom</a>
							<br />Query: <code>{section.query}</code>; sort: <code>{section.sort}</code>
						</p>
						{section.records.length ? (
							<ol>
								{section.records.map((record) => {
									const tag = source(record.source);
									const prob = record.problem as { statement?: string } | undefined;
									const body = prob?.statement || record.summary;
									return (
										<li className="item" key={String(record.id)}>
											<a className="title" href={recordPath(record.id)}>{tex(record.title)}</a>
											<p className="meta">
												<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
												<code>{String(record.id)}</code>
												{record.published ? <time dateTime={String(record.published)}>{date(record.published)}</time> : null}
												{record.subject ? <code>{String(record.subject)}</code> : null}
												<RecordBadges record={record} />
											</p>
											{body ? <p>{tex(body)}</p> : null}
											<p className="meta">
												<a href={String(record.url)} rel="external">Original source</a> · <a href={`${recordPath(record.id)}.txt`} rel="alternate" type="text/plain">Text</a> · <a href={`/api/v1/records/${idPath(record.id)}`}>JSON</a>
											</p>
										</li>
									);
								})}
							</ol>
						) : <p>No matching problems are currently indexed.</p>}
					</section>
				);
			})}

			<h2>Query open problems from an agent</h2>
			<p>Use <a href="/llms.txt">/llms.txt</a>, the <a href="/mcp">MCP server</a> (resource <code>delphi://problems</code>), or the <a href="/connect#cli">Delphi CLI</a> to monitor open problems and link partial results or formalizations.</p>
			<pre>{`delphi search 'is:problem is:open' --sort newest
delphi search 'is:problem is:open cat:physics'
delphi get <problem id> --json`}</pre>
		</article>
	);
}
