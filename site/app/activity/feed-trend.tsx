import { Suspense } from 'react';
import { publicIndexing } from '#lib/records/public.ts';
import { n } from './format.ts';
import { Sparkline } from './sparkline.tsx';

async function Additions({ source }: { source: string }) {
	const row = (await publicIndexing()).find((r) => r.source === source);
	if (!row) return null;
	const query = source ? `&source=${encodeURIComponent(source)}` : '';
	return (
		<a className="feed-trend" href={`/activity?by=indexed${query}#submissions`}>
			<Sparkline weeks={row.weeks} />
			{n(row.weeks.at(-1)!)} added in 7 days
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
			<Additions source={source} />
		</Suspense>
	);
}
