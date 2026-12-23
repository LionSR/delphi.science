import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { PROVIDER_MARKS, TOOL_MARKS } from './provider-marks.ts';

const { providers, models } = JSON.parse(readFileSync(new URL('./records/ai-models.json', import.meta.url), 'utf8')) as {
	providers: { id: string }[];
	models: { id: string; provider: string; kind: string }[];
};

test('every lab has its own mark, and every tool mark belongs to a tool of the catalogue', () => {
	assert.deepEqual(Object.keys(PROVIDER_MARKS).sort(), providers.map((p) => p.id).sort());
	for (const id of Object.keys(TOOL_MARKS)) assert.equal(models.find((m) => m.id === id)?.provider, 'other', id);
	const drawings = [...Object.values(PROVIDER_MARKS), ...Object.values(TOOL_MARKS)].map((mark) => mark.map(([d]) => d).join());
	assert.equal(new Set(drawings).size, drawings.length);
});
