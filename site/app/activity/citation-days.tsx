import { monthLabel, yearEnding } from './months.ts';
import { count, n } from './format.ts';
import styles from './citation-days.module.css';

/** Six calendar months, one mark per day, with the same scale in each month. */
export function CitationDays({ days, total }: { days: Record<string, number>; total: number }) {
	const dates = Object.keys(days).sort();
	if (dates.length < 2) return null;
	const first = dates[0].slice(0, 7);
	const last = dates.at(-1)!.slice(0, 7);
	const months = yearEnding(last)
		.slice(-6)
		.filter((month) => month >= first);
	const today = new Date().toISOString().slice(0, 10);
	const visible = dates.filter((day) => day >= months[0]);
	const sum = (dates: string[]) => dates.reduce((s, day) => s + days[day], 0);
	const dated = sum(dates);
	const earlier = dated - sum(visible);
	const undated = total - dated;
	const peak = Math.max(...visible.map((day) => days[day]));
	return (
		<figure className={styles.figure}>
			<figcaption>
				Independent citations by day
				{earlier > 0 && ` · ${n(earlier)} earlier`}
				{undated > 0 && ` · ${n(undated)} undated`}
			</figcaption>
			<div className={styles.calendar} style={{ maxWidth: `${months.length * 11}rem` }}>
				{months.map((month, i) => {
					const current = today.startsWith(month);
					const values = visible.filter((day) => day.startsWith(month));
					const label = monthLabel(month, i === 0 || month.endsWith('-01'));
					const lastDay = current
						? Number(today.slice(-2))
						: new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(-2)), 0)).getUTCDate();
					return (
						<div key={month} className={current ? styles.current : undefined}>
							<div className={styles.label}>
								<time dateTime={month}>
									{label}
									{current && ' so far'}
								</time>
								<strong>{n(sum(values))}</strong>
							</div>
							<svg
								viewBox="0 0 124 30"
								preserveAspectRatio="none"
								role="img"
								aria-label={
									values.map((day) => `${day}, ${count(days[day], 'citation')}`).join('. ') ||
									`No citations in ${label}`
								}
							>
								<path d={`M0 29.5H${lastDay * 4}`} stroke="var(--rule)" />
								{values.map((day) => (
									<path
										key={day}
										stroke="currentColor"
										strokeWidth="2.6"
										d={`M${Number(day.slice(-2)) * 4 - 2} 29v-${(days[day] / peak) * 28}`}
									>
										<title>{`${day} · ${count(days[day], 'citation')}`}</title>
									</path>
								))}
							</svg>
						</div>
					);
				})}
			</div>
		</figure>
	);
}
