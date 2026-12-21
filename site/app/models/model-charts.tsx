'use client';

// Interactive SVG timeline & version-alias quick search for /models.
import { useState, type FormEvent } from 'react';
import { useRouter } from 'next/navigation';
import { AI_FAMILIES, AI_MODELS, providerInfo, resolveModelQuery } from '#lib/records/ai-models.ts';
import { ProviderLogo } from '#app/ai-model-logos.tsx';

/** Version/alias search box backed by the full llm-zoo catalog; resolves aliases like "Opus 5.5" or "Astra 6.3" across all registries. */
export function ModelQuickSearch({ prefix = '' }: { prefix?: string }) {
	const router = useRouter();
	const [value, setValue] = useState('');

	const onSubmit = (e: FormEvent) => {
		e.preventDefault();
		const raw = value.trim().replace(/^(?:model|ai):/i, '').trim();
		if (!raw) return;
		const resolved = resolveModelQuery(raw);
		const token = resolved.kind === 'substring'
			? (raw.includes(' ') ? `model:"${raw}"` : `model:${raw}`)
			: `model:${resolved.id}`;
		const full = [prefix, token].filter(Boolean).join(' ');
		router.push(`/?q=${encodeURIComponent(full)}`);
	};

	return (
		<form className="models-search-bar" onSubmit={onSubmit} role="search" aria-label="Search papers by AI model version or alias">
			<input
				type="search"
				list="llm-zoo-model-options"
				value={value}
				onChange={(e) => setValue(e.target.value)}
				placeholder='Jump to any model, version, or alias across all registries (e.g. Opus 5.5, Astra 6.3, GPT-6, Gemini 4 Neon, GLM-5.4, Codex)'
				aria-label="Model version, family, or alias"
			/>
			<datalist id="llm-zoo-model-options">
				{AI_FAMILIES.map((f) => (
					<option key={`fam-${f.id}`} value={f.label} />
				))}
				{AI_MODELS.filter((m) => m.version || m.kind === 'harness').map((m) => (
					<option key={m.id} value={m.label} />
				))}
			</datalist>
			<button type="submit">Search model</button>
		</form>
	);
}

