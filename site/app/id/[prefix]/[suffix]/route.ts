// GET /id/<prefix>/<suffix>: redirects to the record's source, or returns JSON / plain text via Accept negotiation.
import { counted, handle } from '#lib/api/caller.ts';
import { pathText } from '#lib/api/text.ts';
import { negotiateFormat } from '#lib/content-negotiation.ts';
import { db } from '#lib/db.ts';
import { NotFoundError } from '#lib/errors.ts';
import { get } from '#lib/records/query.ts';
import { recordId, recordPath, SITE, type IdParams } from '#lib/view.ts';

export const GET = counted('GET /id/{prefix}/{suffix}', (req: Request, ctx: IdParams) =>
	handle(async () => {
		const id = await recordId(ctx);
		const d = await db();
		const rec = await get(d, id);
		if (!rec) throw new NotFoundError(`no record ${JSON.stringify(id)}`, 'Check the id, or search for it at /api/v1/find.');
		const canonical = `${SITE}${recordPath(rec.id)}`;
		const baseHeaders = {
			Vary: 'Accept',
			'X-Robots-Tag': 'noindex',
			Link: `<${canonical}>; rel="describedby"; type="text/html", <${canonical}.txt>; rel="alternate"; type="text/plain"`,
		};
		const format = negotiateFormat(req.headers.get('accept'));
		if (format === 'json') return Response.json(rec, { headers: baseHeaders });
		if (format === 'text') {
			return new Response(await pathText(d, String(rec.id)), {
				headers: { ...baseHeaders, 'Content-Type': 'text/plain; charset=utf-8' },
			});
		}
		return new Response(null, { status: 302, headers: { ...baseHeaders, Location: String(rec.url) } });
	}));
