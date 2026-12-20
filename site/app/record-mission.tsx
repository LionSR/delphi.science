// Agent reproduction mission runner, open task queue, and structured reproduction lists on mission and record pages.
import type { ReactNode } from 'react';
import { CopyBlock } from '#app/copy-block.tsx';
import type { ReproductionReport } from '#lib/records/citations.ts';
import {
	claimTaskHref, discrepancyEntries, formalVerificationInfo, isFormalDisproof, matchTaskClaims, shortLibraryLabel, taskPaperLink,
	type ForumClaim, type MissionData, type MissionTask, type PaperMissionTask,
} from '#lib/records/missions.ts';
import { recordPath, SITE, tex } from '#lib/view.ts';

function outcomePillClass(rep: ReproductionReport): string {
	if (rep.outcome === 'discrepancy' || rep.outcome === 'failed') return 'pill warn';
	if (rep.outcome === 'reproduced') return 'pill accent';
	return 'pill muted';
}

function outcomeLabel(rep: ReproductionReport): string {
	const formal = formalVerificationInfo(rep);
	if (formal) {
		if (isFormalDisproof(rep)) return 'disproved';
		if (rep.outcome === 'reproduced') return 'proved';
		return rep.outcome;
	}
	if (rep.outcome === 'reproduced') return 'full match';
	return rep.outcome;
}

const shortLibraryName = shortLibraryLabel;

function taskDisplayTitle(t: MissionTask): { label: string; slug: string | null } {
	const slugNorm = t.id.replaceAll('-', ' ').toLowerCase();
	const title = (t.title ?? '').trim();
	if (!title || title.toLowerCase() === slugNorm) return { label: title || t.id, slug: null };
	return { label: title, slug: t.id };
}

export function MissionTaskList({
	missionId,
	tasks,
	claimsFor,
	limit = 60,
}: {
	missionId: string;
	tasks: MissionTask[];
	claimsFor: (taskId: string) => ForumClaim[];
	limit?: number;
}) {
	return (
		<ol className="mission-task-list">
			{tasks.slice(0, limit).map((t) => {
				const claims = claimsFor(t.id);
				const paperLink = t.paper ? taskPaperLink(t.paper) : null;
				const { label, slug } = taskDisplayTitle(t);
				const tagParts = [t.kind, t.group].filter(Boolean);
				return (
					<li key={t.id} className="mission-task">
						<div className="mission-task-head">
							<div className="mission-task-id">
								{t.url ? (
									<a className="mission-task-title external" href={t.url} rel="external">{tex(label)}</a>
								) : (
									<span className="mission-task-title">{tex(label)}</span>
								)}
								{slug ? <code className="mission-task-slug">{slug}</code> : null}
								{paperLink ? (
									<a
										href={paperLink.href}
										className={paperLink.external ? 'mission-task-paper external' : 'mission-task-paper'}
										rel={paperLink.external ? 'external' : undefined}
									>
										<code>{t.paper}</code>
									</a>
								) : null}
								{tagParts.length > 0 ? <span className="mission-task-meta">{tex(tagParts.join(' · '))}</span> : null}
							</div>
							<div className="mission-task-actions">
								{claims.slice(0, 2).map((c) => (
									<a key={c.id} className="pill accent" href={`/forum/${c.id}`} title={c.title}>
										{c.open ? 'in progress' : 'discussed'} · #{c.id}
									</a>
								))}
								<a className="mission-claim" href={claimTaskHref(missionId, t)}>Claim</a>
							</div>
						</div>
						{t.summary ? <p className="mission-task-summary">{tex(t.summary)}</p> : null}
					</li>
				);
			})}
		</ol>
	);
}

function DiscrepancyNote({ rep, className }: { rep: ReproductionReport; className: string }) {
	const entries = discrepancyEntries(rep);
	if (!entries.length) return null;
	return (
		<p className={className}>
			<strong>{entries.length === 1 ? 'Discrepancy:' : 'Discrepancies:'}</strong>{' '}
			{entries.map((entry, idx) => (
				<span key={entry.id ?? `${entry.title}:${idx}`}>
					{idx > 0 && ' · '}
					{entry.url ? (
						<a className="external" href={entry.url} rel="external">{tex(entry.title)}</a>
					) : tex(entry.title)}
				</span>
			))}
		</p>
	);
}

