// AI labs and models by the papers that name them, labs by the teams that cite papers their AI wrote, and those papers: every dot is one team.
import type { Metadata } from 'next';
import { Define } from '#app/define.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { ProviderLogo, ProviderLogoDefinitions } from '#app/provider-logos.tsx';
import { StatsSide } from '#app/stats-side.tsx';
import { providerInfo } from '#lib/records/ai-models-catalog.ts';
import { RANKING_DAYS } from '#lib/records/lab-ranking.ts';
import type { LeaderboardSort } from '#lib/records/leaderboard.ts';
import { publicLabRanking, publicLeaderboard } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, recordPath, source, tex } from '#lib/view.ts';
import { count, n } from '../../activity/format.ts';
import styles from './leaderboard.module.css';
import { RankingTable } from './ranking.tsx';

export const dynamic = 'force-dynamic';

const PATH = '/stats/leaderboard';
type Params = Promise<{ period?: string | string[] }>;
const periodOf = async (params: Params): Promise<LeaderboardSort> => ((await params).period === 'month' ? 'month' : 'all');

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	return pageMetadata({ title: 'Leaderboard', description: 'AI labs and models ranked by the research papers that use them, by task and field, and the AI-generated papers that the most teams cite.', path: PATH, noIndex: (await periodOf(searchParams)) === 'month' });
}

/** One dot for each team; the teams of the last 30 days come first. */
const Teams = ({ teams, recent }: { teams: number; recent: number }) => (
	<div className={styles.teams} aria-hidden="true">
		{Array.from({ length: teams }, (_, i) => <i key={i} className={i < recent ? styles.recent : styles.earlier} />)}
	</div>
);

export default async function Leaderboard({ searchParams }: { searchParams: Params }) {
	const period = await periodOf(searchParams);
	const [{ value: works, at }, { value: { ranking, cited }, at: rankedAt }] = await Promise.all([publicLeaderboard(period), publicLabRanking()]);
	// The first of the 30 days, for the links to the papers.
	const since = new Date(rankedAt - (RANKING_DAYS - 1) * 86_400_000).toISOString().slice(0, 10);
	return (
		<article className="page-grid">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Stats', path: '/activity' }, { name: 'Leaderboard', path: PATH }])} />
			<header className="page-head">
				<h1>AI leaderboard</h1>
			</header>
			<StatsSide
				current="leaderboard"
				onPage={[{ href: '#used', label: 'Most used' }, { href: '#cited', label: 'Most cited labs' }, { href: '#papers', label: 'Most cited AI papers' }]}
			/>
			<div className="page-main">
				<ProviderLogoDefinitions />
				<section id="used">
					<h2>The AI that researchers use most</h2>
					<RankingTable ranking={ranking} since={since} />
				</section>
				<section id="cited" className={styles.section}>
					<h2>Labs whose AI-written papers are cited most</h2>
					<table className={styles.ranking}>
						<thead>
							<tr>
								<th scope="col"><span className="sr-only">Rank</span></th>
								<th scope="col">Lab</th>
								<th scope="col" className={styles.plot}><span className="sr-only">Chart</span></th>
								<th scope="col">Teams</th>
								<th scope="col">Last 30 days</th>
								<th scope="col">Cited papers</th>
							</tr>
						</thead>
						<tbody>
							{cited.map((lab, i) => (
								<tr key={lab.id}>
									<td>{i + 1}</td>
									<th scope="row"><span><span className={`ai-color-${lab.id}`}><ProviderLogo shared provider={lab.id} size={20} /></span>{providerInfo(lab.id).name}</span></th>
									<td className={styles.plot} aria-hidden="true"><div><i className={`ai-bg-${lab.id}`} style={{ width: `${(100 * lab.teams) / cited[0].teams}%` }} /></div></td>
									<td><strong>{n(lab.teams)}</strong></td>
									<td>{n(lab.month)}</td>
									<td>{n(lab.works)}</td>
								</tr>
							))}
						</tbody>
					</table>
					<p className={styles.note}>Teams that cite a paper written by a lab’s AI, whoever ran it. A paper written with the AI of two labs counts for both.</p>
				</section>
				<section id="papers" className={styles.section}>
					<h2>AI papers cited by the most teams</h2>
					<nav className={styles.periods} aria-label="Rank by">
						<a href={`${PATH}#papers`} aria-current={period === 'all' ? 'page' : undefined}>All time</a>
						<a href={`${PATH}?period=month#papers`} aria-current={period === 'month' ? 'page' : undefined}>Last 30 days</a>
					</nav>
					<p className={styles.key}>
						Each dot is a team that cites the paper. <span><i className={styles.recent} /> last 30 days</span> <span><i className={styles.earlier} /> earlier</span>
					</p>
					<ol className={styles.list}>
						{works.map((work) => (
							<li key={work.id}>
								<strong className={styles.count}>{n(period === 'month' ? work.month : work.teams)}</strong>
								<div>
									<a className={styles.title} href={recordPath(work.id)}>{tex(work.title)}</a>
									<Teams teams={work.teams} recent={work.month} />
									<p>{source(work.source).name}{work.published && `, ${date(work.published)}`}. Cited by {count(work.teams, 'team')} in {count(work.works, 'work')}, {n(work.month)} of the teams in the last 30 days.</p>
								</div>
							</li>
						))}
					</ol>
					<p className={styles.note}>
						Papers whose source says that AI wrote them. A team is one list of authors, so many papers by the same authors count once. Only <Define term="independent-citation">independent citations</Define> count. Counted {new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }).format(at)} UTC.
					</p>
				</section>
			</div>
		</article>
	);
}
