import { JsonLd } from '#app/json-ld.tsx';
import { StatsSide } from '#app/stats-side.tsx';
import { publicActivity } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { Network } from './network.tsx';
import { Monthly } from './monthly.tsx';
import { Weekly } from './weekly.tsx';
import styles from './activity.module.css';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'AI research statistics',
	description: 'Citations between sources, and works published each month and week, on Delphi.science.',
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
		<article className={`page-grid ${styles.activity}`}>
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'Stats', path: '/activity' },
				])}
			/>
			<header className="page-head">
				<h1>Stats</h1>
				<p className={styles.dateline}>
					<span>Updated {timestamp} UTC</span>
				</p>
			</header>
			<StatsSide
				current="overview"
				onPage={[
					{ href: '#citations', label: 'Citations between sources', icon: 'cite' },
					{ href: '#monthly', label: 'Works by month', icon: 'chart' },
					{ href: '#submissions', label: 'Works by week', icon: 'chart' },
				]}
			/>
			<div className="page-main">
				<section id="citations" aria-labelledby="network-title">
					<div className={styles.heading}>
						<h2 id="network-title">Citations between sources</h2>
					</div>
					<Network network={network} />
				</section>
				<section id="monthly" aria-labelledby="months-title">
					<div className={styles.heading}>
						<h2 id="months-title">Works by month</h2>
					</div>
					<Monthly sources={sources} current={weekly.until.slice(0, 7)} />
				</section>
				<section id="submissions" aria-labelledby="weekly-title">
					<div className={styles.heading}>
						<h2 id="weekly-title">Works by week</h2>
					</div>
					<Weekly data={weekly} initial={initial} focus={focus} />
				</section>
			</div>
		</article>
	);
}
