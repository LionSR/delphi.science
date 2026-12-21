// /models: AI lab, model version, and tool usage across indexed sources.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { ModelLogoBadges, ProviderLogo } from '#app/ai-model-logos.tsx';
import { providerInfo } from '#lib/records/ai-models.ts';
import { publicModelAnalytics } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { DIVISIONS } from '#lib/records/taxonomy.ts';
import { date, NAME, recordPath, source, tex } from '#lib/view.ts';
import { percent } from '../activity/format.ts';
import { VersionTable } from './version-table.tsx';
import { Harnesses } from './harnesses.tsx';
import { ImpactTable } from './impact.tsx';
import { ModelQuickSearch } from './model-search.tsx';
import { AdoptionChart } from './model-charts.tsx';

export const dynamic = 'force-dynamic';

type Params = Promise<{ source?: string; division?: string; trend?: string }>;

const fmt = (n: number) => n.toLocaleString('en');

const DIVISION_NAMES = new Map<string, string>(DIVISIONS.map((d) => [d.key, d.name]));

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { source: src, division: div, trend } = await searchParams;
	const filtered = Boolean(trend || (src && src !== 'all') || (div && div !== 'all'));
	return pageMetadata({
		title: 'AI models in research',
		description: `AI labs, model versions, and coding tools mentioned in indexed papers and repositories on ${NAME}.`,
		path: '/models',
		noIndex: filtered,
	});
}

