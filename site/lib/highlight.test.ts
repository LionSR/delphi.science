import assert from 'node:assert/strict';
import test from 'node:test';
import { highlight, type CodeLang } from './highlight.ts';

const join = (text: string, lang: CodeLang) => highlight(text, lang).map((p) => p.text).join('');
const of = (text: string, lang: CodeLang, kind: string) => highlight(text, lang).filter((p) => p.kind === kind).map((p) => p.text);

test('shell: commands, flags, strings and addresses, with nothing lost', () => {
	const text = "codex mcp add delphi --url https://delphi.science/mcp && delphi search 'spin glass' --limit 3\ncodex mcp login delphi";
	assert.equal(join(text, 'sh'), text);
	assert.deepEqual(of(text, 'sh', 'command'), ['codex', 'delphi', 'codex']);
	assert.deepEqual(of(text, 'sh', 'flag'), ['--url', '--limit']);
	assert.deepEqual(of(text, 'sh', 'url'), ['https://delphi.science/mcp']);
	assert.deepEqual(of(text, 'sh', 'string'), ["'spin glass'"]);
});

test('JSON: keys, strings and addresses, with nothing lost', () => {
	const text = JSON.stringify({ mcpServers: { delphi: { type: 'http', url: 'https://delphi.science/mcp', tools: ['*'] } } }, null, 2);
	assert.equal(join(text, 'json'), text);
	assert.deepEqual(of(text, 'json', 'key'), ['"mcpServers"', '"delphi"', '"type"', '"url"', '"tools"']);
	assert.deepEqual(of(text, 'json', 'url'), ['"https://delphi.science/mcp"']);
	assert.deepEqual(of(text, 'json', 'string'), ['"http"', '"*"']);
});
