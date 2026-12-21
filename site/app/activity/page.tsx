import { JsonLd } from '#app/json-ld.tsx';
import { publicActivity } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { Network } from './network.tsx';
import { Monthly } from './monthly.tsx';
import { Weekly } from './weekly.tsx';
import styles from './activity.module.css';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Stats',
	description: 'Citation flows across research sources, monthly publication totals, and weekly submissions on Delphi.science.',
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
					{ name: 'Stats', path: '/activity' },
				])}
			/>
			<div className={styles.heading}>
				<h1>Stats</h1>
				<nav aria-label="Stats sections">
					<a href="#citations">Citation network ↓</a>
					<a href="#monthly">Works by month ↓</a>
					<a href="#submissions">Week by week ↓</a>
					<a href="/models#versions">AI models ↗</a>
				</nav>
			</div>
			<p className={styles.dateline}>
				<span>Updated {timestamp} UTC</span>
				<span>Earlier totals update as older works are indexed.</span>
			</p>
			<section id="citations" aria-labelledby="network-title">
				<div className={styles.heading}>
					<h2 id="network-title">Citation network</h2>
					<a href="#monthly">Works by month ↓</a>
				</div>
				<Network network={network} />
			</section>
			<section id="monthly" aria-labelledby="months-title">
				<div className={styles.heading}>
					<h2 id="months-title">Works by month</h2>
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
