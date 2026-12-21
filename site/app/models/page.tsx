// /models: AI model & version usage visualizations and verified acknowledgement explorer across all Delphi.science registries.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { ModelLogoBadges, ProviderLogo } from '#app/ai-model-logos.tsx';
import { providerInfo } from '#lib/records/ai-models.ts';
import { publicModelAnalytics } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { DIVISIONS } from '#lib/records/taxonomy.ts';
import { date, NAME, recordPath, source, tex } from '#lib/view.ts';
import { ModelQuickSearch, MonthlyTrendChart } from './model-charts.tsx';

export const dynamic = 'force-dynamic';

type Params = Promise<{ source?: string; division?: string }>;

const fmt = (n: number) => n.toLocaleString('en');
const pct = (part: number, whole: number) => (whole > 0 ? Math.round((part / whole) * 100) : 0);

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
		totals, providers, monthly, coUsage, subjects, registries,
		topModels, topHarnesses, availableSources, availableDivisions, recentAcknowledgements,
	} = data;

	const hrefFor = (next: { source?: string; division?: string }) => {
		const q = new URLSearchParams();
		const s = next.source ?? activeSource;
		const d = next.division ?? activeDivision;
		if (s && s !== 'all') q.set('source', s);
		if (d && d !== 'all') q.set('division', d);
		const qs = q.toString();
		return `/models${qs ? `?${qs}` : ''}`;
	};

	const maxProvider = Math.max(1, ...providers.map((p) => p.total));
	const maxModel = Math.max(1, ...topModels.map((m) => m.count));
	const maxHarness = Math.max(1, ...topHarnesses.map((h) => h.count));
	const trendSeries = providers.filter((p) => p.id !== 'other').slice(0, 5).map((p) => p.id);
	const stackedLabs = providers.filter((p) => p.id !== 'other').slice(0, 5).map((p) => p.id);

	// Off-diagonal maximum for heatmap shading
	let maxOffDiag = 1;
	for (let i = 0; i < coUsage.labs.length; i++) {
		for (let j = i + 1; j < coUsage.labs.length; j++) {
			const c = coUsage.matrix[coUsage.labs[i]]?.[coUsage.labs[j]] ?? 0;
			if (c > maxOffDiag) maxOffDiag = c;
		}
	}

	const filterQueryPrefix = [
		activeSource !== 'all' ? `source:${activeSource}` : '',
		activeDivision !== 'all' ? `cat:${activeDivision}` : '',
	].filter(Boolean).join(' ');

	const searchHref = (extra: string) => {
		const full = [filterQueryPrefix, extra].filter(Boolean).join(' ');
		return `/?q=${encodeURIComponent(full)}`;
	};

	const quickFamilies = ['gpt-6', 'claude-opus', 'claude-fable', 'gemini-4', 'deepseek-r1', 'grok-4', 'codex', 'claude-code'];

	return (
		<article className="models-page">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'AI models', path: '/models' }])} />

			<h1>AI models in research</h1>
			<p className="lead">
				AI labs, exact model versions, and coding harnesses extracted from paper AI acknowledgements, arXiv disclosures,
				Hexagon provenance, Palomar formalizations, GitHub READMEs, and lab releases across all registries.
			</p>

			{/* Search by any model version, family, or alias across all registries */}
			<ModelQuickSearch prefix={filterQueryPrefix} />
			<p className="models-quick-chips" aria-label="Popular model family filters">
				<span className="models-quick-label">Quick filter:</span>
				{quickFamilies.map((slug) => (
					<a key={slug} className="pill muted" href={searchHref(`model:${slug}`)}>
						<code>model:{slug}</code>
					</a>
				))}
			</p>

			{/* Source & field filters */}
			<div className="models-filters">
				<nav className="tabs subtabs" aria-label="Filter by registry">
					<a href={hrefFor({ source: 'all' })} aria-current={activeSource === 'all' ? 'page' : undefined}>
						All registries
					</a>
					{availableSources.slice(0, 10).map((s) => (
						<a key={s.source} href={hrefFor({ source: s.source })} aria-current={activeSource === s.source ? 'page' : undefined}>
							{source(s.source).name} <span className="n">{fmt(s.n)}</span>
						</a>
					))}
				</nav>
				{availableDivisions.length > 1 && (
					<nav className="tabs subtabs" aria-label="Filter by field">
						<a href={hrefFor({ division: 'all' })} aria-current={activeDivision === 'all' ? 'page' : undefined}>
							All fields
						</a>
						{availableDivisions.slice(0, 6).map((d) => (
							<a key={d.division} href={hrefFor({ division: d.division })} aria-current={activeDivision === d.division ? 'page' : undefined}>
								{DIVISION_NAMES.get(d.division) ?? d.division} <span className="n">{fmt(d.n)}</span>
							</a>
						))}
					</nav>
				)}
			</div>

			{/* Hero KPI strip */}
			<dl className="author-metrics" aria-label="AI model summary metrics">
				<div>
					<dt>Papers with AI models</dt>
					<dd><a href={searchHref('is:ai-acknowledged')}>{fmt(totals.papers)}</a></dd>
				</div>
				<div>
					<dt>arXiv acknowledgements</dt>
					<dd><a href={searchHref('source:arxiv is:ai-acknowledged')}>{fmt(totals.arxivPapers)}</a></dd>
				</div>
				<div>
					<dt>Distinct versions</dt>
					<dd>{fmt(totals.distinctVersions)}</dd>
				</div>
				<div>
					<dt>Multi-lab papers</dt>
					<dd>
						<a href={searchHref('is:multi-model')}>{fmt(totals.multiLabPapers)}</a>
						{totals.papers > 0 && <span className="kpi-sub"> ({pct(totals.multiLabPapers, totals.papers)}%)</span>}
					</dd>
				</div>
				<div>
					<dt>Verbatim quotes</dt>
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
					{/* 1. AI Lab Adoption Bar Chart */}
					<section className="record-section" aria-labelledby="lab-adoption-heading">
						<div className="author-section-heading">
							<div>
								<h2 id="lab-adoption-heading">Papers by AI lab</h2>
								<p className="count">
									Each bar splits solo-lab papers (solid) and papers co-using multiple AI labs (tinted). Click any lab to search across all registries.
								</p>
							</div>
						</div>
						<ol className="lab-bars">
							{providers.map((row) => {
								const info = providerInfo(row.id);
								const totalPct = (row.total / maxProvider) * 100;
								const soloShare = row.total > 0 ? (row.solo / row.total) * 100 : 100;
								const paperShare = pct(row.total, totals.papers);
								return (
									<li key={row.id} className="lab-bar-row">
										<a className="lab-bar-name" href={searchHref(`model:${row.id}`)}>
											<span className={`lab-bar-icon ai-color-${row.id}`}>
												<ProviderLogo provider={row.id} size={17} />
											</span>
											<span>{info.name}</span>
										</a>
										<div className="lab-bar-track" aria-hidden="true">
											<div className="lab-bar-fill" style={{ width: `${Math.max(1.5, totalPct)}%` }}>
												<span className={`lab-bar-solo ai-bg-${row.id}`} style={{ width: `${soloShare}%` }} />
												{row.multi > 0 && (
													<span className={`lab-bar-multi ai-bg-${row.id}`} style={{ width: `${100 - soloShare}%` }} />
												)}
											</div>
										</div>
										<div className="lab-bar-meta">
											<strong>{fmt(row.total)}</strong>
											<span className="lab-bar-pct">{paperShare}%</span>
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

					{/* 2. Top Specific Model Versions & Harnesses */}
					{(topModels.length > 0 || topHarnesses.length > 0) && (
						<section className="record-section" aria-labelledby="specific-models-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="specific-models-heading">Top model versions</h2>
									<p className="count">
										Canonical model versions normalized against the <code>llm-zoo</code> catalog (aliases like “Opus 5.5”, “claude-opus-5-5”, and “Astra 6.3” resolve to one version ID). Click any version to browse all matching papers.
									</p>
								</div>
							</div>
							{topModels.length > 0 && (
								<ol className="specific-model-grid">
									{topModels.map((m) => (
										<li key={m.id} className="specific-model-row">
											<a href={searchHref(`model:${m.id}`)} title={`Search all registries for ${m.label} (model:${m.id})`}>
												<span className="specific-model-head">
													<span className="specific-model-name">
														<span className={`ai-color-${m.provider}`}>
															<ProviderLogo provider={m.provider} size={14} />
														</span>
														<span>{m.label}</span>
													</span>
													<span className="n">{fmt(m.count)}</span>
												</span>
												<span className="specific-model-track" aria-hidden="true">
													<span
														className={`specific-model-fill ai-bg-${m.provider}`}
														style={{ width: `${Math.max(2, (m.count / maxModel) * 100)}%` }}
													/>
												</span>
											</a>
										</li>
									))}
								</ol>
							)}

							{topHarnesses.length > 0 && (
								<div className="harnesses-block">
									<h3>Coding agents &amp; research harnesses</h3>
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
															style={{ width: `${Math.max(2, (h.count / maxHarness) * 100)}%` }}
														/>
													</span>
												</a>
											</li>
										))}
									</ol>
								</div>
							)}
						</section>
					)}

					{/* 3. Monthly Timeline */}
					<section className="record-section" aria-labelledby="timeline-heading">
						<div className="author-section-heading">
							<div>
								<h2 id="timeline-heading">Adoption over time</h2>
								<p className="count">
									Monthly papers declaring or acknowledging the top AI labs. Hover or tap a month to inspect counts; click a lab in the legend to isolate it.
								</p>
							</div>
						</div>
						<MonthlyTrendChart monthly={monthly} series={trendSeries} />
					</section>

					{/* 4. Multi-Lab Co-Usage Matrix */}
					{coUsage.labs.length >= 2 && (
						<section className="record-section" aria-labelledby="cousage-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="cousage-heading">Multi-lab co-usage</h2>
									<p className="count">
										How often two AI labs are acknowledged together in the same paper (off-diagonal) vs used alone (diagonal). Click any pair to search those papers.
									</p>
								</div>
							</div>
							<div className="cousage-grid">
								<div className="table-wrap">
									<table className="co-matrix" aria-label="AI lab co-usage matrix">
										<thead>
											<tr>
												<th scope="col"><span className="sr-only">Lab</span></th>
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
														const intensity = !isDiag && count > 0 ? Math.min(82, Math.max(12, Math.round((count / maxOffDiag) * 78))) : 0;
														return (
															<td
																key={colLab}
																className={isDiag ? 'is-diag' : count > 0 ? 'is-pair' : 'is-zero'}
																style={intensity ? { background: `color-mix(in srgb, var(--accent) ${intensity}%, var(--surface))` } : undefined}
															>
																{isDiag ? (
																	<span title={`${providerInfo(rowLab).name} solo papers: ${fmt(count)}`}>{fmt(count)}</span>
																) : count > 0 ? (
																	<a
																		href={searchHref(`model:${rowLab} model:${colLab}`)}
																		title={`${providerInfo(rowLab).name} + ${providerInfo(colLab).name}: ${fmt(count)} papers`}
																		className={intensity >= 52 ? 'is-strong' : undefined}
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
										<h3>Most common multi-lab stacks</h3>
										<ol className="combo-list">
											{coUsage.topCombos.map((combo) => (
												<li key={combo.providers.join('+')}>
													<a href={searchHref(combo.providers.map((p) => `model:${p}`).join(' '))}>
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

					{/* 5. Across All Registries */}
					{activeSource === 'all' && registries.length > 1 && (
						<section className="record-section" aria-labelledby="registries-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="registries-heading">Across all registries</h2>
									<p className="count">
										AI lab distribution across every indexed repository, preprint server, and formalization registry. Click a registry to filter its AI-acknowledged records.
									</p>
								</div>
							</div>
							<div className="subject-legend" aria-hidden="true">
								{stackedLabs.map((lab) => (
									<span key={lab} className="subject-legend-item">
										<span className={`trend-swatch ai-bg-${lab}`} />
										<span>{providerInfo(lab).short}</span>
									</span>
								))}
								<span className="subject-legend-item">
									<span className="trend-swatch ai-bg-other" />
									<span>Other</span>
								</span>
							</div>
							<ol className="subject-bars">
								{registries.map((reg) => {
									const tag = source(reg.source);
									const totalMentions = Object.values(reg.byProvider).reduce((a, b) => a + b, 0);
									const topSum = stackedLabs.reduce((acc, lab) => acc + (reg.byProvider[lab] ?? 0), 0);
									const otherCount = Math.max(0, totalMentions - topSum);
									return (
										<li key={reg.source} className="subject-bar-row">
											<a className="subject-bar-label" href={searchHref(`source:${reg.source} is:ai-acknowledged`)}>
												<span className="registry-bar-name">{tag.name}</span>
												<span className="n">{fmt(reg.total)}</span>
											</a>
											<div className="subject-stack" role="img" aria-label={`${tag.name}: ${stackedLabs.map((l) => `${providerInfo(l).short} ${reg.byProvider[l] ?? 0}`).join(', ')}`}>
												{stackedLabs.map((lab) => {
													const c = reg.byProvider[lab] ?? 0;
													if (!c) return null;
													const w = (c / Math.max(1, totalMentions)) * 100;
													return (
														<span
															key={lab}
															className={`subject-seg ai-bg-${lab}`}
															style={{ width: `${w}%` }}
															title={`${tag.name} · ${providerInfo(lab).name}: ${fmt(c)} (${Math.round(w)}%)`}
														/>
													);
												})}
												{otherCount > 0 && (
													<span
														className="subject-seg ai-bg-other"
														style={{ width: `${(otherCount / Math.max(1, totalMentions)) * 100}%` }}
														title={`${tag.name} · Other labs: ${fmt(otherCount)}`}
													/>
												)}
											</div>
										</li>
									);
								})}
							</ol>
						</section>
					)}

					{/* 6. Field / Subject Specialization */}
					{subjects.length > 0 && (
						<section className="record-section" aria-labelledby="subjects-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="subjects-heading">By research field</h2>
									<p className="count">
										Relative share of AI lab mentions across the top subject categories.
									</p>
								</div>
							</div>
							<div className="subject-legend" aria-hidden="true">
								{stackedLabs.map((lab) => (
									<span key={lab} className="subject-legend-item">
										<span className={`trend-swatch ai-bg-${lab}`} />
										<span>{providerInfo(lab).short}</span>
									</span>
								))}
								<span className="subject-legend-item">
									<span className="trend-swatch ai-bg-other" />
									<span>Other</span>
								</span>
							</div>
							<ol className="subject-bars">
								{subjects.map((sub) => {
									const totalMentions = Object.values(sub.byProvider).reduce((a, b) => a + b, 0);
									const topSum = stackedLabs.reduce((acc, lab) => acc + (sub.byProvider[lab] ?? 0), 0);
									const otherCount = Math.max(0, totalMentions - topSum);
									return (
										<li key={sub.key} className="subject-bar-row">
											<a className="subject-bar-label" href={`/?q=${encodeURIComponent(`cat:${sub.key} is:ai-acknowledged`)}`}>
												<code>{sub.key}</code>
												<span className="n">{fmt(sub.total)}</span>
											</a>
											<div className="subject-stack" role="img" aria-label={`${sub.key}: ${stackedLabs.map((l) => `${providerInfo(l).short} ${sub.byProvider[l] ?? 0}`).join(', ')}`}>
												{stackedLabs.map((lab) => {
													const c = sub.byProvider[lab] ?? 0;
													if (!c) return null;
													const w = (c / Math.max(1, totalMentions)) * 100;
													return (
														<span
															key={lab}
															className={`subject-seg ai-bg-${lab}`}
															style={{ width: `${w}%` }}
															title={`${sub.key} · ${providerInfo(lab).name}: ${fmt(c)} (${Math.round(w)}%)`}
														/>
													);
												})}
												{otherCount > 0 && (
													<span
														className="subject-seg ai-bg-other"
														style={{ width: `${(otherCount / Math.max(1, totalMentions)) * 100}%` }}
														title={`${sub.key} · Other labs: ${fmt(otherCount)}`}
													/>
												)}
											</div>
										</li>
									);
								})}
							</ol>
						</section>
					)}

					{/* 7. Recent Verified AI Acknowledgements */}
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
											<a className="title" href={recordPath(item.id)}>{tex(item.title)}</a>
											{item.authors.length > 0 && <p className="authors">{item.authors.join(', ')}</p>}
											<p className="meta">
												<a className="tag" href={tag.href}>{tag.name}</a>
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
				Methodology: AI labs, model versions, and coding harnesses are normalized against the <code>llm-zoo</code> catalog and extracted across all registries —
				structured declarations (Hexagon, Cogentic, OpenAI Math, Anthropic Science, Lean, Yang–Mills) and verified full-text acknowledgements
				(arXiv LaTeXML HTML/TeX, Palomar &amp; GitHub READMEs, Zenodo deposits).
				Bibliographies, funding-only grants, explicit “no AI used” statements, non-AI software (Python, SymPy, Lean), and person/observatory name collisions are excluded.
				Search across all registries with any provider, family, version, or alias: <code>model:openai</code>, <code>model:gpt-6</code>, <code>model:"Opus 5.5"</code>, <code>model:claude-opus-5.5</code>, <code>model:gemini-4-neon</code>, <code>model:codex</code>, <code>is:ai-acknowledged</code>, or <code>is:multi-model</code>.
			</p>
		</article>
	);
}
