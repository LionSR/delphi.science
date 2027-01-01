// The MCP tools' real results fit their output schemas (objects closed).
// Needs a build: python3 indexer/index.py build.
import { strict as assert } from 'node:assert';
import { existsSync, readFileSync } from 'node:fs';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { Ajv2020 } from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';
import { load } from '#lib/records/load.ts';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { handle } from './mcp.ts';
import { mcpServerCard } from './mcp-card.ts';
import { closed } from './schema.ts';
import type { Db } from '#lib/db.ts';
import { BUILD, migratedDb, sampleItems } from '#lib/testing.ts';

type Json = Record<string, any>;
type Tool = { name: string; description: string; inputSchema: Json; outputSchema: Json };

const rpc = async (db: Db, method: string, params: object = {}) => {
	const req = new Request('http://localhost/mcp', { method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
		headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' } });
	return (await (await handle(req, async () => db)).json()).result;
};
const noDb: Db = { query: async () => { throw new Error('no database in this test'); } };
const listTools = async (db = noDb) => Object.fromEntries(((await rpc(db, 'tools/list')).tools as Tool[]).map((t) => [t.name, t]));
const without = (o: Json, ...keys: string[]) => Object.fromEntries(Object.entries(o).filter(([k]) => !keys.includes(k)));

test('batched discovery keeps both security declarations and does not change other replies', async () => {
	const req = new Request('http://localhost/mcp', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
		body: JSON.stringify([
			{ jsonrpc: '2.0', id: 1, method: 'tools/list' },
			{ jsonrpc: '2.0', id: 2, method: 'ping' },
		]),
	});
	const replies = (await (await handle(req, async () => noDb)).json()) as Json[];
	const listed = replies.find((r) => r.id === 1)?.result.tools as Json[];
	assert.deepEqual(replies.find((r) => r.id === 2)?.result, {});
	const schemes = (name: string) => {
		const tool = listed.find((t) => t.name === name)!;
		assert.deepEqual(tool.securitySchemes, tool._meta.securitySchemes);
		return tool.securitySchemes.map((s: Json) => s.type);
	};
	assert.deepEqual(schemes('search'), ['noauth']);
	assert.deepEqual(schemes('get'), ['noauth', 'oauth2']);
	assert.deepEqual(schemes('post'), ['oauth2']);
});

test('the server names its logo, and the registry file and the server card name the same one', async () => {
	const { serverInfo } = await rpc(noDb, 'initialize', { protocolVersion: '2025-11-25', capabilities: {}, clientInfo: { name: 'test', version: '1' } });
	assert.deepEqual(serverInfo.icons, [{ src: 'https://delphi.science/logo.png', mimeType: 'image/png', sizes: ['512x512'] }]);
	assert.deepEqual(serverInfo.icons, JSON.parse(readFileSync('../server.json', 'utf8')).icons);
	assert.deepEqual(serverInfo.icons, mcpServerCard().serverInfo.icons);
});

test('a 2026-07-28 client, which sends no initialize, discovers, lists and calls the same tools, in JSON', async () => {
	const types = new Set<string | null>();
	const fetchHere = async (url: string | URL, init?: RequestInit) => {
		const res = await handle(new Request(url, init), async () => noDb);
		types.add(res.headers.get('content-type'));
		return res;
	};
	const client = new Client({ name: 'test', version: '1' }, { versionNegotiation: { mode: { pin: '2026-07-28' } } });
	await client.connect(new StreamableHTTPClientTransport(new URL('http://localhost/mcp'), { fetch: fetchHere }));
	const { tools } = await client.listTools();
	assert.deepEqual(tools.map((t) => t.name), Object.keys(await listTools()));
	const refused = await client.callTool({ name: 'vote', arguments: { id: 'app/x', value: 1 } });
	assert.ok(refused.isError && Array.isArray(refused._meta?.['mcp/www_authenticate']));
	assert.deepEqual([...types], ['application/json']);
	await client.close();

	const post = async (method: string, params: object = {}) => (await handle(new Request('http://localhost/mcp', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream', 'MCP-Protocol-Version': '2026-07-28', 'Mcp-Method': method },
		body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params: { ...params, _meta: {
			'io.modelcontextprotocol/protocolVersion': '2026-07-28', 'io.modelcontextprotocol/clientInfo': { name: 'test', version: '1' }, 'io.modelcontextprotocol/clientCapabilities': {} } } }),
	}), async () => noDb)).json() as Promise<Json>;
	for (const tool of (await post('tools/list')).result.tools) assert.deepEqual(tool.securitySchemes, tool._meta.securitySchemes, tool.name);
	// A stream that could never say anything is refused, not held open.
	assert.ok((await post('subscriptions/listen', { notifications: { toolsListChanged: true } })).error);
});

const ajv = addFormats(new Ajv2020({ strict: false, allErrors: true }));
/** The parts of data that the tool's output schema, closed, does not allow. */
const problems = (schema: Json, data: unknown) => {
	const validate = ajv.compile(closed(without(schema, '$schema')) as object);
	return validate(data) ? [] : [...new Set(validate.errors!.map((e) =>
		`${e.instancePath.replace(/\/\d+/g, '[]') || '(body)'} ${e.params.additionalProperty ? `serves ${e.params.additionalProperty}, which is not documented` : e.message}`))];
};

