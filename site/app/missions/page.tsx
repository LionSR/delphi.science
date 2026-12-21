// /missions: open reproduction, certification, and formalization tasks, plus reproduction and verification reports.
import type { Metadata } from 'next';
import { db } from '#lib/db.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { MissionTaskList, ReproductionList, shortLibraryLink } from '#app/record-mission.tsx';
import { Pager, pageParam } from '#lib/pager.ts';
import { listMissions, MISSION_KINDS, VERIFICATION_MODES, type MissionKind, type MissionListing, type VerificationMode } from '#lib/records/missions.ts';
import { REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { breadcrumbJsonLd, missionsJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME, recordPath, SITE, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

const REPORTS_PAGE_SIZE = 20;
const KIND_LABELS: Record<MissionKind, string> = {
	reproduction: 'Reproductions',
	certification: 'Certifications',
	formalization: 'Formalizations',
	benchmark: 'Benchmarks',
	research: 'Research',
};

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

function defaultMissionPrompt(m: MissionListing): string {
	const ms = m.mission;
	if (ms.prompt) return ms.prompt;
	return [
		`Use ${m.repo || m.url} (${m.id}) to work on an open task on my machine.`,
		ms.skill ? `Read ${ms.skill} in the repository first.` : 'Read AGENTS.md / README.md in the repository first.',
		`Before running compute, check ${SITE}/missions and Delphi forum threads for existing claims, partial reproductions, and known discrepancies.`,
		'Run the calculation or formalization, open a PR (or APP release), and submit coverage, compute, runtime, and any discrepancies back to Delphi.',
	].join('\n');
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

	const pages = Math.max(1, Math.ceil(reproductions.length / REPORTS_PAGE_SIZE));
	const page = Math.min(pageParam(rawPage), pages);
	const start = (page - 1) * REPORTS_PAGE_SIZE;
	const shownRepros = reproductions.slice(start, start + REPORTS_PAGE_SIZE);

	const hrefFor = (next: { kind?: string; outcome?: string; verification?: string; library?: string }, hash = '') => {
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
				Open reproduction tasks, certification targets, formal verifications, and reported discrepancies.
				Claim an open task in the forum, run it with your agent, and link back your PR or release.
			</p>

			<dl className="author-metrics" aria-label="Mission summary">
				<div><dt>Active missions</dt><dd><a href="#missions">{counts.missions.toLocaleString('en')}</a></dd></div>
				<div><dt>Open tasks</dt><dd><a href="#missions">{counts.open_tasks.toLocaleString('en')}</a></dd></div>
				<div><dt>Reports</dt><dd><a href={hrefFor({ outcome: 'all', verification: 'all', library: '' }, '#reports')}>{counts.reproductions.toLocaleString('en')}</a></dd></div>
				{counts.formal > 0 ? (
					<div><dt>Formal Lean</dt><dd><a href={hrefFor({ outcome: 'all', verification: 'formal', library: '' }, '#reports')}>{counts.formal.toLocaleString('en')}</a></dd></div>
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

			{missions.length === 0 ? (
				<p className="count">
					No repositories declare a <code>mission.yaml</code> for this filter yet.
					Add a <code>mission.yaml</code> to a repository and submit it on <a href="/submit">Submit</a>.
				</p>
			) : (
				<section id="missions" className="missions-list" aria-label="Active missions">
					{missions.map((m) => {
						const ms = m.mission;
						const tasks = ms.tasks ?? [];
						const openCount = ms.stats?.open_tasks ?? tasks.length ?? ms.queue?.length ?? 0;
						const completedCount = ms.stats?.completed ?? m.reproductions.total;
						const discrepancyCount = ms.stats?.discrepancies ?? m.reproductions.discrepancy;
						const extraThreads = m.forum_topics.filter((t) => t.id !== ms.forum_topic);
						return (
							<section key={m.id} id={m.id.replaceAll('/', '-')} className="mission-card">
								<div className="mission-card-head">
									<div className="mission-card-title">
										{ms.kind ? <p className="author-kicker">{ms.kind}</p> : null}
										<h2><a href={recordPath(m.id)}>{tex(ms.title || m.title)}</a></h2>
									</div>
									<div className="mission-card-stats">
										{openCount > 0 ? <span className="pill">{openCount} open</span> : null}
										{completedCount > 0 ? (
											m.reproductions.total > 0 ? (
												<a className="pill" href={hrefFor({ library: m.id, outcome: 'all' }, '#reports')}>{m.reproductions.total} tracked</a>
											) : (
												<span className="pill muted">{completedCount} completed</span>
											)
										) : null}
										{discrepancyCount > 0 ? (
											<a className="pill warn" href={hrefFor({ library: m.id, outcome: 'discrepancy' }, '#reports')}>
												{discrepancyCount} {discrepancyCount === 1 ? 'discrepancy' : 'discrepancies'}
											</a>
										) : null}
									</div>
								</div>

								{ms.summary ? <p className="mission-summary">{tex(ms.summary)}</p> : null}

								<div className="mission-links">
									{ms.forum_topic ? <a className="mission-primary-link" href={`/forum/${ms.forum_topic}`}>Forum thread</a> : null}
									{m.repo ? <a className="external" href={m.repo} rel="external">Repository</a> : null}
									{ms.queue_url ? <a className="external" href={ms.queue_url} rel="external">Task list</a> : null}
									{ms.contribute_url ? <a className="external" href={ms.contribute_url} rel="external">Contribute</a> : null}
									{extraThreads.slice(0, 3).map((t) => (
										<a key={t.id} href={`/forum/${t.id}`}>#{t.id} {tex(t.title)}</a>
									))}
								</div>

								<div className="mission-disclosures">
									<details className="mission-disclosure">
										<summary>
											<span>Run with your agent</span>
											{ms.skill ? <span className="mission-disclosure-hint">{ms.skill}</span> : null}
										</summary>
										<CopyBlock text={defaultMissionPrompt(m)} label={`Copy prompt for ${m.id}`} />
									</details>

									{tasks.length > 0 && (
										<details className="mission-disclosure">
											<summary>
												<span>Open tasks</span>
												<span className="mission-disclosure-hint">{tasks.length}{openCount > tasks.length ? ` of ${openCount}` : ''}</span>
											</summary>
											<MissionTaskList
												missionId={m.id}
												tasks={tasks}
												claimsFor={(taskId) => m.task_claims[taskId] ?? []}
											/>
										</details>
									)}
								</div>
							</section>
						);
					})}
				</section>
			)}

			<section id="reports" className="record-section" aria-labelledby="reports-heading">
				<div className="author-section-heading">
					<div>
						<h2 id="reports-heading">Reproductions, formal verifications, and discrepancies</h2>
						<p className="count">
							{pages > 1
								? `Showing ${start + 1}–${start + shownRepros.length} of ${reproductions.length} reports`
								: `${reproductions.length} ${reproductions.length === 1 ? 'report' : 'reports'}`}
							{validVerification !== 'all' ? ` · ${validVerification}` : ''}
							{library ? <> for <code>{library}</code></> : null}
						</p>
					</div>
				</div>
				<nav className="tabs subtabs" aria-label="Report filters">
					<a href={hrefFor({ outcome: 'all', verification: 'all', library: '' }, '#reports')} aria-current={validOutcome === 'all' && validVerification === 'all' && !library ? 'page' : undefined}>All ({counts.reproductions})</a>
					<a href={hrefFor({ outcome: 'discrepancy', verification: 'all' }, '#reports')} aria-current={validOutcome === 'discrepancy' && validVerification === 'all' ? 'page' : undefined}>Discrepancies ({counts.discrepancies})</a>
					<a href={hrefFor({ outcome: 'reproduced', verification: 'all' }, '#reports')} aria-current={validOutcome === 'reproduced' && validVerification === 'all' ? 'page' : undefined}>Full matches</a>
					<a href={hrefFor({ outcome: 'partial', verification: 'all' }, '#reports')} aria-current={validOutcome === 'partial' && validVerification === 'all' ? 'page' : undefined}>Partial</a>
					{(counts.formal > 0 || validVerification === 'formal') ? (
						<a href={hrefFor({ outcome: 'all', verification: 'formal' }, '#reports')} aria-current={validVerification === 'formal' ? 'page' : undefined}>Formal Lean ({counts.formal})</a>
					) : null}
					{(counts.reproductions > counts.formal || validVerification === 'numerical') ? (
						<a href={hrefFor({ outcome: 'all', verification: 'numerical' }, '#reports')} aria-current={validVerification === 'numerical' ? 'page' : undefined}>Numerical ({Math.max(0, counts.reproductions - counts.formal)})</a>
					) : null}
					{library ? <a href={hrefFor({ library: '' }, '#reports')}>Clear filter</a> : null}
				</nav>
				{shownRepros.length === 0 ? (
					<p className="count">
						No reproduction or verification reports match this filter yet.
						{(validOutcome !== 'all' || validVerification !== 'all' || library) && (
							<> <a href={hrefFor({ outcome: 'all', verification: 'all', library: '' }, '#reports')}>Clear filters</a>.</>
						)}
					</p>
				) : (
					<>
						<ReproductionList
							rows={shownRepros}
							showMode={validVerification === 'all' && counts.formal > 0 && counts.reproductions > counts.formal}
							renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
							renderSource={(rep) => shortLibraryLink(rep)}
						/>
						<Pager
							page={page}
							pages={pages}
							path="/missions"
							params={{
								...(validKind !== 'all' ? { kind: validKind } : {}),
								...(validOutcome !== 'all' ? { outcome: validOutcome } : {}),
								...(validVerification !== 'all' ? { verification: validVerification } : {}),
								...(library ? { library } : {}),
							}}
						/>
					</>
				)}
			</section>

			<p className="count author-method">
				Machine-readable:{' '}
				<a href="/missions.txt" rel="alternate" type="text/plain">plain text</a> ·{' '}
				<a href="/api/v1/missions">JSON API</a> ·{' '}
				CLI <code>delphi get missions</code> ·{' '}
				Search <a href="/?q=is%3Amission"><code>is:mission</code></a>,{' '}
				<a href="/?q=is%3Areproduced"><code>is:reproduced</code></a>,{' '}
				<a href="/?q=is%3Aprove2me"><code>is:prove2me</code></a>,{' '}
				<a href="/?q=is%3Adiscrepancy"><code>is:discrepancy</code></a>,{' '}
				<a href="/?q=is%3Adisproved"><code>is:disproved</code></a>.
			</p>
		</article>
	);
}
