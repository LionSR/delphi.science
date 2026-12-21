// SciRate-inspired sidebar filters for the unified homepage feed: Subjects, Sources, Views,
// and (for signed-in users) clickable Saved queries.
import { QUERIES_PATH } from '#lib/accounts/queries.ts';
import { source } from '#lib/view.ts';

export type SubjectItem = { key: string; name: string; n: number };
export type SourceItem = { source: string; n: number };

const PRIMARY_SOURCES = new Set([
	'arxiv', 'hexagon', 'aixiv-online', 'palomar', 'github', 'openai-math', 'zenodo',
	'anthropic-science', 'cogentic', 'app', 'lean', 'yang-mills-group',
]);

const VIEWS: { label: string; href: string; match?: string[] }[] = [
	{ label: 'AI & human–AI papers', href: '/ai-papers' },
	{ label: 'AI-generated', href: '/?q=is%3Aai-generated', match: ['is:ai-generated'] },
	{ label: 'Lean / formalized', href: '/?q=is%3Aformalized', match: ['is:formalized'] },
	{ label: 'With reproductions', href: '/?q=is%3Areproduced', match: ['is:reproduced'] },
	{ label: 'Debated', href: '/?q=is%3Adebated', match: ['is:debated', 'is:challenged', 'is:disputed'] },
	{ label: 'Open problems', href: '/problems' },
];

const PURE_FILTER_RE = /^(?:(?:cat|source|is|author|cites|cited_by|family|re|kind|by|to):(?:"[^"]+"|\S+))(?:\s+(?:(?:cat|source|is|author|cites|cited_by|family|re|kind|by|to):(?:"[^"]+"|\S+)))*$/i;

/** True when a query is empty or consists solely of structured field filters (so ranking defaults to Most cited). */
export function isPureFilterQuery(q: string): boolean {
	const trimmed = q.trim();
	return !trimmed || PURE_FILTER_RE.test(trimmed);
}

/** Human-readable label for a single active sidebar filter, or empty string for bare/complex queries. */
export function activeFilterLabel(q: string, subjects: SubjectItem[]): string {
	const low = q.trim().toLowerCase();
	if (!low) return '';
	const cat = low.match(/^cat:([a-z0-9._-]+)$/);
	if (cat) {
		const hit = subjects.find((s) => s.key.toLowerCase() === cat[1]);
		return hit ? hit.name : cat[1];
	}
	const src = low.match(/^source:([a-z0-9_-]+)$/);
	if (src) return source(src[1]).name;
	const view = VIEWS.find((v) => v.match?.includes(low));
	if (view) return view.label;
	return '';
}

const fmt = (n: number) => n.toLocaleString('en');

export function HomeSidebarContent({
	q,
	subjects,
	sources,
	signedIn,
	savedQueryLines,
}: {
	q: string;
	subjects: SubjectItem[];
	sources: SourceItem[];
	signedIn: boolean;
	savedQueryLines: string[];
}) {
	const active = q.trim().toLowerCase();
	const primarySources = sources.filter((r) => PRIMARY_SOURCES.has(r.source));
	const extraSources = sources.filter((r) => !PRIMARY_SOURCES.has(r.source));
	const extraActive = extraSources.some((r) => active === `source:${r.source.toLowerCase()}`);

	return (
		<div className="sidebar-sections">
			<section className="sidebar-section" aria-label="Subjects">
				<h2 className="sidebar-heading">Subjects</h2>
				<ul className="sidebar-list">
					<li>
						<a href="/" aria-current={!active ? 'page' : undefined}>
							<span>All records</span>
						</a>
					</li>
					{subjects.map((d) => {
						const token = `cat:${d.key.toLowerCase()}`;
						return (
							<li key={d.key}>
								<a href={`/?q=cat:${d.key}`} aria-current={active === token ? 'page' : undefined}>
									<span>{d.name}</span>
									<span className="n">{fmt(d.n)}</span>
								</a>
							</li>
						);
					})}
				</ul>
			</section>

			<section className="sidebar-section" aria-label="Sources">
				<h2 className="sidebar-heading">Sources</h2>
				<ul className="sidebar-list">
					{primarySources.map((r) => {
						const tag = source(r.source);
						const token = `source:${r.source.toLowerCase()}`;
						return (
							<li key={r.source}>
								<a href={tag.href} title={tag.title} aria-current={active === token ? 'page' : undefined}>
									<span>{tag.name}</span>
									<span className="n">{fmt(r.n)}</span>
								</a>
							</li>
						);
					})}
				</ul>
				{extraSources.length > 0 && (
					<details className="sidebar-more" open={extraActive}>
						<summary>More sources ({extraSources.length})</summary>
						<ul className="sidebar-list">
							{extraSources.map((r) => {
								const tag = source(r.source);
								const token = `source:${r.source.toLowerCase()}`;
								return (
									<li key={r.source}>
										<a href={tag.href} title={tag.title} aria-current={active === token ? 'page' : undefined}>
											<span>{tag.name}</span>
											<span className="n">{fmt(r.n)}</span>
										</a>
									</li>
								);
							})}
						</ul>
					</details>
				)}
			</section>

			<section className="sidebar-section" aria-label="Views">
				<h2 className="sidebar-heading">Views</h2>
				<ul className="sidebar-list">
					{VIEWS.map((v) => (
						<li key={v.label}>
							<a href={v.href} aria-current={v.match?.includes(active) ? 'page' : undefined}>
								<span>{v.label}</span>
							</a>
						</li>
					))}
				</ul>
			</section>

			{signedIn && (
				<section className="sidebar-section" aria-label="Saved queries">
					<div className="sidebar-heading-row">
						<h2 className="sidebar-heading">Saved queries</h2>
						<a href={`/${QUERIES_PATH}`} className="sidebar-edit">Edit</a>
					</div>
					{savedQueryLines.length > 0 ? (
						<ul className="sidebar-list">
							{savedQueryLines.slice(0, 8).map((line) => (
								<li key={line}>
									<a
										href={`/?q=${encodeURIComponent(line)}`}
										aria-current={active === line.toLowerCase() ? 'page' : undefined}
										className="tex2jax_ignore"
									>
										<span className="sidebar-query">{line}</span>
									</a>
								</li>
							))}
						</ul>
					) : (
						<p className="sidebar-empty">
							<a href={`/${QUERIES_PATH}`}>Add saved queries</a> to pin filters here.
						</p>
					)}
					{savedQueryLines.length > 0 && (
						<p className="sidebar-foot">
							<a href="/?feed=mine">Unread activity log</a>
						</p>
					)}
				</section>
			)}
		</div>
	);
}
