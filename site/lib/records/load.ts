// Loads the built records (dist/index.json items[]) into Postgres, upserting only those whose
// content_hash changed, and keeps open_index.record_ai_models synchronized for changed records.
import type { Db } from '#lib/db.ts';
import { sha256 } from '#lib/hash.ts';
import { check, type Item } from '#lib/api/schema.ts';
import { expandIndexModelIds, inferModelIds, recordAiDisclosure, recordModelRows, recordProviders } from './ai-models.ts';

export type { Item };

export const COLUMNS = ['id', 'source', 'url', 'title', 'authors', 'abstract', 'tags', 'subject', 'division', 'domain', 'published',
	'category', 'origin', 'family', 'agent_ready', 'formalized', 'verified', 'withdrawn', 'gone', 'stars', 'ai_providers', 'ai_model_ids', 'ai_disclosure', 'record', 'content_hash'];

const str = (v: unknown) => (typeof v === 'string' ? v : '');
const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : []);

export function row(it: Item): unknown[] {
	const record = JSON.stringify(it);
	const recObj = it as Record<string, unknown>;
	const providers = recordProviders(recObj);
	const modelIds = expandIndexModelIds(inferModelIds(recObj));
	const aiDisclosure = recordAiDisclosure(recObj);
	return [
		it.id, it.source, it.url, it.title, list(it.authors).join('; '), str(it.summary), list(it.tags).join(' '),
		str(it.subject), str(it.division), str(it.domain), /^\d{4}-\d{2}-\d{2}$/.test(str(it.published)) ? it.published : null,
		str(it.category) || 'research', str(it.origin), str(it.family), Boolean(it.agent_ready), Boolean(it.formalized),
		Boolean(it.verified), Boolean(it.withdrawn), Boolean(it.gone),
		Math.max(0, Number(it.stars ?? 0) || 0),
		providers,
		modelIds,
		aiDisclosure,
		it, // the object, not the string: postgres.js would encode a string again as a jsonb string
		sha256(record),
	];
}

const RETRYABLE_PG_CODES = new Set(['55P03', '40P01']);

async function runWithLockRetry<T>(fn: () => Promise<T>, maxAttempts = 4, baseDelayMs = 1000): Promise<T> {
	for (let attempt = 1; ; attempt++) {
		try {
			return await fn();
		} catch (err) {
			const code = typeof err === 'object' && err !== null && 'code' in err ? String((err as { code?: unknown }).code ?? '') : '';
			if (!RETRYABLE_PG_CODES.has(code) || attempt >= maxAttempts) throw err;
			await new Promise((resolve) => setTimeout(resolve, baseDelayMs * 2 ** (attempt - 1)));
		}
	}
}

/** Upserts the new and changed items in batches and returns how many were written. */
export async function load(db: Db, items: Item[], batch = 200): Promise<number> {
	if (!items.length) return 0;
	for (const it of items) check('Record', it, it.id);
	const HASH = COLUMNS.indexOf('content_hash');
	const stored = new Map((await db.query<{ id: string; content_hash: string }>('SELECT id, content_hash FROM open_index.records')).rows
		.map((r) => [r.id, r.content_hash]));
	const changed: { item: Item; row: unknown[] }[] = [];
	for (const it of items) {
		const r = row(it);
		if (stored.get(r[0] as string) !== r[HASH]) changed.push({ item: it, row: r });
	}
	// Deterministic id order minimizes lock-order deadlocks against concurrent writers.
	changed.sort((a, b) => (a.item.id < b.item.id ? -1 : a.item.id > b.item.id ? 1 : 0));
	const changedItems = changed.map((c) => c.item);
	const rows = changed.map((c) => c.row);
	const updates = COLUMNS.filter((c) => c !== 'id').map((c) => `${c} = excluded.${c}`).join(', ');
	for (let i = 0; i < rows.length; i += batch) {
		const chunk = rows.slice(i, i + batch);
		const itemChunk = changedItems.slice(i, i + batch);
		const tuples = chunk.map((_, j) => `(${COLUMNS.map((_, k) => `$${j * COLUMNS.length + k + 1}`).join(', ')})`);
		// Commit records and their declarations together so readers never see an empty model batch.
		const write = async (tx: Db) => {
			await tx.query(
				`INSERT INTO open_index.records (${COLUMNS.join(', ')}) VALUES ${tuples.join(', ')}
				 ON CONFLICT (id) DO UPDATE SET ${updates}`,
				chunk.flat(),
			);
			// Synchronize normalized record_ai_models rows for this batch
			const batchIds = itemChunk.map((it) => it.id);
			const modelRows = itemChunk.flatMap((it) => recordModelRows(it.id, it as Record<string, unknown>));
			await tx.query('DELETE FROM open_index.record_ai_models WHERE record_id = ANY($1::text[])', [batchIds]);
			if (modelRows.length) {
				const mCols = 7;
				const mTuples = modelRows.map((_, j) =>
					`($${j * mCols + 1}, $${j * mCols + 2}, $${j * mCols + 3}, $${j * mCols + 4}, $${j * mCols + 5}, $${j * mCols + 6}, $${j * mCols + 7})`,
				);
				await tx.query(
					`INSERT INTO open_index.record_ai_models (record_id, model_id, provider, family, version, label, kind)
					 VALUES ${mTuples.join(', ')} ON CONFLICT (record_id, model_id) DO NOTHING`,
					modelRows.flatMap((m) => [m.record_id, m.model_id, m.provider, m.family, m.version, m.label, m.kind]),
				);
			}
		};
		await runWithLockRetry(() => (db.transaction ? db.transaction(write) : write(db)));
	}
	return rows.length;
}