export default async function ModelsPage({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const activeSource = params.source && params.source !== 'all' ? params.source : 'all';
	const activeDivision = params.division && params.division !== 'all' ? params.division : 'all';
	const trendParams = new URLSearchParams();
	if (activeSource !== 'all') trendParams.set('source', activeSource);
	if (activeDivision !== 'all') trendParams.set('division', activeDivision);
	trendParams.set('trend', '');
	const trendBase = '/models?' + trendParams;

	const data = await publicModelAnalytics({ source: activeSource, division: activeDivision });
	const {
		totals,
		disclosure,
		providers,
		monthly,
		coUsage,
		subjects,
		registries,
		topModels,
		topHarnesses,
		availableSources,
		availableDivisions,
		recentAcknowledgements,
	} = data;

	const states = [
		{ id: 'declared', label: 'AI declared', query: 'is:ai-declared', n: disclosure.declared },
		{ id: 'explicit-none', label: 'Explicitly no AI', query: 'is:no-ai-declared', n: disclosure.explicitNone },
		{ id: 'none-found', label: 'No disclosure found', query: 'is:no-ai-disclosure', n: disclosure.noneFound },
	];
	const maxProvider = Math.max(1, ...providers.map((p) => p.total));
	const stackedLabs = providers
		.filter((p) => p.id !== 'other')
		.slice(0, 5)
		.map((p) => p.id);

	// Off-diagonal maximum for heatmap shading
	let maxOffDiag = 1;
	for (let i = 0; i < coUsage.labs.length; i++) {
		for (let j = i + 1; j < coUsage.labs.length; j++) {
			const c = coUsage.matrix[coUsage.labs[i]]?.[coUsage.labs[j]] ?? 0;
			if (c > maxOffDiag) maxOffDiag = c;
		}
	}

	const filterQueryPrefix = [activeSource !== 'all' ? `source:${activeSource}` : '', activeDivision !== 'all' ? `cat:${activeDivision}` : '']
		.filter(Boolean)
		.join(' ');

	const searchHref = (extra: string) => {
		const full = [filterQueryPrefix, extra].filter(Boolean).join(' ');
		return `/?q=${encodeURIComponent(full)}&sort=newest`;
	};

	// Pair cells include larger combinations. The adjoining list counts exact sets.
	const combinationHref = (ids: string[]) => {
		const terms = ids.map((id) => `model:${id}`).join(' ');
		const others = providers.filter((p) => !ids.includes(p.id)).map((p) => `model:${p.id}`);
		return searchHref(others.length ? `${terms} ANDNOT (${others.join(' OR ')})` : terms);
	};

	return (
		<article className="models-page">
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'AI models', path: '/models' },
				])}
			/>

			<h1>AI models in research</h1>
			<p className="lead">AI models and tools named in papers, repositories and formalizations.</p>
			<nav aria-label="Model statistics" className="model-contents">
				{totals.papers > 0 && (
					<>
						<a href="#versions">Versions</a>
						<a href="#h-index">AI h-index</a>
						<a href="#adoption">Adoption over time</a>
						{topHarnesses.length > 0 && <a href="#tools">Agents and harnesses</a>}
					</>
				)}
				<a href="/activity">Citation network →</a>
			</nav>
			<div className="models-controls">
				<form className="models-filters" action="/models" aria-label="Filter AI model statistics">
					<select name="source" defaultValue={activeSource} aria-label="Registry">
						<option value="all">All registries</option>
						{availableSources.map((s) => (
							<option key={s.source} value={s.source}>
								{source(s.source).name} · {fmt(s.n)}
							</option>
						))}
					</select>
					<select name="division" defaultValue={activeDivision} aria-label="Field">
						<option value="all">All fields</option>
						{availableDivisions.map((d) => (
							<option key={d.division} value={d.division}>
								{DIVISION_NAMES.get(d.division) ?? d.division} · {fmt(d.n)}
							</option>
						))}
					</select>
					<button type="submit">Apply</button>
					{filterQueryPrefix && <a href="/models">Clear</a>}
				</form>
				<ModelQuickSearch prefix={filterQueryPrefix} />
			</div>
			<dl className="author-metrics citation-metrics" aria-label="AI model summary">
				<div>
					<dt>AI declared</dt>
					<dd>
						<a href={searchHref('is:ai-declared')}>{fmt(disclosure.declared)}</a>
					</dd>
				</div>
				<div>
					<dt>With a version</dt>
					<dd>{totals.papers ? <a href="#versions">{fmt(totals.versionedRecords)}</a> : 0}</dd>
				</div>
				<div>
					<dt>Distinct versions</dt>
					<dd>{fmt(totals.distinctVersions)}</dd>
				</div>
				<div>
					<dt>Multiple providers</dt>
					<dd>
						<a href={searchHref('is:multi-model')}>{fmt(totals.multiLabPapers)}</a>
						{totals.papers > 0 && <span className="kpi-sub"> ({percent(totals.multiLabPapers / totals.papers)})</span>}
					</dd>
				</div>
				<div>
					<dt>With quotes</dt>
					<dd>{fmt(totals.withQuote)}</dd>
				</div>
			</dl>

			{disclosure.checked > 0 && (disclosure.explicitNone > 0 || disclosure.noneFound > 0) && (
				<section className="disclosure-card" aria-label="AI disclosure coverage">
					<div className="disclosure-card-head">
						<span className="ai-ack-kicker">AI disclosures</span>
						<a href={searchHref('is:ai-checked')} className="count">
							{fmt(disclosure.checked)} checked records
						</a>
					</div>
					<div className="disclosure-bar">
						{states
							.filter((state) => state.n > 0)
							.map((state) => (
								<a
									key={state.id}
									tabIndex={-1}
									href={searchHref(state.query)}
									title={state.label + ' · ' + fmt(state.n)}
									aria-label={state.label}
									className={'disclosure-seg disclosure-seg-' + state.id}
									style={{ width: (100 * state.n) / disclosure.checked + '%' }}
								/>
							))}
					</div>
					<ul className="disclosure-legend">
						{states.map((state) => (
							<li key={state.id}>
								<a href={searchHref(state.query)}>
									<span className={'trend-swatch disclosure-seg-' + state.id} />
									<span>{state.label}</span>
									<strong>{fmt(state.n)}</strong>
									<span className="n">{percent(state.n / disclosure.checked)}</span>
								</a>
							</li>
						))}
					</ul>
				</section>
			)}

			{totals.papers === 0 && disclosure.checked === 0 && (
				<div className="author-empty">
					<h2>No matching records</h2>
					<p>Clear the registry or field filter above to see all records.</p>
				</div>
			)}

			{totals.papers > 0 && (
				<>
					<section className="record-section" id="versions" aria-labelledby="specific-models-heading">
						<h2 id="specific-models-heading">Model versions</h2>
						<p className="count">
							{totals.versionedRecords === 0 ? (
								'This selection names only providers, tools or models without a version.'
							) : totals.papers === 1 ? (
								'This record names a specific model version.'
							) : (
								<>
									Shares use the{' '}
									<strong>
										{fmt(totals.versionedRecords)} of {fmt(totals.papers)}
									</strong>{' '}
									records that name a specific model version.
								</>
							)}
						</p>
						<VersionTable
							unit="records"
							covered={totals.versionedRecords}
							versions={topModels}
							prefix={filterQueryPrefix}
							trendBase={trendBase}
						/>
					</section>

					<section className="record-section" id="h-index" aria-labelledby="h-heading">
						<h2 id="h-heading">AI h-index</h2>
						<p className="count">
							For this estimate, a declaration gives a model full coauthor credit for a work. An index of <i>h</i> means at least{' '}
							<i>h</i> works have <i>h</i> or more AI citations each.
						</p>
						<ImpactTable impact={data.impact} />
						<p className="count">
							As on <a href="/authors?sort=hindex">author profiles</a>, each citing work from an indexed AI research source counts
							once per cited work. Independent counts exclude same-group citations. Registry and field filters select the credited
							works.
						</p>
					</section>

					<section className="record-section" aria-labelledby="lab-adoption-heading">
						<div className="author-section-heading">
							<div>
								<h2 id="lab-adoption-heading">Records by provider</h2>
								<p className="count">
									Solid bars count records naming one provider. Lighter segments count records naming several. Each percentage
									uses all records naming AI in this selection.
								</p>
							</div>
						</div>
						<ol className="lab-bars">
							{providers.map((row) => {
								const info = providerInfo(row.id);
								const totalPct = (row.total / maxProvider) * 100;
								const soloShare = row.total > 0 ? (row.solo / row.total) * 100 : 100;
								const paperShare = row.total / totals.papers;
								return (
									<li key={row.id} className="lab-bar-row">
										<a className="lab-bar-name" href={searchHref(`model:${row.id}`)}>
											<span className={`lab-bar-icon ai-color-${row.id}`}>
												<ProviderLogo provider={row.id} size={17} />
											</span>
											<span>{info.name}</span>
										</a>
										<div className="lab-bar-track" aria-hidden="true">
											<div className="lab-bar-fill" style={{ width: `${totalPct}%` }}>
												<span className={`lab-bar-solo ai-bg-${row.id}`} style={{ width: `${soloShare}%` }} />
												{row.multi > 0 && (
													<span className={`lab-bar-multi ai-bg-${row.id}`} style={{ width: `${100 - soloShare}%` }} />
												)}
											</div>
										</div>
										<div className="lab-bar-meta">
											<strong>{fmt(row.total)}</strong>
											<span className="lab-bar-pct">{percent(paperShare)}</span>
											<span className="lab-bar-detail">
												{row.multi > 0 ? `${fmt(row.multi)} multi-lab` : 'solo'}
												{row.arxiv > 0 && activeSource === 'all' ? ` · ${fmt(row.arxiv)} arXiv` : ''}
												{row.formalized > 0 ? ` · ${fmt(row.formalized)} Lean` : ''}
											</span>
										</div>
									</li>
								);
							})}
						</ol>
					</section>

					<AdoptionChart
						key={[activeSource, activeDivision, params.trend].join('/')}
						initialTrend={params.trend}
						monthly={monthly}
						versions={topModels}
						versionMonths={data.versionMonths}
						tools={topHarnesses}
						current={new Date().toISOString().slice(0, 7)}
					/>

					{coUsage.labs.length >= 2 && (
						<section className="record-section" aria-labelledby="cousage-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="cousage-heading">Providers named together</h2>
									<p className="count">
										The diagonal counts records naming only one provider. Other cells count records naming both providers,
										including records that also name others.
									</p>
								</div>
							</div>
							<div className="cousage-grid">
								<div className="table-wrap">
									<table className="co-matrix" aria-label="AI lab co-usage matrix">
										<thead>
											<tr>
												<th scope="col">
													<span className="sr-only">Lab</span>
												</th>
												{coUsage.labs.map((lab) => (
													<th key={lab} scope="col" title={providerInfo(lab).name} aria-label={providerInfo(lab).name}>
														<span className={`co-head ai-color-${lab}`}>
															<ProviderLogo provider={lab} size={14} />
															<span>{providerInfo(lab).short}</span>
														</span>
													</th>
												))}
											</tr>
										</thead>
										<tbody>
											{coUsage.labs.map((rowLab) => (
												<tr key={rowLab}>
													<th scope="row">
														<span className={`co-row-head ai-color-${rowLab}`}>
															<ProviderLogo provider={rowLab} size={14} />
															<span>{providerInfo(rowLab).short}</span>
														</span>
													</th>
													{coUsage.labs.map((colLab) => {
														const count = coUsage.matrix[rowLab]?.[colLab] ?? 0;
														const isDiag = rowLab === colLab;
														const intensity = !isDiag && count > 0 ? Math.round((count / maxOffDiag) * 36) : 0;
														return (
															<td
																key={colLab}
																className={isDiag ? 'is-diag' : count > 0 ? 'is-pair' : 'is-zero'}
																style={
																	intensity
																		? {
																				background: `color-mix(in srgb, var(--accent) ${intensity}%, var(--surface))`,
																			}
																		: undefined
																}
															>
																{isDiag ? (
																	<span title={`${providerInfo(rowLab).name} alone · ${fmt(count)} records`}>
																		{fmt(count)}
																	</span>
																) : count > 0 ? (
																	<a
																		href={searchHref(`model:${rowLab} model:${colLab}`)}
																		title={`${providerInfo(rowLab).name} + ${providerInfo(colLab).name} · ${fmt(count)} records`}
																	>
																		{fmt(count)}
																	</a>
																) : (
																	<span aria-hidden="true">·</span>
																)}
															</td>
														);
													})}
												</tr>
											))}
										</tbody>
									</table>
								</div>

								{coUsage.topCombos.length > 0 && (
									<div className="combo-panel">
										<h3>Only these providers</h3>
										<ol className="combo-list">
											{coUsage.topCombos.map((combo) => (
												<li key={combo.providers.join('+')}>
													<a href={combinationHref(combo.providers)}>
														<span className="combo-logos">
															{combo.providers.map((p) => (
																<span key={p} className={`combo-badge ai-color-${p}`}>
																	<ProviderLogo provider={p} size={13} />
																	<span>{providerInfo(p).short}</span>
																</span>
															))}
														</span>
														<span className="n">{fmt(combo.count)}</span>
													</a>
												</li>
											))}
										</ol>
									</div>
								)}
							</div>
						</section>
					)}

					{activeSource === 'all' && registries.length > 1 && (
						<section className="record-section" aria-labelledby="registries-heading">
							<h2 id="registries-heading">Across registries</h2>
							<p className="count">
								Numbers count records. Bars divide provider mentions. A record naming two providers contributes once to each.
							</p>
							<ProviderBreakdown
								labs={stackedLabs}
								rows={registries.map((reg) => ({
									...reg,
									key: reg.source,
									name: source(reg.source).name,
									href: searchHref(`source:${reg.source} is:ai-acknowledged`),
								}))}
							/>
						</section>
					)}

					{subjects.length > 0 && (
						<section className="record-section" aria-labelledby="subjects-heading">
							<h2 id="subjects-heading">By research field</h2>
							<p className="count">Each bar shows shares of provider mentions. Numbers count records in the subject.</p>
							<ProviderBreakdown
								labs={stackedLabs}
								rows={subjects.map((sub) => ({
									...sub,
									name: sub.key,
									href: searchHref(`cat:${sub.key} is:ai-acknowledged`),
								}))}
							/>
						</section>
					)}

					<Harnesses tools={topHarnesses} impact={data.impact.tools} prefix={filterQueryPrefix} trendBase={trendBase} />

					{recentAcknowledgements.length > 0 && (
						<section className="record-section" aria-labelledby="recent-acks-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="recent-acks-heading">Recent acknowledgements</h2>
									<p className="count">Excerpts from paper disclosures, source metadata, and repository READMEs.</p>
								</div>
							</div>
							<ol className="ack-feed">
								{recentAcknowledgements.map((item) => {
									const tag = source(item.source);
									return (
										<li key={item.id} className="ack-feed-item">
											<a className="title" href={recordPath(item.id)}>
												{tex(item.title)}
											</a>
											<p className="authors">
												{item.authors.length > 0 && <span className="authors-names">{item.authors.join(', ')}</span>}
												<ModelLogoBadges
													record={{
														ai_providers: item.providers,
														ai_model_ids: item.modelIds,
														ai_models: item.models,
														ai_acknowledgement: item.ack,
													}}
													showNames
												/>
											</p>
											<p className="meta">
												<a className="tag" href={tag.href}>
													{tag.name}
												</a>
												{item.published ? <time dateTime={item.published}>{date(item.published)}</time> : null}
												{item.subject ? <code>{item.subject}</code> : null}
											</p>
											{item.ack.quote && (
												<blockquote className="ai-ack-quote">
													<p>“{item.ack.quote}”</p>
												</blockquote>
											)}
										</li>
									);
								})}
							</ol>
						</section>
					)}
				</>
			)}

			{/* 8. Recent Explicit "No AI Used" Declarations (rendered independently of positive-model counts) */}
			{disclosure.recentExplicitNone.length > 0 && (
				<section className="record-section" aria-labelledby="recent-no-ai-heading">
					<div className="author-section-heading">
						<div>
							<h2 id="recent-no-ai-heading">Recent declarations of no AI use</h2>
							<p className="count">Authors explicitly report that they did not use generative AI.</p>
						</div>
						<p className="count">
							<a href={searchHref('is:no-ai-declared')}>Browse all {fmt(disclosure.explicitNone)}</a>
						</p>
					</div>
					<ol className="ack-feed">
						{disclosure.recentExplicitNone.map((item) => {
							const tag = source(item.source);
							return (
								<li key={item.id} className="ack-feed-item">
									<a className="title" href={recordPath(item.id)}>
										{tex(item.title)}
									</a>
									<p className="authors">
										{item.authors.length > 0 && <span className="authors-names">{item.authors.join(', ')}</span>}
										<ModelLogoBadges record={{ ai_disclosure: 'explicit_none', ai_acknowledgement: item.ack }} />
									</p>
									<p className="meta">
										<a className="tag" href={tag.href}>
											{tag.name}
										</a>
										{item.published ? <time dateTime={item.published}>{date(item.published)}</time> : null}
										{item.subject ? <code>{item.subject}</code> : null}
									</p>
									{item.ack.quote && (
										<blockquote className="ai-ack-quote">
											<p>“{item.ack.quote}”</p>
										</blockquote>
									)}
								</li>
							);
						})}
					</ol>
				</section>
			)}

			<p className="count author-method">
				Delphi matches model names in source metadata, disclosure statements and project documentation to the <code>llm-zoo</code>{' '}
				catalog. Each record counts once per model, even if it mentions the model several times. Separate registrations of the same work
				count separately. A missing disclosure leaves AI use unknown. Coverage varies across sources.
			</p>
		</article>
	);
}

