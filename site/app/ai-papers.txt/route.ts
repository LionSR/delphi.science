import { RECORDS } from '#lib/api/cache.ts';
import { counted } from '#lib/api/caller.ts';
import { aiPapersMarkdown } from '#lib/records/discovery.ts';
import { publicAiPaperSections } from '#lib/records/public.ts';

export const dynamic = 'force-dynamic';

export const GET = counted('GET /ai-papers.txt', async () => {
	const sections = await publicAiPaperSections();
	return new Response(aiPapersMarkdown(sections), { headers: { 'Content-Type': 'text/plain; charset=utf-8', ...RECORDS } });
});
