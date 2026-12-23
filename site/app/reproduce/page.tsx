// /reproduce: papers to reproduce with a calculation, a Lean proof or experimental data, and the reports.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { Place } from '#app/logo.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { MissionTaskList } from '#app/record-mission.tsx';
import { missionIcon } from '#app/sidebar-icons.ts';
import { db } from '#lib/db.ts';
import { pageParam } from '#lib/pager.ts';
import { hasSection, listMissions, missionPath, openTasks, VERIFICATION_MODES, type VerificationMode } from '#lib/records/missions.ts';
import { REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { breadcrumbJsonLd, pageMetadata, reproduceJsonLd } from '#lib/records/seo.ts';
import { NAME, tex } from '#lib/view.ts';
import { ReportFilters, Reports } from './reports.tsx';

export const dynamic = 'force-dynamic';

/** The papers shown for each mission. The rest are on its page. */
const SHOWN = 5;

type Params = Promise<{ outcome?: string; verification?: string; library?: string; page?: string }>;

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { outcome, verification, library, page } = await searchParams;
	return pageMetadata({
		title: 'Reproduce a paper',
		description: `Papers to reproduce with a calculation, a Lean proof or experimental data, and the reports, on ${NAME}.`,
		path: '/reproduce',
		alternates: { 'text/plain': '/missions.txt', 'application/json': '/api/v1/missions' },
		noIndex: Boolean((outcome && outcome !== 'all') || (verification && verification !== 'all') || library || pageParam(page) > 1),
	});
}

export default async function ReproducePage({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const outcome = REPRODUCTION_OUTCOMES.find((o) => o === params.outcome) ?? 'all';
	const verification: VerificationMode | 'all' = VERIFICATION_MODES.find((v) => v === params.verification) ?? 'all';
	const library = params.library ?? '';
	const data = await listMissions(await db(), {
		outcome: outcome === 'all' ? undefined : outcome,
		verification: verification === 'all' ? undefined : verification,
		library: library || undefined,
		limit: 100,
	});
	const missions = data.missions.filter((m) => hasSection(m.mission, 'reproduction'));
	const filters = { outcome, verification, library };

	return (
		<article className="missions-page page-grid">
			<JsonLd data={reproduceJsonLd({ ...data, missions })} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Reproduce', path: '/reproduce' }])} />
			<header className="page-head">
				<div className="with-place">
					<div>
						<h1>Reproduce</h1>
						<p className="submit-intro">
							Papers to reproduce with a calculation, a Lean proof or experimental data. The shared code and proofs go into a library, which is then used for harder papers and <a href="/missions">open problems</a>.
						</p>
					</div>
					<Place page="/reproduce" />
				</div>
			</header>
			<PageSide label="Missions and report filters" summary="Filter reports">
				<SideList title="Missions" links={missions.map((m) => ({
					href: missionPath(m.slug), label: m.mission.title || m.title, icon: missionIcon(m.mission.kind), n: openTasks(m.mission, 'reproduction').count,
				}))} />
				<ReportFilters counts={data.counts} {...filters} />
				<SideList title="Take part" links={[
					{ href: '/submit?tab=report', label: 'Submit a reproduction', icon: 'paper' },
					{ href: '/submit?tab=mission', label: 'Connect your project', icon: 'code' },
				]} />
				<SideList title="Data" links={[
					{ href: '/missions.txt', label: 'Plain text', icon: 'paper' },
					{ href: '/api/v1/missions', label: 'JSON', icon: 'code' },
				]} />
			</PageSide>
			<div className="page-main">
				{missions.map((m) => {
					const { tasks, count } = openTasks(m.mission, 'reproduction');
					const href = missionPath(m.slug);
					return (
						<section key={m.id} className="mission-card">
							<div className="author-section-heading">
								<h2><a href={href}>{tex(m.mission.title || m.title)}</a></h2>
								<a href={href}>All {count}</a>
							</div>
							<MissionTaskList missionId={m.id} missionHref={href} tasks={tasks.slice(0, SHOWN)} allTasks={m.mission.tasks} claimsFor={(taskId) => m.task_claims[taskId] ?? []} />
						</section>
					);
				})}
				<Reports reproductions={data.reproductions} counts={data.counts} {...filters} rawPage={params.page} />
			</div>
		</article>
	);
}
