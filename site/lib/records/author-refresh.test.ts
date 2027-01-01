import { strict as assert } from 'node:assert';
import { after, before, describe, test } from 'node:test';
import type { Db } from '#lib/db.ts';
import { migratedDb } from '#lib/testing.ts';
import { rebuildAuthorDirectory, refreshAuthorDirectory } from './author-refresh.ts';
import { getRecordPage } from './detail.ts';
import { load } from './load.ts';

describe('when the author directory is rebuilt', () => {
	let db: Awaited<ReturnType<typeof migratedDb>>;
	const id = 'arxiv/2001.00001';
	// A change that the directory has not seen, and a state as if the last rebuild ran then.
	const change = () => db.query('UPDATE open_index.authors SET name = name');
	const state = (refreshed: string, attempted: string | null) =>
		db.query('UPDATE open_index.author_directory_state SET refreshed_at = now() - $1::interval, attempted_at = now() - $2::interval', [refreshed, attempted]);
	/** Whether a page view asks for a rebuild, which must agree with whether one starts. */
	const asks = async () => {
		let asked = false;
		await getRecordPage(db, id, () => (asked = true));
		return asked;
	};

	before(async () => {
		db = await migratedDb();
		await load(db, [{ id, source: 'arxiv', title: 'A paper', authors: ['Ada Lovelace'], url: 'https://arxiv.org/abs/2001.00001', published: '2026-01-01', category: 'research' }]);
		await refreshAuthorDirectory(db);
	});
	after(() => db.close());

	test('five minutes after the last one, and not before', async () => {
		await change();
		await state('4 minutes', '4 minutes 16 seconds');
		assert.equal(await asks(), false);
		assert.equal(await rebuildAuthorDirectory(db), false);
		await state('6 minutes', '6 minutes 16 seconds');
		assert.equal(await asks(), true);
		assert.equal(await rebuildAuthorDirectory(db), true);
		assert.equal(await asks(), false);
	});

	test('after a slow one, only when it has rested four times as long', async () => {
		await change();
		await state('7 minutes', '9 minutes');
		assert.equal(await asks(), false);
		assert.equal(await rebuildAuthorDirectory(db), false);
		await state('9 minutes', '11 minutes');
		assert.equal(await asks(), true);
		assert.equal(await rebuildAuthorDirectory(db), true);
	});

	test('ten minutes after a failure, which leaves the start stored', async () => {
		await change();
		await state('1 hour', '61 minutes');
		const failing: Db = { query: (sql, params) => db.query(sql, params), transaction: async () => { throw new Error('canceling statement due to statement timeout'); } };
		await assert.rejects(rebuildAuthorDirectory(failing), /statement timeout/);
		assert.equal(await asks(), false);
		assert.equal(await rebuildAuthorDirectory(db), false);
		await state('1 hour', '11 minutes');
		assert.equal(await asks(), true);
		assert.equal(await rebuildAuthorDirectory(db), true);
	});

	test('under its own time limits, which end with it', async () => {
		await change();
		await state('1 hour', null);
		const limits = async (d: Db) => (await d.query("SELECT current_setting('statement_timeout') AS statement, current_setting('lock_timeout') AS lock")).rows[0];
		const usual = await limits(db);
		let during: unknown;
		const watched: Db = {
			query: (sql, params) => db.query(sql, params),
			transaction: (run) => db.transaction(async (tx) => { const done = await run(tx as Db); during = await limits(tx as Db); return done; }) as never,
		};
		assert.equal(await rebuildAuthorDirectory(watched), true);
		assert.deepEqual(during, { statement: '4min', lock: '10s' });
		assert.deepEqual(await limits(db), usual);
	});
});
