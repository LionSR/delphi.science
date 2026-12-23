// GET /llms.txt: concise agent discovery and connection guide; /llms-full.txt has every operation and workflow.
import { llmsGuide } from '#lib/agent-discovery.ts';
import { DOCUMENT } from '#lib/api/cache.ts';
import { counted } from '#lib/api/caller.ts';

export const dynamic = 'force-dynamic';

export const GET = counted('GET /llms.txt', () =>
	new Response(llmsGuide(), { headers: { 'Content-Type': 'text/plain; charset=utf-8', ...DOCUMENT } }));
