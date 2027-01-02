import assert from 'node:assert/strict';
import { test } from 'node:test';
import { PROMPTS_TEXT } from './prompts.ts';
import { SORTS } from './records/query.ts';

test('the templates use real search parameters and never print the key', () => {
	for (const sort of PROMPTS_TEXT.matchAll(/sort=(\w+)/g)) assert.ok((SORTS as readonly string[]).includes(sort[1]), sort[1]);
	assert.match(PROMPTS_TEXT, /Never print it/);
});
