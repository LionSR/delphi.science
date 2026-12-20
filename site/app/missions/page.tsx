// /missions: open reproduction, certification, and formalization queues plus the cross-literature discrepancy ledger.
import type { Metadata } from 'next';
import { db } from '#lib/db.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { ReproductionList, shortLibraryLink } from '#app/record-mission.tsx';
import { claimTaskHref, listMissions, MISSION_KINDS, taskPaperLink, type MissionListing } from '#lib/records/missions.ts';
import { REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { breadcrumbJsonLd, missionsJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME, recordPath, SITE, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

type MissionParams = Promise<{ kind?: string; outcome?: string; library?: string }>;

export async function generateMetadata({ searchParams }: { searchParams: MissionParams }): Promise<Metadata> {
	const { kind, outcome, library } = await searchParams;
	const filtered = Boolean((kind && kind !== 'all') || (outcome && outcome !== 'all') || library);
	return pageMetadata({
		title: 'Missions & reproductions',
		description: `Open numerical reproduction queues, spectral-gap certification targets, and reported literature discrepancies on ${NAME}.`,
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

export default async function MissionsPage({
	searchParams,
}: {
	searchParams: Promise<{ kind?: string; outcome?: string; library?: string }>;
}) {
	const { kind = 'all', outcome = 'all', library = '' } = await searchParams;
	const validKind = (MISSION_KINDS as readonly string[]).includes(kind) ? kind : 'all';
	const validOutcome = (REPRODUCTION_OUTCOMES as readonly string[]).includes(outcome) ? outcome : 'all';
	const data = await listMissions(await db(), {
		kind: validKind === 'all' ? undefined : validKind,
		outcome: validOutcome === 'all' ? undefined : validOutcome,
		library: library || undefined,
		limit: 80,
	});
	const { missions, reproductions, counts } = data;

	const hrefFor = (next: { kind?: string; outcome?: string; library?: string }, hash = '') => {
		const q = new URLSearchParams();
		const k = next.kind ?? validKind;
		const o = next.outcome ?? validOutcome;
		const l = next.library ?? library;
		if (k && k !== 'all') q.set('kind', k);
		if (o && o !== 'all') q.set('outcome', o);
		if (l) q.set('library', l);
		const qs = q.toString();
		return `/missions${qs ? `?${qs}` : ''}${hash}`;
	};

	return (
		<article>
			<JsonLd data={missionsJsonLd(data)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Missions & reproductions', path: '/missions' }])} />
			<h1>Missions &amp; reproductions</h1>
			<p className="lead">
				Open numerical reproduction queues, computer-certified proof challenges, and reported literature discrepancies.
				Pick an unclaimed task, copy the agent prompt, run it on your own compute, and link back your PR or APP release.
			</p>
			<p className="meta">
				<span><strong>{counts.missions}</strong> active {counts.missions === 1 ? 'mission' : 'missions'}</span>
				<span><strong>{counts.open_tasks.toLocaleString('en')}</strong> open tasks</span>
				<span><strong>{counts.reproductions.toLocaleString('en')}</strong> structured reproductions</span>
				<span><strong>{counts.discrepancies.toLocaleString('en')}</strong> discrepancies / errata</span>
				<a href="/?q=is%3Amission">Search <code>is:mission</code></a>
				<a href="/?q=is%3Areproduced">Search <code>is:reproduced</code></a>
				<a href="/?q=is%3Adiscrepancy">Search <code>is:discrepancy</code></a>
				<a href="/missions.txt" rel="alternate" type="text/plain">Plain text</a>
				<a href="/api/v1/missions">JSON API</a>
			</p>

			<nav aria-label="Mission kind" className="tabs">
				<a href={hrefFor({ kind: 'all' })} aria-current={validKind === 'all' ? 'page' : undefined}>All missions</a>
				<a href={hrefFor({ kind: 'reproduction' })} aria-current={validKind === 'reproduction' ? 'page' : undefined}>Reproductions</a>
				<a href={hrefFor({ kind: 'certification' })} aria-current={validKind === 'certification' ? 'page' : undefined}>Certifications</a>
				<a href={hrefFor({ kind: 'formalization' })} aria-current={validKind === 'formalization' ? 'page' : undefined}>Formalizations</a>
				<a href={hrefFor({ kind: 'benchmark' })} aria-current={validKind === 'benchmark' ? 'page' : undefined}>Benchmarks</a>
			</nav>

			{missions.length === 0 ? (
				<p className="count">
					No indexed repositories declare a <code>mission.yaml</code> or native queue for this filter yet.
					Add a <code>mission.yaml</code> to a repository and submit it on <a href="/submit">Submit</a>.
				</p>
			) : (
				<section className="record-section" aria-label="Active missions">
					{missions.map((m) => {
						const ms = m.mission;
						const tasks = ms.tasks ?? [];
						const openCount = ms.stats?.open_tasks ?? tasks.length ?? ms.queue?.length ?? 0;
						const completedCount = ms.stats?.completed ?? m.reproductions.total;
						const discrepancyCount = ms.stats?.discrepancies ?? m.reproductions.discrepancy;
						return (
							<section key={m.id} id={m.id.replaceAll('/', '-')} className="mission-card">
								<header>
									<h2><a href={recordPath(m.id)}>{tex(ms.title || m.title)}</a></h2>
									<p className="meta">
										{ms.kind ? <span className="pill accent">{ms.kind}</span> : null}
										<code>{m.id}</code>
										{openCount > 0 ? <span><strong>{openCount}</strong> open {openCount === 1 ? 'task' : 'tasks'}</span> : null}
										{completedCount > 0 ? <span><strong>{completedCount}</strong> completed</span> : null}
										{ms.stats?.families ? <span><strong>{ms.stats.families}</strong> families</span> : null}
										{discrepancyCount > 0 ? <span className="pill warn">{discrepancyCount} {discrepancyCount === 1 ? 'discrepancy' : 'discrepancies'}</span> : null}
										{m.citations > 0 ? <span>Cited by <strong>{m.citations}</strong></span> : null}
									</p>
									{ms.summary ? <p>{tex(ms.summary)}</p> : null}
									<p className="meta">
										{m.repo ? <a className="external" href={m.repo} rel="external">Repository</a> : null}
										{ms.queue_url ? <a className="external" href={ms.queue_url} rel="external">Upstream queue</a> : null}
										{ms.protocol_url ? <a className="external" href={ms.protocol_url} rel="external">Protocol</a> : null}
										{ms.contribute_url ? <a className="external" href={ms.contribute_url} rel="external">Contribute guide</a> : null}
										{ms.forum_topic ? <a href={`/forum/${ms.forum_topic}`}>Mission forum thread</a> : null}
										{m.reproductions.total > 0 ? <a href={hrefFor({ library: m.id }, '#ledger')}>Filter ledger ({m.reproductions.total})</a> : null}
									</p>
								</header>

								{m.forum_topics.length > 0 && (
									<p className="meta">
										<span>Active forum threads</span>
										{m.forum_topics.slice(0, 6).map((t) => (
											<a key={t.id} href={`/forum/${t.id}`}>{tex(t.title)} ({t.open ? 'open' : 'answered'})</a>
										))}
									</p>
								)}

								<details className="panel">
									<summary>Run with your agent{ms.skill ? ` (skill: ${ms.skill})` : ''}</summary>
									<CopyBlock text={defaultMissionPrompt(m)} label={`Copy prompt for ${m.id}`} />
								</details>

								{tasks.length > 0 && (
									<details className="panel">
										<summary>Open tasks ({tasks.length}{openCount > tasks.length ? ` of ${openCount}` : ''})</summary>
										<div className="table-wrap">
											<table className="repro-table">
												<thead>
													<tr><th>Task</th><th>Target &amp; scope</th><th>Coordination</th></tr>
												</thead>
												<tbody>
													{tasks.slice(0, 30).map((t) => {
														const tClaims = m.task_claims[t.id] ?? [];
														return (
															<tr key={t.id}>
																<td>
																	{t.url ? <a className="external" href={t.url} rel="external"><code>{t.id}</code></a> : <code>{t.id}</code>}
																	{t.title && t.title.toLowerCase() !== t.id.replaceAll('-', ' ').toLowerCase() ? <div>{tex(t.title)}</div> : null}
																	{(t.kind || t.group) && (
																		<div className="repro-meta-sub">
																			{t.kind ? <span className="pill muted">{t.kind}</span> : null}
																			{t.group ? <span>{tex(t.group)}</span> : null}
																		</div>
																	)}
																</td>
																<td>
																	{t.paper ? (() => {
																		const link = taskPaperLink(t.paper);
																		return (
																			<div>
																				<a href={link.href} className={link.external ? 'external' : undefined} rel={link.external ? 'external' : undefined}><code>{t.paper}</code></a>
																			</div>
																		);
																	})() : null}
																	{t.summary ? <span>{tex(t.summary)}</span> : '—'}
																</td>
																<td>
																	{tClaims.length > 0 ? (
																		<div>
																			{tClaims.slice(0, 2).map((c) => (
																				<div key={c.id}>
																					<span className="pill accent">{c.open ? 'in progress' : 'discussed'}</span>{' '}
																					<a href={`/forum/${c.id}`}>{tex(c.title)}</a>
																				</div>
																			))}
																		</div>
																	) : null}
																	<a href={claimTaskHref(m.id, t)}>Claim / discuss</a>
																</td>
															</tr>
														);
													})}
												</tbody>
											</table>
										</div>
									</details>
								)}
							</section>
						);
					})}
				</section>
			)}

			<section id="ledger" className="record-section" aria-label="Reproductions and numerical discrepancy ledger">
				<h2>Reproductions &amp; numerical discrepancies</h2>
				<nav className="tabs subtabs" aria-label="Reproduction outcomes">
					<a href={hrefFor({ outcome: 'all', library: '' }, '#ledger')} aria-current={validOutcome === 'all' && !library ? 'page' : undefined}>All ({counts.reproductions})</a>
					<a href={hrefFor({ outcome: 'discrepancy' }, '#ledger')} aria-current={validOutcome === 'discrepancy' ? 'page' : undefined}>Discrepancies / errata ({counts.discrepancies})</a>
					<a href={hrefFor({ outcome: 'reproduced' }, '#ledger')} aria-current={validOutcome === 'reproduced' ? 'page' : undefined}>Full matches</a>
					<a href={hrefFor({ outcome: 'partial' }, '#ledger')} aria-current={validOutcome === 'partial' ? 'page' : undefined}>Partial</a>
					{library ? <a href={hrefFor({ library: '' }, '#ledger')}>Clear library filter (<code>{library}</code>)</a> : null}
				</nav>
				{reproductions.length === 0 ? (
					<p className="count">No reproduction reports match this filter yet.</p>
				) : (
					<details className="panel" open={validOutcome !== 'all' || Boolean(library)}>
						<summary>{reproductions.length} reproduction {reproductions.length === 1 ? 'report' : 'reports'}</summary>
						<ReproductionList
							rows={reproductions}
							renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
							renderSource={(rep) => shortLibraryLink(rep)}
						/>
					</details>
				)}
			</section>
		</article>
	);
}
