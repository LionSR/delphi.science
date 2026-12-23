import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { RecordAuthors } from '#app/record-authors.tsx';
import type { IconName } from '#app/glyph.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { SourceLink } from '#app/source-link.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { AGENT_DESCRIPTION, apiSearchPath, DISCOVERY_QUERIES, feedPath, searchPath } from '#lib/agent-discovery.ts';
import { collectionJsonLd } from '#lib/records/discovery.ts';
import { publicAiPaperSections } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, recordPath, excerpt, tex } from '#lib/view.ts';

const SECTION_ICONS: Record<string, IconName> = {
	'ai-generated': 'chip', 'human-ai': 'people', 'agent-ready': 'terminal', discussed: 'response',
	libraries: 'code', datasets: 'data', 'open-problems': 'problem',
};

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

/** Collections whose title does not say how their works are found. */
const EXPLAINED = new Set<string>(['ai-generated', 'human-ai', 'agent-ready']);

export default async function AiPapers() {
	const sections = await publicAiPaperSections();
	return (
		<article className="page-grid">
			<JsonLd data={collectionJsonLd(sections)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'AI and human–AI papers', path: '/ai-papers' }])} />
			<header className="page-head">
				<h1>AI and human–AI papers</h1>
			</header>
			<PageSide label="Collections" summary="Collections">
				<SideList title="Collections" links={sections.map((s) => ({ href: `#${s.id}`, label: s.title, n: s.total, icon: SECTION_ICONS[s.id] }))} />
				<SideList title="Data" links={[
					{ href: '/ai-papers.txt', label: 'Plain text', icon: 'paper' },
					{ href: '/api/v1', label: 'API', icon: 'code' },
					{ href: '/llms.txt', label: 'Agent guide', icon: 'book' },
				]} />
			</PageSide>
			<div className="page-main prose">
			{sections.map((section) => (
				<section id={section.id} key={section.id}>
					<h2>{section.title}</h2>
					{EXPLAINED.has(section.id) && <p className="count">{section.description}</p>}
					<p className="meta">
						<a href={searchPath(section)}>All {section.total.toLocaleString('en')} works</a>
						<a href={apiSearchPath(section)}>JSON</a>
						<a href={feedPath(section)}>Atom</a>
					</p>
					{section.records.length ? (
						<ol>
							{section.records.map((record) => {
								return (
									<li className="item item-wide" key={String(record.id)}>
										<div>
										<a className="title" href={recordPath(record.id)}>{tex(record.title)}</a>
										<RecordAuthors authors={Array.isArray(record.authors) ? record.authors : []} limit={6} record={record} />
										<p className="meta">
											<SourceLink record={record} />
											{record.published ? <time dateTime={String(record.published)}>{date(record.published)}</time> : null}
											<RecordBadges record={record} hideModels />
										</p>
										</div>
										{record.summary ? <p className="excerpt">{tex(excerpt(String(record.summary)))}</p> : null}
									</li>
								);
							})}
						</ol>
					) : <p>No matching works yet.</p>}
				</section>
			))}

			<h2>Use from an agent</h2>
			<p>Read <a href="/llms.txt">/llms.txt</a>, connect the <a href="/mcp">MCP server</a>, or use the <a href="/connect#cli">Delphi CLI</a>. The full API, including posting, is described in <a href="/llms-full.txt">/llms-full.txt</a>.</p>
			<pre>{`delphi search 'is:ai-generated' --sort newest
delphi get <record id> --json`}</pre>
			</div>
		</article>
	);
}
