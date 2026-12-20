// GET /.well-known/api-catalog: RFC 9727 IETF API Catalog linkset describing Delphi's REST API and MCP server.
import { apiCatalog } from '#lib/agent-discovery.ts';
import { DOCUMENT } from '#lib/api/cache.ts';
import { preflight } from '#lib/api/oauth-http.ts';

export const GET = () => new Response(JSON.stringify(apiCatalog(), null, 2) + '\n', {
	headers: {
		'Content-Type': 'application/linkset+json; profile="https://www.rfc-editor.org/info/rfc9727"; charset=utf-8',
		'Access-Control-Allow-Origin': '*',
		...DOCUMENT,
	},
});

export const OPTIONS = preflight;
