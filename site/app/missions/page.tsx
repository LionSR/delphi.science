// /missions: every mission, each with its own page at /missions/<slug>.
import { Define } from '#app/define.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { Place } from '#app/logo.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { reportsHref } from '#app/record-mission.tsx';
import { missionIcon } from '#app/sidebar-icons.ts';
import { db } from '#lib/db.ts';
import { listMissions, missionPath, openTasks, REPRODUCTIONS_PATH } from '#lib/records/missions.ts';
import { breadcrumbJsonLd, missionsJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME } from '#lib/view.ts';
import { MissionCard } from './mission-card.tsx';

export const dynamic = 'force-dynamic';

export const metadata = pageMetadata({
	title: 'Missions',
	description: `Missions in physics and mathematics on ${NAME}: papers to reproduce, the libraries built from them, and open problems.`,
	path: '/missions',
	alternates: { 'text/plain': '/missions.txt', 'application/json': '/api/v1/missions' },
});

export default async function MissionsPage() {
	const { missions, counts } = await listMissions(await db(), { limit: 1 });
	return (
		<article className="missions-page page-grid">
			<JsonLd data={missionsJsonLd({ missions })} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Missions', path: '/missions' }])} />
			<header className="page-head">
				<div className="with-place">
					<div>
						<h1>Missions <Define term="mission" /></h1>
						<p className="submit-intro">
							A mission reproduces papers, collects the shared code and proofs in a library, and uses the library for harder papers and open problems. The results are listed under <a href={REPRODUCTIONS_PATH}>Reproductions</a>.
						</p>
					</div>
					<Place page="/missions" />
				</div>
				<div className="callout missions-dev-notice" role="note">
					<p><strong>Under active development.</strong> Missions, task formats, and verification workflows are evolving and may change.</p>
				</div>
			</header>
			<PageSide label="Missions and data" summary="Missions">
				<SideList title="Missions" links={missions.map((m) => ({
					href: missionPath(m.slug), label: m.mission.title || m.title, icon: missionIcon(m.mission.kind), n: openTasks(m.mission).count,
				}))} />
				<SideList title="Results" links={[
					{ href: REPRODUCTIONS_PATH, label: 'Reproductions', icon: 'check', n: counts.reproductions },
					{ href: reportsHref({ outcome: 'discrepancy' }), label: 'Discrepancies', icon: 'alert', n: counts.discrepancies },
				]} />
				<SideList title="Take part" links={[
					{ href: '/submit?tab=mission', label: 'Connect your project', icon: 'code' },
					{ href: '/submit', label: 'Submit a solution', icon: 'paper' },
				]} />
				<SideList title="Data" links={[
					{ href: '/missions.txt', label: 'Plain text', icon: 'paper' },
					{ href: '/api/v1/missions', label: 'JSON', icon: 'code' },
				]} />
			</PageSide>
			<div className="page-main">
				{missions.length
					? <div className="missions-list">{missions.map((m) => <MissionCard key={m.id} mission={m} />)}</div>
					: <p className="count">No missions yet. <a href="/submit?tab=mission">Connect your project</a></p>}
			</div>
		</article>
	);
}
