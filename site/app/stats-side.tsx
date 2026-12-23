import { PageSide, SideList, type SideLink } from '#app/page-side.tsx';

export type StatsSection = 'overview' | 'leaderboard' | 'authors' | 'models';

export function StatsSide({ current, onPage, sections }: { current: StatsSection; onPage?: SideLink[]; sections?: { title: string; links: SideLink[] } }) {
	return (
		<PageSide label="Stats sections" summary="Stats">
			<SideList
				title="Stats"
				links={[
					{ href: '/activity', label: 'Overview', icon: 'chart', current: current === 'overview' },
					{ href: '/stats/leaderboard', label: 'Leaderboard', icon: 'trophy', current: current === 'leaderboard' },
					{ href: '/stats/authors', label: 'Authors', icon: 'people', current: current === 'authors' },
					{ href: '/stats/models', label: 'Models', icon: 'chip', current: current === 'models' },
				]}
			/>
			{sections && <SideList {...sections} />}
			{onPage && onPage.length > 0 && <SideList title="On this page" links={onPage} />}
		</PageSide>
	);
}
