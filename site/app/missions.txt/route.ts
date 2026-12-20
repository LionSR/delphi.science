// GET /missions.txt: plain-text / Markdown mirror of active research missions, open tasks, and numerical discrepancies.
import { RECORDS } from '#lib/api/cache.ts';
import { missionsMarkdown } from '#lib/records/discovery.ts';
import { publicMissions } from '#lib/records/public.ts';

export const dynamic = 'force-dynamic';

export const GET = async () => {
	const data = await publicMissions(80);
	return new Response(missionsMarkdown(data), {
		headers: { 'Content-Type': 'text/plain; charset=utf-8', ...RECORDS },
	});
};
