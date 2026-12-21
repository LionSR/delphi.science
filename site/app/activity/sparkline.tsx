import { n } from './format.ts';

export function Sparkline({ weeks, className }: { weeks: number[]; className?: string }) {
	const max = Math.max(1, ...weeks);
	const x = (i: number) => 4 + (i * 112) / (weeks.length - 1);
	const y = (v: number) => 26 - (v / max) * 22;
	return (
		<svg className={className} viewBox="0 0 120 30" role="img" aria-label={`Weekly totals, oldest first, ${weeks.join(', ')}`}>
			<title>{`Weekly totals, oldest first — ${weeks.map(n).join(' · ')}`}</title>
			<polyline points={weeks.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke="currentColor" strokeWidth="1.5" />
			<circle cx="116" cy={y(weeks.at(-1)!)} r="3" fill="var(--accent)" />
		</svg>
	);
}
