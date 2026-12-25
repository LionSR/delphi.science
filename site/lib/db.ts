// Postgres via DATABASE_URL (Supabase pooler, transaction mode), or for development an in-process PGlite
// loaded with the last local build.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { attachDatabasePool } from '@vercel/functions/db-connections';
import type { ISql, Sql } from 'postgres';

/** Anything that runs a parameterized query: PGlite's db.query, or postgres.js via sql.unsafe. */
export type Db = {
	query<T = Record<string, unknown>>(sql: string, params?: unknown[]): Promise<{ rows: T[] }>;
	transaction?<T>(run: (tx: Db) => Promise<T>): Promise<T>;
};

const MIGRATIONS = 'supabase/migrations';

/** The .sql files in `dir`, in the order they apply. */
export const migrations = (dir: string) => readdirSync(dir).filter((f) => f.endsWith('.sql')).sort()
	.map((name) => ({ name, sql: readFileSync(join(dir, name), 'utf8') }));
const BUILD = '../dist/index.json';

// Every Vercel instance has its own pool. Leave room for other instances and overlapping deployments.
// Background work has a pool of its own: on a page's connection, one long statement makes every page of the instance wait.
export const postgresOptions = (env = process.env, use: 'pages' | 'background' = 'pages') => ({
	prepare: false,
	infer: true, // Preserve the parameter types used by postgres.js 3.
	max: use === 'background' ? 1 : env.VERCEL ? 2 : 5,
	// Seconds a page's query may wait for a connection and run. Without it a page waits until Vercel stops it, at 300.
	query_timeout: use === 'background' ? 0 : 30,
	max_pipeline: 1, // In postgres.js 4 this includes the active query. Supavisor needs one at a time.
	connect_timeout: 10,
	// Vercel keeps an instance running, and counts its memory, until its connections have been idle this long (connect, below).
	idle_timeout: env.VERCEL ? 1 : 20,
	max_lifetime: 60 * 10,
});

export function postgresDb(sql: Sql): Db {
	const queryOn =
		(conn: ISql): Db['query'] =>
		async (text, params = []) => ({ rows: (await conn.unsafe(text, params as never[])) as never[] });
	return {
		query: queryOn(sql),
		// Wrapped in an object so sql.begin does not unwrap a returned array.
		transaction: async (run) => (await sql.begin(async (tx) => ({ value: await run({ query: queryOn(tx) }) }))).value,
	};
}

async function connect(url: string, use?: 'pages' | 'background'): Promise<Db> {
	const { default: postgres } = await import('postgres');
	const sql = postgres(url, postgresOptions(process.env, use));
	// Let idle connections close before Vercel suspends the instance and freezes its timers.
	if (process.env.VERCEL) attachDatabasePool(sql);
	return postgresDb(sql);
}

async function open(): Promise<Db> {
	if (process.env.DATABASE_URL) return connect(process.env.DATABASE_URL);
	if (process.env.NODE_ENV === 'production') {
		throw new Error('DATABASE_URL must point to the Supabase transaction pooler in production.');
	}
	const { PGlite } = await import('@electric-sql/pglite');
	const { vector } = await import('@electric-sql/pglite/vector');
	const { load } = await import('./records/load.ts');
	const pg = new PGlite({ extensions: { vector } });
	for (const m of migrations(join(process.cwd(), MIGRATIONS))) await pg.exec(m.sql);
	await load(pg, JSON.parse(readFileSync(join(process.cwd(), BUILD), 'utf8')).items);
	return pg;
}

// One pool per server process, kept across hot reloads in development.
const cache = globalThis as { openIndexDb?: Promise<Db>; openIndexBackgroundDb?: Promise<Db> };
export const db = () => (cache.openIndexDb ??= open());

/** For long work after a response. It never takes a connection from the pages; PGlite has only one. */
export const backgroundDb = () =>
	process.env.DATABASE_URL ? (cache.openIndexBackgroundDb ??= connect(process.env.DATABASE_URL, 'background')) : db();
