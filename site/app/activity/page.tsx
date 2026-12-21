import { JsonLd } from '#app/json-ld.tsx';
import { publicCitationNetwork, publicSubmissions } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { Network } from './network.tsx';
import { Monthly } from './monthly.tsx';
import { Weekly } from './weekly.tsx';
import styles from './activity.module.css';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Citation network, monthly records and weekly submissions',
	description:
		'Trace citations between research sources and compare monthly records, weekly additions and direct submissions to Delphi.',
	path: '/activity',
});

type Params = Promise<{ by?: string | string[]; source?: string | string[] }>;

export default async function Activity({ searchParams }: { searchParams: Params }) {
	const [network, { sources, weekly }, { by, source }] = await Promise.all([
		publicCitationNetwork(),
		publicSubmissions(),
		searchParams,
	]);
	const initial = by === 'indexed' || by === 'direct' ? by : 'published';
	const focus = weekly.indexed.find((row) => row.source === source)?.source;
	return (
		<article className={styles.activity}>
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'Citations and submissions', path: '/activity' },
				])}
			/>
			<section id="citations" aria-labelledby="network-title">
				<div className={styles.heading}>
					<h1 id="network-title">Citation network</h1>
					<nav aria-label="More activity">
						<a href="#monthly">Records by month ↓</a>
						<a href="#submissions">Weekly submissions ↓</a>
					</nav>
				</div>
				<Network network={network} />
			</section>
			<section id="monthly" aria-labelledby="months-title">
				<div className={styles.heading}>
					<h2 id="months-title">Records by month</h2>
					<a href="#submissions">Weekly submissions ↓</a>
				</div>
				<Monthly sources={sources} current={weekly.until.slice(0, 7)} />
			</section>
			<section id="submissions" aria-labelledby="weekly-title">
				<div className={styles.heading}>
					<h2 id="weekly-title">Weekly submissions</h2>
					<a href="#citations">Citation network ↑</a>
				</div>
				<Weekly data={weekly} initial={initial} focus={focus} />
			</section>
		</article>
	);
}
