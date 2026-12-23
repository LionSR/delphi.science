import { MissionCounts, reportsHref } from '#app/record-mission.tsx';
import { missionPath, type MissionListing } from '#lib/records/missions.ts';
import { tex } from '#lib/view.ts';

/** A mission in a list: what it is about, how much is open, and the way to its page. */
export function MissionCard({ mission: m }: { mission: MissionListing }) {
	const { total } = m.reproductions;
	return (
		<article className="mission-card">
			<h2><a href={missionPath(m.slug)}>{tex(m.mission.title || m.title)}</a></h2>
			{m.mission.summary ? <p className="mission-summary">{tex(m.mission.summary)}</p> : null}
			<MissionCounts mission={m.mission}>
				{total > 0 ? <a href={reportsHref({ library: m.id })}><strong>{total}</strong> {total === 1 ? 'report' : 'reports'}</a> : null}
			</MissionCounts>
		</article>
	);
}
