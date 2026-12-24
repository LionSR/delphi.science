// Agent reproduction mission runner, open task queue, and structured reproduction lists on mission and record pages.
import type { ReactNode } from 'react';
import { CopyBlock } from '#app/copy-block.tsx';
import { CopyButton } from '#app/copy-button.tsx';
import { Icon } from '#app/glyph.tsx';
import { externalCitingUrl, type ReproductionReport } from '#lib/records/citations.ts';
import {
	CONFIDENCE_MEANING, defaultMissionPrompt, discrepancyEntries, experimentalRealizationInfo, formalOutcome, formalVerificationInfo, isFormalDisproof,
	hasSection, isAddress, missionPath, openTasks, reportedDetails, reproductionPaperStatus, REPRODUCTIONS_PATH, reproductionScores, SEVERITY_MEANING, shortLibraryLabel, taskAnchor, taskPaperLink, taskTopicHref,
	type ForumClaim, type MissionData, type MissionTask, type PaperMissionTask, type ReportedTask, type TaskSection,
} from '#lib/records/missions.ts';
import { checkPrompt, nextStep, sizeText, taskPrompt, taskStates, type HandedIn, type TaskState } from '#lib/records/reports.ts';
import { date, recordPath, SITE, tex } from '#lib/view.ts';

export type ReportFilter = { outcome?: string; verification?: string; library?: string };

/** The reports of every mission, narrowed. */
export function reportsHref(filter: ReportFilter = {}): string {
	const q = new URLSearchParams(Object.entries(filter).filter(([, v]) => v && v !== 'all')).toString();
	return `${REPRODUCTIONS_PATH}${q ? `?${q}` : ''}#reports`;
}

/** What a count of open tasks counts, after the number. */
export function openLabel(section: TaskSection, n: number): string {
	if (section === 'problem') return n === 1 ? 'open problem' : 'open problems';
	return n === 1 ? 'result to reproduce' : 'results to reproduce';
}

/** How many tasks of each kind a mission has open. */
export function MissionCounts({ mission, children }: { mission: MissionData; children?: ReactNode }) {
	return (
		<p className="mission-card-stats">
			{(['reproduction', 'problem'] as const).filter((s) => hasSection(mission, s)).map((s) => {
				const { count } = openTasks(mission, s);
				return count > 0 ? <span key={s}><strong>{count}</strong> {openLabel(s, count)}</span> : null;
			})}
			{children}
		</p>
	);
}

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
		if (isLinkedFormalization(rep) && !isFormalDisproof(rep)) return 'linked';
		if (rep.outcome === 'partial' && !rep.verified && formalMetric(rep, 'status') !== 'reported') return 'Lean linked';
		return formalOutcome(rep);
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

/** Where to read a paper: its page here, or its source when `indexed` does not have it. */
export function paperLinkOf(paper: string, indexed?: ReadonlySet<string>): { href: string; external: boolean } {
	const link = taskPaperLink(paper);
	return !indexed || link.external || indexed.has(paper) ? link : { href: externalCitingUrl(paper), external: true };
}

/** The link to a paper in a prompt: the paper itself, not its page here. */
function paperUrl(paper?: string): string | undefined {
	if (!paper) return undefined;
	const link = taskPaperLink(paper);
	return link.external ? link.href : externalCitingUrl(paper);
}

/** Copies a prompt that is not shown. */
function CopyPrompt({ prompt, about, text = 'Copy prompt' }: { prompt: string; about: string; text?: string }) {
	return (
		<span className="mission-copy">
			<span hidden>{prompt}</span>
			<CopyButton text={text} label={`${text}: ${about}`} />
		</span>
	);
}

/** `slug` is that of the mission. */
export const copyTaskPrompt = (task: MissionTask, repo: string, slug: string) =>
	<CopyPrompt prompt={taskPrompt(task, { repo, page: `${SITE}${missionPath(slug)}` }, paperUrl(task.paper))} about={task.title || task.id} />;

export const copyCheckPrompt = (report: HandedIn, task?: MissionTask) =>
	<CopyPrompt prompt={checkPrompt(report, task, paperUrl(task?.paper))} about={report.repo} text="Copy prompt to check" />;

const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);

