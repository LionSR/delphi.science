'use client';

import { useEffect, useRef, useState, type RefObject } from 'react';
import { count, n, percent } from '../activity/format.ts';
import { monthLabel } from '../activity/months.ts';
import { placeLabels } from '../activity/slopes.ts';
import styles from './adoption.module.css';

/** One line: the works it counts in each month, and its colour, one of the ai-stroke-* and ai-bg-* classes. */
export type Line = { id: string; name: string; color: string; months: Record<string, number> };

/** Rounds `v` up to an axis that is easy to read (1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8 or 10 × 10^k). */
function niceCeiling(v: number): number {
	const safe = Math.max(1, v);
	const magnitude = 10 ** Math.floor(Math.log10(safe));
	const step = [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find((s) => safe <= s * magnitude) ?? 10;
	return Math.ceil(step * magnitude);
}

/** The width at which the drawing is shown, so that its text keeps one size. */
function useSvgWidth(ref: RefObject<SVGSVGElement | null>): number {
	const [width, setWidth] = useState(760);
	useEffect(() => {
		if (!ref.current) return;
		const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
		observer.observe(ref.current);
		return () => observer.disconnect();
	}, [ref]);
	return width;
}

/** Works a month as lines, in numbers or as a share of `totals`, with a readout of one month below. A single line is drawn as bars. */
export function LineChart({
	lines,
	months,
	totals,
	share,
	shareCeiling = () => 100,
	by,
	totalLabel,
	highlight,
	initialFocus = '',
}: {
	lines: Line[];
	months: string[];
	totals: Record<string, number>;
	share: boolean;
	/** The top of the axis for the largest share, when several lines are shown. */
	shareCeiling?: (peak: number) => number;
	/** What the lines stand for, as in "Monthly works by …". */
	by: string;
	totalLabel: (total: number) => string;
	/** What the buttons of the readout do. */
	highlight: string;
	initialFocus?: string;
}) {
	const [chosen, setChosen] = useState(initialFocus);
	const focus = lines.some((line) => line.id === chosen) ? chosen : '';
	// On a direct link start at the latest observed declaration, even for an older or one-off tool.
	const [active, setActive] = useState(() =>
		initialFocus ? months.findLastIndex((m) => lines.some((line) => line.id === initialFocus && line.months[m])) : months.length - 1,
	);
	const svg = useRef<SVGSVGElement>(null);
	const width = useSvgWidth(svg);
	const ym = months[active],
		total = totals[ym] ?? 0;
	const value = (line: Line, month: string) => {
		const v = line.months[month] ?? 0;
		return share && totals[month] ? (100 * v) / totals[month] : v;
	};
	const shareIn = (month: string, works: number) => totals[month] ? percent(works / totals[month]) : '—';
	const peak = Math.max(0, ...lines.flatMap((line) => months.map((m) => value(line, m))));
	const solo = lines.length === 1;
	const max = share ? (solo ? Math.min(100, 10 ** Math.ceil(Math.log10(peak || 1))) : shareCeiling(peak)) : niceCeiling(peak);
	const ticks = [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => (share ? max * f : Math.round(max * f))))];
	const W = Math.max(240, width),
		H = solo ? 172 : W < 500 ? 205 : 258;
	const left = share && max < 1 ? 60 : 47,
		top = 16,
		bottom = H - 32;
	const labelSpace = 32 + Math.max(...lines.map((line) => line.name.length)) * 7.5;
	const labels = !solo && W - labelSpace > 370;
	const right = W - (labels ? labelSpace : 21);
	const spacing = (right - left) / Math.max(1, months.length - 1);
	const x = (i: number) => left + i * spacing;
	const y = (v: number) => bottom - ((bottom - top) * v) / max;
	const valid = (month: string) => !share || totals[month] > 0;
	const last = months.at(-1)!;
	const ends = lines.map((line) => ({ count: value(line, last), label: 0, y: 0 }));
	placeLabels([...ends], max, (100 * 18) / (bottom - top));
	const step = Math.ceil(44 / spacing);
	return (
		<figure className={styles.plot}>
			{months.length > 1 ? (
				<svg
					ref={svg}
					viewBox={`0 0 ${W} ${H}`}
					role="img"
					aria-label={`Monthly ${share ? 'share' : 'works'} by ${by}, ${monthLabel(months[0], true)} to ${monthLabel(last, true)}`}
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
					{lines.map((line, i) => {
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
								className={`trend-series ai-stroke-${line.color}`}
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
												<title>{`${line.name} · ${monthLabel(m, true)} · ${count(line.months[m] ?? 0, 'work')} (${shareIn(m, line.months[m] ?? 0)})`}</title>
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
				<p className="count">All of these works were published in one month.</p>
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
					<span>{totalLabel(total)}</span>
				</div>
				{solo ? (
					<span className={styles.single}>
						<i className={`trend-swatch ai-bg-${lines[0].color}`} aria-hidden="true" />
						{lines[0].name} <strong>{count(lines[0].months[ym] ?? 0, 'work')}</strong>
						{total > 0 && (
							<>
								{' '}
								·{' '}
								{((lines[0].months[ym] ?? 0) / total).toLocaleString('en', {
									style: 'percent',
									maximumSignificantDigits: 3,
								})}
							</>
						)}
					</span>
				) : (
					<div className={styles.values} role="group" aria-label={highlight}>
						{lines.map((line) => {
							const works = line.months[ym] ?? 0;
							const pct = shareIn(ym, works);
							return (
								<button
									type="button"
									key={line.id}
									aria-pressed={focus === line.id}
									onClick={() => setChosen(focus === line.id ? '' : line.id)}
								>
									<span>
										<i className={`trend-swatch ai-bg-${line.color}`} aria-hidden="true" />
										{line.name}
									</span>
									<span>
										<strong>{share ? pct : n(works)}</strong> {share ? n(works) : pct}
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
