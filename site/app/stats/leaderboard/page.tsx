// The AI papers that the most teams cite: every dot is one team.
import type { Metadata } from 'next';
import { Define } from '#app/define.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { StatsSide } from '#app/stats-side.tsx';
import type { LeaderboardSort } from '#lib/records/leaderboard.ts';
import { publicLeaderboard } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, recordPath, source, tex } from '#lib/view.ts';
import { count, n } from '../../activity/format.ts';
import styles from './leaderboard.module.css';

export const dynamic = 'force-dynamic';

const PATH = '/stats/leaderboard';
type Params = Promise<{ period?: string | string[] }>;
const periodOf = async (params: Params): Promise<LeaderboardSort> => ((await params).period === 'month' ? 'month' : 'all');

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	return pageMetadata({ title: 'Leaderboard', description: 'The AI-generated papers that the most teams cite, over all time and in the last 30 days.', path: PATH, noIndex: (await periodOf(searchParams)) === 'month' });
}

/** One dot for each team; the teams of the last 30 days come first. */
const Teams = ({ teams, recent }: { teams: number; recent: number }) => (
	<div className={styles.teams} aria-hidden="true">
		{Array.from({ length: teams }, (_, i) => <i key={i} className={i < recent ? styles.recent : styles.earlier} />)}
	</div>
);

export default async function Leaderboard({ searchParams }: { searchParams: Params }) {
	const period = await periodOf(searchParams);
	const { value: works, at } = await publicLeaderboard(period);
	return (
		<article className="page-grid">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Stats', path: '/activity' }, { name: 'Leaderboard', path: PATH }])} />
			<header className="page-head">
				<h1>AI papers cited by the most teams</h1>
			</header>
			<StatsSide current="leaderboard" />
			<div className="page-main">
				<nav className={styles.periods} aria-label="Rank by">
					<a href={PATH} aria-current={period === 'all' ? 'page' : undefined}>All time</a>
					<a href={`${PATH}?period=month`} aria-current={period === 'month' ? 'page' : undefined}>Last 30 days</a>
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
			</div>
		</article>
	);
}
