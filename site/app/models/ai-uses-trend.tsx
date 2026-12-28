'use client';

import { useState } from 'react';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import type { AiUseId } from '#lib/records/ai-uses.ts';
import { count } from '../activity/format.ts';
import { monthLabel } from '../activity/months.ts';
import { LineChart } from './line-chart.tsx';
import styles from './adoption.module.css';

const USE_COLORS: Record<AiUseId, string> = {
	reasoning: 'google',
	code: 'openai',
	writing: 'anthropic',
	formalization: 'harmonic',
	literature: 'mistral',
};

/** Each reported use of AI month by month, first as a share of the declarations with text. */
export function AiUsesTrendChart({
	uses,
	useMonthly,
}: {
	uses: ModelAnalytics['uses'];
	useMonthly: ModelAnalytics['useMonthly'];
}) {
	const [share, setShare] = useState(true);
	const in2026 = useMonthly.filter((m) => m.ym >= '2026-01' && m.ym <= '2026-12' && m.total > 0);
	const rows = in2026.length >= 2 ? in2026 : useMonthly.filter((m) => m.total > 0).slice(-12);
	if (rows.length < 2 || !uses.length) return null;

	return (
		<div>
			<div className={styles.controls}>
				<span className={styles.note} style={{ margin: 0 }}>
					{in2026.length >= 2 ? 'Monthly share in 2026' : 'Monthly trend'} ({monthLabel(rows[0].ym, true)} – {monthLabel(rows.at(-1)!.ym, true)})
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
			<LineChart
				lines={uses.map((u) => ({
					id: u.id,
					name: u.shortLabel,
					color: USE_COLORS[u.id],
					months: Object.fromEntries(rows.map((r) => [r.ym, r.byUse[u.id] ?? 0])),
				}))}
				months={rows.map((r) => r.ym)}
				totals={Object.fromEntries(rows.map((r) => [r.ym, r.total]))}
				share={share}
				shareCeiling={(peak) => Math.min(100, Math.ceil(peak / 20) * 20 || 100)}
				by="reported AI use"
				totalLabel={(total) => `${count(total, 'declaration')} with text`}
				highlight="Highlight an AI use"
			/>
		</div>
	);
}