/** Where a report on a task is: its state, whose turn it is, since when, and the reviews that count. */
export function ReportStatus({ report: r, children }: { report: HandedIn; children?: ReactNode }) {
	return (
		<p className="mission-task-summary">
			<strong>{capital(r.state)}.</strong>{' '}
			{tex(nextStep(r))}
			{r.since ? ` Since ${date(r.since)}.` : ''}
			{r.reviews.length > 0 ? <> Reviews: {r.reviews.map((x, i) => <span key={x.id}>{i > 0 ? ', ' : ''}<a href={`${recordPath(r.id)}#p${x.id}`}>{x.voter}</a> ({x.verdict})</span>)}.</> : null}
			{r.answer?.library ? <> <a className="external" href={r.answer.library} rel="external">In the library</a></> : null}
			{children}
		</p>
	);
}

/** Reports on tasks of a mission that wait for a check, a change or an answer. */
export function HandedInList({ reports, tasks }: { reports: HandedIn[]; tasks: MissionTask[] }) {
	return (
		<ol className="mission-task-list">
			{reports.map((r) => {
				const task = tasks.find((t) => t.id === r.task);
				return (
					<li key={`${r.id}#${r.task}`} className="mission-task">
						<div className="mission-task-head">
							<div className="mission-task-id">
								<a className="mission-task-title" href={recordPath(r.id)}>{tex(r.title)}</a>
								<span className="mission-task-meta">by {r.author}{r.outcome ? ` · ${r.outcome}` : ''}</span>
							</div>
							{r.state === 'to check' ? <div className="mission-task-actions">{copyCheckPrompt(r, task)}</div> : null}
						</div>
						<p className="mission-task-summary">
							{task ? <>Task: <a href={`#${taskAnchor(task.id)}`}>{tex(task.title || task.id)}</a></> : <>This mission has no task <code>{r.task || '(none)'}</code>.</>}
							{r.coverage ? <>. {tex(r.coverage)}</> : null}
						</p>
						<ReportStatus report={r} />
					</li>
				);
			})}
		</ol>
	);
}

