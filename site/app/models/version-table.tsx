import type { VersionUsage } from '#lib/records/model-usage.ts';
import { modelInfo, resolveModelQuery } from '#lib/records/ai-models-catalog.ts';
import { count, n } from '../activity/format.ts';
import { yearEnding } from '../activity/months.ts';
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
	return (
		<div className={styles.figure}>
			<VersionRows rows={rows} covered={covered} unit={unit} registries={ordered} months={months} trendBase={trendBase} />
		</div>
	);
}

export function CitingModels({ versions, covered, total }: { versions: VersionUsage[]; covered: number; total: number }) {
	if (!covered) return null;
	return (
		<details className={styles.panel}>
			<summary>
				AI models named by citing works{' '}
				<span>
					({n(covered)} of {count(total, 'citation')} name a version)
				</span>
			</summary>
			<p id="citing-models">Shares are of the {count(covered, 'citation')} from works that name a model version.</p>
			<VersionTable unit="citations" covered={covered} versions={versions} />
			<a href="/models#versions">Model versions in all works</a>
		</details>
	);
}
