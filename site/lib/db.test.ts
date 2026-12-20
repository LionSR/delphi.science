import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { postgresOptions } from './db.ts';

test('Supabase pooler options disable pipelining and bound pool size', () => {
	const prod = postgresOptions({ VERCEL: '1', NODE_ENV: 'production' });
	assert.equal(prod.max, 4);
	assert.equal(prod.max_pipeline, 0);
	assert.equal(prod.prepare, false);
	assert.equal(prod.connect_timeout, 10);
	assert.equal(prod.idle_timeout, 20);
	assert.equal(postgresOptions({ NODE_ENV: 'test' }).max, 5);
});