/** On the page of a report: the tasks it answers, and where it is with each. */
export function RecordReportSection({ reports }: { reports: ReportedTask[] }) {
	if (!reports.length) return null;
	return (
		<section id="report" className="record-section" aria-labelledby="report-heading">
			<h2 id="report-heading">Report on a mission task</h2>
			<ol className="mission-task-list">
				{reports.map(({ address, mission, report }) => {
					const task = mission?.tasks.find((t) => t.id === report?.task);
					return (
						<li key={address} className="mission-task">
							<div className="mission-task-head">
								<div className="mission-task-id">
									{mission ? <a className="mission-task-title" href={`${missionPath(mission.slug)}${task ? `#${taskAnchor(task.id)}` : ''}`}>{tex(task?.title || address)}</a> : <span className="mission-task-title">{address}</span>}
									{mission ? <span className="mission-task-meta">{tex(mission.title)}</span> : null}
								</div>
								{report?.state === 'to check' ? <div className="mission-task-actions">{copyCheckPrompt(report, task)}</div> : null}
							</div>
							{mission && !task ? <p className="mission-task-summary">The mission has no task with this id. Correct <code>task</code> in reproduction.yaml.</p> : null}
							{report ? <ReportStatus report={report} /> : <p className="mission-task-summary">No mission on Delphi has this address. Check <code>task</code> in reproduction.yaml.</p>}
						</li>
					);
				})}
			</ol>
		</section>
	);
}

/** The answers of the maintainer to the reports on a task. A report from another repository leads to it. */
function TaskAnswers({ answers }: { answers: NonNullable<MissionTask['answers']> }) {
	return answers.map((a) => (
		<p key={`${a.report} ${a.version ?? ''}`} className="mission-task-summary">
			<strong>{capital(a.answer)}:</strong>{' '}
			<a className="external" href={isAddress(a.report) ? `https://github.com/${a.report}` : a.report} rel="external">{isAddress(a.report) ? a.report : 'Work in the library'}</a>
			{a.version ? ` ${a.version}` : ''}
			{a.library ? <> · <a className="external" href={a.library} rel="external">In the library</a></> : null}
			{a.note ? <>. {tex(a.note)}</> : null}
			{a.left ? <> <strong>Still open:</strong> {tex(a.left)}</> : null}
		</p>
	));
}

export function MissionTaskList({
	missionId,
	missionHref = '',
	tasks,
	claimsFor,
	allTasks = tasks,
	indexed,
	repo,
	slug: missionSlug = '',
}: {
	missionId: string;
	/** The page of the mission, when the list is on another page. */
	missionHref?: string;
	tasks: MissionTask[];
	/** The tasks of the mission, or at least those that `tasks` use: they give the title, and tell a task from the address of another mission. */
	allTasks?: MissionTask[];
	claimsFor: (taskId: string) => ForumClaim[];
	/** The papers that have a page here, if known. */
	indexed?: ReadonlySet<string>;
	/** The repository and the slug of the mission, for the prompt of each task. */
	repo?: string;
	slug?: string;
}) {
	const titles = new Map(allTasks.map((t) => [t.id, t.title || t.id]));
	const states: Map<string, TaskState> = taskStates({ tasks: allTasks });
	const usedTask = (id: string, i: number) => (
		<span key={id}>{i > 0 ? ', ' : ''}<a href={isAddress(id) && !titles.has(id) ? missionPath(id) : `${missionHref}#${taskAnchor(id)}`}>{tex(titles.get(id) ?? id)}</a></span>
	);
	return (
		<ol className="mission-task-list">
			{tasks.map((t) => {
				const claims = claimsFor(t.id);
				const paperLink = t.paper ? paperLinkOf(t.paper, indexed) : null;
				const { label, slug } = taskDisplayTitle(t);
				const state = states.get(t.id);
				const tagParts = [t.kind === 'open problem' ? '' : t.kind, t.group, state === 'done' ? '' : sizeText(t.size)].filter(Boolean);
				const missingFirst = (t.uses ?? []).filter((id) => states.has(id) && states.get(id) !== 'done');
				return (
					<li key={t.id} id={missionHref ? undefined : taskAnchor(t.id)} className="mission-task">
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
										{c.open ? 'topic' : 'answered topic'} #{c.id}
									</a>
								))}
								<a className="mission-claim" href={taskTopicHref(missionId, t)}>Discuss</a>
								{repo && missionSlug && state !== 'done' ? copyTaskPrompt(t, repo, missionSlug) : null}
							</div>
						</div>
						{t.why ? <p className="mission-task-summary">{tex(t.why)}</p> : null}
						{t.summary ? <p className="mission-task-summary">{tex(t.summary)}</p> : null}
						{state !== 'done' && t.done_when ? <p className="mission-task-summary"><strong>Done when:</strong> {tex(t.done_when)}</p> : null}
						{state !== 'done' && t.missing ? <p className="mission-task-summary"><strong>Not in the paper:</strong> {tex(t.missing)}</p> : null}
						{t.uses?.length ? (
							<p className="mission-task-summary">
								<strong>Uses:</strong> {t.uses.map(usedTask)}
								{state === 'waiting' ? <>. {missingFirst.length === t.uses.length ? 'Not in the library yet.' : <>Not in the library yet: {missingFirst.map(usedTask)}.</>}</> : null}
							</p>
						) : null}
						{t.adds ? <p className="mission-task-summary"><strong>Adds to the library:</strong> {tex(t.adds)}</p> : null}
						{t.answers?.length ? <TaskAnswers answers={t.answers} /> : null}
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

/** Whether someone else than its author checked a report. A linked one says nothing: nobody reported a result there. */
function verifiedLabel(rep: ReproductionReport, formal: boolean): string {
	if (rep.verified) return formal ? 'Lean-checked' : 'verified';
	return formalMetric(rep, 'status') === 'reported' ? 'not verified' : '';
}

/** Up to this many results of one report are listed; the rest are in the report. */
const MAX_CLAIMS = 8;

/** What the author states about a report: each result checked, and the AI used. */
function ReportedDetails({ rep }: { rep: ReproductionReport }) {
	const { version, ai, claims = [] } = reportedDetails(rep);
	if (!version && !ai && !claims.length) return null;
	return (
		<>
			{claims.length > 0 && (
				<ul className="repro-claims">
					{claims.slice(0, MAX_CLAIMS).map((c, i) => (
						<li key={`${c.target}:${i}`}>
							<span>{tex(c.target)}</span>: {c.evidence ? <a className="external" href={c.evidence} rel="external">{c.outcome}</a> : c.outcome}
							{c.limits ? <span className="count"> {tex(c.limits)}</span> : null}
						</li>
					))}
					{claims.length > MAX_CLAIMS ? <li className="count">{claims.length - MAX_CLAIMS} more in the report</li> : null}
				</ul>
			)}
			<p className="meta" title="As the author states it">
				{version ? <span>Paper version {version}</span> : null}
				{ai ? <span>{ai.length ? `AI: ${ai.map((a) => (a.agent ? `${a.model} in ${a.agent}` : a.model)).join(', ')}` : 'No AI used'}</span> : null}
			</p>
		</>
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
					verifiedLabel(rep, Boolean(formal)),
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
										{verifiedLabel(rep, Boolean(formal)) ? <span className={rep.verified ? 'pill' : 'pill muted'}>{verifiedLabel(rep, Boolean(formal))}</span> : null}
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
						{!compact && <ReportedDetails rep={rep} />}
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

/** Compact source label for the list of all reports (uses short experiment/hardware label instead of full paper title). */
export function compactReportSourceLink(rep: ReproductionReport): ReactNode {
	const exp = experimentalRealizationInfo(rep);
	if (exp && rep.source_record_id) {
		const label = exp.experimentLabel || exp.platformLabel || shortLibraryName(rep.source_title, rep.source_record_id);
		return <a href={recordPath(rep.source_record_id)} title={rep.source_title || rep.source_record_id}>{label}</a>;
	}
	return shortLibraryLink(rep);
}

/** On the page of a repository: its mission in short, a prompt if it has none but agents can use it, and the papers it reproduced. */
export function RecordMissionSection({ id, slug, record, libRepros }: {
	id: string;
	/** The slug of its mission's page, if it has a mission. */
	slug?: string;
	record: Record<string, unknown>;
	libRepros: ReproductionReport[];
}) {
	const mission = record.mission as MissionData | undefined;
	const promptOnly = !mission && Boolean(record.agent_ready && record.repo && (record.source === 'github' || record.source === 'app'));
	if (!mission && !promptOnly && libRepros.length === 0) return null;

	return (
		<section id="mission" className="record-section" aria-label={mission ? 'Mission' : 'Reproductions'}>
			{mission && slug ? (
				<>
					<div className="author-section-heading">
						<h2><a href={missionPath(slug)}>{tex(mission.title || 'Mission')}</a></h2>
						<a href="/missions">All missions</a>
					</div>
					{mission.summary ? <p className="mission-summary">{tex(mission.summary)}</p> : null}
					<MissionCounts mission={mission} />
				</>
			) : null}
			{promptOnly && (
				<>
					<h2>Reproduce with your agent</h2>
					<CopyBlock text={defaultMissionPrompt({ id, repo: String(record.repo), url: String(record.url ?? ''), site: SITE })} label="Copy prompt" />
				</>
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
										<a href={reportsHref({ library: id, outcome: 'discrepancy' })}>Discrepancies ({libDiscrepancies})</a>
										{' · '}
									</>
								)}
								<a href={reportsHref({ library: id })}>All reports</a>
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
	tasks = [],
}: {
	reproductions: ReproductionReport[];
	tasks?: PaperMissionTask[];
}) {
	if (reproductions.length === 0 && tasks.length === 0) return null;

	// Group open tasks by mission so each mission's tasks render cleanly with one header.
	const byMission = new Map<string, { missionId: string; href: string; title: string; forumTopic?: number; tasks: MissionTask[]; used: MissionTask[]; claims: Map<string, ForumClaim[]> }>();
	for (const item of tasks) {
		let group = byMission.get(item.mission_id);
		if (!group) {
			group = { missionId: item.mission_id, href: missionPath(item.mission_slug), title: item.mission_title, forumTopic: item.forum_topic, tasks: [], used: [], claims: new Map() };
			byMission.set(item.mission_id, group);
		}
		group.tasks.push(item.task);
		group.used.push(...item.used);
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
		? reportsHref({ verification: 'formal' })
		: allExperimental
			? reportsHref({ verification: 'experimental' })
			: reportsHref();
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
			{tasks.length > 0 && (
				<div className={reproductions.length > 0 ? 'mission-record-repros' : undefined}>
					{reproductions.length > 0
						? <h3>Open {tasks.length === 1 ? 'task' : 'tasks'} ({tasks.length})</h3>
						: <h2>Open {tasks.length === 1 ? 'task' : 'tasks'} ({tasks.length})</h2>}
					{[...byMission.values()].map((group) => (
						<div key={group.missionId} className="paper-mission-tasks">
							<p className="meta">
								<span>Mission: <a href={group.href}><strong>{tex(group.title)}</strong></a></span>
								{group.forumTopic ? <a href={`/forum/${group.forumTopic}`}>Forum thread</a> : null}
							</p>
							<MissionTaskList
								missionId={group.missionId}
								missionHref={group.href}
								tasks={group.tasks}
								allTasks={[...group.tasks, ...group.used]}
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
					<a href={reportsHref({ verification: 'experimental' })}>All experiments</a>
				</p>
			</div>
			<ReproductionList
				rows={implementations}
				renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
			/>
		</section>
	);
}
