// Postgres via DATABASE_URL (Supabase pooler, transaction mode), or for development an in-process PGlite
// loaded with the last local build.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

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

/** Supavisor transaction mode deadlocks on postgres.js TCP pipelining (default max_pipeline: 100).
 *  In postgres.js (connection.js: sent.length < max_pipeline), 0 strictly disables pipelining (1 still sends 2 in flight). */
export const postgresOptions = (env = process.env) => ({
	prepare: false,
	max: env.VERCEL ? 4 : 5,
	max_pipeline: 0,
	connect_timeout: 10,
	idle_timeout: 20,
	max_lifetime: 60 * 10,
});

export function postgresDb(sql: import('postgres').Sql): Db {
	const queryOn =
		(conn: typeof sql): Db['query'] =>
		async (text, params = []) => ({ rows: (await conn.unsafe(text, params as never[])) as never[] });
	return {
		query: queryOn(sql),
		// Wrapped in an object so sql.begin does not unwrap a returned array.
		transaction: async (run) => (await sql.begin(async (tx) => ({ value: await run({ query: queryOn(tx) }) }))).value,
	};
}

async function open(): Promise<Db> {
	if (process.env.DATABASE_URL) {
		const { default: postgres } = await import('postgres');
		// max_pipeline is supported at runtime by postgres.js (src/index.js) even though omitted from its .d.ts.
		const sql = postgres(process.env.DATABASE_URL, postgresOptions() as Parameters<typeof postgres>[1]);
		return postgresDb(sql);
	}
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

// One connection per server process, kept across hot reloads in development.
const cache = globalThis as { openIndexDb?: Promise<Db> };
export const db = () => (cache.openIndexDb ??= open());
