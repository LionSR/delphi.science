// The filters beside the home page's list: subjects as a tree, type, evidence, AI use, sources, AI models,
// and a signed-in reader's saved queries.
import { QUERIES_PATH } from '#lib/accounts/queries.ts';
import type { SourceHistory } from '#lib/records/activity.ts';
import { FILTER_GROUPS, filterOf } from '#lib/records/filters.ts';
import { collectionName } from '#lib/records/problem-collections.ts';
import { subjectPath, type SubjectNode } from '#lib/records/subjects.ts';
import { source } from '#lib/view.ts';
import { Icon, isIcon, type IconName } from './glyph.tsx';
import { sourceIcon } from './sidebar-icons.ts';
import { SubjectTree } from './subject-tree.tsx';
import { yearEnding } from './activity/months.ts';
import { MonthBars } from './activity/month-bars.tsx';
import type { AiUseCount, LanguageCount, ProviderCount, TopModelCount } from '#lib/records/ai-models-analytics.ts';
import { providerInfo, resolveModelQuery } from '#lib/records/ai-models-catalog.ts';
import { aiUseInfo, resolveAiUseQuery, type AiUseId } from '#lib/records/ai-uses.ts';
import { codeLanguageInfo, resolveCodeLanguageQuery, resolveCodeToolQuery } from '#lib/records/code-languages.ts';
import { ProviderLogo } from './provider-logos.tsx';

const AI_USE_ICONS: Record<AiUseId, IconName> = { reasoning: 'math', code: 'code', writing: 'pen', formalization: 'lean', literature: 'book' };

const PRIMARY_SOURCES = new Set([
	'arxiv', 'iacr', 'hexagon', 'palomar', 'github', 'openai-math', 'aixiv-online',
]);

const PROBLEM_SOURCES = new Set([
	'unsolvedmath', 'physics-commons', 'formal-conjectures', 'open-problem-garden',
	'open-quantum-problems', 'qiqc', 'physics-open-problems', 'iqoqi-oqp', 'tnlean', 'iamp',
]);

/** If `q` is a problem or problem-catalog scope (possibly with a cat: term), return its non-cat prefix. */
function problemScopePrefix(q: string): string {
	const tokens = q.trim().split(/\s+/).filter(Boolean);
	if (!tokens.length || tokens.some((t) => /^(?:OR|NOT|ANDNOT|\(|\))$/i.test(t))) return '';
	const nonCat = tokens.filter((t) => !/^cat:/i.test(t));
	if (!nonCat.length) return '';
	const isScoped = nonCat.some((t) => {
		const low = t.toLowerCase();
		if (['is:problem', 'is:open', 'is:partial', 'is:solved', 'is:claimed-solved', 'is:checker', 'is:prize'].includes(low)) return true;
		if (low.startsWith('collection:')) return true;
		if (low.startsWith('source:') && PROBLEM_SOURCES.has(low.slice(7))) return true;
		return false;
	});
	return isScoped ? nonCat.join(' ') : '';
}

