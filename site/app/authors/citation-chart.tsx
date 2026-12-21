'use client';

import { useState } from 'react';
import { count, n } from '../activity/format.ts';
import { monthLabel, yearEnding } from '../activity/months.ts';
import styles from './citation-chart.module.css';

type Registry = { key: string; name: string; href: string; total: number; months: Record<string, number> };
type Props = {
	monthly: Record<string, number>;
	total: number;
	registries: Registry[];
	active: string;
	allHref: string;
	current: string;
};

function RegistryLinks({ registries, active, allHref }: Pick<Props, 'registries' | 'active' | 'allHref'>) {
	if (!registries.length) return null;
	return (
		<nav className="author-source-filter" aria-label="Filter by citing source">
			<a className="pill" href={allHref} aria-current={!active ? 'page' : undefined}>
				All sources
			</a>
			{registries.map((row) => (
				<a key={row.key} className="pill" href={row.href} aria-current={active === row.key ? 'page' : undefined}>
					{row.name} <span className="n">{n(row.total)}</span>
				</a>
			))}
		</nav>
	);
}

function Reading({
	month,
	total,
	registries,
	current,
	highlight,
}: {
	month: string;
	total: number;
	registries: Registry[];
	current: string;
	highlight: string;
}) {
	const leaders = registries.filter((row) => row.months[month]).sort((a, b) => b.months[month] - a.months[month]);
	const row = registries.find((row) => row.key === highlight) ?? leaders[0];
	const shared = !highlight && leaders.length > 1 && leaders[1].months[month] === row.months[month];
	return (
		<div className={styles.reading} aria-hidden="true">
			<time dateTime={month}>
				{monthLabel(month, true)}
				{month === current && ' so far'}
			</time>
			{!total ? (
				'No citations'
			) : shared ? (
				`${n(total)} citations from ${leaders.length} registries`
			) : (
				<span>
					<b>{n(row.months[month] ?? 0)}</b>{' '}
					{row.months[month] === total ? (total === 1 ? 'citation' : 'citations') : `of ${n(total)}`}
					<br />
					from {row.name}
				</span>
			)}
		</div>
	);
}

// A shared unit square keeps very small fractions visible without inflating the segment heights.
function Stack({ parts, month, max, highlight }: { parts: Registry[]; month: string; max: number; highlight: string }) {
	let y = 1;
	const segments = parts.map((row) => {
		const height = row.months[month] / max;
		y -= height;
		return (
			<rect
				key={row.key}
				data-registry={row.key}
				data-faint={(highlight && highlight !== row.key) || undefined}
				x={0}
				y={y}
				width={1}
				height={height}
			/>
		);
	});
	return (
		<span className={styles.track} aria-hidden="true">
			<svg viewBox="0 0 1 1" preserveAspectRatio="none">
				<g>{segments}</g>
			</svg>
		</span>
	);
}

export function CitationChart({ monthly, total, registries, active, allHref, current }: Props) {
	const [selected, select] = useState('');
	const [highlight, setHighlight] = useState('');
	const dated = Object.keys(monthly).sort();
	const last = dated.at(-1);
	const links = <RegistryLinks registries={registries} active={active} allHref={allHref} />;
	if (!last)
		return (
			<>
				{total ? <p className="count">No citation dates available.</p> : null}
				{links}
			</>
		);
	const months = yearEnding(last).filter((key) => key >= dated[0]);
	const focus = months.includes(selected) ? selected : last;
	const visible = active ? registries.filter((r) => r.key === active) : registries;
	const split = visible.length > 1;
	const max = Math.max(...months.map((key) => monthly[key] ?? 0));
	const allDated = Object.values(monthly).reduce((sum, v) => sum + v, 0);
	const earlier = allDated - months.reduce((sum, key) => sum + (monthly[key] ?? 0), 0);
	const undated = total - allDated;
	const compact = months.length === 1;
	const label = (key: string) => monthLabel(key) + (key === months[0] || key.endsWith('-01') ? ` ’${key.slice(2, 4)}` : '');
	return (
		<>
			<figure className={styles.chart} data-split={split || undefined} data-single={compact || undefined}>
				{(!compact || split) && (
					<div className={styles.plot}>
						{split && !compact && (
							<Reading
								month={focus}
								total={monthly[focus] ?? 0}
								registries={visible}
								current={current}
								highlight={highlight}
							/>
						)}
						<ul className={styles.bars} aria-label="Citations by month">
							{months.map((month) => {
								const value = monthly[month] ?? 0;
								const parts = visible.filter((r) => r.months[month]);
								const description = [
									`${label(month)} ${count(value, 'citation')}`,
									...parts.map((r) => `${r.name} ${n(r.months[month])}`),
								].join(' · ');
								const bar = (
									<>
										<time dateTime={month}>{label(month)}</time> <span className={styles.value}>{n(value)}</span>
										<Stack parts={parts} month={month} max={max} highlight={highlight} />
									</>
								);
								return (
									<li
										key={month}
										aria-current={month === current ? 'date' : undefined}
										title={split ? undefined : description}
									>
										{split && !compact ? (
											<button
												type="button"
												className={styles.bar}
												aria-label={description}
												aria-pressed={month === focus}
												onClick={() => select(month)}
												onFocus={() => select(month)}
												onPointerEnter={(event) => {
													if (event.pointerType === 'mouse') select(month);
												}}
											>
												{bar}
											</button>
										) : (
											<div className={styles.bar}>{bar}</div>
										)}
									</li>
								);
							})}
						</ul>
					</div>
				)}
				{split && !compact && <p className={styles.hint}>Select a month to compare registries.</p>}
				{split && (
					<table className={styles.breakdown}>
						<caption className="sr-only">
							Citations by month and citing registry. Choose a registry to filter the profile.
						</caption>
						<thead>
							<tr>
								<th scope="col">Citing registry</th>
								<th scope="col">Total</th>
								{months.map((key) => (
									<th key={key} scope="col" data-selected={key === focus || undefined}>
										<time dateTime={key}>{label(key)}</time>
									</th>
								))}
							</tr>
						</thead>
						<tbody>
							{visible.map((row) => (
								<tr
									key={row.key}
									onPointerEnter={() => setHighlight(row.key)}
									onPointerLeave={() => setHighlight('')}
									onFocus={() => setHighlight(row.key)}
									onBlur={() => setHighlight('')}
								>
									<th scope="row">
										<a href={row.href} title={`Filter to citations from ${row.name}`}>
											<span data-registry={row.key} aria-hidden="true" />
											{row.name}
										</a>
									</th>
									<td>{n(row.total)}</td>
									{months.map((key) => (
										<td key={key} data-selected={key === focus || undefined}>
											{row.months[key] ? (
												n(row.months[key])
											) : (
												<>
													<span className={styles.zero} aria-hidden="true">
														·
													</span>
													<span className="sr-only">0</span>
												</>
											)}
										</td>
									))}
								</tr>
							))}
						</tbody>
					</table>
				)}
				<figcaption>
					<span>
						{compact ? (
							<>
								{count(monthly[last], 'citation')} in <time dateTime={last}>{monthLabel(last, true)}</time>
								{last === current && ' so far'}
							</>
						) : (
							<>Citations by month{months.includes(current) && ` · ${monthLabel(current)} in progress`}</>
						)}
						{earlier > 0 && ` · ${n(earlier)} earlier`}
						{undated > 0 && ` · ${n(undated)} undated`}
					</span>
					<a href="/activity#citations">Delphi citation network</a>
				</figcaption>
			</figure>
			{!split && links}
		</>
	);
}
