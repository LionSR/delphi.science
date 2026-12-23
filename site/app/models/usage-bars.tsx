import { MonthBars } from '../activity/month-bars.tsx';

type Props = {
	id: string;
	name: string;
	months: string[];
	counts: Record<string, number>;
	trendBase?: string;
};

/** Global monthly series have a full-size comparison. An author's citing records have a different scope. */
export function UsageBars({ id, name, months, counts, trendBase }: Props) {
	if (!Object.keys(counts).length) return <span title="No publication date">—</span>;
	const bars = months.some((m) => counts[m]) ? <MonthBars months={months} counts={counts} label={name} /> : 'Earlier';
	return trendBase ? (
		<a href={trendBase + encodeURIComponent(id) + '#adoption'} aria-label={`Monthly history for ${name}`}>
			{bars}
		</a>
	) : (
		bars
	);
}
