import { JsonLd } from '#app/json-ld.tsx';
import { Place } from '#app/logo.tsx';
import { StatsSide } from '#app/stats-side.tsx';
import { publicActivity, publicLabRanking } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { LabComparison } from './lab-comparison.tsx';
import { Network } from './network.tsx';
import { Monthly } from './monthly.tsx';
import { Weekly } from './weekly.tsx';
import styles from './activity.module.css';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'AI research statistics',
	description: 'AI labs compared, works published each month and week, and citations between sources, on Delphi.science.',
	path: '/activity',
});

type Params = Promise<{ by?: string | string[]; source?: string | string[] }>;

export default async function Activity({ searchParams }: { searchParams: Params }) {
	const [{ network, sources, weekly, countedAt }, { value: labs }, { by, source }] = await Promise.all([publicActivity(), publicLabRanking(), searchParams]);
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
				<div className="with-place">
					<div>
						<h1>Stats</h1>
						<p className={styles.dateline}>
							<span>Updated {timestamp} UTC</span>
						</p>
					</div>
					<Place page="/activity" />
				</div>
			</header>
			<StatsSide
				current="overview"
				onPage={[
					{ href: '#labs', label: 'The labs compared', icon: 'trophy' },
					{ href: '#monthly', label: 'Works by month', icon: 'chart' },
					{ href: '#citations', label: 'Citations between sources', icon: 'cite' },
					{ href: '#submissions', label: 'Works by week', icon: 'chart' },
				]}
			/>
			<div className="page-main">
				<section id="labs" aria-labelledby="labs-title">
					<div className={styles.heading}>
						<h2 id="labs-title">The labs compared</h2>
					</div>
					<LabComparison ranking={labs.ranking} cited={labs.cited} />
				</section>
				<section id="monthly" aria-labelledby="months-title">
					<div className={styles.heading}>
						<h2 id="months-title">Works by month</h2>
					</div>
					<Monthly sources={sources} current={weekly.until.slice(0, 7)} />
				</section>
				<section id="citations" aria-labelledby="network-title">
					<div className={styles.heading}>
						<h2 id="network-title">Citations between sources</h2>
					</div>
					<Network network={network} />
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
