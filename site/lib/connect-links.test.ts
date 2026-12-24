import { existsSync, readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
import { cursorMcpInstall, vscodeMcpInstall } from './connect-links.ts';

const endpoint = 'https://delphi.science/mcp';

test('VS Code installation links encode the remote MCP server exactly once inside the editor URI', () => {
	for (const insiders of [false, true]) {
		const link = new URL(vscodeMcpInstall(endpoint, insiders));
		assert.equal(link.origin, 'https://vscode.dev');
		assert.equal(link.pathname, '/redirect');
		const uri = link.searchParams.get('url')!;
		assert.ok(uri.startsWith(`${insiders ? 'vscode-insiders' : 'vscode'}:mcp/install?`));
		assert.deepEqual(JSON.parse(decodeURIComponent(uri.slice(uri.indexOf('?') + 1))), {
			name: 'delphi', type: 'http', url: endpoint,
		});
	}
});

test('Cursor installation link contains only the public remote URL', () => {
	const link = new URL(cursorMcpInstall(endpoint));
	assert.equal(link.origin, 'https://cursor.com');
	assert.equal(link.pathname, '/install-mcp');
	assert.equal(link.searchParams.get('name'), 'delphi');
	assert.deepEqual(JSON.parse(Buffer.from(link.searchParams.get('config')!, 'base64').toString('utf8')), { url: endpoint });
});

test('every app on the Connect page has the picture it names', () => {
	const names = [...readFileSync(new URL('../app/connect/clients.tsx', import.meta.url), 'utf8').matchAll(/<Mark name="([^"]+)"/g)].map((m) => m[1]);
	assert.ok(names.length > 5);
	for (const name of names) assert.ok(existsSync(new URL(`../public/clients/${name}.svg`, import.meta.url)), name);
});
