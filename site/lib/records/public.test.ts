// How long the shared cache of lib/records/public.ts keeps a result, with a stand-in for Next's cache that goes by key and age.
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
const { publicAuthorProfileWithSources } = await import('./public.ts');

const PROFILE = 'public-author-profile-sources-v17';
const profileReads = () => reads.filter((name) => name === PROFILE).length;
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

test('an author profile is counted once until the directory is rebuilt, and then again', async () => {
	assert.equal(await citations(), 1);
	wait(3 * 3600);
	assert.equal(await citations(), 1);
	assert.equal(profileReads(), 1, 'nothing changed, so three hours later the count is reused');

	await cite('openai-math/Second-Result');
	assert.equal(await refreshAuthorDirectory(pg), true);
	wait(61);
	assert.equal(await citations(), 2, 'a new citation shows within a minute of the rebuild');
	assert.equal(profileReads(), 2);
});

test('a change that does not rebuild the directory shows after six hours', async () => {
	const title = async () => (await publicAuthorProfileWithSources('ada-lovelace'))!.profile.works[0].title;
	assert.equal(await title(), 'A cited paper');
	await pg.query("UPDATE open_index.records SET title = 'A renamed paper' WHERE id = 'arxiv/2001.00001'");
	assert.equal(await refreshAuthorDirectory(pg), false);
	wait(6 * 3600 + 1);
	assert.equal(await title(), 'A renamed paper');
});