/** Human-readable label for a single active sidebar filter, or empty string for bare/complex queries. */
export function activeFilterLabel(q: string, subjects: SubjectNode[]): string {
	const low = q.trim().toLowerCase();
	if (!low) return '';
	const cat = low.match(/^cat:([a-z0-9._-]+)$/);
	if (cat) return subjectPath(subjects, cat[1]).at(-1)?.name ?? cat[1];
	const src = low.match(/^source:([a-z0-9_-]+)$/);
	if (src) return source(src[1]).name;
	const srcCat = low.match(/^source:([a-z0-9_-]+)\s+cat:([a-z0-9._-]+)$/);
	if (srcCat) return `${source(srcCat[1]).name} · ${subjectPath(subjects, srcCat[2]).at(-1)?.name ?? srcCat[2]}`;
	const mod = q.trim().match(/^(?:model|ai):(?:"([^"]+)"|(\S+))$/i);
	if (mod) {
		const raw = mod[1] ?? mod[2];
		const resolved = resolveModelQuery(raw);
		return `Names ${resolved.kind === 'substring' ? raw : resolved.label}`;
	}
	const useMatch = low.match(/^use:([a-z0-9_-]+)$/);
	if (useMatch) {
		const id = resolveAiUseQuery(useMatch[1]);
		if (id) return `AI used for ${aiUseInfo(id)!.label.toLowerCase()}`;
	}
	const langMatch = low.match(/^(?:lang|language):([a-z0-9_+#.-]+)$/);
	if (langMatch) {
		const resolved = resolveCodeLanguageQuery(langMatch[1]);
		if (resolved) return `${resolved.meta.label} works`;
	}
	const toolMatch = low.match(/^(?:tool|framework):([a-z0-9_+#.-]+)$/);
	if (toolMatch) {
		const tool = resolveCodeToolQuery(toolMatch[1]);
		if (tool) return `${tool.label} works`;
	}
	const filter = filterOf(low);
	if (filter) return filter.label;
	if (low === 'is:no-ai-disclosure') return 'No AI declaration found';
	if (low === 'is:ai-checked') return 'Checked for an AI declaration';
	const col = low.match(/^(?:is:problem\s+)?collection:([a-z0-9_-]+)$/);
	if (col) return collectionName(col[1]);
	const probFormalCat = low.match(/^is:problem\s+is:formalized\s+cat:([a-z0-9._-]+)$/);
	if (probFormalCat) return `Lean-formalized problems · ${subjectPath(subjects, probFormalCat[1]).at(-1)?.name ?? probFormalCat[1]}`;
	const probCat = low.match(/^is:problem\s+cat:([a-z0-9._-]+)$/);
	if (probCat) return `Problems in ${subjectPath(subjects, probCat[1]).at(-1)?.name ?? probCat[1]}`;
	const probStatus: Record<string, string> = {
		'is:problem is:open': 'Open problems',
		'is:problem is:partial': 'Partially solved problems',
		'is:problem is:solved': 'Solved problems',
		'is:problem is:formalized': 'Lean-formalized problems',
		'is:problem is:claimed-solved': 'Claimed solved problems',
		'is:problem is:disputed': 'Disputed problems',
		'is:problem is:checker': 'Problems with a checker',
		'is:problem is:prize': 'Prize problems',
		'is:problem is:cited': 'Cited problems',
		'is:problem is:discussed': 'Discussed problems',
	};
	if (low in probStatus) return probStatus[low];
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
							<span><Icon name={sourceIcon(row.source)} />{tag.name}</span>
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
	flags,
	sources,
	until,
	providers = [],
	topModels = [],
	aiUses = [],
	languages = [],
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
	aiUses?: AiUseCount[];
	languages?: LanguageCount[];
	signedIn: boolean;
	savedQueryLines: string[];
}) {
	const active = q.trim().toLowerCase();
	const scope = problemScopePrefix(q);
	const activeCode = active.match(/(?:^|\s)cat:([a-z0-9._-]+)/)?.[1] ?? '';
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
	const activeUseMatch = active.match(/^use:([a-z0-9_-]+)$/);
	const activeUseId = activeUseMatch ? resolveAiUseQuery(activeUseMatch[1]) : null;
	const activeLangMatch = active.match(/^(?:lang|language):([a-z0-9_+#.-]+)$/);
	const activeLangResolved = activeLangMatch ? resolveCodeLanguageQuery(activeLangMatch[1]) : null;
	const activeLangId = activeLangResolved?.kind === 'language' ? activeLangResolved.meta.id : null;

	return (
		<div className="sidebar-sections">
			<SubjectTree
				subjects={subjects}
				activeCode={activeCode}
				hrefFor={(key) => `/?q=${encodeURIComponent(scope ? `${scope} cat:${key}` : `cat:${key}`)}`}
				leading={
					<li>
						<a href="/?sort=cited" aria-current={!active ? 'page' : undefined}>
							<span><Icon name="list" />All works</span>
						</a>
					</li>
				}
			/>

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
					{group.title === 'Type' && languages.length > 0 && (
						<details className="sidebar-more" open={Boolean(activeLangId)}>
							<summary>By language ({languages.length})</summary>
							<ul className="sidebar-list">
								{languages.map((lang) => {
									const info = codeLanguageInfo(lang.id);
									return (
										<li key={lang.id}>
											<a
												href={`/?q=${encodeURIComponent(`lang:${lang.id}`)}&sort=newest`}
												aria-current={activeLangId === lang.id ? 'page' : undefined}
												title={`Works using ${info?.label ?? lang.id}`}
											>
												<span className="sidebar-lang-label">
													<span className="lang-dot" style={{ backgroundColor: info?.color ?? '#64748B' }} aria-hidden="true" />
													<span>{info?.shortLabel ?? info?.label ?? lang.id}</span>
												</span>
												<span className="n">{fmt(lang.n)}</span>
											</a>
										</li>
									);
								})}
							</ul>
						</details>
					)}
					{group.title === 'AI use' && aiUses.length > 0 && (
						<details className="sidebar-more" open={Boolean(activeUseId)}>
							<summary>By reported task ({aiUses.length})</summary>
							<ul className="sidebar-list">
								{aiUses.map((u) => {
									const info = aiUseInfo(u.use);
									return (
										<li key={u.use}>
											<a
												href={`/?q=${encodeURIComponent(`use:${u.use}`)}&sort=newest`}
												aria-current={activeUseId === u.use ? 'page' : undefined}
												title={info?.description}
											>
												<span>{info && <Icon name={AI_USE_ICONS[info.id]} />}{info?.shortLabel ?? u.use}</span>
												<span className="n">{fmt(u.n)}</span>
											</a>
										</li>
									);
								})}
							</ul>
						</details>
					)}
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
						<a href="/models" className="sidebar-edit">All models</a>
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
							<summary>Most named versions ({shownVersions.length})</summary>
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
										<Icon name="search" />
										<span className="sidebar-query">{line}</span>
									</a>
								</li>
							))}
						</ul>
					) : (
						<p className="sidebar-empty">
							<a href={`/${QUERIES_PATH}`}>Add a saved query</a> to list it here.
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
