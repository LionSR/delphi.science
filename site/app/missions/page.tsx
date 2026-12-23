// /missions: open reproduction, certification, and formalization tasks, plus reproduction and verification reports.
import type { Metadata } from 'next';
import { Define } from '#app/define.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { db } from '#lib/db.ts';
import { pageParam } from '#lib/pager.ts';
import { listMissions, MISSION_KINDS, VERIFICATION_MODES, type MissionKind, type VerificationMode } from '#lib/records/missions.ts';
import { REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { breadcrumbJsonLd, missionsJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME } from '#lib/view.ts';
import { MissionCard } from './mission-card.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { MissionLedger, ReportFilters } from './mission-ledger.tsx';
import { KIND_ICONS, KIND_LABELS, type MissionFilters } from './mission-shared.ts';

export const dynamic = 'force-dynamic';

type MissionParams = Promise<{ kind?: string; outcome?: string; verification?: string; library?: string; page?: string }>;

export async function generateMetadata({ searchParams }: { searchParams: MissionParams }): Promise<Metadata> {
	const { kind, outcome, verification, library, page } = await searchParams;
	const filtered = Boolean((kind && kind !== 'all') || (outcome && outcome !== 'all') || (verification && verification !== 'all') || library || pageParam(page) > 1);
	return pageMetadata({
		title: 'Missions',
		description: `Open tasks to reproduce, certify or formalize published results, with reports of reproductions, Lean verifications and discrepancies, on ${NAME}.`,
		path: '/missions',
		alternates: {
			'text/plain': '/missions.txt',
			'application/json': '/api/v1/missions',
		},
		noIndex: filtered,
	});
}

export default async function MissionsPage({ searchParams }: { searchParams: MissionParams }) {
	const { kind = 'all', outcome = 'all', verification = 'all', library = '', page: rawPage } = await searchParams;
	const validKind = (MISSION_KINDS as readonly string[]).includes(kind) ? (kind as MissionKind) : 'all';
	const validOutcome = (REPRODUCTION_OUTCOMES as readonly string[]).includes(outcome) ? outcome : 'all';
	const validVerification = (VERIFICATION_MODES as readonly string[]).includes(verification) ? (verification as VerificationMode) : 'all';
	const data = await listMissions(await db(), {
		outcome: validOutcome === 'all' ? undefined : validOutcome,
		verification: validVerification === 'all' ? undefined : validVerification,
		library: library || undefined,
		limit: 100,
	});
	const { missions: allMissions, reproductions, counts } = data;
	const availableKinds = MISSION_KINDS.filter((k) => allMissions.some((m) => (m.mission.kind ?? 'reproduction') === k));
	const missions = validKind === 'all' ? allMissions : allMissions.filter((m) => (m.mission.kind ?? 'reproduction') === validKind);

	const hrefFor = (next: MissionFilters, hash = '') => {
		const q = new URLSearchParams();
		const k = next.kind ?? validKind;
		const o = next.outcome ?? validOutcome;
		const v = next.verification ?? validVerification;
		const l = next.library ?? library;
		if (k && k !== 'all') q.set('kind', k);
		if (o && o !== 'all') q.set('outcome', o);
		if (v && v !== 'all') q.set('verification', v);
		if (l) q.set('library', l);
		const qs = q.toString();
		return `/missions${qs ? `?${qs}` : ''}${hash}`;
	};

	return (
		<article className="missions-page page-grid">
			<JsonLd data={missionsJsonLd(data)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Missions', path: '/missions' }])} />
			<header className="page-head">
				<h1>Missions <Define term="mission" /></h1>
				<div className="callout missions-dev-notice" role="note">
					<p><strong>Under active development.</strong> Missions, task formats, and verification workflows are evolving and may change.</p>
				</div>
			</header>
			<PageSide label="Filter missions and reports" summary="Filter missions and reports">
				<SideList title="Missions" links={[
					{ href: hrefFor({ kind: 'all' }), label: 'All', icon: 'list', n: allMissions.length, current: validKind === 'all' },
					...(availableKinds.length > 1 ? availableKinds.map((k) => ({
						href: hrefFor({ kind: k }), label: KIND_LABELS[k], icon: KIND_ICONS[k], current: validKind === k,
						n: allMissions.filter((m) => (m.mission.kind ?? 'reproduction') === k).length,
					})) : []),
				]} />
				<ReportFilters counts={counts} outcome={validOutcome} verification={validVerification} library={library} hrefFor={hrefFor} />
				<SideList title="Data" links={[
					{ href: '/missions.txt', label: 'Plain text', icon: 'paper' },
					{ href: '/api/v1/missions', label: 'JSON', icon: 'code' },
				]} />
			</PageSide>
			<div className="page-main">
			<section id="missions" className="missions-index" aria-labelledby="missions-heading">
				<h2 id="missions-heading" className="sr-only">Active missions</h2>
				{missions.length === 0 ? (
					<p className="count">
						No missions match this filter. <a href="/submit?tab=mission">Start a mission</a>
					</p>
				) : (
					<div className="missions-list">
						{missions.map((mission) => <MissionCard key={mission.id} mission={mission} hrefFor={hrefFor} />)}
					</div>
				)}
			</section>

			<MissionLedger
				reproductions={reproductions}
				counts={counts}
				kind={validKind}
				outcome={validOutcome}
				verification={validVerification}
				library={library}
				rawPage={rawPage}
				hrefFor={hrefFor}
			/>

			</div>
		</article>
	);
}
