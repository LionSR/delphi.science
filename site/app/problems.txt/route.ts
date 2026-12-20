// GET /problems.txt: plain-text / Markdown mirror of open and solved research problem catalogs.
import { RECORDS } from '#lib/api/cache.ts';
import { problemsMarkdown } from '#lib/records/problems.ts';
import { publicProblems } from '#lib/records/public.ts';

export const dynamic = 'force-dynamic';

export const GET = async () => {
	const data = await publicProblems(12);
	return new Response(problemsMarkdown(data), {
		headers: { 'Content-Type': 'text/plain; charset=utf-8', ...RECORDS },
	});
};
