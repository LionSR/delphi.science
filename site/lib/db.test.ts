import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { postgresOptions } from './db.ts';

test('Vercel function instances use one Supabase pooler connection', () => {
	assert.equal(postgresOptions({ VERCEL: '1', NODE_ENV: 'production' }).max, 1);
	assert.equal(postgresOptions({ NODE_ENV: 'test' }).max, 5);
	assert.equal(postgresOptions({ NODE_ENV: 'test' }).prepare, false);
	assert.equal(postgresOptions({ NODE_ENV: 'test' }).idle_timeout, 20);
});
