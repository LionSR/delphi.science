'use client';

import { useEffect, useRef, useState } from 'react';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import type { AiUseId } from '#lib/records/ai-uses.ts';
import { count, n, percent } from '../activity/format.ts';
import { monthLabel } from '../activity/months.ts';
import { placeLabels } from '../activity/slopes.ts';
import styles from './adoption.module.css';

const USE_COLORS: Record<AiUseId, string> = {
	reasoning: 'google',
	code: 'openai',
	writing: 'anthropic',
	formalization: 'harmonic',
	literature: 'mistral',
};

function ceiling(v: number) {
	const magnitude = 10 ** Math.floor(Math.log10(Math.max(1, v)));
	const step = [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find((s) => v <= s * magnitude) ?? 10;
	return Math.ceil(step * magnitude);
}

/** Monthly share / count trend chart for the 5 reported AI use categories (defaulting to 2026 monthly share). */
export function AiUsesTrendChart({
	uses,
	useMonthly,
}: {
	uses: ModelAnalytics['uses'];
	useMonthly: ModelAnalytics['useMonthly'];
}) {
	const in2026 = useMonthly.filter((m) => m.ym >= '2026-01' && m.ym <= '2026-12' && m.total > 0);
	const rows = in2026.length >= 2 ? in2026 : useMonthly.filter((m) => m.total > 0).slice(-12);
	const [share, setShare] = useState(true);
	const [focus, setFocus] = useState('');
	const [active, setActive] = useState(() => Math.max(0, rows.length - 1));
	const svg = useRef<SVGSVGElement>(null);
	const [width, setWidth] = useState(760);

	useEffect(() => {
		if (!svg.current) return;
		const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
		observer.observe(svg.current);
		return () => observer.disconnect();
	}, []);

	if (rows.length < 2 || !uses.length) return null;

	const idx = Math.min(active, rows.length - 1);
	const current = rows[idx];
	const months = rows.map((r) => r.ym);
	const totals = Object.fromEntries(rows.map((r) => [r.ym, r.total]));
	const valueOf = (id: AiUseId, ym: string) => {
		const row = rows.find((r) => r.ym === ym);
		const v = row?.byUse[id] ?? 0;
		return share && row?.total ? (100 * v) / row.total : v;
	};
	const peak = Math.max(1, ...uses.flatMap((u) => months.map((m) => valueOf(u.id, m))));
	const max = share ? Math.min(100, Math.ceil(peak / 20) * 20 || 100) : ceiling(peak);
	const ticks = [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(max * f)))];

	const W = Math.max(240, width);
	const H = W < 500 ? 205 : 248;
	const left = 47;
	const top = 16;
	const bottom = H - 32;
	const labelSpace = 32 + Math.max(...uses.map((u) => u.shortLabel.length)) * 7.5;
	const showLabels = W - labelSpace > 360;
	const right = W - (showLabels ? labelSpace : 21);
	const spacing = (right - left) / Math.max(1, months.length - 1);
	const x = (i: number) => left + i * spacing;
	const y = (v: number) => bottom - ((bottom - top) * v) / max;

	const lastYm = months.at(-1)!;
	const ends = uses.map((u) => ({ count: valueOf(u.id, lastYm), label: 0, y: 0 }));
	placeLabels([...ends], max, (100 * 18) / (bottom - top));
	const step = Math.ceil(44 / spacing);

	return (
		<div>
			<div className={styles.controls}>
				<span className={styles.note} style={{ margin: 0 }}>
					{in2026.length >= 2 ? 'Monthly share in 2026' : 'Monthly trend'} ({monthLabel(months[0], true)} – {monthLabel(lastYm, true)})
				</span>
				<div role="group" aria-label="AI use trend scale">
					<button type="button" aria-pressed={share} onClick={() => setShare(true)}>
						Share
					</button>
					<button type="button" aria-pressed={!share} onClick={() => setShare(false)}>
						Works
					</button>
				</div>
			</div>
			<figure className={styles.plot}>
				<svg
					ref={svg}
					viewBox={`0 0 ${W} ${H}`}
					role="img"
					aria-label={`Monthly ${share ? 'share' : 'works'} by reported AI use, ${monthLabel(months[0], true)} to ${monthLabel(lastYm, true)}`}
				>
					{ticks.map((t) => (
						<g key={t}>
							<line x1={left} y1={y(t)} x2={right} y2={y(t)} className={styles.grid} />
							<text x={left - 8} y={y(t) + 4} textAnchor="end">
								{share ? `${t}%` : n(t)}
							</text>
						</g>
					))}
					<line x1={x(idx)} y1={top} x2={x(idx)} y2={bottom} className={styles.guide} />
					{uses.map((u, i) => {
						const color = USE_COLORS[u.id];
						const d = months
							.map((m, j) => `${j === 0 ? 'M' : 'L'}${x(j).toFixed(1)},${y(valueOf(u.id, m)).toFixed(1)}`)
							.join(' ');
						const labelY = top + (ends[i].label * (bottom - top)) / 100;
						const dimmed = Boolean(focus && focus !== u.id);
						return (
							<g key={u.id} className={`trend-series ai-stroke-${color}`} opacity={dimmed ? 0.17 : 1}>
								<path d={d} fill="none" stroke="currentColor" strokeWidth={focus === u.id ? 2.7 : 1.85} strokeLinejoin="round" />
								{months.map((m, j) => {
									const v = rows[j].byUse[u.id] ?? 0;
									const pct = totals[m] ? percent(v / totals[m]) : '—';
									return (
										<circle key={m} fill="currentColor" cx={x(j)} cy={y(valueOf(u.id, m))} r={j === idx ? 3.9 : 2.2}>
											<title>{`${u.label} · ${monthLabel(m, true)} · ${pct} (${count(v, 'work')})`}</title>
										</circle>
									);
								})}
								{showLabels && (
									<>
										<path d={`M${right + 4} ${y(ends[i].count)} L${right + 21} ${labelY}`} stroke="currentColor" opacity=".8" />
										<text x={right + 25} y={labelY + 4} className={styles.endpoint}>
											{u.shortLabel}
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
									<text x={x(i)} y={H - 9} textAnchor="middle" className={i === idx ? styles.active : undefined}>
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
				<figcaption className="trend-readout" aria-live="polite">
					<div className="trend-month">
						<button type="button" aria-label="Previous month" onClick={() => setActive(idx - 1)} disabled={idx <= 0}>
							←
						</button>
						<strong>{monthLabel(current.ym, true)}</strong>
						<button type="button" aria-label="Next month" onClick={() => setActive(idx + 1)} disabled={idx >= rows.length - 1}>
							→
						</button>
						<span>{count(current.total, 'declaration')} with text</span>
					</div>
					<div className={styles.values} role="group" aria-label="Highlight an AI use">
						{uses.map((u) => {
							const v = current.byUse[u.id] ?? 0;
							const pct = current.total ? percent(v / current.total) : '—';
							return (
								<button
									type="button"
									key={u.id}
									aria-pressed={focus === u.id}
									onClick={() => setFocus(focus === u.id ? '' : u.id)}
								>
									<span>
										<i className={`trend-swatch ai-bg-${USE_COLORS[u.id]}`} aria-hidden="true" />
										{u.shortLabel}
									</span>
									<span>
										<strong>{share ? pct : n(v)}</strong> {share ? n(v) : pct}
									</span>
								</button>
							);
						})}
					</div>
				</figcaption>
			</figure>
		</div>
	);
}
