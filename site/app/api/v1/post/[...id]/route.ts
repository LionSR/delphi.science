// POST /api/v1/post/<path> {"body", …}: a comment, review, reply, new topic or answer at the path, or at records a
// link to index (post). The same call as the MCP tool post. 201 when something was made, 200 for a link already listed.
import { db } from '#lib/db.ts';
import { postTool } from '#lib/api/mcp-tools.ts';
import { operation } from '#lib/api/operation.ts';
import { PRIVATE } from '#lib/api/cache.ts';

export const POST = operation('post', async ({ params, body, voter }) => {
	const out = await postTool(await db(), { ...body, ...params }, voter, 'rest');
	const existing = out.status === 'already_listed' || out.status === 'already_cited' || out.status === 'already_proposed';
	return Response.json(out, { status: existing ? 200 : 201, headers: PRIVATE });
});