export function ReproductionList({
	rows,
	renderTitle,
	renderSource,
}: {
	rows: ReproductionReport[];
	renderTitle: (rep: ReproductionReport) => ReactNode;
	renderSource?: (rep: ReproductionReport) => ReactNode;
}) {
	return (
		<ol className="repro-list">
			{rows.map((rep) => {
				const formal = formalVerificationInfo(rep);
				const compute = [
					rep.compute,
					rep.runtime,
					formal?.toolchain ? `${formal.toolchain}${formal.mathlibRev ? ` · Mathlib ${formal.mathlibRev.slice(0, 7)}` : ''}` : '',
				].filter(Boolean).join(' · ');
				const src = renderSource?.(rep);
				return (
					<li key={rep.id} className="repro-item">
						<div className="repro-head">
							<span className="title">{renderTitle(rep)}</span>
							<span className="repro-badges">
								<span className={outcomePillClass(rep)}>{outcomeLabel(rep)}</span>
								{rep.verified ? <span className="pill">{formal ? 'Lean-checked' : 'verified'}</span> : null}
							</span>
						</div>
						{(src || rep.artifact_url) && (
							<p className="meta">
								{src}
								{rep.artifact_url ? <a className="external" href={rep.artifact_url} rel="external">{formal ? `${formal.platformLabel} mission` : 'Artifact'}</a> : null}
							</p>
						)}
						<DiscrepancyNote rep={rep} className="repro-note" />
						{rep.coverage ? <p className="repro-detail">{tex(rep.coverage)}</p> : null}
						{compute ? <p className="repro-compute">{tex(compute)}</p> : null}
					</li>
				);
			})}
		</ol>
	);
}

export function shortLibraryLink(rep: ReproductionReport): ReactNode {
	if (rep.library_id) return <a href={recordPath(rep.library_id)} title={rep.library_title || rep.library_id}>{shortLibraryName(rep.library_title, rep.library_id)}</a>;
	if (rep.source_record_id) return <a href={recordPath(rep.source_record_id)} title={rep.source_title || rep.source_record_id}>{shortLibraryName(rep.source_title, rep.source_record_id)}</a>;
	const formal = formalVerificationInfo(rep);
	if (formal) {
		return formal.missionUrl
			? <a className="external" href={formal.missionUrl} rel="external">{formal.platformLabel}</a>
			: <span>{formal.platformLabel}</span>;
	}
	return rep.submitted_by ? <span>@{rep.submitted_by}</span> : null;
}

