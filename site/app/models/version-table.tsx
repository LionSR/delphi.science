import type { VersionUsage } from '#lib/records/model-usage.ts';
import { modelInfo, resolveModelQuery } from '#lib/records/ai-models-catalog.ts';
import { count, n } from '../activity/format.ts';
import { monthLabel, yearEnding } from '../activity/months.ts';
import { VersionRows } from './version-rows.tsx';
import styles from './version-table.module.css';

type Props = {
	versions: VersionUsage[];
	covered: number;
	unit: 'works' | 'citations';
	prefix?: string;
	trendBase?: string;
};

export function exactLink(id: string, prefix?: string) {
	if (prefix === undefined) return;
	const target = resolveModelQuery(id);
	// A term like GPT-5 searches the entire family. Only link exact matches.
	if (target.kind !== 'model' || target.id !== id) return;
	return `/?q=${encodeURIComponent([prefix, 'model:' + id].filter(Boolean).join(' '))}&sort=newest`;
}

export function VersionTable({ versions, covered, unit, prefix, trendBase }: Props) {
	if (!covered) return null;
	const rows = versions.map((row) => ({ ...row, name: modelInfo(row.id)?.label ?? row.id, href: exactLink(row.id, prefix) }));
	const volumes = new Map<string, number>();
	for (const row of versions) {
		for (const [key, value] of Object.entries(row.sources)) volumes.set(key, (volumes.get(key) ?? 0) + value);
	}
	const ordered = [...volumes.keys()].sort((a, b) => volumes.get(b)! - volumes.get(a)! || a.localeCompare(b));
	const last = versions
		.flatMap((v) => Object.keys(v.months))
		.sort()
		.at(-1);
	const months = last ? yearEnding(last) : [];
	const current = new Date().toISOString().slice(0, 7);
	return (
		<div className={styles.figure}>
			<VersionRows rows={rows} covered={covered} unit={unit} registries={ordered} months={months} trendBase={trendBase} />
			<p>
				Shares overlap when works name several versions.
				{trendBase && last && <> Select a chart to see its history.</>}
				{last && (
					<>
						{' '}
						Each chart uses its own scale from {monthLabel(months[0], true)} to {monthLabel(last, true)}
						{current === last ? ' (in progress)' : ''}.
					</>
				)}
			</p>
		</div>
	);
}

export function CitingModels({ versions, covered, total }: { versions: VersionUsage[]; covered: number; total: number }) {
	if (!covered) return null;
	return (
		<details className={styles.panel}>
			<summary>
				AI models in citing works{' '}
				<span>
					· {n(covered)} of {count(total, 'citation')} with a version
				</span>
			</summary>
			<p id="citing-models">
				Shares use the {count(covered, 'citation')} from works naming a model version. A work citing two of this author’s
				papers contributes two citations.
			</p>
			<VersionTable unit="citations" covered={covered} versions={versions} />
			<a href="/models#versions">Compare model versions across Delphi →</a>
		</details>
	);
}
