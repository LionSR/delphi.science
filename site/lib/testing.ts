// For tests: an in-process Postgres (PGlite with pgvector) carrying the same migrations as production, the last local
// build of the records, and the hooks that let tests call route handlers.
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { createRequire, registerHooks } from 'node:module';
import { fileURLToPath } from 'node:url';
import { PGlite } from '@electric-sql/pglite';
import { vector } from '@electric-sql/pglite/vector';
import type { Item } from './api/schema.ts';
import { migrations } from './db.ts';

const MIGRATIONS = fileURLToPath(new URL('../supabase/migrations/', import.meta.url));

/** dist/index.json, the last local build of the records; tests that need it skip when it is absent. */
export const BUILD = new URL('../../dist/index.json', import.meta.url);

/** The records of the last local build. */
export const buildItems = (): Item[] => JSON.parse(readFileSync(BUILD, 'utf8')).items;

/** Every discussed record of the build and 300 others: enough for each field to appear, quick to load. */
export function sampleItems(): Item[] {
	const all = buildItems();
	return [...all.filter((i) => (i.discussion as unknown[] | undefined)?.length), ...all.filter((i) => !i.discussion).slice(0, 300)];
}

const SNAPSHOTS = fileURLToPath(new URL('../node_modules/.cache/delphi-db/', import.meta.url));

/** Where the migrated database is kept, named by the migrations and the PGlite version it was made with. */
function snapshotPath(files: { name: string; sql: string }[]): string {
	const version = JSON.parse(readFileSync(createRequire(import.meta.url).resolve('@electric-sql/pglite').replace(/dist\/.*$/, 'package.json'), 'utf8')).version;
	return `${SNAPSHOTS}${createHash('sha256').update(JSON.stringify([version, files])).digest('hex').slice(0, 16)}.tar`;
}

/** A new database with every migration applied: a copy of a snapshot, made the first time these migrations are seen. */
export async function migratedDb(): Promise<PGlite> {
	const files = migrations(MIGRATIONS);
	const snapshot = snapshotPath(files);
	if (existsSync(snapshot)) return PGlite.create({ extensions: { vector }, loadDataDir: new Blob([readFileSync(snapshot)]) });
	const db = await PGlite.create({ extensions: { vector } });
	for (const m of files) await db.exec(m.sql);
	const dump = Buffer.from(await (await db.dumpDataDir('none')).arrayBuffer());
	mkdirSync(SNAPSHOTS, { recursive: true });
	writeFileSync(`${snapshot}.${process.pid}`, dump); // renamed when whole, as test files run side by side
	renameSync(`${snapshot}.${process.pid}`, snapshot);
	return db;
}

/** Hands `db` to every route, as lib/db.ts's per-process cache would; with none, routes open their own again. */
export function useDb(db?: unknown) {
	const cache = globalThis as { openIndexDb?: Promise<unknown> };
	if (db === undefined) delete cache.openIndexDb;
	else cache.openIndexDb = Promise.resolve(db);
}

/** Lets tests import route modules: outside Next, Node finds these entry points only by their file names. */
export const allowRouteImports = () => registerHooks({ resolve: (name, ctx, next) => next(name === 'next/server' || name === 'next/cache' ? `${name}.js` : name, ctx) });
