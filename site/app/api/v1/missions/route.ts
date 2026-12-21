// GET /api/v1/missions: active research missions (open reproduction & certification queues) and discrepancy ledger.
import { db } from '#lib/db.ts';
import { operation } from '#lib/api/operation.ts';
import { FORUM } from '#lib/api/cache.ts';
import { listMissions } from '#lib/records/missions.ts';

export const dynamic = 'force-dynamic';

export const GET = operation('listMissions', async ({ query }) => {
	const data = await listMissions(await db(), {
		kind: query.kind,
		outcome: query.outcome,
		verification: query.verification,
		library: query.library,
		limit: query.limit,
	});
	return Response.json(data, { headers: FORUM });
});
