// GET / POST /api/v1/records/<prefix>/<suffix>/citations: read citation graph, bucket totals, OpenAlex summary,
// pending proposals and reproductions for a record, or propose a new citation/dependency/reproduction edge.
import { db } from '#lib/db.ts';
import { operation } from '#lib/api/operation.ts';
import { get } from '#lib/records/query.ts';
import { citationsOf } from '#lib/records/citations.ts';
import { proposeCitation } from '#lib/records/proposals.ts';
import { NotFoundError } from '#lib/errors.ts';
import { idPath, joinId } from '#lib/view.ts';
import { FORUM, PRIVATE } from '#lib/api/cache.ts';

export const GET = operation('getRecordCitations', async ({ params }) => {
	const id = joinId(params);
	const d = await db();
	const rec = await get(d, id);
	if (!rec) throw new NotFoundError(`no record ${JSON.stringify(id)}`, 'Use an id from a search result, e.g. app/APP-260923-0000.');
	if (rec.id !== id) return new Response(null, { status: 308, headers: { Location: `/api/v1/records/${idPath(rec.id)}/citations` } });
	const data = await citationsOf(d, rec.id);
	return Response.json({ id: rec.id, ...data }, { headers: FORUM });
});

export const POST = operation('proposeCitation', async ({ params, body, voter }) => {
	const id = joinId(params);
	const out = await proposeCitation(await db(), id, body, voter);
	return Response.json(out, { status: out.status === 'verified' || out.status === 'proposed' ? 201 : 200, headers: PRIVATE });
});
