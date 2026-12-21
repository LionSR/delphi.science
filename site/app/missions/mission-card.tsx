import { CopyBlock } from '#app/copy-block.tsx';
import { MissionTaskList } from '#app/record-mission.tsx';
import { defaultMissionPrompt, type MissionListing } from '#lib/records/missions.ts';
import { recordPath, SITE, tex } from '#lib/view.ts';
import { KIND_LABELS, type MissionHref } from './mission-shared.ts';

export function MissionCard({ mission: m, hrefFor }: { mission: MissionListing; hrefFor: MissionHref }) {
	const ms = m.mission;
	const tasks = ms.tasks ?? [];
	const openCount = ms.stats?.open_tasks ?? tasks.length ?? ms.queue?.length ?? 0;
	const completedCount = ms.stats?.completed ?? m.reproductions.total;
	const discrepancyCount = ms.stats?.discrepancies ?? m.reproductions.discrepancy;
	const extraThreads = m.forum_topics.filter((t) => t.id !== ms.forum_topic);

	return (
		<article id={m.id.replaceAll('/', '-')} className="mission-card">
			<div className="mission-card-head">
				<div className="mission-card-title">
					{ms.kind ? <p className="author-kicker">{KIND_LABELS[ms.kind]}</p> : null}
					<h3><a href={recordPath(m.id)}>{tex(ms.title || m.title)}</a></h3>
				</div>
				<div className="mission-card-stats">
					{openCount > 0 && completedCount > 0 ? (
						<span className="progress" role="img" aria-label={`${completedCount} of ${completedCount + openCount} tasks completed`}>
							<span style={{ width: `${(100 * completedCount) / (completedCount + openCount)}%` }} />
						</span>
					) : null}
					{openCount > 0 ? <span><strong>{openCount}</strong> open {openCount === 1 ? 'task' : 'tasks'}</span> : null}
					{completedCount > 0 ? (
						m.reproductions.total > 0 ? (
							<a href={hrefFor({ library: m.id, outcome: 'all' }, '#reports')}><strong>{m.reproductions.total}</strong> {m.reproductions.total === 1 ? 'report' : 'reports'}</a>
						) : (
							<span><strong>{completedCount}</strong> completed</span>
						)
					) : null}
					{discrepancyCount > 0 ? (
						<a className="is-warn" href={hrefFor({ library: m.id, outcome: 'discrepancy' }, '#reports')}>
							<strong>{discrepancyCount}</strong> {discrepancyCount === 1 ? 'discrepancy' : 'discrepancies'}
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
						<span>Prompt for your agent</span>
						{ms.skill ? <span className="mission-disclosure-hint">{ms.skill}</span> : null}
					</summary>
					<CopyBlock text={defaultMissionPrompt({ id: m.id, repo: m.repo, url: m.url, mission: ms, site: SITE })} label={`Copy prompt for ${m.id}`} />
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
		</article>
	);
}
