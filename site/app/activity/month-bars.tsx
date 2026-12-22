import { monthLabel } from './months.ts';
import { n } from './format.ts';

export function hasComparison(months: string[], counts: Record<string, number>) {
	return months.filter((month) => counts[month]).length > 1;
}

/** Calendar months on a common time axis. Each row has its own zero and peak. */
export function MonthBars({ months, counts, label }: { months: string[]; counts: Record<string, number>; label?: string }) {
	const values = months.map((month) => counts[month] ?? 0);
	const max = Math.max(...values);
	if (!max) return null;
	const bar = (v: number, i: number) => `M${2 + i * 4} 16v-${((16 * v) / max).toFixed(2)}`;
	const description = months.map((key, i) => `${monthLabel(key, i === 0 || key.endsWith('-01'))} ${n(values[i])}`).join(' · ');
	const text = label ? `${label} by month: ${description}` : description;
	return (
		<svg
			className={months.length > 6 ? 'month-bars' : 'month-bars short'}
			viewBox={`0 0 ${months.length * 4} 16`}
			strokeWidth="2.7"
			role={label ? 'img' : undefined}
			aria-label={label ? text : undefined}
			aria-hidden={label ? undefined : true}
		>
			<title>{text}</title>
			<path stroke="currentColor" d={values.slice(0, -1).map(bar).join('')} />
			<path stroke="var(--accent)" d={bar(values.at(-1)!, months.length - 1)} />
		</svg>
	);
}
