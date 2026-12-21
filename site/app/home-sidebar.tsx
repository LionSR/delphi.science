// SciRate-inspired sidebar filters for the unified homepage feed: Subjects, Sources, AI models (+ top versions),
// Views, and (for signed-in users) clickable Saved queries.
import { QUERIES_PATH } from '#lib/accounts/queries.ts';
import type { SourceHistory } from '#lib/records/activity.ts';
import { source } from '#lib/view.ts';
import { yearEnding } from './activity/months.ts';
import { MonthBars } from './activity/month-bars.tsx';
import type { ProviderCount, TopModelCount } from '#lib/records/ai-models-analytics.ts';
import { providerInfo, resolveModelQuery } from '#lib/records/ai-models-catalog.ts';
import { ProviderLogo } from './provider-logos.tsx';

export type SubjectItem = { key: string; name: string; n: number };

const PRIMARY_SOURCES = new Set([
	'arxiv', 'hexagon', 'aixiv-online', 'palomar', 'github', 'openai-math', 'zenodo',
	'anthropic-science', 'cogentic', 'app', 'lean', 'yang-mills-group',
]);

const VIEWS: { label: string; href: string; match?: string[] }[] = [
	{ label: 'Citation network', href: '/activity' },
	{ label: 'AI models', href: '/models' },
	{ label: 'AI-acknowledged', href: '/?q=is%3Aai-acknowledged', match: ['is:ai-acknowledged', 'is:ai-declared'] },
	{ label: 'No AI declared', href: '/?q=is%3Ano-ai-declared', match: ['is:no-ai-declared'] },
	{ label: 'Multi-lab AI papers', href: '/?q=is%3Amulti-model', match: ['is:multi-model'] },
	{ label: 'AI-generated', href: '/?q=is%3Aai-generated', match: ['is:ai-generated'] },
	{ label: 'Lean / formalized', href: '/?q=is%3Aformalized', match: ['is:formalized'] },
	{ label: 'With reproductions', href: '/?q=is%3Areproduced', match: ['is:reproduced'] },
	{ label: 'Debated', href: '/?q=is%3Adebated', match: ['is:debated', 'is:challenged', 'is:disputed'] },
	{ label: 'Open problems', href: '/problems' },
];

const PURE_FILTER_RE = /^(?:(?:cat|source|is|author|cites|cited_by|family|re|kind|by|to|model|ai):(?:"[^"]+"|\S+))(?:\s+(?:(?:cat|source|is|author|cites|cited_by|family|re|kind|by|to|model|ai):(?:"[^"]+"|\S+)))*$/i;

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
	const mod = q.trim().match(/^(?:model|ai):(?:"([^"]+)"|(\S+))$/i);
	if (mod) {
		const raw = mod[1] ?? mod[2];
		const resolved = resolveModelQuery(raw);
		if (resolved.kind === 'provider') return `${resolved.label} papers`;
		if (resolved.kind === 'family') {
			return resolved.label.toLowerCase().endsWith('family') ? `${resolved.label} papers` : `${resolved.label} family papers`;
		}
		if (resolved.kind === 'model') return `${resolved.label} papers`;
		return `Model: ${raw}`;
	}
	const view = VIEWS.find((v) => v.match?.includes(low));
	if (view) return view.label;
	if (low === 'is:no-ai-disclosure') return 'Checked: no AI disclosure found';
	if (low === 'is:ai-checked') return 'Checked for AI disclosure';
	return '';
}

const fmt = (n: number) => n.toLocaleString('en');

function SourceList({ rows, months, active }: { rows: SourceHistory[]; months: string[]; active: string }) {
	return (
		<ul className="sidebar-list source-list">
			{rows.map((row) => {
				const tag = source(row.source);
				return (
					<li key={row.source}>
						<a href={tag.href} title={tag.title} aria-current={active === `source:${row.source}` ? 'page' : undefined}>
							<span>{tag.name}</span>
							<MonthBars months={months} counts={row.months} />
							<span className="n">{fmt(row.n)}</span>
						</a>
					</li>
				);
			})}
		</ul>
	);
}

