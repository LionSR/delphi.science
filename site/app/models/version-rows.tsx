'use client';

import { Fragment, useState } from 'react';
import { ProviderLogo } from '#app/provider-logos.tsx';
import { source } from '#lib/view.ts';
import type { VersionUsage } from '#lib/records/model-usage.ts';
import { count, n, percent } from '../activity/format.ts';
import { UsageBars } from './usage-bars.tsx';
import { monthLabel } from '../activity/months.ts';
import { rowProvider } from './model-labels.ts';
import styles from './version-table.module.css';

type Row = VersionUsage & { name: string; href?: string };

function Breakdown({ row, months, registries }: { row: Row; months: string[]; registries: string[] }) {
	const dated = Object.values(row.months).reduce((a, b) => a + b, 0);
	const visible = months.map((month) => row.months[month] ?? 0);
	const earlier = dated - visible.reduce((a, b) => a + b, 0);
	return (
		<div className={styles.detail}>
			{months.length > 0 && (
				<dl className={styles.calendar}>
					{months.map((month, i) => (
						<div key={month}>
							<dt>
								<time dateTime={month}>{monthLabel(month)}</time>
							</dt>
							<dd>{n(visible[i])}</dd>
						</div>
					))}
				</dl>
			)}
			<dl className={styles.detailCounts}>
				{earlier > 0 && (
					<div>
						<dt>Earlier</dt>
						<dd>{n(earlier)}</dd>
					</div>
				)}
				{row.count > dated && (
					<div>
						<dt>Undated</dt>
						<dd>{n(row.count - dated)}</dd>
					</div>
				)}
				{registries.map(
					(key) =>
						row.sources[key] && (
							<div key={key}>
								<dt>{source(key).name}</dt>
								<dd>{n(row.sources[key])}</dd>
							</div>
						),
				)}
			</dl>
		</div>
	);
}

export function VersionRows({
	rows,
	covered,
	unit,
	registries,
	months,
	trendBase,
}: {
	rows: Row[];
	covered: number;
	unit: 'citations' | 'works';
	registries: string[];
	months: string[];
	trendBase?: string;
}) {
	const [expanded, setExpanded] = useState('');
	const [all, setAll] = useState(false);
	const columns = registries.length > 1 ? registries.slice(0, registries.length > 4 ? 3 : 4) : [];
	const other = registries.length > 4 ? registries.slice(3) : [];
	const limit = unit === 'works' ? 10 : 6;
	const showMonths = months.length > 0;
	return (
		<>
			<table className={styles.versions}>
				<caption className="sr-only">
					Model versions by number of {unit}. Shares are of the {n(covered)} {unit} with a named version. Expand a row for monthly and source
					counts.
				</caption>
				<thead>
					<tr>
						<th scope="col">Model version</th>
						{showMonths && (
							<th className={styles.trend} scope="col">
								By month
							</th>
						)}
						<th scope="col">{unit === 'citations' ? 'Citations' : 'Works'}</th>
						<th scope="col">Share</th>
						{columns.map((key) => (
							<th scope="col" className={styles.source} key={key}>
								{source(key).name}
							</th>
						))}
						{other.length > 0 && (
							<th scope="col" className={styles.source} title={other.map((key) => source(key).name).join(', ')}>
								Other sources
							</th>
						)}
					</tr>
				</thead>
				<tbody>
					{(all ? rows : rows.slice(0, limit)).map((row) => {
						const ratio = row.count / covered;
						const values = columns.map((key) => row.sources[key] ?? 0);
						if (other.length) values.push(other.reduce((s, key) => s + (row.sources[key] ?? 0), 0));
						const open = expanded === row.id;
						return (
							<Fragment key={row.id}>
								<tr>
									<th scope="row">
										<div className={styles.model}>
											<button
												type="button"
												aria-label={`Monthly and source counts for ${row.name}`}
												aria-expanded={open}
												onClick={() => setExpanded(open ? '' : row.id)}
											>
												<span aria-hidden="true">{open ? '−' : '+'}</span>
											</button>
											<span className={`ai-color-${rowProvider(row.id, 'versions')}`}>
												<ProviderLogo provider={rowProvider(row.id, 'versions')} />
											</span>
											{row.href ? <a href={row.href}>{row.name}</a> : row.name}
										</div>
									</th>
									{showMonths && (
										<td className={styles.trend}>
											<UsageBars
												months={months}
												counts={row.months}
												name={row.name}
												id={row.id}
												trendBase={trendBase}
											/>
										</td>
									)}
									<td>
										<strong>{n(row.count)}</strong>
									</td>
									<td>
										<div className={styles.share}>
											<svg viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true">
												<path stroke="var(--rule)" d="M0 4H100" />
												<path stroke="currentColor" strokeWidth="2" d={`M0 4H${100 * ratio}`} />
												<circle cx={100 * ratio} cy="4" r="2.8" />
											</svg>
											{percent(ratio)}
										</div>
									</td>
									{values.map((v, i) => (
										<td key={i} className={styles.source}>
											{v ? (
												n(v)
											) : (
												<>
													<span aria-hidden="true">·</span>
													<span className="sr-only">0</span>
												</>
											)}
										</td>
									))}
								</tr>
								{open && (
									<tr>
										<td colSpan={3 + Number(showMonths) + values.length}>
											<Breakdown row={row} months={months} registries={registries} />
										</td>
									</tr>
								)}
							</Fragment>
						);
					})}
				</tbody>
			</table>
			{rows.length > limit && (
				<button type="button" className={styles.more} aria-expanded={all} onClick={() => setAll(!all)}>
					{all ? 'Show fewer versions' : `Show ${count(rows.length - limit, 'more version')}`}
				</button>
			)}
		</>
	);
}
