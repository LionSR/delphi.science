import { Suspense } from 'react';
import { publicPublicationWeeks } from '#lib/records/public.ts';
import { n } from './format.ts';
import { Sparkline } from './sparkline.tsx';

async function Publications({ source }: { source: string }) {
	const row = (await publicPublicationWeeks()).find((r) => r.source === source);
	if (!row) return null;
	const query = source ? `?source=${encodeURIComponent(source)}` : '';
	return (
		<a
			className="feed-trend"
			href={`/activity${query}#submissions`}
			title="Publication and release dates over the last seven complete UTC days"
		>
			<Sparkline weeks={row.weeks} />
			{n(row.weeks.at(-1)!)} published in 7 days
		</a>
	);
}

/** Show a trend only when its scope matches the record count beside it. */
export function FeedTrend({ q }: { q: string }) {
	const query = q.trim().toLowerCase();
	const source = query ? /^source:([a-z0-9_-]+)$/.exec(query)?.[1] : '';
	if (source === undefined) return null;
	return (
		<Suspense fallback={null}>
			<Publications source={source} />
		</Suspense>
	);
}
