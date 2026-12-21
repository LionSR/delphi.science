'use client';

import { useEffect, useRef, useState } from 'react';
import { count, n, percent } from '../activity/format.ts';
import { monthLabel } from '../activity/months.ts';
import { placeLabels } from '../activity/slopes.ts';
import { adoptionSeries, adoptionWindow, trendEnd, type AdoptionData, type Layer } from './adoption.ts';
import { familyName } from './model-labels.ts';
import styles from './adoption.module.css';

const layers = { versions: 'Versions', providers: 'Providers', tools: 'Tools' };
const palette = ['google', 'anthropic', 'openai', 'harmonic', 'minimax'];

function ceiling(v: number) {
	const magnitude = 10 ** Math.floor(Math.log10(v));
	const step = [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find((s) => v <= s * magnitude) ?? 10;
	return Math.ceil(step * magnitude);
}

export function AdoptionChart({ current, initialTrend = '', ...data }: AdoptionData & { current: string; initialTrend?: string }) {
	const families = Object.keys(data.versionMonths)
		.filter(Boolean)
		.sort((a, b) => familyName(a).localeCompare(familyName(b), 'en'));
	const available = (Object.keys(layers) as Layer[]).filter((layer) => adoptionSeries(data, layer, '').lines.length > 0);
	const [selection, setSelection] = useState<Layer>(data.tools.some((t) => t.id === initialTrend) ? 'tools' : available[0]);
	const layer = available.includes(selection) ? selection : available[0];
	const [group, setGroup] = useState('');
	const family = layer === 'versions' && families.includes(group) ? group : '';
	const [include, setInclude] = useState(initialTrend);
	const [compare, setCompare] = useState(false);
	const [end, setEnd] = useState(() => trendEnd(data, initialTrend));
	const [share, setShare] = useState(false);
	if (!layer)
		return (
			<section className="record-section" id="adoption">
				<h2>Adoption over time</h2>
				<p>No dated declarations for this selection.</p>
			</section>
		);
	const dataSet = adoptionSeries(data, layer, family);
	const plot = adoptionWindow(dataSet, end, include, compare);
	const { series, dates, last, ranked } = plot;
	const lookUp = layer === 'versions' ? 'version' : layer === 'providers' ? 'provider' : 'tool';
	const chosen = series.some((line) => line.id === include) ? include : '';
	const denominator =
		layer === 'versions' ? (family ? 'a specific ' + familyName(family) + ' version' : 'a specific model version') : 'AI';
	function reset() {
		setInclude('');
		setCompare(false);
		setEnd('');
	}

	return (
		<section className="record-section" id="adoption" aria-labelledby="timeline-heading">
			<h2 id="timeline-heading">Adoption over time</h2>
			<p className="count">
				By publication or creation month. A later revision can acknowledge a newer model.
				{last === current && <> {monthLabel(current, true)} is in progress.</>}
			</p>
			<div className={styles.controls}>
				<div role="group" aria-label="Compare declarations by">
					{available.map((key) => (
						<button
							type="button"
							key={key}
							aria-pressed={key === layer}
							onClick={() => {
								setSelection(key);
								reset();
							}}
						>
							{layers[key]}
						</button>
					))}
				</div>
				{layer === 'versions' && families.length > 1 && (
					<select
						value={family}
						aria-label="Model family"
						onChange={(e) => {
							setGroup(e.target.value);
							reset();
						}}
					>
						<option value="">All families</option>
						{families.map((f) => (
							<option key={f} value={f}>
								{familyName(f)}
							</option>
						))}
					</select>
				)}
				{ranked.length > 1 && (
					<select
						aria-label={'Choose a ' + lookUp}
						value={chosen}
						onChange={(e) => {
							setInclude(e.target.value);
							setCompare(false);
						}}
					>
						<option value="">{ranked.length > 5 ? 'Top five' : 'All ' + layers[layer].toLowerCase()}</option>
						{ranked.map((line) => (
							<option key={line.id} value={line.id}>
								{line.name}
							</option>
						))}
					</select>
				)}
				{chosen && ranked.length > 1 && (
					<button type="button" aria-pressed={compare} onClick={() => setCompare(!compare)}>
						{compare ? 'Show alone' : 'Compare'}
					</button>
				)}
				{dates.length > 1 && (
					<label>
						To{' '}
						<select
							aria-label="Last month"
							value={last}
							onChange={(e) => {
								setEnd(e.target.value);
								setInclude('');
							}}
						>
							{[...dates].reverse().map((ym) => (
								<option key={ym} value={ym}>
									{monthLabel(ym, true)}
								</option>
							))}
						</select>
					</label>
				)}
				<div role="group" aria-label="Chart y-axis scale">
					<button type="button" aria-pressed={!share} onClick={() => setShare(false)}>
						Records
					</button>
					<button type="button" aria-pressed={share} onClick={() => setShare(true)}>
						Share %
					</button>
				</div>
			</div>
			{series.length > 0 ? (
				<Timeline
					key={[layer, family, last, chosen].join('/')}
					plot={plot}
					totals={dataSet.totals}
					layer={layer}
					share={share}
					initialFocus={chosen}
				/>
			) : (
				<p className="count">No dated {lookUp} declarations in this period.</p>
			)}
			<p className={styles.note}>
				Shares use each month’s records naming {denominator}. A record can name several {layers[layer].toLowerCase()}.
				{series.length > 1 && <> Select a name to trace its line.</>}
			</p>
		</section>
	);
}

type Plot = ReturnType<typeof adoptionWindow>;

function Timeline({
	plot,
	totals,
	layer,
	share,
	initialFocus,
}: {
	plot: Plot;
	totals: Record<string, number>;
	layer: Layer;
	share: boolean;
	initialFocus: string;
}) {
	const { series, months } = plot;
	const [highlight, setHighlight] = useState(initialFocus);
	const focus = series.some((s) => s.id === highlight) ? highlight : '';
	// On a direct link start at the latest observed declaration, even for an older or one-off tool.
	const [active, setActive] = useState(() =>
		initialFocus ? months.findLastIndex((m) => series.some((s) => s.id === initialFocus && s.months[m])) : months.length - 1,
	);
	const svg = useRef<SVGSVGElement>(null);
	const [width, setWidth] = useState(760);
	useEffect(() => {
		if (!svg.current) return;
		const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
		observer.observe(svg.current);
		return () => observer.disconnect();
	}, []);
	const ym = months[active],
		total = totals[ym] ?? 0;
	const color = (i: number) => (layer === 'providers' ? series[i].id : palette[i]);
	const value = (line: Plot['series'][number], month: string) => {
		const v = line.months[month] ?? 0;
		return share && totals[month] ? (100 * v) / totals[month] : v;
	};
	const peak = Math.max(0, ...series.flatMap((line) => months.map((m) => value(line, m))));
	const solo = series.length === 1;
	const max = share ? (solo ? Math.min(100, 10 ** Math.ceil(Math.log10(peak || 1))) : 100) : ceiling(Math.max(1, peak));
	const ticks = [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => (share ? max * f : Math.round(max * f))))];
	const W = Math.max(240, width),
		H = solo ? 172 : W < 500 ? 205 : 258;
	const left = share && max < 1 ? 60 : 47,
		top = 16,
		bottom = H - 32;
	const labelSpace = 32 + Math.max(...series.map((s) => s.name.length)) * 7.5;
	const labels = !solo && W - labelSpace > 370;
	const right = W - (labels ? labelSpace : 21);
	const spacing = (right - left) / Math.max(1, months.length - 1);
	const x = (i: number) => left + i * spacing;
	const y = (v: number) => bottom - ((bottom - top) * v) / max;
	const valid = (month: string) => !share || totals[month] > 0;
	const last = months.at(-1)!;
	const ends = series.map((s) => ({ count: value(s, last), label: 0, y: 0 }));
	placeLabels([...ends], max, (100 * 18) / (bottom - top));
	const step = Math.ceil(44 / spacing);
	return (
		<figure className={styles.plot}>
			{months.length > 1 ? (
				<svg
					ref={svg}
					viewBox={`0 0 ${W} ${H}`}
					role="img"
					aria-label={`Monthly ${share ? 'share' : 'records'} by ${layers[layer].toLowerCase()}, ${monthLabel(months[0], true)} to ${monthLabel(last, true)}`}
				>
					{ticks.map((t) => (
						<g key={t}>
							<line x1={left} y1={y(t)} x2={right} y2={y(t)} className={styles.grid} />
							<text x={left - 8} y={y(t) + 4} textAnchor="end">
								{share ? Number(t.toPrecision(4)) + '%' : n(t)}
							</text>
						</g>
					))}
					<line x1={x(active)} y1={top} x2={x(active)} y2={bottom} className={styles.guide} />
					{series.map((line, i) => {
						const path = months
							.map((m, j) => {
								if (!valid(m)) return '';
								const cmd = !j || !valid(months[j - 1]) ? 'M' : 'L';
								const point = x(j).toFixed(1) + ',' + y(value(line, m)).toFixed(1);
								return solo ? 'M' + point + 'V' + bottom : cmd + point;
							})
							.join(' ');
						const labelY = top + (ends[i].label * (bottom - top)) / 100;
						return (
							<g
								key={line.id}
								className={`trend-series ai-stroke-${color(i)}`}
								opacity={focus && focus !== line.id ? 0.17 : 1}
							>
								<path
									d={path}
									fill="none"
									stroke="currentColor"
									strokeWidth={solo ? 1.6 : focus === line.id ? 2.7 : 1.75}
									strokeLinejoin="round"
								/>
								{months.map(
									(m, j) =>
										valid(m) && (
											<circle
												key={m}
												fill="currentColor"
												cx={x(j)}
												cy={y(value(line, m))}
												r={j === active ? 3.9 : 2.1}
											>
												<title>{`${line.name} · ${monthLabel(m, true)} · ${count(line.months[m] ?? 0, 'record')}`}</title>
											</circle>
										),
								)}
								{labels && valid(last) && (
									<>
										<path
											d={`M${right + 4} ${y(ends[i].count)} L${right + 21} ${labelY}`}
											stroke="currentColor"
											opacity=".8"
										/>
										<text x={right + 25} y={labelY + 4} className={styles.endpoint}>
											{line.name}
										</text>
									</>
								)}
							</g>
						);
					})}
					{months.map((m, i) => {
						const tick = (i % step === 0 && months.length - 1 - i >= step) || i === months.length - 1;
						return (
							<g key={m}>
								{tick && (
									<text x={x(i)} y={H - 9} textAnchor="middle" className={i === active ? styles.active : undefined}>
										{monthLabel(m)}
										{!i ? ' ’' + m.slice(2, 4) : ''}
									</text>
								)}
								<rect
									x={x(i) - (i ? spacing / 2 : 8)}
									y={top}
									width={i && i < months.length - 1 ? spacing : spacing / 2 + 8}
									height={bottom - top + 29}
									fill="transparent"
									className="trend-hit"
									onMouseEnter={() => setActive(i)}
									onClick={() => setActive(i)}
								/>
							</g>
						);
					})}
				</svg>
			) : (
				<p className="count">Only one publication month is available.</p>
			)}
			<figcaption className="trend-readout" aria-live="polite">
				<div className="trend-month">
					<button type="button" aria-label="Previous month" onClick={() => setActive(active - 1)} disabled={!active}>
						←
					</button>
					<strong>{monthLabel(ym, true)}</strong>
					<button
						type="button"
						aria-label="Next month"
						onClick={() => setActive(active + 1)}
						disabled={active === months.length - 1}
					>
						→
					</button>
					<span>
						{count(total, 'record')} {layer === 'versions' ? 'with a version' : 'naming AI'}
					</span>
				</div>
				{solo ? (
					<span className={styles.single}>
						<i className={`trend-swatch ai-bg-${color(0)}`} aria-hidden="true" />
						{series[0].name} <strong>{count(series[0].months[ym] ?? 0, 'record')}</strong>
						{total > 0 && (
							<>
								{' '}
								·{' '}
								{((series[0].months[ym] ?? 0) / total).toLocaleString('en', {
									style: 'percent',
									maximumSignificantDigits: 3,
								})}
							</>
						)}
					</span>
				) : (
					<div className={styles.values} role="group" aria-label="Highlight a series">
						{series.map((s, i) => {
							const value = s.months[ym] ?? 0;
							const pct = total ? percent(value / total) : '—';
							return (
								<button
									type="button"
									key={s.id}
									aria-pressed={focus === s.id}
									onClick={() => setHighlight(focus === s.id ? '' : s.id)}
								>
									<span>
										<i className={`trend-swatch ai-bg-${color(i)}`} aria-hidden="true" />
										{s.name}
									</span>
									<span>
										<strong>{share ? pct : n(value)}</strong> {share ? n(value) : pct}
									</span>
								</button>
							);
						})}
					</div>
				)}
			</figcaption>
		</figure>
	);
}
