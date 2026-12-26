import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { allowRouteImports } from '#lib/testing.ts';
import config from '../../next.config.ts';

allowRouteImports();

const open = async (accept: string) => {
	const { GET } = await import(new URL('../../app/api/v1/keys/device/route.ts', import.meta.url).href);
	return await GET(new Request('https://delphi.science/api/v1/keys/device', { headers: { accept } })) as Response;
};

test('a person who opens the address of the device request in a browser goes to Connect', async () => {
	const response = await open('text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8');
	assert.equal(response.status, 303);
	assert.equal(response.headers.get('location'), '/connect');
	assert.equal(response.headers.get('cache-control'), 'private, no-store');
});

test('a program that reads it is told to send a POST, and what to do when it cannot', async () => {
	for (const accept of ['*/*', 'application/json']) {
		const response = await open(accept);
		assert.equal(response.status, 405);
		assert.equal(response.headers.get('allow'), 'POST');
		const { error } = await response.json();
		assert.equal(error.code, 'use_post');
		assert.match(error.fix, /\{"agent": /);
		assert.match(error.fix, /\/connect/);
	}
});

test('/login leads to Connect, where a person signs in', async () => {
	const rule = (await config.redirects!()).find((r) => r.source === '/login');
	assert.deepEqual(rule, { source: '/login', destination: '/connect', permanent: false });
});
