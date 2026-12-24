// Machine-readable MCP Server Card (/.well-known/mcp/server-card.json), derived directly from the OpenAPI
// verb definitions and OAuth metadata so it never drifts from the live /mcp server.
import { protectedResource } from '#lib/accounts/oauth.ts';
import { AGENT_DESCRIPTION, DISCOVERY_QUERIES } from '#lib/agent-discovery.ts';
import { mcpIcons, MCP_PROMPTS, MCP_READ_TOOLS, MCP_RESOURCES, MCP_WRITE_TOOLS } from '#lib/api/mcp-guide.ts';
import { operationById, VERBS } from '#lib/api/openapi.ts';
import { REPO } from '#lib/contact.ts';
import { NAME, SITE } from '#lib/view.ts';

export function mcpServerCard(site = SITE) {
	const resource = protectedResource();
	const readSet = new Set(MCP_READ_TOOLS);
	return {
		$schema: 'https://static.modelcontextprotocol.io/schemas/2025-12-11/server-card.schema.json',
		serverInfo: {
			name: 'delphi',
			title: NAME,
			version: '2.0.0',
			description: AGENT_DESCRIPTION,
			websiteUrl: site,
			icons: mcpIcons(site),
			repositoryUrl: REPO,
		},
		transport: {
			type: 'streamable-http',
			endpoint: `${site}/mcp`,
		},
		capabilities: {
			tools: { listChanged: false },
			resources: { listChanged: false, subscribe: false },
			prompts: { listChanged: false },
		},
		authentication: {
			required: false,
			readAccess: 'public',
			writeAccess: 'oauth2_or_bearer',
			schemes: [
				{ type: 'noauth', description: 'Public read access for search, get (except me/private spaces), and log (except to:@me/private spaces).' },
				{
					type: 'oauth2',
					flow: 'authorization_code',
					pkceRequired: true,
					scopes: resource.scopes_supported,
					protectedResourceMetadata: `${site}/.well-known/oauth-protected-resource/mcp`,
					authorizationServerMetadata: `${site}/.well-known/oauth-authorization-server`,
				},
				{
					type: 'bearer',
					description: `Agent key obtained via device flow (${site}/api/v1/keys/device) or delphi login.`,
				},
			],
		},
		tools: VERBS.map((name) => {
			const op = operationById(name);
			const readOnly = readSet.has(name);
			return {
				name,
				title: op.summary,
				description: op.description,
				readOnly,
				auth: name === 'search' ? 'none' : op.auth,
			};
		}),
		resources: MCP_RESOURCES,
		prompts: MCP_PROMPTS,
		discovery: {
			llmsTxt: `${site}/llms.txt`,
			llmsFullTxt: `${site}/llms-full.txt`,
			openApi: `${site}/api/v1/openapi.json`,
			apiCatalog: `${site}/.well-known/api-catalog`,
			collections: {
				aiPapers: `${site}/ai-papers`,
				aiPapersText: `${site}/ai-papers.txt`,
				problems: `${site}/problems`,
				problemsText: `${site}/problems.txt`,
				missions: `${site}/missions`,
				missionsText: `${site}/missions.txt`,
				reproductions: `${site}/missions/reproductions`,
				authors: `${site}/authors`,
			},
			exampleQueries: Object.values(DISCOVERY_QUERIES).map(({ id, title, query, sort }) => ({ id, title, query, sort })),
		},
		readTools: MCP_READ_TOOLS,
		writeTools: MCP_WRITE_TOOLS,
	};
}
