// /models: AI lab, model version, and tool usage across indexed sources.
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
		description: `AI labs, model versions, and coding tools mentioned in indexed papers and repositories on ${NAME}.`,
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
		topModels, topHarnesses, availableSources, availableDivisions, disclosure, recentAcknowledgements,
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
				AI labs, model versions, and coding tools mentioned in indexed papers, repositories, and formalizations.
			</p>

			<ModelQuickSearch prefix={filterQueryPrefix} />
			<p className="models-quick-chips" aria-label="Model family filters">
				<span className="models-quick-label">Filter:</span>
				{quickFamilies.map((slug) => (
					<a key={slug} className="pill muted" href={searchHref(`model:${slug}`)}>
						<code>model:{slug}</code>
					</a>
				))}
			</p>

			<div className="models-filters">
				<nav className="tabs subtabs" aria-label="Filter by source">
					<a href={hrefFor({ source: 'all' })} aria-current={activeSource === 'all' ? 'page' : undefined}>
						All sources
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

			<dl className="author-metrics" aria-label="AI model summary">
				<div>
					<dt>Papers</dt>
					<dd><a href={searchHref('is:ai-acknowledged')}>{fmt(totals.papers)}</a></dd>
				</div>
				<div>
					<dt>On arXiv</dt>
					<dd><a href={searchHref('source:arxiv is:ai-acknowledged')}>{fmt(totals.arxivPapers)}</a></dd>
				</div>
				<div>
					<dt>Model versions</dt>
					<dd>{fmt(totals.distinctVersions)}</dd>
				</div>
				<div>
					<dt>Multi-lab</dt>
					<dd>
						<a href={searchHref('is:multi-model')}>{fmt(totals.multiLabPapers)}</a>
						{totals.papers > 0 && <span className="kpi-sub"> ({pct(totals.multiLabPapers, totals.papers)}%)</span>}
					</dd>
				</div>
				<div>
					<dt>With quotes</dt>
					<dd>{fmt(totals.withQuote)}</dd>
				</div>
				{disclosure.explicitNone > 0 && (
					<div>
						<dt>Explicitly no AI</dt>
						<dd><a href={searchHref('is:no-ai-declared')}>{fmt(disclosure.explicitNone)}</a></dd>
					</div>
				)}
			</dl>

			{disclosure.checked > 0 && (disclosure.explicitNone > 0 || disclosure.noneFound > 0) && (
				<section className="disclosure-card" aria-label="Full-text AI disclosure coverage">
					<div className="disclosure-card-head">
						<span className="ai-ack-kicker">Full-text AI disclosure status</span>
						<a href={searchHref('is:ai-checked')} className="count">{fmt(disclosure.checked)} checked records</a>
					</div>
					<div
						className="disclosure-bar"
						role="img"
						aria-label={`${fmt(disclosure.declared)} AI declared, ${fmt(disclosure.explicitNone)} explicitly no AI, ${fmt(disclosure.noneFound)} checked with no disclosure found`}
					>
						{disclosure.declared > 0 && (
							<a
								href={searchHref('is:ai-declared')}
								className="disclosure-seg disclosure-seg-declared"
								style={{ width: `${(disclosure.declared / disclosure.checked) * 100}%` }}
								title={`AI declared: ${fmt(disclosure.declared)} (${pct(disclosure.declared, disclosure.checked)}%)`}
							/>
						)}
						{disclosure.explicitNone > 0 && (
							<a
								href={searchHref('is:no-ai-declared')}
								className="disclosure-seg disclosure-seg-explicit-none"
								style={{ width: `${Math.max(0.8, (disclosure.explicitNone / disclosure.checked) * 100)}%` }}
								title={`Explicitly no AI declared: ${fmt(disclosure.explicitNone)} (${pct(disclosure.explicitNone, disclosure.checked)}%)`}
							/>
						)}
						{disclosure.noneFound > 0 && (
							<a
								href={searchHref('is:no-ai-disclosure')}
								className="disclosure-seg disclosure-seg-none-found"
								style={{ width: `${(disclosure.noneFound / disclosure.checked) * 100}%` }}
								title={`Checked, no AI disclosure found: ${fmt(disclosure.noneFound)} (${pct(disclosure.noneFound, disclosure.checked)}%)`}
							/>
						)}
					</div>
					<ul className="disclosure-legend">
						<li>
							<a href={searchHref('is:ai-declared')}>
								<span className="trend-swatch disclosure-seg-declared" />
								<span>AI declared</span>
								<strong>{fmt(disclosure.declared)}</strong>
								<span className="n">{pct(disclosure.declared, disclosure.checked)}%</span>
							</a>
						</li>
						<li>
							<a href={searchHref('is:no-ai-declared')}>
								<span className="trend-swatch disclosure-seg-explicit-none" />
								<span>Explicitly no AI</span>
								<strong>{fmt(disclosure.explicitNone)}</strong>
								<span className="n">{pct(disclosure.explicitNone, disclosure.checked)}%</span>
							</a>
						</li>
						<li>
							<a href={searchHref('is:no-ai-disclosure')}>
								<span className="trend-swatch disclosure-seg-none-found" />
								<span>Checked, none found</span>
								<strong>{fmt(disclosure.noneFound)}</strong>
								<span className="n">{pct(disclosure.noneFound, disclosure.checked)}%</span>
							</a>
						</li>
					</ul>
				</section>
			)}

			{totals.papers === 0 && disclosure.checked === 0 && (
				<div className="author-empty">
					<h2>No matching records</h2>
					<p>Clear the source or field filter above to see all records.</p>
				</div>
			)}

			{totals.papers > 0 && (
				<>
					{/* 1. AI Lab Bar Chart */}
					<section className="record-section" aria-labelledby="lab-adoption-heading">
						<div className="author-section-heading">
							<div>
								<h2 id="lab-adoption-heading">Papers by AI lab</h2>
								<p className="count">
									Solid bars show papers mentioning one lab; tinted bars show papers mentioning multiple labs.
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

					{/* 2. Top Model Versions & Tools */}
					{(topModels.length > 0 || topHarnesses.length > 0) && (
						<section className="record-section" aria-labelledby="specific-models-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="specific-models-heading">Top model versions</h2>
									<p className="count">
										Aliases (such as “Opus 5.5” and “claude-opus-5-5”) are grouped under one version.
									</p>
								</div>
							</div>
							{topModels.length > 0 && (
								<ol className="specific-model-grid">
									{topModels.map((m) => (
										<li key={m.id} className="specific-model-row">
											<a href={searchHref(`model:${m.id}`)} title={`${m.label} (model:${m.id})`}>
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
									<h3>Coding tools &amp; agents</h3>
									<ol className="specific-model-grid">
										{topHarnesses.map((h) => (
											<li key={h.id} className="specific-model-row">
												<a href={searchHref(`model:${h.id}`)} title={`${h.label} (model:${h.id})`}>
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
								<h2 id="timeline-heading">By month</h2>
								<p className="count">
									Monthly papers mentioning the top AI labs.
								</p>
							</div>
						</div>
						<MonthlyTrendChart monthly={monthly} series={trendSeries} />
					</section>

					{/* 4. Labs Used Together */}
					{coUsage.labs.length >= 2 && (
						<section className="record-section" aria-labelledby="cousage-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="cousage-heading">Labs used together</h2>
									<p className="count">
										Papers mentioning two labs together (off-diagonal) vs. one lab alone (diagonal).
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
										<h3>Most common combinations</h3>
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

					{/* 5. By Source */}
					{activeSource === 'all' && registries.length > 1 && (
						<section className="record-section" aria-labelledby="registries-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="registries-heading">By source</h2>
									<p className="count">
										Share of AI lab mentions by source.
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

					{/* 6. By Research Field */}
					{subjects.length > 0 && (
						<section className="record-section" aria-labelledby="subjects-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="subjects-heading">By research field</h2>
									<p className="count">
										Share of AI lab mentions in the top subjects.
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

					{/* 7. Recent Acknowledgements */}
					{recentAcknowledgements.length > 0 && (
						<section className="record-section" aria-labelledby="recent-acks-heading">
							<div className="author-section-heading">
								<div>
									<h2 id="recent-acks-heading">Recent acknowledgements</h2>
									<p className="count">
										Excerpts from paper disclosures, source metadata, and repository READMEs.
									</p>
								</div>
							</div>
							<ol className="ack-feed">
								{recentAcknowledgements.map((item) => {
									const tag = source(item.source);
									return (
										<li key={item.id} className="ack-feed-item">
											<a className="title" href={recordPath(item.id)}>{tex(item.title)}</a>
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
												<a className="tag" href={tag.href}>{tag.name}</a>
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
							<h2 id="recent-no-ai-heading">Recent explicit “no AI” declarations</h2>
							<p className="count">
								Papers whose authors explicitly state in the manuscript that no generative AI or LLM tools were used.
							</p>
						</div>
						<p className="count"><a href={searchHref('is:no-ai-declared')}>Browse all {fmt(disclosure.explicitNone)}</a></p>
					</div>
					<ol className="ack-feed">
						{disclosure.recentExplicitNone.map((item) => {
							const tag = source(item.source);
							return (
								<li key={item.id} className="ack-feed-item">
									<a className="title" href={recordPath(item.id)}>{tex(item.title)}</a>
									<p className="authors">
										{item.authors.length > 0 && <span className="authors-names">{item.authors.join(', ')}</span>}
										<ModelLogoBadges record={{ ai_disclosure: 'explicit_none', ai_acknowledgement: item.ack }} />
									</p>
									<p className="meta">
										<a className="tag" href={tag.href}>{tag.name}</a>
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
				Extracted from source metadata (Hexagon, Cogentic, OpenAI Math, Anthropic Science, Lean, Yang–Mills) and paper or README text
				(arXiv HTML/TeX, Palomar, GitHub, Zenodo), excluding bibliographies, funding notes, and non-AI software such as Python, SymPy, or Lean.
				Checked papers carry one of three states: AI declared (<code>is:ai-declared</code>), explicitly no AI used (<code>is:no-ai-declared</code>),
				or checked with none found (<code>is:no-ai-disclosure</code>).
				Search with <code>model:openai</code>, <code>model:gpt-6</code>, <code>model:&quot;Opus 5.5&quot;</code>, <code>model:codex</code>, <code>is:ai-declared</code>, <code>is:no-ai-declared</code>, <code>is:no-ai-disclosure</code>, or <code>is:multi-model</code>.
			</p>
		</article>
	);
}
