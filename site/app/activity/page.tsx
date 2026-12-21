import { JsonLd } from '#app/json-ld.tsx';
import { publicActivity } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { Network } from './network.tsx';
import { Monthly } from './monthly.tsx';
import { Weekly } from './weekly.tsx';
import styles from './activity.module.css';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Stats · Citations, publications and submissions',
	description:
		'Trace citations between research sources and compare monthly and weekly publications with direct submissions to Delphi.',
	path: '/activity',
});

type Params = Promise<{ by?: string | string[]; source?: string | string[] }>;

export default async function Activity({ searchParams }: { searchParams: Params }) {
	const [{ network, sources, weekly, countedAt }, { by, source }] = await Promise.all([publicActivity(), searchParams]);
	const timestamp = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }).formatRange(
		Math.min(...countedAt),
		Math.max(...countedAt),
	);
	const initial = by === 'direct' ? by : 'published';
	const focus = weekly[initial].find((row) => row.source === source)?.source;
	return (
		<article className={styles.activity}>
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'Citations and submissions', path: '/activity' },
				])}
			/>
			<p className={styles.dateline}>
				<span>Stats · {timestamp} UTC</span>
				<span>Earlier totals can change as Delphi indexes older work.</span>
			</p>
			<section id="citations" aria-labelledby="network-title">
				<div className={styles.heading}>
					<h1 id="network-title">Citation network</h1>
					<nav aria-label="More activity">
						<a href="#monthly">Records by month ↓</a>
						<a href="#submissions">Week by week ↓</a>
						<a href="/models#versions">AI models ↗</a>
					</nav>
				</div>
				<Network network={network} />
			</section>
			<section id="monthly" aria-labelledby="months-title">
				<div className={styles.heading}>
					<h2 id="months-title">Records by month</h2>
					<a href="#submissions">Week by week ↓</a>
				</div>
				<Monthly sources={sources} current={weekly.until.slice(0, 7)} />
			</section>
			<section id="submissions" aria-labelledby="weekly-title">
				<div className={styles.heading}>
					<h2 id="weekly-title">Week by week</h2>
					<a href="#citations">Citation network ↑</a>
				</div>
				<Weekly data={weekly} initial={initial} focus={focus} />
			</section>
		</article>
	);
}
