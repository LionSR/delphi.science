// Agent reproduction mission runner, open task queue, and structured reproduction lists on mission and record pages.
import type { ReactNode } from 'react';
import { CopyBlock } from '#app/copy-block.tsx';
import { Icon } from '#app/glyph.tsx';
import type { ReproductionReport } from '#lib/records/citations.ts';
import {
	claimTaskHref, CONFIDENCE_MEANING, defaultMissionPrompt, discrepancyEntries, experimentalRealizationInfo, formalVerificationInfo, isFormalDisproof,
	matchTaskClaims, reproductionPaperStatus, reproductionScores, SEVERITY_MEANING, shortLibraryLabel, taskPaperLink,
	type ForumClaim, type MissionData, type MissionTask, type PaperMissionTask,
} from '#lib/records/missions.ts';
import { recordPath, SITE, tex } from '#lib/view.ts';

function outcomePillClass(rep: ReproductionReport): string {
	const { severity } = reproductionScores(rep);
	const status = reproductionPaperStatus(rep);
	if (rep.outcome === 'failed') return 'pill warn';
	if (rep.outcome === 'discrepancy') {
		if ((severity ?? 0) >= 4 || status !== 'unconfirmed') return 'pill warn';
		return 'pill muted';
	}
	if (rep.outcome === 'reproduced') return 'pill accent';
	if ((severity ?? 0) >= 5) return 'pill warn';
	return 'pill muted';
}

function formalMetric(rep: ReproductionReport, key: string): string {
	const m = rep.metrics as Record<string, unknown> | null | undefined;
	const v = m?.[key];
	return typeof v === 'string' ? v.trim() : '';
}

/** Author-linked Lean formalization that Delphi has not checked (indexer/lean_links.py, status "linked"). */
function isLinkedFormalization(rep: ReproductionReport): boolean {
	return formalMetric(rep, 'status') === 'linked';
}