export type MonthlyPoint = {
	ym: string;
	total: number;
	byProvider: Record<string, number>;
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;

function shortMonth(ym: string, index: number): string {
	const [y, m] = ym.split('-').map(Number);
	const mon = MONTHS[(m ?? 1) - 1] ?? ym;
	return index === 0 || m === 1 ? `${mon} ’${String(y).slice(-2)}` : mon;
}

function fullMonth(ym: string): string {
	const [y, m] = ym.split('-').map(Number);
	return `${MONTHS[(m ?? 1) - 1] ?? ym} ${y}`;
}

const fmt = (n: number) => n.toLocaleString('en');

export function MonthlyTrendChart({
	monthly,
	series,
}: {
	monthly: MonthlyPoint[];
	series: string[];
}) {
	const [mode, setMode] = useState<'count' | 'share'>('count');
	const [focusLab, setFocusLab] = useState<string | null>(null);
	const [activeIdx, setActiveIdx] = useState<number>(Math.max(0, monthly.length - 1));

	if (monthly.length < 2 || !series.length) {
		return <p className="count">Not enough dated monthly data for a timeline under this filter.</p>;
	}

	const W = 760;
	const H = 260;
	const padL = 46;
	const padR = 18;
	const padT = 16;
	const padB = 34;
	const innerW = W - padL - padR;
	const innerH = H - padT - padB;

	const valueOf = (pt: MonthlyPoint, lab: string): number => {
		const c = pt.byProvider[lab] ?? 0;
		if (mode === 'count') return c;
		return pt.total > 0 ? (c / pt.total) * 100 : 0;
	};

	const rawMax = mode === 'share'
		? 100
		: Math.max(
			1,
			...monthly.flatMap((pt) => series.map((lab) => valueOf(pt, lab))),
		);
	// Clean 4-interval ceiling so Y-axis ticks are always crisp round numbers (e.g. 0, 1000, 2000, 3000, 4000).
	const niceCeiling = (v: number): number => {
		const rawStep = Math.max(1, v) / 4;
		const mag = 10 ** Math.floor(Math.log10(rawStep));
		const norm = rawStep / mag;
		const step = norm <= 1 ? mag : norm <= 2 ? 2 * mag : norm <= 2.5 ? 2.5 * mag : norm <= 5 ? 5 * mag : 10 * mag;
		return Math.round(step * 4);
	};
	const niceMax = mode === 'share' ? 100 : niceCeiling(rawMax);

	const xOf = (i: number) => padL + (monthly.length === 1 ? innerW / 2 : (i / (monthly.length - 1)) * innerW);
	const yOf = (v: number) => padT + innerH - (Math.min(v, niceMax) / niceMax) * innerH;

	const ticks = [0, 0.25, 0.5, 0.75, 1].map((frac) => Math.round(niceMax * frac));
	const clampedIdx = Math.min(Math.max(activeIdx, 0), monthly.length - 1);
	const activePoint = monthly[clampedIdx];

	return (
		<div className="trend-panel">
			<div className="trend-toolbar">
				<div className="trend-legend" role="group" aria-label="Highlight an AI lab">
					{series.map((lab) => {
						const info = providerInfo(lab);
						const selected = focusLab === lab;
						const dimmed = focusLab !== null && !selected;
						return (
							<button
								key={lab}
								type="button"
								className={`trend-legend-btn${selected ? ' is-selected' : ''}${dimmed ? ' is-dimmed' : ''}`}
								aria-pressed={selected}
								onClick={() => setFocusLab(selected ? null : lab)}
							>
								<span className={`ai-color-${lab}`}><ProviderLogo provider={lab} size={14} /></span>
								<span>{info.name}</span>
							</button>
						);
					})}
				</div>
				<div className="trend-mode" role="group" aria-label="Chart y-axis scale">
					<button
						type="button"
						className={mode === 'count' ? 'is-active' : undefined}
						aria-pressed={mode === 'count'}
						onClick={() => setMode('count')}
					>
						Papers
					</button>
					<button
						type="button"
						className={mode === 'share' ? 'is-active' : undefined}
						aria-pressed={mode === 'share'}
						onClick={() => setMode('share')}
					>
						Share %
					</button>
				</div>
			</div>

			<figure className="trend-chart">
				<svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Monthly AI lab adoption trend">
					{/* Horizontal gridlines & Y ticks */}
					{ticks.map((t) => {
						const y = yOf(t);
						return (
							<g key={t}>
								<line x1={padL} y1={y} x2={W - padR} y2={y} className="trend-grid" />
								<text x={padL - 8} y={y + 3.5} textAnchor="end" className="trend-axis-label">
									{mode === 'share' ? `${t}%` : fmt(t)}
								</text>
							</g>
						);
					})}

					{/* Active month vertical guide */}
					<line
						x1={xOf(clampedIdx)}
						y1={padT}
						x2={xOf(clampedIdx)}
						y2={padT + innerH}
						className="trend-guide"
					/>

					{/* Series lines */}
					{series.map((lab) => {
						const pts = monthly.map((pt, i) => `${xOf(i).toFixed(1)},${yOf(valueOf(pt, lab)).toFixed(1)}`);
						const pathD = `M ${pts.join(' L ')}`;
						const dimmed = focusLab !== null && focusLab !== lab;
						const highlighted = focusLab === lab;
						return (
							<g key={lab} className={`trend-series ai-stroke-${lab}${dimmed ? ' is-dimmed' : ''}${highlighted ? ' is-highlighted' : ''}`}>
								<path d={pathD} fill="none" stroke="currentColor" strokeWidth={highlighted ? 2.75 : 2.1} strokeLinejoin="round" strokeLinecap="round" />
								{monthly.map((pt, i) => (
									<circle
										key={pt.ym}
										cx={xOf(i)}
										cy={yOf(valueOf(pt, lab))}
										r={i === clampedIdx ? 4.2 : 2.4}
										fill="currentColor"
										className="trend-dot"
									/>
								))}
							</g>
						);
					})}

					{/* X-axis labels & wide hover/click columns */}
					{monthly.map((pt, i) => {
						const step = monthly.length > 14 ? 2 : 1;
						const showLabel = i % step === 0 || i === monthly.length - 1;
						const colW = innerW / Math.max(1, monthly.length - 1);
						return (
							<g key={pt.ym}>
								{showLabel && (
									<text x={xOf(i)} y={H - 10} textAnchor="middle" className={`trend-axis-label${i === clampedIdx ? ' is-active' : ''}`}>
										{shortMonth(pt.ym, i)}
									</text>
								)}
								<rect
									x={Math.max(padL, xOf(i) - colW / 2)}
									y={padT}
									width={colW}
									height={innerH + padB}
									fill="transparent"
									className="trend-hit"
									onMouseEnter={() => setActiveIdx(i)}
									onClick={() => setActiveIdx(i)}
								/>
							</g>
						);
					})}
				</svg>

				{/* Live readout bar for the hovered / selected month */}
				<figcaption className="trend-readout" aria-live="polite">
					<strong>{fullMonth(activePoint.ym)}</strong>
					<span className="trend-readout-total">{fmt(activePoint.total)} {activePoint.total === 1 ? 'paper' : 'papers'}</span>
					<span className="trend-readout-items">
						{series.map((lab) => {
							const info = providerInfo(lab);
							const count = activePoint.byProvider[lab] ?? 0;
							const pct = activePoint.total > 0 ? Math.round((count / activePoint.total) * 100) : 0;
							return (
								<span key={lab} className={`trend-readout-chip${focusLab === lab ? ' is-selected' : ''}`}>
									<span className={`trend-swatch ai-bg-${lab}`} aria-hidden="true" />
									<span>{info.short}:</span>
									<strong>{mode === 'share' ? `${pct}%` : fmt(count)}</strong>
									{mode === 'count' && count > 0 && <span className="trend-readout-pct">({pct}%)</span>}
								</span>
							);
						})}
					</span>
				</figcaption>
			</figure>
		</div>
	);
}
