// Provider adoption bars, co-usage heatmap, and stacked registry/field breakdowns for /models.
import { ProviderLogo } from '#app/provider-logos.tsx';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { providerInfo } from '#lib/records/ai-models-catalog.ts';
import { n as fmt, percent } from '../activity/format.ts';

export function ProviderBars({
	providers,
	totalPapers,
	activeSource,
	searchHref,
}: {
	providers: ModelAnalytics['providers'];
	totalPapers: number;
	activeSource: string;
	searchHref: (query: string) => string;
}) {
	const maxProvider = Math.max(1, ...providers.map((p) => p.total));
	return (
		<section className="record-section" aria-labelledby="lab-adoption-heading">
			<div className="author-section-heading">
				<div>
					<h2 id="lab-adoption-heading">Works by provider</h2>
					<p className="count">
						The solid part counts works that name only this provider, and the lighter part works that also name others.
					</p>
				</div>
			</div>
			<ol className="lab-bars">
				{providers.map((row) => {
					const info = providerInfo(row.id);
					const totalPct = (row.total / maxProvider) * 100;
					const soloShare = row.total > 0 ? (row.solo / row.total) * 100 : 100;
					return (
						<li key={row.id} className="lab-bar-row">
							<a className="lab-bar-name" href={searchHref(`model:${row.id}`)}>
								<span className={`lab-bar-icon ai-color-${row.id}`}>
									<ProviderLogo shared provider={row.id} size={17} />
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
								<span className="lab-bar-pct">{percent(row.total / totalPapers)}</span>
								<span className="lab-bar-detail">
									{[
										row.multi > 0 && `${fmt(row.multi)} with others`,
										row.arxiv > 0 && activeSource === 'all' && `${fmt(row.arxiv)} on arXiv`,
										row.formalized > 0 && `${fmt(row.formalized)} in Lean`,
									].filter(Boolean).join(', ')}
								</span>
							</div>
						</li>
					);
				})}
			</ol>
		</section>
	);
}

export function CoUsageMatrix({
	coUsage,
	providers,
	searchHref,
}: {
	coUsage: ModelAnalytics['coUsage'];
	providers: ModelAnalytics['providers'];
	searchHref: (query: string) => string;
}) {
	if (coUsage.labs.length < 2) return null;

	let maxOffDiag = 1;
	for (let i = 0; i < coUsage.labs.length; i++) {
		for (let j = i + 1; j < coUsage.labs.length; j++) {
			const c = coUsage.matrix[coUsage.labs[i]]?.[coUsage.labs[j]] ?? 0;
			if (c > maxOffDiag) maxOffDiag = c;
		}
	}

	// Pair cells include larger combinations. The adjoining list counts exact sets.
	const combinationHref = (ids: string[]) => {
		const terms = ids.map((id) => `model:${id}`).join(' ');
		const others = providers.filter((p) => !ids.includes(p.id)).map((p) => `model:${p.id}`);
		return searchHref(others.length ? `${terms} ANDNOT (${others.join(' OR ')})` : terms);
	};

	return (
		<section className="record-section" aria-labelledby="cousage-heading">
			<div className="author-section-heading">
				<div>
					<h2 id="cousage-heading">Providers named together</h2>
					<p className="count">
						Works that name both providers. The diagonal counts works that name only one.
					</p>
				</div>
			</div>
			<div className="cousage-grid">
				<div className="table-wrap">
					<table className="co-matrix" aria-label="Works that name each pair of providers">
						<thead>
							<tr>
								<th scope="col">
									<span className="sr-only">Provider</span>
								</th>
								{coUsage.labs.map((lab) => (
									<th key={lab} scope="col" title={providerInfo(lab).name} aria-label={providerInfo(lab).name}>
										<span className={`co-head ai-color-${lab}`}>
											<ProviderLogo shared provider={lab} size={14} />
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
											<ProviderLogo shared provider={rowLab} size={14} />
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
														? { background: `color-mix(in srgb, var(--accent) ${intensity}%, var(--surface))` }
														: undefined
												}
											>
												{isDiag ? (
													<span title={`Only ${providerInfo(rowLab).name}: ${fmt(count)} works`}>{fmt(count)}</span>
												) : count > 0 ? (
													<a
														href={searchHref(`model:${rowLab} model:${colLab}`)}
														title={`${providerInfo(rowLab).name} and ${providerInfo(colLab).name}: ${fmt(count)} works`}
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
									<a href={combinationHref(combo.providers)}>
										<span className="combo-logos">
											{combo.providers.map((p) => (
												<span key={p} className={`combo-badge ai-color-${p}`}>
													<ProviderLogo shared provider={p} size={13} />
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
	);
}

export type SegmentRow = {
	key: string;
	name: string;
	href: string;
	total: number;
	byProvider: Record<string, number>;
};

/** A record can name multiple providers, so the stack partitions mentions while labels count records. */
export function ProviderBreakdown({ labs, rows }: { labs: string[]; rows: SegmentRow[] }) {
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
							aria-label={`${row.name}: ${row.segments.map((s) => s.name + ' ' + fmt(s.n)).join(', ')}`}
						>
							{row.segments.map(({ id, name, n }) => (
								<span
									key={id}
									className={`subject-seg ai-bg-${id}`}
									style={{ width: `${(100 * n) / row.mentions}%` }}
									title={`${row.name}, ${name}: ${fmt(n)} (${percent(n / row.mentions)})`}
								/>
							))}
						</div>
					</li>
				))}
			</ol>
		</>
	);
}
