import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { postgresOptions } from './db.ts';

test('Supabase pooler options disable pipelining and bound pool size', () => {
	const prod = postgresOptions({ VERCEL: '1', NODE_ENV: 'production' });
	assert.equal(prod.max, 2);
	assert.equal(prod.max_pipeline, 1);
	assert.equal(prod.prepare, false);
	assert.equal(prod.connect_timeout, 10);
	assert.equal(prod.idle_timeout, 1);
	assert.equal(postgresOptions({ NODE_ENV: 'test' }).max, 5);
});

test('a page gives up on a query, and background work has one connection of its own without that limit', () => {
	const pages = postgresOptions({ VERCEL: '1', NODE_ENV: 'production' });
	assert.equal(pages.query_timeout, 30);
	const background = postgresOptions({ VERCEL: '1', NODE_ENV: 'production' }, 'background');
	assert.equal(background.max, 1);
	assert.equal(background.query_timeout, 0);
	assert.equal(background.idle_timeout, pages.idle_timeout);
});
