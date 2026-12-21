// The filters beside the home page's list: subjects as a tree, type, evidence, AI use, sources, AI models,
// and a signed-in reader's saved queries.
import { QUERIES_PATH } from '#lib/accounts/queries.ts';
import type { SourceHistory } from '#lib/records/activity.ts';
import { FILTER_GROUPS, filterOf } from '#lib/records/filters.ts';
import { subjectPath, type SubjectNode } from '#lib/records/subjects.ts';
import { source } from '#lib/view.ts';
import { Icon, isIcon } from './glyph.tsx';
import { yearEnding } from './activity/months.ts';
import { MonthBars } from './activity/month-bars.tsx';
import type { ProviderCount, TopModelCount } from '#lib/records/ai-models-analytics.ts';
import { providerInfo, resolveModelQuery } from '#lib/records/ai-models-catalog.ts';
import { ProviderLogo } from './provider-logos.tsx';

const PRIMARY_SOURCES = new Set([
	'arxiv', 'hexagon', 'palomar', 'github', 'openai-math', 'aixiv-online',
]);

/** Human-readable label for a single active sidebar filter, or empty string for bare/complex queries. */
export function activeFilterLabel(q: string, subjects: SubjectNode[]): string {
	const low = q.trim().toLowerCase();
	if (!low) return '';
	const cat = low.match(/^cat:([a-z0-9._-]+)$/);
	if (cat) return subjectPath(subjects, cat[1]).at(-1)?.name ?? cat[1];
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
	const filter = filterOf(low);
	if (filter) return filter.label;
	if (low === 'is:no-ai-disclosure') return 'Checked: no AI declaration found';
	if (low === 'is:ai-checked') return 'Checked for AI declaration';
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

/** A subject and, when it has any, the subjects below it. The branch that holds the current subject starts open. */
function Subject({ node, path, top }: { node: SubjectNode; path: SubjectNode[]; top?: boolean }) {
	const link = (
		<a href={`/?q=cat:${node.key}`} title={node.key} aria-current={path.at(-1) === node ? 'page' : undefined}>
			{top && isIcon(node.key) && <Icon name={node.key} />}
			{node.name}
		</a>
	);
	const n = <span className="n">{fmt(node.n)}</span>;
	if (!node.children.length) return <li className="subject">{link}{n}</li>;
	return (
		<li>
			<details open={path.includes(node)}>
				<summary className="subject">{link}{n}</summary>
				<ul className="sidebar-list">{node.children.map((child) => <Subject key={child.key} node={child} path={path} />)}</ul>
			</details>
		</li>
	);
}

export function HomeSidebarContent({
	q,
	subjects,
	flags,
	sources,
	until,
	providers = [],
	topModels = [],
	signedIn,
	savedQueryLines,
}: {
	q: string;
	subjects: SubjectNode[];
	flags: Record<string, number>;
	sources: SourceHistory[];
	until: string;
	providers?: ProviderCount[];
	topModels?: TopModelCount[];
	signedIn: boolean;
	savedQueryLines: string[];
}) {
	const active = q.trim().toLowerCase();
	const path = active.startsWith('cat:') ? subjectPath(subjects, active.slice(4)) : [];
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
					{subjects.map((node) => <Subject key={node.key} node={node} path={path} top />)}
				</ul>
			</section>

			{FILTER_GROUPS.map((group) => (
				<section className="sidebar-section" aria-label={group.title} key={group.title}>
					<h2 className="sidebar-heading">{group.title}</h2>
					<ul className="sidebar-list">
						{group.filters.map((f) => (
							<li key={f.flag}>
								<a href={`/?q=is:${f.flag}`} aria-current={filterOf(active) === f ? 'page' : undefined}>
									<span>{isIcon(f.icon) && <Icon name={f.icon} />}{f.label}</span>
									<span className="n">{fmt(flags[f.flag] ?? 0)}</span>
								</a>
							</li>
						))}
					</ul>
				</section>
			))}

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
												<ProviderLogo shared provider={row.provider} size={13} />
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
													<ProviderLogo shared provider={m.provider} size={12} />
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
