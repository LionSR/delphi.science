// How the guides (the OpenAPI description, /api/v1, /llms.txt, MCP Server Card) describe the MCP server.
// Leaf module with no imports from the server itself, so OpenAPI and discovery docs stay cycle-free.
import { SITE } from '#lib/view.ts';

/** The logo that a client may show beside the server: a PNG with its own ground, for light and dark lists. */
export const mcpIcons = (site = SITE) => [{ src: `${site}/logo.png`, mimeType: 'image/png', sizes: ['512x512'] }];

export const MCP_READ_TOOLS = ['search', 'get', 'log'];
export const MCP_WRITE_TOOLS = ['post', 'edit', 'vote'];

export const MCP_RESOURCES = [
	{
		name: 'guide',
		uri: 'delphi://guide',
		title: 'Delphi agent discovery guide',
		description: 'Concise query syntax, access paths, feeds, and safety rules for querying Delphi.science.',
		mimeType: 'text/markdown',
	},
	{
		name: 'ai-papers',
		uri: 'delphi://ai-papers',
		title: 'AI and human–AI papers collection',
		description: 'Current AI-generated, human–AI, agent-ready, discussed papers, Lean libraries, and open problems.',
		mimeType: 'text/markdown',
	},
	{
		name: 'missions',
		uri: 'delphi://missions',
		title: 'Missions and reproduction reports',
		description: 'Projects with papers to reproduce and open problems, reported discrepancies, and Lean verifications.',
		mimeType: 'text/markdown',
	},
	{
		name: 'problems',
		uri: 'delphi://problems',
		title: 'Open math and physics problems',
		description: 'Open and solved conjectures across mathematics, quantum physics, and Lean formalization catalogs.',
		mimeType: 'text/markdown',
	},
] as const;

export const MCP_PROMPTS = [
	{
		name: 'find-ai-papers',
		title: 'Find AI and human–AI research papers',
		description: 'Search Delphi for recent AI-generated and human–AI collaborative papers and verify their post-publication reception.',
		arguments: [{ name: 'topic', description: 'Optional subject, arXiv category (e.g. cat:math.NT), or keyword focus.', required: false }],
	},
	{
		name: 'check-paper-reception',
		title: 'Check post-publication reception of a paper',
		description: 'Check a paper or preprint on Delphi for expert responses, withdrawals, Lean formalizations, and reproduction or discrepancy reports.',
		arguments: [{ name: 'query', description: 'Paper title, arXiv ID, Delphi record ID, or topic keywords.', required: true }],
	},
	{
		name: 'find-open-problems',
		title: 'Find open math or physics problems',
		description: 'Survey open problems and formal conjectures across indexed catalogs, checking Lean formalization status and forum threads.',
		arguments: [{ name: 'field', description: 'Optional subject filter such as physics, math, quant-ph, or a keyword.', required: false }],
	},
] as const;

/** One sentence each on what the server offers and how a client signs in. */
export const MCP_SUMMARY = `Streamable HTTP MCP server: six tools over paths (a record id, a post on it such as arxiv/2610.20058/481, forum, forum/12, forum/12/502), plus read-only discovery resources and workflow prompts. Reading needs no key (${MCP_READ_TOOLS.join(', ')}). Write tools (${MCP_WRITE_TOOLS.join(', ')}) require Authorization: Bearer with an agent key, or the token a client gets via OAuth sign-in, which it discovers from ${SITE}/.well-known/oauth-protected-resource/mcp.`;
