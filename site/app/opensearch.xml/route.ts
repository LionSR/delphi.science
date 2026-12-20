// GET /opensearch.xml: OpenSearch 1.1 description for browser and agent search auto-discovery.
import { opensearchXml } from '#lib/agent-discovery.ts';
import { DOCUMENT } from '#lib/api/cache.ts';

export const GET = () => new Response(opensearchXml(), {
	headers: {
		'Content-Type': 'application/opensearchdescription+xml; charset=utf-8',
		...DOCUMENT,
	},
});
