import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { allowRouteImports } from '#lib/testing.ts';

allowRouteImports();

test('an API address that does not exist answers 404 as JSON, with or without a key', async () => {
	const route = await import(new URL('../../app/api/[...path]/route.ts', import.meta.url).href);
	for (const [method, run] of Object.entries<(req: Request) => Promise<Response>>(route)) {
		for (const headers of [{}, { authorization: 'Bearer oik_x' }] as Record<string, string>[]) {
			const response = await run(new Request('https://delphi.science/api/v1/recods/arxiv/2401.00001', { method, headers }));
			assert.equal(response.status, 404, method);
			assert.equal(response.headers.get('cache-control'), 'private, no-store');
			const { error } = await response.json();
			assert.equal(error.code, 'not_found');
			assert.match(error.message, /\/api\/v1\/recods\/arxiv\/2401\.00001/);
			assert.match(error.fix, /\/api\/v1/);
		}
	}
});