/** Library/repository runner prompt, open task queue with forum claims, and papers reproduced using this codebase. */
export function RecordMissionSection({
	id,
	record,
	libRepros,
	missionTopics = [],
}: {
	id: string;
	record: Record<string, unknown>;
	libRepros: ReproductionReport[];
	missionTopics?: ForumClaim[];
}) {
	const mission = record.mission as MissionData | undefined;
	const showRunner = Boolean(
		mission || (record.agent_ready && record.repo && (record.source === 'github' || record.source === 'app')),
	);
	if (!showRunner && libRepros.length === 0) return null;
	const tasks = mission?.tasks ?? [];
	const openCount = mission?.stats?.open_tasks ?? tasks.length ?? mission?.queue?.length ?? 0;
	const defaultPrompt = mission?.prompt || [
		`Use ${String(record.repo || record.url)} (${id}) to reproduce or optimize a paper on my machine.`,
		mission?.skill ? `Read the repository skill at ${mission.skill} first.` : 'Read AGENTS.md / README.md in the repository first.',
		mission?.queue?.length ? `Open target queue: ${mission.queue.slice(0, 8).join(', ')}.` : 'Pick a target paper (or one of my own prior papers).',
		`Before running, check ${SITE}/missions (or Delphi CLI / MCP) for existing partial reproductions, forum claims, and known errata on the target paper.`,
		'Run the computation, open a PR (or APP release), and submit the structured coverage, discrepancy, and compute report back to Delphi.',
	].join('\n');

	return (
		<section id="mission" className="record-section" aria-label="Reproduction workflow">
			<div className="author-section-heading">
				<div>
					{mission?.kind ? <p className="author-kicker">{mission.kind}</p> : null}
					<h2>{mission?.title ? tex(mission.title) : 'Run with your agent'}</h2>
				</div>
				<a href="/missions">All missions</a>
			</div>
			{mission?.summary ? <p className="mission-summary">{tex(mission.summary)}</p> : null}
			{(openCount > 0 || mission?.stats?.completed || mission?.stats?.discrepancies || mission?.queue_url || mission?.contribute_url || mission?.forum_topic) && (
				<div className="mission-links">
					{mission?.forum_topic ? <a className="mission-primary-link" href={`/forum/${mission.forum_topic}`}>Forum thread</a> : null}
					{mission?.queue_url ? <a className="external" href={mission.queue_url} rel="external">Queue</a> : null}
					{mission?.contribute_url ? <a className="external" href={mission.contribute_url} rel="external">Contribute</a> : null}
					{openCount > 0 ? <span className="mission-stat-inline"><strong>{openCount}</strong> open</span> : null}
					{mission?.stats?.completed ? (
						libRepros.length > 0 ? (
							<a className="mission-stat-inline" href={`/missions?library=${encodeURIComponent(id)}#ledger`}><strong>{mission.stats.completed}</strong> completed</a>
						) : (
							<span className="mission-stat-inline"><strong>{mission.stats.completed}</strong> completed</span>
						)
					) : null}
					{mission?.stats?.discrepancies ? (
						<a className="pill warn" href={`/missions?library=${encodeURIComponent(id)}&outcome=discrepancy#ledger`}>
							{mission.stats.discrepancies} {mission.stats.discrepancies === 1 ? 'discrepancy' : 'discrepancies'}
						</a>
					) : null}
				</div>
			)}
			{tasks.length === 0 && mission?.queue && mission.queue.length > 0 && (
				<p className="meta">
					<span>Open queue</span>
					{mission.queue.slice(0, 15).map((q) => {
						const link = taskPaperLink(q);
						return <a key={q} href={link.href} className={link.external ? 'external' : undefined} rel={link.external ? 'external' : undefined}><code>{q}</code></a>;
					})}
				</p>
			)}
			{(showRunner || tasks.length > 0) && (
				<div className="mission-disclosures">
					{showRunner && (
						<details className="mission-disclosure">
							<summary>
								<span>Copy agent prompt</span>
								{mission?.skill ? <span className="mission-disclosure-hint">{mission.skill}</span> : null}
							</summary>
							<CopyBlock text={defaultPrompt} label="Copy prompt" />
						</details>
					)}
					{tasks.length > 0 && (
						<details className="mission-disclosure">
							<summary>
								<span>Open tasks</span>
								<span className="mission-disclosure-hint">{tasks.length}{openCount > tasks.length ? ` of ${openCount}` : ''}</span>
							</summary>
							<MissionTaskList
								missionId={id}
								tasks={tasks}
								claimsFor={(taskId) => matchTaskClaims(taskId, missionTopics, mission?.forum_topic)}
							/>
						</details>
					)}
				</div>
			)}
			{libRepros.length > 0 && (() => {
				const libDiscrepancies = libRepros.filter((r) => r.outcome === 'discrepancy').length;
				return (
					<div className="mission-record-repros">
						<div className="author-section-heading">
							<h3>Reproduced papers ({libRepros.length})</h3>
							<p className="count">
								{libDiscrepancies > 0 && (
									<>
										<a href={`/missions?library=${encodeURIComponent(id)}&outcome=discrepancy#ledger`}>Discrepancies ({libDiscrepancies})</a>
										{' · '}
									</>
								)}
								<a href={`/missions?library=${encodeURIComponent(id)}#ledger`}>Open full ledger</a>
							</p>
						</div>
						<ReproductionList
							rows={libRepros.slice(0, 10)}
							renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
						/>
					</div>
				);
			})()}
		</section>
	);
}