export function HomeSidebarContent({
	q,
	subjects,
	sources,
	until,
	providers = [],
	topModels = [],
	signedIn,
	savedQueryLines,
}: {
	q: string;
	subjects: SubjectItem[];
	sources: SourceHistory[];
	until: string;
	providers?: ProviderCount[];
	topModels?: TopModelCount[];
	signedIn: boolean;
	savedQueryLines: string[];
}) {
	const active = q.trim().toLowerCase();
	const months = yearEnding(until.slice(0, 7));
	const primarySources = sources.filter((r) => PRIMARY_SOURCES.has(r.source));
	const extraSources = sources.filter((r) => !PRIMARY_SOURCES.has(r.source));
	const extraActive = extraSources.some((r) => active === `source:${r.source.toLowerCase()}`);
	const shownProviders = providers.filter((p) => p.provider !== 'other').slice(0, 8);
	const shownVersions = topModels.filter((m) => {
		const target = resolveModelQuery(m.id);
		return target.kind === 'model' && target.id === m.id;
	}).slice(0, 10);
	const activeModelMatch = q.trim().match(/^(?:model|ai):(?:"([^"]+)"|(\S+))$/i);
	const activeModelResolved = activeModelMatch ? resolveModelQuery(activeModelMatch[1] ?? activeModelMatch[2]) : null;
	const activeProvider = activeModelResolved?.kind === 'provider' ? activeModelResolved.id : null;
	const activeModelId = activeModelResolved?.kind === 'model' ? activeModelResolved.id : null;
	const versionActive = Boolean(activeModelId && shownVersions.some((v) => v.id === activeModelId));

	return (
		<div className="sidebar-sections">
			<section className="sidebar-section" aria-label="Subjects">
				<h2 className="sidebar-heading">Subjects</h2>
				<ul className="sidebar-list">
					<li>
						<a href="/" aria-current={!active ? 'page' : undefined}>
							<span>All works</span>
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
				<div className="sidebar-heading-row">
					<h2 className="sidebar-heading">Sources</h2>
					<a className="sidebar-edit" href="/activity#monthly">By month</a>
				</div>
				<SourceList rows={primarySources} months={months} active={active} />
				{extraSources.length > 0 && (
					<details className="sidebar-more" open={extraActive}>
						<summary>More sources ({extraSources.length})</summary>
						<SourceList rows={extraSources} months={months} active={active} />
					</details>
				)}
			</section>

			{shownProviders.length > 0 && (
				<section className="sidebar-section" aria-label="AI models">
					<div className="sidebar-heading-row">
						<h2 className="sidebar-heading">AI models</h2>
						<a href="/models" className="sidebar-edit">Charts</a>
					</div>
					<ul className="sidebar-list source-list">
						{shownProviders.map((row) => {
							const info = providerInfo(row.provider);
							return (
								<li key={row.provider}>
									<a
										href={`/?q=${encodeURIComponent(`model:${row.provider}`)}&sort=newest`}
										aria-current={activeProvider === row.provider ? 'page' : undefined}
										title={`Works naming ${info.name}`}
									>
										<span className="sidebar-model-label">
											<span className={`sidebar-model-icon ai-color-${row.provider}`}>
												<ProviderLogo provider={row.provider} size={13} />
											</span>
											<span>{info.name}</span>
										</span>
										<MonthBars months={months} counts={row.months} />
										<span className="n">{fmt(row.n)}</span>
									</a>
								</li>
							);
						})}
					</ul>
					{shownVersions.length > 0 && (
						<details className="sidebar-more" open={versionActive}>
							<summary>Top versions ({shownVersions.length})</summary>
							<ul className="sidebar-list sidebar-models">
								{shownVersions.map((m) => (
									<li key={m.id}>
										<a
											href={`/?q=${encodeURIComponent(`model:${m.id}`)}&sort=newest`}
											aria-current={activeModelId === m.id ? 'page' : undefined}
											title={`Works naming ${m.label}`}
										>
											<span className="sidebar-model-label">
												<span className={`sidebar-model-icon ai-color-${m.provider}`}>
													<ProviderLogo provider={m.provider} size={12} />
												</span>
												<span className="sidebar-version-name">{m.label}</span>
											</span>
											<span className="n">{fmt(m.n)}</span>
										</a>
									</li>
								))}
							</ul>
						</details>
					)}
				</section>
			)}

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
							<a href="/?feed=mine">Open My feed</a>
						</p>
					)}
				</section>
			)}
		</div>
	);
}
