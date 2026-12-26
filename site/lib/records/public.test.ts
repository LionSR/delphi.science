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
const { publicAuthorProfileWithSources, publicAuthorSources, publicResponseStream } = await import('./public.ts');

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

test('every filter and page of the responses comes from one read a minute, and shows a new response after it', async () => {
	const respond = (id: string, urls: string[]) => pg.query(
		"UPDATE open_index.records SET record = record || jsonb_build_object('discussion', $2::jsonb) WHERE id = $1",
		[id, urls.map((url, i) => ({ url, type: 'blog', title: url, date: `2026-12-0${i + 1}`, stance: i ? 'confirms' : 'questions' }))],
	);
	await respond('arxiv/2001.00001', ['https://blog.example/a', 'https://blog.example/b']);
	await respond('openai-math/First-Result', ['https://blog.example/b']);
	const query = mock.method(pg, 'query');
	const all = await publicResponseStream({ sort: 'top' });
	const views = await Promise.all([
		publicResponseStream({ sort: 'newest' }), publicResponseStream({ aiOnly: true }), publicResponseStream({ stance: 'confirms' }),
		publicResponseStream({ type: 'talk' }), publicResponseStream({ page: 2, limit: 1, sort: 'newest' }),
	]);
	assert.deepEqual([all, ...views].map((view) => view.total), [2, 2, 1, 1, 0, 2]);
	assert.deepEqual(views[4].items.map((item) => item.url), ['https://blog.example/a']);
	assert.deepEqual(await publicResponseStream({ sort: 'top' }), all, 'no view changes the entries that the others use');
	assert.equal(query.mock.callCount(), 1);
	query.mock.restore();

	await respond('openai-math/Second-Result', ['https://blog.example/c']);
	assert.equal((await publicResponseStream()).total, 2);
	wait(60);
	assert.equal((await publicResponseStream()).total, 3);
});
