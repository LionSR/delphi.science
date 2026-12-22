import { source } from '#lib/view.ts';
import type { ActivitySeries } from '#lib/records/activity.ts';
import { n } from './format.ts';
import { weeklySlopes } from './slopes.ts';
import styles from './activity.module.css';

const name = (key: string) => (key ? source(key).name : 'Other sources');

export function Slopegraph({ rows, prior, latest }: { rows: ActivitySeries[]; prior: string; latest: string }) {
	const lines = weeklySlopes(rows);
	if (!lines.length) return null;
	const largest = Math.max(...lines.filter((row) => row.source).map((row) => Math.abs(row.change)));
	const highlight = (row: (typeof lines)[number]) =>
		row.source && largest > 0 && Math.abs(row.change) === largest ? styles.emphasis : undefined;
	const labels = (side: 'prior' | 'latest') => (
		<div className={styles.endpoints}>
			{lines.map((row) => (
				<div key={row.source} style={{ top: `${row[side].label}%` }} className={highlight(row)}>
					<span>{name(row.source)}</span>
					<b>{n(row[side].count)}</b>
				</div>
			))}
		</div>
	);
	return (
		<figure className={styles.comparison}>
			<div
				className={styles.slopes}
				role="img"
				aria-label={
					`Weekly counts, ${prior} to ${latest}. ` +
					lines.map((row) => `${name(row.source)} ${n(row.prior.count)} to ${n(row.latest.count)}`).join('. ')
				}
			>
				<span>{prior}</span>
				<span>{latest}</span>
				{labels('prior')}
				<svg viewBox="0 0 400 100" preserveAspectRatio="none" aria-hidden="true">
					{lines.map((row) => {
						const { prior: left, latest: right } = row;
						return (
							<g key={row.source} className={highlight(row)}>
								<path d={`M0 ${left.label} L24 ${left.y} M376 ${right.y} L400 ${right.label}`} />
								<line x1="24" y1={left.y} x2="376" y2={right.y} />
								<path d={`M24 ${left.y}h0 M376 ${right.y}h0`} />
							</g>
						);
					})}
				</svg>
				{labels('latest')}
			</div>
		</figure>
	);
}
