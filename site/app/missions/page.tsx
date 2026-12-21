// /missions: open reproduction, certification, and formalization tasks, plus reproduction and verification reports.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { db } from '#lib/db.ts';
import { pageParam } from '#lib/pager.ts';
import { listMissions, MISSION_KINDS, VERIFICATION_MODES, type MissionKind, type VerificationMode } from '#lib/records/missions.ts';
import { REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { breadcrumbJsonLd, missionsJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME } from '#lib/view.ts';
import { MissionCard } from './mission-card.tsx';
import { MissionLedger } from './mission-ledger.tsx';
import { KIND_LABELS, type MissionFilters } from './mission-shared.ts';

export const dynamic = 'force-dynamic';

type MissionParams = Promise<{ kind?: string; outcome?: string; verification?: string; library?: string; page?: string }>;

export async function generateMetadata({ searchParams }: { searchParams: MissionParams }): Promise<Metadata> {
	const { kind, outcome, verification, library, page } = await searchParams;
	const filtered = Boolean((kind && kind !== 'all') || (outcome && outcome !== 'all') || (verification && verification !== 'all') || library || pageParam(page) > 1);
	return pageMetadata({
		title: 'Missions',
		description: `Open reproduction tasks, formal Lean verifications, certification targets, and reported discrepancies on ${NAME}.`,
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
		<article className="missions-page">
			<JsonLd data={missionsJsonLd(data)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Missions', path: '/missions' }])} />
			<h1>Missions</h1>
			<p className="lead">
				Open reproduction, certification, and formalization tasks, plus verification and discrepancy reports.
				Claim a task in the forum, run it locally or with your agent, and link back your PR or release.
			</p>

			<dl className="author-metrics" aria-label="Mission summary">
				<div><dt>Active missions</dt><dd><a href="#missions">{counts.missions.toLocaleString('en')}</a></dd></div>
				<div><dt>Open tasks</dt><dd><a href="#missions">{counts.open_tasks.toLocaleString('en')}</a></dd></div>
				<div><dt>Reports</dt><dd><a href={hrefFor({ outcome: 'all', verification: 'all', library: '' }, '#reports')}>{counts.reproductions.toLocaleString('en')}</a></dd></div>
				{counts.formal > 0 ? (
					<div><dt>Formal Lean</dt><dd><a href={hrefFor({ outcome: 'all', verification: 'formal', library: '' }, '#reports')}>{counts.formal.toLocaleString('en')}</a></dd></div>
				) : null}
				{counts.experimental > 0 ? (
					<div><dt>Experimental</dt><dd><a href={hrefFor({ outcome: 'all', verification: 'experimental', library: '' }, '#reports')}>{counts.experimental.toLocaleString('en')}</a></dd></div>
				) : null}
				<div><dt>Discrepancies</dt><dd><a href={hrefFor({ outcome: 'discrepancy', verification: 'all', library: '' }, '#reports')}>{counts.discrepancies.toLocaleString('en')}</a></dd></div>
			</dl>

			{availableKinds.length > 1 && (
				<nav aria-label="Mission kind" className="tabs">
					<a href={hrefFor({ kind: 'all' })} aria-current={validKind === 'all' ? 'page' : undefined}>All</a>
					{availableKinds.map((k) => (
						<a key={k} href={hrefFor({ kind: k })} aria-current={validKind === k ? 'page' : undefined}>{KIND_LABELS[k]}</a>
					))}
				</nav>
			)}

			<section id="missions" className="missions-index" aria-labelledby="missions-heading">
				<div className="author-section-heading">
					<h2 id="missions-heading">Active missions</h2>
					<p className="count">
						{missions.length} {missions.length === 1 ? 'mission' : 'missions'}
						{validKind !== 'all' ? ` · ${KIND_LABELS[validKind]}` : ''}
					</p>
				</div>
				{missions.length === 0 ? (
					<p className="count">
						No repositories declare a <code>mission.yaml</code> for this filter yet.
						Add a <code>mission.yaml</code> to a repository and submit it on <a href="/submit">Submit</a>.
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

			<p className="count author-method">
				Machine-readable:{' '}
				<a href="/missions.txt" rel="alternate" type="text/plain">plain text</a> ·{' '}
				<a href="/api/v1/missions">JSON API</a> ·{' '}
				CLI <code>delphi get missions</code> ·{' '}
				Search <a href="/?q=is%3Amission"><code>is:mission</code></a>,{' '}
				<a href="/?q=is%3Areproduced"><code>is:reproduced</code></a>,{' '}
				<a href="/?q=is%3Aexperimental"><code>is:experimental</code></a>,{' '}
				<a href="/?q=is%3Aprove2me"><code>is:prove2me</code></a>,{' '}
				<a href="/?q=is%3Adiscrepancy"><code>is:discrepancy</code></a>,{' '}
				<a href="/?q=is%3Adisproved"><code>is:disproved</code></a>.
			</p>
		</article>
	);
}