type SegmentRow = {
	key: string;
	name: string;
	href: string;
	total: number;
	byProvider: Record<string, number>;
};

/** A record can name multiple providers, so the stack partitions mentions, while the labels count records. */
function ProviderBreakdown({ labs, rows }: { labs: string[]; rows: SegmentRow[] }) {
	const labels = labs.map((id) => ({ id, name: providerInfo(id).name }));
	const other = { id: 'other', name: 'Other' };
	const stacks = rows.map((row) => {
		const total = Object.values(row.byProvider).reduce((a, b) => a + b, 0);
		const main = labels.map((lab) => ({ ...lab, n: row.byProvider[lab.id] ?? 0 }));
		const rest = total - main.reduce((sum, lab) => sum + lab.n, 0);
		return { ...row, mentions: total, segments: [...main, { ...other, n: rest }].filter((s) => s.n > 0) };
	});
	const legend = [...labels, other].filter((lab) => stacks.some((row) => row.segments.some((s) => s.id === lab.id)));
	return (
		<>
			<div className="subject-legend" aria-hidden="true">
				{legend.map((lab) => (
					<span key={lab.id} className="subject-legend-item">
						<span className={`trend-swatch ai-bg-${lab.id}`} />
						{lab.name}
					</span>
				))}
			</div>
			<ol className="subject-bars">
				{stacks.map((row) => (
					<li key={row.key} className="subject-bar-row">
						<a className="subject-bar-label" href={row.href}>
							<span className="registry-bar-name">{row.name}</span>
							<span className="n">{fmt(row.total)}</span>
						</a>
						<div
							className="subject-stack"
							role="img"
							aria-label={`${row.name} · ${row.segments.map((s) => s.name + ' ' + fmt(s.n)).join(', ')}`}
						>
							{row.segments.map(({ id, name, n }) => (
								<span
									key={id}
									className={`subject-seg ai-bg-${id}`}
									style={{ width: `${(100 * n) / row.mentions}%` }}
									title={`${row.name} · ${name} ${fmt(n)} (${percent(n / row.mentions)})`}
								/>
							))}
						</div>
					</li>
				))}
			</ol>
		</>
	);
}
