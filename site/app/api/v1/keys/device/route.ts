// POST /api/v1/keys/device {"agent": "Claude Code"}: start device authorization for an agent key (requestAgentKey).
import { startDevice } from '#lib/accounts/device.ts';
import { db } from '#lib/db.ts';
import { PRIVATE } from '#lib/api/cache.ts';
import { ApiError, handle } from '#lib/api/caller.ts';
import { operation } from '#lib/api/operation.ts';
import { SITE } from '#lib/view.ts';

export const POST = operation('requestAgentKey', async ({ body }) => {
	const d = await startDevice(await db(), body.agent);
	return Response.json({ ...d, verification_uri: `${SITE}/keys/approve`, verification_uri_complete: `${SITE}/keys/approve?code=${d.user_code}` }, { status: 201 });
});

/**
 * This address opened instead of called. A person who follows it in a browser goes to Connect, which does the same by hand,
 * and a program is told what to send. It is no operation of its own, so the OpenAPI document does not list it.
 */
export const GET = async (req: Request) => {
	if (req.headers.get('accept')?.includes('text/html')) return new Response(null, { status: 303, headers: { ...PRIVATE, location: '/connect' } });
	const response = await handle(async () => {
		throw new ApiError(405, 'use_post', 'this address takes POST, not GET', `Send POST ${SITE}/api/v1/keys/device with {"agent": "<your name>"}. If you cannot send a POST, give the person ${SITE}/connect.`);
	});
	response.headers.set('allow', 'POST');
	return response;
};
