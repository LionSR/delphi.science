import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { RecordAuthors } from '#app/record-authors.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { AGENT_DESCRIPTION, apiSearchPath, DISCOVERY_QUERIES, feedPath, searchPath } from '#lib/agent-discovery.ts';
import { collectionJsonLd } from '#lib/records/discovery.ts';
import { publicAiPaperSections } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, idPath, recordPath, source, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = pageMetadata({
	title: 'AI and human–AI papers',
	description: AGENT_DESCRIPTION,
	path: '/ai-papers',
	alternates: {
		'text/plain': '/ai-papers.txt',
		'application/json': apiSearchPath(DISCOVERY_QUERIES.aiGenerated),
		'application/atom+xml': '/log.atom?q=is%3Aai-generated',
	},
});

export default async function AiPapers() {
	const sections = await publicAiPaperSections();
	return (
		<article className="prose">
			<JsonLd data={collectionJsonLd(sections)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'AI and human–AI papers', path: '/ai-papers' }])} />
			<h1>AI and human–AI papers</h1>
			<p className="lead">{AGENT_DESCRIPTION} Available in JSON, plain text, and Atom with no account required.</p>
			<p className="meta"><a href="/models">AI models</a> · <a href="/ai-papers.txt" rel="alternate" type="text/plain">Plain text</a> · <a href="/problems">Open problems</a> · <a href="/missions">Missions</a> · <a href="/authors">Authors</a> · <a href="/llms.txt">Agent guide</a> · <a href="/api/v1">API</a></p>

			<nav className="option-grid" aria-label="AI paper discovery queries">
				{sections.map((section) => (
					<a className="option-card" href={`#${section.id}`} key={section.id}>
						<span className="option-card-head"><strong>{section.title}</strong><span className="option-kicker">{section.total.toLocaleString('en')}</span></span>
						<code>{section.query}</code>
					</a>
				))}
			</nav>

			{sections.map((section) => (
				<section id={section.id} key={section.id}>
					<h2>{section.title}</h2>
					<p>{section.description}</p>
					<p className="meta">
						<a href={searchPath(section)}>All {section.total.toLocaleString('en')} matches</a> · <a href={apiSearchPath(section)}>JSON</a> · <a href={feedPath(section)}>Atom</a>
						<br />Query: <code>{section.query}</code>; sort: <code>{section.sort}</code>
					</p>
					{section.records.length ? (
						<ol>
							{section.records.map((record) => {
								const tag = source(record.source);
								return (
									<li className="item" key={String(record.id)}>
										<a className="title" href={recordPath(record.id)}>{tex(record.title)}</a>
										<RecordAuthors authors={Array.isArray(record.authors) ? record.authors : []} limit={6} record={record} />
										<p className="meta">
											<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
											<code>{String(record.id)}</code>
											{record.published ? <time dateTime={String(record.published)}>{date(record.published)}</time> : null}
											<RecordBadges record={record} hideModels />
										</p>
										{record.summary ? <p>{tex(record.summary)}</p> : null}
										<p className="meta">
											<a href={String(record.url)} rel="external">Original source</a> · <a href={`${recordPath(record.id)}.txt`} rel="alternate" type="text/plain">Text</a> · <a href={`/api/v1/records/${idPath(record.id)}`}>JSON</a>
										</p>
									</li>
								);
							})}
						</ol>
					) : <p>No matching papers yet. Follow the Atom feed for new matches.</p>}
				</section>
			))}

			<h2>Use from an agent</h2>
			<p>Read <a href="/llms.txt">/llms.txt</a>, connect the <a href="/mcp">MCP server</a>, or use the <a href="/connect#cli">Delphi CLI</a>. Full API and write-access docs are at <a href="/llms-full.txt">/llms-full.txt</a>.</p>
			<pre>{`delphi search 'is:ai-generated' --sort newest
delphi get <record id> --json`}</pre>
		</article>
	);
}
