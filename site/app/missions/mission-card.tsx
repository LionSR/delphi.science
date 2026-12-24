import { missionIcon } from '#app/sidebar-icons.ts';
import { MissionCounts, MissionTaskList, reportsHref } from '#app/record-mission.tsx';
import { missionPath, missionTaskGroups, type MissionListing } from '#lib/records/missions.ts';
import { gate, INKS } from '#lib/scenes.ts';
import { tex } from '#lib/view.ts';

/** The tasks shown for each mission. The rest are on its page. */
const SHOWN = 3;

/** A mission in a list: what it is about, how much is open, and its first tasks: papers to reproduce, if it has any. */
export function MissionCard({ mission: m }: { mission: MissionListing }) {
	const { total } = m.reproductions;
	const href = missionPath(m.slug);
	const [group] = missionTaskGroups(m.mission);
	return (
		<article className="mission-card">
			{/* Decorative: the temple of Delphi with the icon of the mission's kind. */}
			<div className="place mission-emblem" aria-hidden="true" dangerouslySetInnerHTML={{ __html: gate(missionIcon(m.mission.kind), INKS.page) }} />
			<h2><a href={href}>{tex(m.mission.title || m.title)}</a></h2>
			{m.mission.summary ? <p className="mission-summary">{tex(m.mission.summary)}</p> : null}
			<MissionCounts mission={m.mission}>
				{total > 0 ? <a href={reportsHref({ library: m.id })}><strong>{total}</strong> {total === 1 ? 'report' : 'reports'}</a> : null}
			</MissionCounts>
			{group ? (
				<>
					<div className="author-section-heading">
						<h3>{group.title}</h3>
						{group.count > SHOWN ? <a href={`${href}#section_${group.id}`}>All {group.count}</a> : null}
					</div>
					<MissionTaskList missionId={m.id} missionHref={href} tasks={group.tasks.slice(0, SHOWN)} allTasks={m.mission.tasks} repo={m.repo} slug={m.slug} claimsFor={(taskId) => m.task_claims[taskId] ?? []} />
				</>
			) : null}
		</article>
	);
}