/** Above-the-fold reproduction summary attached directly under a paper's header (parallels Reception summary). */
export function RecordReproductionCallout({
	reproductions,
	openTasks = [],
}: {
	reproductions: ReproductionReport[];
	openTasks?: PaperMissionTask[];
}) {
	if (!reproductions.length && !openTasks.length) return null;
	const top = reproductions[0];
	if (!top) {
		const first = openTasks[0];
		return (
			<section id="reproductions" className="reception" aria-label="Open reproduction tasks">
				<p className="reception-kicker">Open reproduction {openTasks.length === 1 ? 'task' : 'tasks'}</p>
				<p>
					Targeted by <a href={recordPath(first.mission_id)}><strong>{first.mission_title}</strong></a>
					{' '}({openTasks.length} open {openTasks.length === 1 ? 'task' : 'tasks'}).
				</p>
				<p className="meta">
					<a href="#reproduction-details">View &amp; claim {openTasks.length === 1 ? 'task' : 'tasks'}</a>
					{first.forum_topic ? <a href={`/forum/${first.forum_topic}`}>Mission forum thread</a> : null}
					<a href="/missions">All missions</a>
				</p>
			</section>
		);
	}
	const formal = formalVerificationInfo(top);
	const disproved = isFormalDisproof(top);
	const isWarn = top.outcome === 'discrepancy' || top.outcome === 'failed';
	const compute = [
		top.compute,
		top.runtime,
		formal?.toolchain ? `${formal.toolchain}${formal.mathlibRev ? ` · Mathlib ${formal.mathlibRev.slice(0, 7)}` : ''}` : '',
	].filter(Boolean).join(' · ');
	const extraCount = reproductions.length - 1;
	const libLink = shortLibraryLink(top);
	const kicker = formal
		? (disproved
			? 'Formal verification · disproof'
			: top.outcome === 'discrepancy'
				? 'Formal verification · discrepancy'
				: 'Formal verification · Lean 4')
		: (top.outcome === 'discrepancy'
			? 'Numerical reproduction · discrepancy'
			: top.outcome === 'failed'
				? 'Numerical reproduction · failed'
				: 'Numerical reproduction');
	const leadPrefix = formal
		? (disproved
			? 'Formally disproved via'
			: top.outcome === 'reproduced'
				? 'Formally proved via'
				: top.outcome === 'partial'
					? 'Partially formalized via'
					: 'Formalization discrepancy via')
		: (top.outcome === 'reproduced'
			? 'Reproduced via'
			: top.outcome === 'partial'
				? 'Partially reproduced via'
				: top.outcome === 'discrepancy'
					? 'Discrepancy reported via'
					: 'Reproduction attempt failed via');
	return (
		<section
			id="reproductions"
			className={isWarn ? 'reception is-warn' : 'reception'}
			aria-label={formal ? 'Formal verification summary' : 'Numerical reproduction summary'}
		>
			<p className="reception-kicker">{kicker}</p>
			<div className="repro-callout-head">
				<p>
					{leadPrefix} <strong>{libLink ?? 'community report'}</strong>
					{extraCount > 0 ? ` (+${extraCount} more ${extraCount === 1 ? 'report' : 'reports'})` : ''}
				</p>
				<span className="repro-badges">
					<span className={outcomePillClass(top)}>{outcomeLabel(top)}</span>
					{top.verified ? <span className="pill">{formal ? 'Lean-checked' : 'verified'}</span> : null}
				</span>
			</div>
			<DiscrepancyNote rep={top} className="repro-callout-note" />
			{top.coverage ? <p className="repro-callout-detail">{tex(top.coverage)}</p> : null}
			{compute ? <p className="repro-compute">{tex(compute)}</p> : null}
			<p className="meta">
				{top.artifact_url ? <a className="external" href={top.artifact_url} rel="external">{formal ? `${formal.platformLabel} mission` : 'Benchmark report'}</a> : null}
				{extraCount > 0 ? <a href="#reproduction-details">Compare all {reproductions.length} reports</a> : null}
				{openTasks.length > 0 ? (
					<a href="#reproduction-details">{openTasks.length} open follow-up {openTasks.length === 1 ? 'task' : 'tasks'}</a>
				) : null}
				<a href={isWarn ? '/missions?outcome=discrepancy#ledger' : '/missions#ledger'}>Missions ledger</a>
			</p>
		</section>
	);
}

