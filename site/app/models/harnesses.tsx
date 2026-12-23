import { Define } from '#app/define.tsx';
import { ProviderLogo } from '#app/provider-logos.tsx';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { modelInfo } from '#lib/records/ai-models-catalog.ts';
import { count, n } from '../activity/format.ts';
import { UsageBars } from './usage-bars.tsx';
import { yearEnding } from '../activity/months.ts';
import { rowProvider } from './model-labels.ts';
import { exactLink } from './version-table.tsx';
import styles from './version-table.module.css';

type Props = {
	tools: ModelAnalytics['topHarnesses'];
	impact: ModelAnalytics['impact']['tools'];
	prefix: string;
	trendBase: string;
};

export function Harnesses({ tools, impact, prefix, trendBase }: Props) {
	if (!tools.length) return null;
	const last = tools
		.flatMap((tool) => Object.keys(tool.months))
		.sort()
		.at(-1);
	const months = last ? yearEnding(last) : [];
	const peak = Math.max(...tools.map((t) => t.count));
	// A strip of dots keeps both single declarations and several thousand readable.
	const decades = Math.max(1, Math.ceil(Math.log10(peak)));
	const ticks = Array.from({ length: decades + 1 }, (_, i) => 10 ** i);
	const position = (v: number) => `${(100 * Math.log10(v)) / decades}%`;
	const byId = new Map(impact.map((row) => [row.id, row]));
	return (
		<section className="record-section" id="tools" aria-labelledby="tools-heading">
			<h2 id="tools-heading">Harnesses <Define term="harness" /></h2>
			<div className={styles.figure}>
				<table className={styles.versions}>
					<caption className="sr-only">Harnesses by number of listings, publication month and AI h-index</caption>
					<thead>
						<tr>
							<th scope="col">Harness</th>
							{last && (
								<th className={styles.trend} scope="col">
									By month
								</th>
							)}
							<th scope="col" className={styles.usage} aria-label="Listings on a logarithmic scale">
								<div className={styles.axis}>
									{ticks.map((t) => (
										<span key={t} style={{ left: position(t) }}>
											{t >= 1000 ? t / 1000 + 'k' : t}
										</span>
									))}
								</div>
							</th>
							<th scope="col">Listings</th>
							<th scope="col" className={styles.toolDetails}>
								Distinct works
							</th>
							<th scope="col">
								<i>h</i> (all)
								<span className="sr-only"> AI citations</span>
							</th>
							<th scope="col" className={styles.toolDetails}>
								<i>h</i> (independent)
							</th>
						</tr>
					</thead>
					<tbody>
						{tools.map((tool) => {
							const row = byId.get(tool.id);
							const url = modelInfo(tool.id)?.homepage;
							const records = exactLink(tool.id, prefix);
							return (
								<tr key={tool.id}>
									<th scope="row">
										<div className={styles.model}>
											<span className={`ai-color-${rowProvider(tool.id, 'tools')}`}>
												<ProviderLogo provider={rowProvider(tool.id, 'tools')} tool={tool.id} />
											</span>
											{url ? (
												<a href={url} className={styles.project}>
													{tool.label}
													<span aria-hidden="true">↗</span>
												</a>
											) : (
												tool.label
											)}
										</div>
									</th>
									{last && (
										<td className={styles.trend}>
											<UsageBars
												months={months}
												counts={tool.months}
												name={tool.label}
												id={tool.id}
												trendBase={trendBase}
											/>
										</td>
									)}
									<td className={styles.usage}>
										<div className={styles.dots} aria-hidden="true">
											{ticks.map((t) => (
												<span key={t} style={{ left: position(t) }} />
											))}
											<b style={{ left: position(tool.count) }} />
										</div>
									</td>
									<td className={styles.records}>
										{records ? (
											<a href={records} aria-label={`${count(tool.count, 'work')} naming ${tool.label}`}>
												{n(tool.count)}
											</a>
										) : (
											n(tool.count)
										)}
									</td>
									<td className={styles.toolDetails}>{row ? n(row.works) : '—'}</td>
									<td>{row ? n(row.all.h) : '—'}</td>
									<td className={styles.toolDetails}>{row ? n(row.independent.h) : '—'}</td>
								</tr>
							);
						})}
					</tbody>
				</table>
				<p className={styles.toolDetails}>Dots show listings on a logarithmic scale. A work can have several listings.</p>
			</div>
		</section>
	);
}
