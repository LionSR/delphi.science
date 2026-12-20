// Agent reproduction mission runner, open task queue, and structured reproduction tables on a record page.
import type { ReactNode } from 'react';
import { CopyBlock } from '#app/copy-block.tsx';
import type { ReproductionReport } from '#lib/records/citations.ts';
import { claimTaskHref, matchTaskClaims, taskPaperLink, type ForumClaim, type MissionData } from '#lib/records/missions.ts';
import { recordPath, SITE, tex } from '#lib/view.ts';

function outcomePillClass(rep: ReproductionReport): string {
	if (rep.outcome === 'discrepancy' || rep.outcome === 'failed') return 'pill warn';
	return rep.verified ? 'pill accent' : 'pill muted';
}

function shortLibraryName(title: string | null | undefined, id: string | null | undefined): string {
	const raw = (title || id || '').trim();
	const colon = raw.indexOf(':');
	return colon > 0 && colon <= 40 ? raw.slice(0, colon) : raw;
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
				const compute = [rep.compute, rep.runtime].filter(Boolean).join(' · ');
				const src = renderSource?.(rep);
				return (
					<li key={rep.id} className="repro-item">
						<div className="repro-head">
							<span className="title">{renderTitle(rep)}</span>
							<span className={outcomePillClass(rep)}>
								{rep.verified ? `${rep.outcome} (verified)` : rep.outcome}
							</span>
						</div>
						{(src || rep.artifact_url) && (
							<p className="meta">
								{src}
								{rep.artifact_url ? <a className="external" href={rep.artifact_url} rel="external">Artifact</a> : null}
							</p>
						)}
						{rep.discrepancy ? <p className="repro-note"><strong>Discrepancy:</strong> {tex(rep.discrepancy)}</p> : null}
						{rep.coverage ? <p className="repro-detail">{tex(rep.coverage)}</p> : null}
						{compute ? <p className="repro-compute">{compute}</p> : null}
					</li>
				);
			})}
		</ol>
	);
}

export function shortLibraryLink(rep: ReproductionReport): ReactNode {
	if (rep.library_id) return <a href={recordPath(rep.library_id)} title={rep.library_title || rep.library_id}>{shortLibraryName(rep.library_title, rep.library_id)}</a>;
	if (rep.source_record_id) return <a href={recordPath(rep.source_record_id)} title={rep.source_title || rep.source_record_id}>{shortLibraryName(rep.source_title, rep.source_record_id)}</a>;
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
			<h2>
				{mission?.title ? tex(mission.title) : 'Run with your agent'}
				{libRepros.length > 0 ? ` (${libRepros.length} papers reproduced)` : ''}
			</h2>
			{mission?.summary ? <p>{tex(mission.summary)}</p> : null}
			{(mission?.kind || openCount > 0 || mission?.queue_url || mission?.protocol_url || mission?.contribute_url || mission?.forum_topic) && (
				<p className="meta">
					{mission?.kind ? <span className="pill accent">{mission.kind}</span> : null}
					{openCount > 0 ? <span><strong>{openCount}</strong> open {openCount === 1 ? 'task' : 'tasks'}</span> : null}
					{mission?.stats?.completed ? <span><strong>{mission.stats.completed}</strong> completed</span> : null}
					{mission?.stats?.families ? <span><strong>{mission.stats.families}</strong> families</span> : null}
					{mission?.stats?.discrepancies ? <span className="pill warn">{mission.stats.discrepancies} discrepancies</span> : null}
					{mission?.queue_url ? <a className="external" href={mission.queue_url} rel="external">Upstream queue</a> : null}
					{mission?.protocol_url ? <a className="external" href={mission.protocol_url} rel="external">Protocol</a> : null}
					{mission?.contribute_url ? <a className="external" href={mission.contribute_url} rel="external">Contribute guide</a> : null}
					{mission?.forum_topic ? <a href={`/forum/${mission.forum_topic}`}>Mission forum thread</a> : null}
					<a href="/missions">All missions</a>
				</p>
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
			{showRunner && (
				<details className="panel">
					<summary>Copy agent prompt{mission?.skill ? ` (skill: ${mission.skill})` : ''}</summary>
					<CopyBlock text={defaultPrompt} label="Copy prompt" />
				</details>
			)}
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
									const matched = matchTaskClaims(t.id, missionTopics, mission?.forum_topic);
									const paperLink = t.paper ? taskPaperLink(t.paper) : null;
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
												{paperLink ? <div><a href={paperLink.href} className={paperLink.external ? 'external' : undefined} rel={paperLink.external ? 'external' : undefined}><code>{t.paper}</code></a></div> : null}
												{t.summary ? <span>{tex(t.summary)}</span> : '—'}
											</td>
											<td>
												{matched.map((c) => (
													<div key={c.id}>
														<span className="pill accent">{c.open ? 'in progress' : 'discussed'}</span>{' '}
														<a href={`/forum/${c.id}`}>{tex(c.title)}</a>
													</div>
												))}
												<a href={claimTaskHref(id, t)}>Claim / discuss</a>
											</td>
										</tr>
									);
								})}
							</tbody>
						</table>
					</div>
				</details>
			)}
			{libRepros.length > 0 && (
				<ReproductionList
					rows={libRepros}
					renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
				/>
			)}
		</section>
	);
}

/** Structured reproduction and numerical audit comparison table on a target paper page. */
export function RecordReproductionsSection({ reproductions }: { reproductions: ReproductionReport[] }) {
	if (!reproductions.length) return null;
	const full = reproductions.filter((r) => r.outcome === 'reproduced').length;
	const partial = reproductions.filter((r) => r.outcome === 'partial').length;
	const discrepancies = reproductions.filter((r) => r.outcome === 'discrepancy').length;
	const verified = reproductions.filter((r) => r.verified).length;
	return (
		<section id="reproductions" className="record-section" aria-label="Reproductions and numerical audits">
			<h2>Reproductions &amp; numerical audits ({reproductions.length})</h2>
			<p className="meta">
				{full > 0 ? <span className="pill accent">{full} full {full === 1 ? 'match' : 'matches'}</span> : null}
				{partial > 0 ? <span className="pill muted">{partial} partial</span> : null}
				{discrepancies > 0 ? <span className="pill warn">{discrepancies} {discrepancies === 1 ? 'discrepancy' : 'discrepancies'}</span> : null}
				{verified > 0 ? <span>{verified} verified</span> : null}
				<a href="/missions?outcome=discrepancy#ledger">All literature discrepancies</a>
			</p>
			<ReproductionList
				rows={reproductions}
				renderTitle={(rep) => shortLibraryLink(rep) ?? '—'}
			/>
		</section>
	);
}
