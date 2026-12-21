// /models: AI model & version usage visualizations and verified acknowledgement explorer across all Delphi.science registries.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { ModelLogoBadges, ProviderLogo } from '#app/ai-model-logos.tsx';
import { providerInfo } from '#lib/records/ai-models.ts';
import { publicModelAnalytics } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { DIVISIONS } from '#lib/records/taxonomy.ts';
import { date, NAME, recordPath, source, tex } from '#lib/view.ts';
import { percent } from '../activity/format.ts';
import { monthLabel, yearEnding } from '../activity/months.ts';
import { VersionTable } from './version-table.tsx';
import { ModelQuickSearch, MonthlyTrendChart } from './model-charts.tsx';

export const dynamic = 'force-dynamic';

type Params = Promise<{ source?: string; division?: string }>;

const fmt = (n: number) => n.toLocaleString('en');

const DIVISION_NAMES = new Map<string, string>(DIVISIONS.map((d) => [d.key, d.name]));

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { source: src, division: div } = await searchParams;
	const filtered = Boolean((src && src !== 'all') || (div && div !== 'all'));
	return pageMetadata({
		title: 'AI models in research',
		description: `Which AI labs, exact model versions, and coding harnesses research papers acknowledge across arXiv, Hexagon, Palomar, OpenAI Math, Anthropic Science, Cogentic, GitHub, Lean, and Zenodo on ${NAME}.`,
		path: '/models',
		noIndex: filtered,
	});
}

export default async function ModelsPage({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const activeSource = params.source && params.source !== 'all' ? params.source : 'all';
	const activeDivision = params.division && params.division !== 'all' ? params.division : 'all';

	const data = await publicModelAnalytics({ source: activeSource, division: activeDivision });
	const {
		totals,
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

	const last = monthly.at(-1)?.ym;
	const timeline = last
		? yearEnding(last)
				.filter((ym) => ym >= monthly[0].ym)
				.map((ym) => monthly.find((row) => row.ym === ym) ?? { ym, total: 0, byProvider: {} })
		: [];
	const current = new Date().toISOString().slice(0, 7);
	const maxProvider = Math.max(1, ...providers.map((p) => p.total));
	const maxHarness = Math.max(1, ...topHarnesses.map((h) => h.count));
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
			<p className="lead">
				Research records naming an AI model, provider or tool. <a href="/activity">Citation network →</a>
			</p>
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
					<dt>Records</dt>
					<dd>
						<a href={searchHref('is:ai-acknowledged')}>{fmt(totals.papers)}</a>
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
					<dt>With a quote</dt>
					<dd>{fmt(totals.withQuote)}</dd>
				</div>
			</dl>

			{totals.papers === 0 ? (
				<div className="author-empty">
					<h2>No AI-acknowledged records match this filter</h2>
					<p>Try clearing the registry or field filter above.</p>
				</div>
			) : (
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
						<VersionTable unit="records" covered={totals.versionedRecords} versions={topModels} prefix={filterQueryPrefix} />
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

					<section className="record-section" aria-labelledby="timeline-heading">
						<div className="author-section-heading">
							<div>
								<h2 id="timeline-heading">Providers by publication month</h2>
								<p className="count">
									Count or share of records naming AI, by publication or creation month. A later revision can add an
									acknowledgement.
									{last === current && <> {monthLabel(current, true)} is in progress.</>}
								</p>
							</div>
						</div>
						<MonthlyTrendChart monthly={timeline} series={stackedLabs} />
					</section>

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
													<th key={lab} scope="col" title={providerInfo(lab).name}>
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
																	<span title={`${providerInfo(rowLab).name} solo papers: ${fmt(count)}`}>
																		{fmt(count)}
																	</span>
																) : count > 0 ? (
																	<a
																		href={searchHref(`model:${rowLab} model:${colLab}`)}
																		title={`${providerInfo(rowLab).name} + ${providerInfo(colLab).name}: ${fmt(count)} papers`}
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

					{topHarnesses.length > 0 && (
						<section className="record-section" aria-labelledby="tools-heading">
							<h2 id="tools-heading">Coding agents and research tools</h2>
							<ol className="specific-model-grid">
								{topHarnesses.map((h) => (
									<li key={h.id} className="specific-model-row">
										<a href={searchHref(`model:${h.id}`)} title={`Search all registries using ${h.label} (model:${h.id})`}>
											<span className="specific-model-head">
												<span className="specific-model-name">
													<span className={`ai-color-${h.provider}`}>
														<ProviderLogo provider={h.provider} size={14} />
													</span>
													<span>{h.label}</span>
												</span>
												<span className="n">{fmt(h.count)}</span>
											</span>
											<span className="specific-model-track" aria-hidden="true">
												<span
													className={`specific-model-fill ai-bg-${h.provider}`}
													style={{ width: `${(h.count / maxHarness) * 100}%` }}
												/>
											</span>
										</a>
									</li>
								))}
							</ol>
						</section>
					)}

					{recentAcknowledgements.length > 0 && (
						<section className="record-section" aria-labelledby="recent-acks-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="recent-acks-heading">Recent extracted AI acknowledgements</h2>
									<p className="count">
										Verbatim excerpts from paper disclosure sections, deposit provenance, and repository documentation.
									</p>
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
											{item.authors.length > 0 && <p className="authors">{item.authors.join(', ')}</p>}
											<p className="meta">
												<a className="tag" href={tag.href}>
													{tag.name}
												</a>
												{item.published ? <time dateTime={item.published}>{date(item.published)}</time> : null}
												{item.subject ? <code>{item.subject}</code> : null}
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

			<p className="count author-method">
				Delphi matches model names in source metadata, disclosure statements and project documentation to the <code>llm-zoo</code>{' '}
				catalog. Each record counts once per model, even if it mentions the model several times. Separate registrations of the same work
				count separately. Coverage varies across sources. Acknowledgements alone cannot measure how often researchers use AI.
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
