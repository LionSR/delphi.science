import type { ActivitySeries } from '#lib/records/activity.ts';
import { n } from './format.ts';
import { Sparkline } from './sparkline.tsx';

/** Only the full index and single-source feeds have corresponding publication figures. */
export function FeedTrend({ q, published }: { q: string; published: ActivitySeries[] }) {
	const filter = q.trim().toLowerCase();
	const source = filter ? /^source:([a-z0-9_-]+)$/.exec(filter)?.[1] : '';
	const row = published.find((r) => r.source === source);
	if (!row) return null;
	const query = source ? `?source=${encodeURIComponent(source)}` : '';
	return (
		<a
			className="feed-trend"
			href={`/activity${query}#submissions`}
			title="Source publication, registration, or repository creation dates over the last seven complete UTC days"
		>
			<Sparkline weeks={row.weeks} />
			{n(row.weeks.at(-1)!)} published in 7 days
		</a>
	);
}