describe('what the tools return fits their output schemas, closed', { skip: !existsSync(BUILD) && 'build the index first' }, () => {
	let pg: PGlite;
	let tools: Record<string, Tool> = {};
	let discussed = '';
	before(async () => {
		pg = await migratedDb();
		const items = sampleItems();
		await load(pg, items);
		discussed = items.find((i) => (i.discussion as unknown[]).length > 2)!.id as string;
		tools = await listTools(pg);
	});
	const call = async (name: string, args: object) => {
		const r = await rpc(pg, 'tools/call', { name, arguments: args });
		assert.ok(!r.isError, `${name}: ${r.content?.[0]?.text}`);
		assert.deepEqual(JSON.parse(r.content[0].text), r.structuredContent);
		return r.structuredContent;
	};

	test('get: a real record fits, and a field the schema leaves out does not', async () => {
		const rec = await call('get', { id: discussed });
		assert.ok(rec.discussion.length > 2);
		assert.deepEqual(problems(tools.get.outputSchema, rec), []);
		assert.deepEqual(problems(tools.get.outputSchema, { ...rec, secret: 1 }), ['(body) serves secret, which is not documented']);
		assert.deepEqual(problems(tools.get.outputSchema, { ...rec, discussion: [{ ...rec.discussion[0], kind: 'web' }] }),
			['/discussion[] serves kind, which is not documented']);
		for (const id of ['missions', 'missions/discrepancies', 'responses', 'responses/talks', 'responses/workshops', 'responses/blogs', `${discussed}/citations`]) {
			assert.deepEqual(problems(tools.get.outputSchema, await call('get', { id })), [], id);
		}
	});

	test('a record answers to its arXiv number, its DOI, its link and its page here, and get and log take either argument name', async () => {
		await load(pg, [...sampleItems(),
			{ id: 'arxiv/2610.20058', source: 'arxiv', title: 'Primes between eighth powers', url: 'https://arxiv.org/abs/2610.20058', published: '2026-10-14' },
			{ id: 'zenodo/1234567', source: 'zenodo', title: 'A data set', url: 'https://zenodo.org/records/1234567', published: '2026-10-14' },
			{ id: 'github/LionSR__gaussianx', source: 'github', title: 'gaussianx', url: 'https://github.com/LionSR/gaussianx', published: '2026-10-14' }]);
		for (const [id, names] of Object.entries({
			'arxiv/2610.20058': ['2610.20058', 'arXiv:2610.20058v2', 'https://arxiv.org/abs/2610.20058', '10.48550/arXiv.2610.20058', 'https://delphi.science/r/arxiv/2610.20058'],
			'zenodo/1234567': ['zenodo/1234567', '10.5281/zenodo.1234567', 'https://zenodo.org/records/1234567'],
			'github/LionSR__gaussianx': ['https://github.com/lionsr/gaussianx', 'github/LionSR/gaussianx', 'github/lionsr__gaussianx'],
		})) for (const name of names) {
			assert.equal((await call('get', { id: name })).id, id, name);
			// A search finds a repository by its exact name only.
			if (!name.includes('lionsr')) assert.deepEqual((await call('search', { q: name })).results.map((r: Json) => r.id), [id], name);
		}
		assert.equal((await call('get', { id: 'arXiv:2610.20058/citations' })).id, 'arxiv/2610.20058/citations');
		assert.equal((await call('get', { path: 'arxiv/2610.20058' })).id, 'arxiv/2610.20058');
		const log = async (args: object) => (await rpc(pg, 'tools/call', { name: 'log', arguments: args })).structuredContent.entries;
		assert.deepEqual(await log({ id: 'arxiv/2610.20058' }), await log({ path: 'arxiv/2610.20058' }));
		assert.deepEqual([Object.keys(tools.get.inputSchema.properties), tools.log.inputSchema.properties.id], [['id'], undefined]);
		const missing = await rpc(pg, 'tools/call', { name: 'get', arguments: { id: 'arXiv:2610.99999' } });
		assert.match(missing.content[0].text, /no record "arxiv\/2610\.99999"/);
	});

	test('brief search keeps results and flags while get retains the full discussion', async () => {
		const q = 'is:discussed';
		const full = await call('search', { q, sort: 'responded', limit: 5, fields: 'full' });
		const brief = await call('search', { q, sort: 'responded', limit: 5, fields: 'brief' });
		assert.deepEqual(problems(tools.search.outputSchema, brief), []);
		assert.equal(brief.next_cursor, full.next_cursor);
		assert.ok(brief.results.length);
		for (const [i, hit] of brief.results.entries()) {
			for (const key of ['id', 'title', 'source', 'url', 'page', 'discussed', 'score', 'citations'])
				assert.equal(hit[key], full.results[i][key]);
			for (const key of ['disputed', 'withdrawn', 'gone', 'verified']) assert.equal(Boolean(hit[key]), Boolean(full.results[i][key]));
			for (const key of ['summary', 'authors', 'problem', 'discussion', 'latest_response']) assert.equal(key in hit, false);
		}
		assert.deepEqual((await call('get', { id: brief.results[0].id })).discussion, full.results[0].discussion);
	});

	test('search: records compact and full, by newest response with that response, and the forum', async () => {
		for (const args of [{ q: 'is:discussed', limit: 5 }, { q: `id:${JSON.stringify(discussed)}`, fields: 'full' }, { limit: 3, sort: 'responded' }, { in: 'forum' }]) {
			assert.deepEqual(problems(tools.search.outputSchema, await call('search', args)), [], JSON.stringify(args));
		}
		for (const args of [{ q: 'is:discussed', sort: 'responded', limit: 5 }, { q: 'is:discussed AND (source:openai-math)', sort: 'responded', limit: 2, fields: 'full' }]) {
			const found = await call('search', args);
			assert.deepEqual(problems(tools.search.outputSchema, found), [], JSON.stringify(args));
			assert.ok(found.results.length && found.results.every((r: Json) => r.latest_response?.url && r.discussed), JSON.stringify(args));
			assert.equal('discussion' in found.results[0], args.fields === 'full');
		}
	});
});
