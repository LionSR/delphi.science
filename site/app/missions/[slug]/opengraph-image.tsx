import { ImageResponse } from 'next/og';
import { db } from '#lib/db.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_CONTENT_TYPE, OG_SIZE, OgSheet, type OgFact } from '#lib/og.tsx';
import { missionBySlug, missionTaskGroups } from '#lib/records/missions.ts';
import { readableSnippet } from '#lib/records/seo.ts';
import { decodeSegment, NAME, readableText, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research mission on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

/** What each group of tasks counts, for one and for more. */
const COUNTED = { reproduce: ['paper to reproduce', 'papers to reproduce'], experiments: ['experiment', 'experiments'], problems: ['open problem', 'open problems'] } as const;

export default async function MissionOpenGraphImage({ params }: { params: Promise<{ slug: string }> }) {
	const mission = (await missionBySlug(await db(), decodeSegment((await params).slug), 1).catch(() => null))?.mission;
	const facts: OgFact[] = mission ? missionTaskGroups(mission.mission).map(({ id, count }) => ({ value: count.toLocaleString('en'), label: COUNTED[id][count === 1 ? 0 : 1] })) : [];
	const reports = mission?.reproductions.total ?? 0;
	if (reports > 0) facts.push({ value: reports.toLocaleString('en'), label: reports === 1 ? 'report' : 'reports' });
	const title = mission ? mission.mission.title || mission.title : 'Missions';

	return new ImageResponse(
		<OgSheet
			kicker="Mission"
			title={truncate(readableText(title) || title, 150)}
			facts={facts}
			text={mission ? readableSnippet(mission.mission.summary, 700) || 'Papers to reproduce and open problems.' : 'This mission is not in the index.'}
		/>,
		{ ...size, ...(await ogOptions(mission ? 'records' : null)) },
	);
}
