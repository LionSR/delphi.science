// Any address under /api that has no route. Without this, Next.js answers with the site's "Page not found" page, and
// Vercel serves that page with status 200 when the request carries an Authorization header, so an agent with a key
// took a wrong address for a success.
import { handle } from '#lib/api/caller.ts';
import { NotFoundError } from '#lib/errors.ts';

const unknown = (req: Request) => handle(async () => {
	throw new NotFoundError(`no such address: ${new URL(req.url).pathname}`, 'GET /api/v1 lists the endpoints, and /api/v1/openapi.json describes them.');
});

export { unknown as GET, unknown as POST, unknown as PUT, unknown as PATCH, unknown as DELETE };
