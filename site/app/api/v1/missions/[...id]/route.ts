// GET /api/v1/missions/<slug> or /api/v1/missions/<owner>/<repo>: one mission and its reports. Also at /missions/<name>.json.
import { db } from '#lib/db.ts';
import { operation } from '#lib/api/operation.ts';
import { FORUM } from '#lib/api/cache.ts';
import { NotFoundError } from '#lib/errors.ts';
import { missionBySlug } from '#lib/records/missions.ts';

export const dynamic = 'force-dynamic';

export const GET = operation('getMission', async ({ params }) => {
	const page = await missionBySlug(await db(), params.id, 100);
	if (!page) throw new NotFoundError(`no mission ${JSON.stringify(params.id)}`, 'Use the slug of a mission from GET /api/v1/missions, or its repository, e.g. LionSR/gaussianx.');
	return Response.json({ ...page.mission, reports: page.reports }, { headers: FORUM });
});