/** Link text for a formal report's artifact: a Prove2Me theorem/mission, a Palomar entry, or Lean source files. */
function formalArtifactLabel(rep: ReproductionReport, formal: NonNullable<ReturnType<typeof formalVerificationInfo>>): string {
	if (rep.artifact_url && /\/theorems\//i.test(rep.artifact_url)) return `${formal.platformLabel} theorem`;
	if (formal.missionId) return `${formal.platformLabel} mission`;
	return formalMetric(rep, 'artifact_label') || `${formal.platformLabel} formalization`;
}

function outcomeLabel(rep: ReproductionReport): string {
	const formal = formalVerificationInfo(rep);
	if (formal) {
		if (isFormalDisproof(rep)) return 'disproved';
		if (isLinkedFormalization(rep)) return 'linked';
		if (rep.outcome === 'reproduced') return 'proved';
		if (rep.outcome === 'partial' && !rep.verified) return 'Lean linked';
		return rep.outcome;
	}
	const exp = experimentalRealizationInfo(rep);
	if (exp) {
		if (exp.status === 'linked') return 'linked';
		if (rep.outcome === 'reproduced') return 'realized';
		return rep.outcome;
	}
	if (rep.outcome === 'reproduced') return 'full match';
	if (rep.outcome === 'discrepancy' && reproductionPaperStatus(rep) === 'unconfirmed') {
		const { severity } = reproductionScores(rep);
		return (severity ?? 0) >= 4 ? 'discrepancy' : 'unconfirmed';
	}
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

function compactScope(coverage: string): string {
	const s = (coverage || '').trim();
	if (!s) return '';
	const colon = s.indexOf(':');
	if (colon > 0 && colon <= 48) return s.slice(0, colon).trim();
	if (s.length <= 70 && !s.endsWith('…')) return s;
	return '';
}

function compactCompute(compute: string, runtime: string): string {
	const parts: string[] = [];
	const c = (compute || '').trim();
	if (c && c.length <= 72 && !c.endsWith('…') && !c.includes('$')) parts.push(c);
	const r = (runtime || '').trim();
	if (r && r.length <= 40) parts.push(r);
	return parts.join(' · ');
}

function confirmedByLabel(confirmedBy?: string): string {
	if (confirmedBy === 'author') return 'confirmed by source author';
	if (confirmedBy === 'erratum') return 'confirmed in published erratum';
	if (confirmedBy === 'auditor') return 'confirmed by independent audit';
	if (confirmedBy === 'formalizer') return 'checked by formalizer';
	if (confirmedBy === 'none') return 'unaudited AI note';
	return '';
}

function FindingsList({ rep, max = 3 }: { rep: ReproductionReport; max?: number }) {
	const entries = discrepancyEntries(rep);
	if (!entries.length) return null;
	const formal = formalVerificationInfo(rep);
	const moreUrl = formal?.auditUrl || formal?.notesUrl || rep.artifact_url;
	const shown = entries.slice(0, max);
	const extra = entries.length - shown.length;
	return (
		<ul className="repro-findings">
			{shown.map((entry, idx) => {
				const confNote = confirmedByLabel(entry.confirmedBy);
				const confTitle = [
					entry.confidence ? `C${entry.confidence}: ${CONFIDENCE_MEANING[entry.confidence] ?? ''}` : '',
					confNote,
				].filter(Boolean).join(' · ');
				const tagText = entry.confirmedBy === 'author'
					? (entry.status === 'open' ? 'author-confirmed · open' : 'author-confirmed')
					: entry.confirmedBy === 'none'
						? 'AI unaudited'
						: entry.status === 'open'
							? 'open'
							: '';
				return (
					<li key={entry.id ?? `${entry.title}:${idx}`}>
						{entry.severity ? (
							<span className={`score-pill sev-${entry.severity}`} title={`S${entry.severity}: ${SEVERITY_MEANING[entry.severity] ?? ''}`}>
								S{entry.severity}
							</span>
						) : null}
						{entry.confidence ? (
							<span className="score-pill conf" title={confTitle}>
								C{entry.confidence}
							</span>
						) : null}
						{entry.url ? (
							<a className="external" href={entry.url} rel="external">{tex(entry.title)}</a>
						) : (
							<span>{tex(entry.title)}</span>
						)}
						{entry.sourceUrl ? (
							<a
								className="repro-verification external"
								href={entry.sourceUrl}
								rel="external"
								title={`Jump to cited passage${entry.sourceVersion ? ` (${entry.sourceVersion})` : ''}`}
							>
								{entry.location && entry.location.length <= 24 ? entry.location : 'arXiv passage'}
							</a>
						) : null}
						{tagText ? <span className="repro-verification">{tagText}</span> : null}
					</li>
				);
			})}
			{extra > 0 && moreUrl ? (
				<li className="repro-findings-more">
					<a className="external" href={moreUrl} rel="external">+{extra} more in report</a>
				</li>
			) : null}
		</ul>
	);
}

export function ReproductionList({
	rows,
	renderTitle,
	renderSource,
	showMode = false,
	compact = false,
}: {
	rows: ReproductionReport[];
	renderTitle: (rep: ReproductionReport) => ReactNode;
	renderSource?: (rep: ReproductionReport) => ReactNode;
	showMode?: boolean;
	compact?: boolean;
}) {
	return (
		<ol className="repro-list">
			{rows.map((rep) => {
				const formal = formalVerificationInfo(rep);
				const exp = experimentalRealizationInfo(rep);
				const modeLabel = formal ? 'Lean 4' : exp ? 'Experiment' : 'Numerical';
				const isTheoremUrl = Boolean(rep.artifact_url && /\/theorems\//i.test(rep.artifact_url));
				const scope = (isTheoremUrl && formal?.missionName) ? formal.missionName : exp ? '' : compactScope(rep.coverage);
				const artifactLinkText = formal
					? (formal.artifactLabel || `${formal.platformLabel} ${isTheoremUrl ? 'theorem' : 'mission'}`)
					: exp
						? (exp.artifactLabel || exp.venue || 'Experiment paper')
						: 'Benchmark report';
				const toolchain = formal?.toolchain ? `${formal.toolchain}${formal.mathlibRev ? ` · Mathlib ${formal.mathlibRev.slice(0, 7)}` : ''}` : '';
				const compute = [
					compactCompute(rep.compute, rep.runtime),
					exp?.hardware && !rep.compute.includes(exp.hardware) ? exp.hardware : '',
					exp?.section ? exp.section : '',
					formal?.theorems ? `${formal.theorems.toLocaleString('en')} Lean ${formal.theorems === 1 ? 'theorem' : 'theorems'}` : '',
					formal?.contributors ? `${formal.contributors.toLocaleString('en')} ${formal.contributors === 1 ? 'contributor' : 'contributors'}` : '',
					formal?.captain ? `captain: ${formal.captain}` : '',
					toolchain,
				].filter(Boolean).join(' · ');
				const src = renderSource?.(rep);
				const verificationLabel = compact ? [
					rep.verified ? (formal ? 'Lean-checked' : 'verified') : '',
					formal?.audited === true ? 'audited' : formal?.audited === false ? 'audit pending' : '',
				].filter(Boolean).join(' · ') : '';
				const verificationTitle = formal?.audited === true
					? 'Mission goal statements and definitions audited for faithfulness'
					: formal?.audited === false
						? 'Lean 4 proof compiled; statement faithfulness audit pending'
						: undefined;
				return (
					<li key={rep.id} className="repro-item">
						<div className="repro-head">
							<span className="repro-head-left">
								<span className="title">{renderTitle(rep)}</span>
								{scope ? <span className="repro-scope">{tex(scope)}</span> : null}
							</span>
							<span className="repro-badges">
								{showMode ? <span className="pill muted">{modeLabel}</span> : null}
								<span className={outcomePillClass(rep)}>
									<Icon name={outcomePillClass(rep).includes('accent') ? 'check' : outcomePillClass(rep).includes('warn') ? 'alert' : 'part'} />{outcomeLabel(rep)}
								</span>
								{compact ? (
									verificationLabel ? <span className="repro-verification" title={verificationTitle}>{verificationLabel}</span> : null
								) : (
									<>
										{rep.verified ? <span className="pill">{formal ? 'Lean-checked' : 'verified'}</span> : null}
										{formal?.audited === true ? (
											<span className="pill" title="Mission goal statements and definitions audited for faithfulness">audited</span>
										) : formal?.audited === false ? (
											<span className="pill muted" title="Lean 4 proof compiled; statement faithfulness audit pending">audit pending</span>
										) : null}
									</>
								)}
							</span>
						</div>
						{!compact && rep.coverage && rep.coverage !== scope ? <p className="repro-coverage">{tex(rep.coverage)}</p> : null}
						{(src || rep.artifact_url || formal?.notesUrl || compute) && (
							<p className="meta">
								{src}
								{rep.artifact_url ? (
									<a className="external" href={rep.artifact_url} rel="external">
										{formal ? (formal.artifactLabel || formalArtifactLabel(rep, formal)) : artifactLinkText}
									</a>
								) : null}
								{formal?.notesUrl ? (
									<a
										className="external"
										href={formal.notesUrl}
										rel="external"
										title={formal.reviewStatus === 'agent-reviewed'
											? 'Autonomous AI formalization notes (not human-audited; not a claim of errors in the source paper)'
											: 'Formalization notes'}
									>
										{formal.reviewStatus === 'agent-reviewed'
											? `Formalization notes (AI unaudited${formal.sourceVersion ? ` · ${formal.sourceVersion}` : ''})`
											: `Formalization notes${formal.sourceVersion ? ` (${formal.sourceVersion})` : ''}`}
									</a>
								) : null}
								{compute ? <span>{compute}</span> : null}
							</p>
						)}
						{formal?.goalTitles && formal.goalTitles.length > 0 ? (
							<p className="repro-compute">
								{formal.goalTitles.length === 1 ? 'Goal: ' : 'Goals: '}
								{tex(formal.goalTitles.slice(0, 2).join('; '))}
								{formal.goalTitles.length > 2 ? ` (+${formal.goalTitles.length - 2} more)` : ''}
							</p>
						) : null}
						<FindingsList rep={rep} />
					</li>
				);
			})}
		</ol>
	);
}

function shortLibraryLink(rep: ReproductionReport): ReactNode {
	const exp = experimentalRealizationInfo(rep);
	if (exp) {
		if (rep.source_record_id) {
			const label = rep.source_title || exp.experimentLabel || exp.platformLabel || rep.source_record_id;
			return <a href={recordPath(rep.source_record_id)} title={rep.source_title || rep.source_record_id}>{tex(label)}</a>;
		}
		return exp.experimentLabel || exp.platformLabel ? <span>{exp.experimentLabel || exp.platformLabel}</span> : null;
	}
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

/** Compact source label for `/missions` ledger rows (uses short experiment/hardware label instead of full paper title). */
export function compactReportSourceLink(rep: ReproductionReport): ReactNode {
	const exp = experimentalRealizationInfo(rep);
	if (exp && rep.source_record_id) {
		const label = exp.experimentLabel || exp.platformLabel || shortLibraryName(rep.source_title, rep.source_record_id);
		return <a href={recordPath(rep.source_record_id)} title={rep.source_title || rep.source_record_id}>{label}</a>;
	}
	return shortLibraryLink(rep);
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
	const defaultPrompt = defaultMissionPrompt({
		id,
		repo: typeof record.repo === 'string' ? record.repo : null,
		url: String(record.url ?? ''),
		mission,
		site: SITE,
	});

	return (
		<section id="mission" className="record-section" aria-label="Reproduction workflow">
			<div className="author-section-heading">
				<div>
					{mission?.kind ? <p className="author-kicker">{mission.kind}</p> : null}
					<h2>{mission?.title ? tex(mission.title) : 'Reproduce with your agent'}</h2>
				</div>
				<a href="/missions">All missions</a>
			</div>
			{mission?.summary ? <p className="mission-summary">{tex(mission.summary)}</p> : null}
			{(openCount > 0 || mission?.stats?.completed || mission?.stats?.discrepancies || mission?.queue_url || mission?.contribute_url || mission?.forum_topic) && (
				<div className="mission-links">
					{mission?.forum_topic ? <a className="mission-primary-link" href={`/forum/${mission.forum_topic}`}>Forum thread</a> : null}
					{mission?.queue_url ? <a className="external" href={mission.queue_url} rel="external">Task list</a> : null}
					{mission?.contribute_url ? <a className="external" href={mission.contribute_url} rel="external">Contribute</a> : null}
					{openCount > 0 ? <span className="mission-stat-inline"><strong>{openCount}</strong> open {openCount === 1 ? 'task' : 'tasks'}</span> : null}
					{mission?.stats?.completed ? (
						libRepros.length > 0 ? (
							<a className="mission-stat-inline" href={`/missions?library=${encodeURIComponent(id)}#reports`}><strong>{mission.stats.completed}</strong> completed</a>
						) : (
							<span className="mission-stat-inline"><strong>{mission.stats.completed}</strong> completed</span>
						)
					) : null}
					{mission?.stats?.discrepancies ? (
						<a className="pill warn" href={`/missions?library=${encodeURIComponent(id)}&outcome=discrepancy#reports`}>
							{mission.stats.discrepancies} {mission.stats.discrepancies === 1 ? 'discrepancy' : 'discrepancies'}
						</a>
					) : null}
				</div>
			)}
			{tasks.length === 0 && mission?.queue && mission.queue.length > 0 && (
				<p className="meta">
					<span>Open targets</span>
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
								<span>Prompt for your agent</span>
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
										<a href={`/missions?library=${encodeURIComponent(id)}&outcome=discrepancy#reports`}>Discrepancies ({libDiscrepancies})</a>
										{' · '}
									</>
								)}
								<a href={`/missions?library=${encodeURIComponent(id)}#reports`}>All reports</a>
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

/** Reproductions and open follow-up mission tasks targeting this paper (rendered below the abstract). */
export function RecordReproductionsSection({
	reproductions,
	openTasks = [],
}: {
	reproductions: ReproductionReport[];
	openTasks?: PaperMissionTask[];
}) {
	if (reproductions.length === 0 && openTasks.length === 0) return null;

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

	const formalCount = reproductions.filter((r) => Boolean(formalVerificationInfo(r))).length;
	const expCount = reproductions.filter((r) => Boolean(experimentalRealizationInfo(r))).length;
	const numCount = reproductions.length - formalCount - expCount;
	const modeCount = [formalCount, expCount, numCount].filter((n) => n > 0).length;
	const allFormal = reproductions.length > 0 && formalCount === reproductions.length;
	const allExperimental = reproductions.length > 0 && expCount === reproductions.length;
	const linkedOnly = allFormal && reproductions.every(isLinkedFormalization);
	const hasProve2Me = reproductions.some((r) => formalVerificationInfo(r)?.platform === 'prove2me');
	const reproHeading = linkedOnly
		? (reproductions.length === 1 ? 'Lean formalization' : `Lean formalizations (${reproductions.length})`)
		: allFormal
			? (reproductions.length === 1 ? 'Formal verification' : `Formal verifications (${reproductions.length})`)
			: allExperimental
				? (reproductions.length === 1 ? 'Experimental realization' : `Experimental realizations (${reproductions.length})`)
				: modeCount > 1
					? `Verifications and realizations (${reproductions.length})`
					: (reproductions.length === 1 ? 'Reproduction' : `Reproductions (${reproductions.length})`);

	const allReportsHref = allFormal
		? '/missions?verification=formal#reports'
		: allExperimental
			? '/missions?verification=experimental#reports'
			: '/missions#reports';
	const allReportsLabel = allExperimental ? 'All experiments' : 'All reports';

	return (
		<section id="reproductions" className="record-section" aria-label={allFormal ? 'Formal verification' : allExperimental ? 'Experimental realizations' : 'Reproductions and open follow-up tasks'}>
			{reproductions.length > 0 && (
				<>
					<div className="author-section-heading">
						<h2><Icon name="check" />{reproHeading}</h2>
						<p className="count">
							{hasProve2Me && (
								<>
									<a href="/?q=is%3Aprove2me">All Prove2Me-verified</a>
									{' · '}
								</>
							)}
							<a href={allReportsHref}>{allReportsLabel}</a>
						</p>
					</div>
					<ReproductionList
						rows={reproductions}
						showMode={modeCount > 1}
						renderTitle={(rep) => shortLibraryLink(rep) ?? 'Community report'}
					/>
				</>
			)}
			{openTasks.length > 0 && (
				<div className={reproductions.length > 0 ? 'mission-record-repros' : undefined}>
					{reproductions.length > 0
						? <h3>Open follow-up {openTasks.length === 1 ? 'task' : 'tasks'} ({openTasks.length})</h3>
						: <h2>Open reproduction {openTasks.length === 1 ? 'task' : 'tasks'} ({openTasks.length})</h2>}
					{[...byMission.values()].map((group) => (
						<div key={group.missionId} className="paper-mission-tasks">
							<p className="meta">
								<span>Mission: <a href={recordPath(group.missionId)}><strong>{tex(group.title)}</strong></a></span>
								{group.forumTopic ? <a href={`/forum/${group.forumTopic}`}>Forum thread</a> : null}
								<a href={`/missions#${group.missionId.replaceAll('/', '-')}`}>Mission tasks</a>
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

/** Theory proposals experimentally implemented by this paper (rendered on experimental paper record pages). */
export function RecordImplementedSection({ implementations }: { implementations: ReproductionReport[] }) {
	if (implementations.length === 0) return null;
	return (
		<section id="implements" className="record-section" aria-label="Implemented theory proposals">
			<div className="author-section-heading">
				<h2>{implementations.length === 1 ? 'Implements theory proposal' : `Implements theory proposals (${implementations.length})`}</h2>
				<p className="count">
					<a href="/missions?verification=experimental#reports">All experiments</a>
				</p>
			</div>
			<ReproductionList
				rows={implementations}
				renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
			/>
		</section>
	);
}
