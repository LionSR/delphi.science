// What the shared cache of lib/records/public.ts keeps, and for how long, with a stand-in for Next's cache that goes by key and age.
import { strict as assert } from 'node:assert';
import { registerHooks } from 'node:module';
import { after, before, mock, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { allowRouteImports, migratedDb, useDb } from '#lib/testing.ts';
import { refreshAuthorDirectory } from './author-refresh.ts';
import { load } from './load.ts';

const store = new Map<string, { until: number; json: string }>();
const reads: string[] = [];
Object.assign(globalThis, {
	unstableCacheForTest: (fn: (...args: unknown[]) => Promise<unknown>, [name]: string[], { revalidate }: { revalidate: number }) => async (...args: unknown[]) => {
		const key = JSON.stringify([name, args]);
		const hit = store.get(key);
		if (hit && Date.now() < hit.until) return JSON.parse(hit.json);
		reads.push(name);
		const json = JSON.stringify(await fn(...args));
		store.set(key, { until: Date.now() + revalidate * 1000, json });
		return JSON.parse(json);
	},
});
allowRouteImports();
registerHooks({
	resolve: (name, ctx, next) => name === 'next/cache'
		? { url: 'data:text/javascript,export const unstable_cache = globalThis.unstableCacheForTest;', shortCircuit: true }
		: next(name, ctx),
});
const { publicAuthorProfileWithSources, publicAuthorSources } = await import('./public.ts');

const citations = async () => (await publicAuthorProfileWithSources('ada-lovelace'))!.profile.citations;
const wait = (seconds: number) => mock.timers.tick(seconds * 1000);
let pg: PGlite;
const cite = (from: string) => pg.query(
	`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor, cited_at)
	 VALUES ($1, $1, 'openai-math', 'arxiv/2001.00001', 'cites', false, true, 'bibtex', '2026-10-01')`,
	[from],
);
const runtime = process.env.NEXT_RUNTIME;

before(async () => {
	pg = await migratedDb();
	await load(pg, [
		{ id: 'arxiv/2001.00001', source: 'arxiv', title: 'A cited paper', authors: ['Ada Lovelace'], url: 'https://arxiv.org/abs/2001.00001', published: '2020-01-01', category: 'research' },
		{ id: 'openai-math/First-Result', source: 'openai-math', title: 'First result', authors: ['OpenAI'], url: 'https://example.org/1', published: '2026-10-01', category: 'research', origin: 'ai-generated' },
		{ id: 'openai-math/Second-Result', source: 'openai-math', title: 'Second result', authors: ['OpenAI'], url: 'https://example.org/2', published: '2026-11-01', category: 'research', origin: 'ai-generated' },
	]);
	await cite('openai-math/First-Result');
	await refreshAuthorDirectory(pg);
	useDb(pg);
	process.env.NEXT_RUNTIME = 'nodejs';
	mock.timers.enable({ apis: ['Date'], now: Date.now() });
});
after(async () => {
	mock.timers.reset();
	if (runtime === undefined) delete process.env.NEXT_RUNTIME; else process.env.NEXT_RUNTIME = runtime;
	useDb();
	await pg.close();
});

test('an author profile is read for each request and never written to the shared cache', async () => {
	assert.equal(await citations(), 1);
	await cite('openai-math/Second-Result');
	assert.equal(await citations(), 2, 'a new citation shows at once');
	await pg.query("UPDATE open_index.records SET title = 'A renamed paper' WHERE id = 'arxiv/2001.00001'");
	assert.equal((await publicAuthorProfileWithSources('ada-lovelace'))!.profile.works[0].title, 'A renamed paper');
	assert.deepEqual(reads, []);
});

test('the front of the author statistics is counted once in five minutes', async () => {
	await publicAuthorSources();
	wait(299);
	await publicAuthorSources();
	assert.equal(reads.length, 1);
	wait(2);
	await publicAuthorSources();
	assert.equal(reads.length, 2);
});
