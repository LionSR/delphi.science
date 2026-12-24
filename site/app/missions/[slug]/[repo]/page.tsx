// /missions/<owner>/<repo>: the address of a mission. It leads to the page of the mission, and the browser keeps #<task>.
import { notFound, redirect } from 'next/navigation';
import { db } from '#lib/db.ts';
import { missionNamed, missionPath } from '#lib/records/missions.ts';
import { decodeSegment } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export default async function MissionAddress({ params }: { params: Promise<{ slug: string; repo: string }> }) {
	const { slug: owner, repo } = await params;
	const mission = await missionNamed(await db(), `${decodeSegment(owner)}/${decodeSegment(repo)}`);
	if (!mission) notFound();
	redirect(missionPath(mission.slug));
}
