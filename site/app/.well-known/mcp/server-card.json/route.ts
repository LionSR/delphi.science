// GET /.well-known/mcp/server-card.json: machine-readable MCP Server Card for client and registry auto-discovery.
import { DOCUMENT } from '#lib/api/cache.ts';
import { mcpServerCard } from '#lib/api/mcp-card.ts';
import { preflight } from '#lib/api/oauth-http.ts';

export const GET = () => Response.json(mcpServerCard(), {
	headers: {
		'Access-Control-Allow-Origin': '*',
		...DOCUMENT,
	},
});

export const OPTIONS = preflight;