/** Competing reproductions comparison and open follow-up mission tasks targeting this paper. */
export function RecordReproductionsSection({
	reproductions,
	openTasks = [],
}: {
	reproductions: ReproductionReport[];
	openTasks?: PaperMissionTask[];
}) {
	if (reproductions.length <= 1 && openTasks.length === 0) return null;
	const full = reproductions.filter((r) => r.outcome === 'reproduced').length;
	const partial = reproductions.filter((r) => r.outcome === 'partial').length;
	const discrepancies = reproductions.filter((r) => r.outcome === 'discrepancy').length;
	const verified = reproductions.filter((r) => r.verified).length;

	// Group open tasks by mission so each mission's tasks render cleanly with one header.
	const byMission = new Map<string, { missionId: string; title: string; forumTopic?: number; tasks: MissionTask[]; claims: Map<string, ForumClaim[]> }>();
	for (const item of openTasks) {
		let group = byMission.get(item.mission_id);
		if (!group) {
			group = { missionId: item.mission_id, title: item.mission_title, forumTopic: item.forum_topic, tasks: [], claims: new Map() };
			byMission.set(item.mission_id, group);
		}
		group.tasks.push(item.task);
		group.claims.set(item.task.id, item.claims);
	}

	return (
		<section id="reproduction-details" className="record-section" aria-label="Reproductions and open follow-up tasks">
			{reproductions.length > 1 && (
				<>
					<div className="author-section-heading">
						<h2>Competing reproductions &amp; audits ({reproductions.length})</h2>
						<a href="/missions?outcome=discrepancy#ledger">All literature discrepancies</a>
					</div>
					<p className="meta">
						{full > 0 ? <span className="pill accent">{full} full {full === 1 ? 'match' : 'matches'}</span> : null}
						{partial > 0 ? <span className="pill muted">{partial} partial</span> : null}
						{discrepancies > 0 ? <span className="pill warn">{discrepancies} {discrepancies === 1 ? 'discrepancy' : 'discrepancies'}</span> : null}
						{verified > 0 ? <span>{verified} verified</span> : null}
					</p>
					<ReproductionList
						rows={reproductions}
						renderTitle={(rep) => shortLibraryLink(rep) ?? '—'}
					/>
				</>
			)}
			{openTasks.length > 0 && (
				<div className={reproductions.length > 1 ? 'mission-record-repros' : undefined}>
					{reproductions.length > 1 ? <h3>Open follow-up tasks ({openTasks.length})</h3> : <h2>Open reproduction {openTasks.length === 1 ? 'task' : 'tasks'} ({openTasks.length})</h2>}
					{[...byMission.values()].map((group) => (
						<div key={group.missionId} className="paper-mission-tasks">
							<p className="meta">
								<span>Mission: <a href={recordPath(group.missionId)}><strong>{group.title}</strong></a></span>
								{group.forumTopic ? <a href={`/forum/${group.forumTopic}`}>Forum thread</a> : null}
								<a href={`/missions#${group.missionId.replaceAll('/', '-')}`}>Mission queue</a>
							</p>
							<MissionTaskList
								missionId={group.missionId}
								tasks={group.tasks}
								claimsFor={(tid) => group.claims.get(tid) ?? []}
							/>
						</div>
					))}
				</div>
			)}
		</section>
	);
}
