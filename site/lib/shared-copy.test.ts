import { strict as assert } from 'node:assert';
import { mock, test } from 'node:test';
import { sharedCopy } from './shared-copy.ts';

test('a shared copy is read once a minute, and outlives a read that fails', async (t) => {
	mock.timers.enable({ apis: ['Date'], now: 0 });
	t.after(() => mock.timers.reset());
	t.mock.method(console, 'error', () => {});
	let reads = 0;
	let broken = true;
	const copy = sharedCopy(async () => {
		reads += 1;
		if (broken) throw new Error('no database');
		return reads;
	}, 60);

	await assert.rejects(copy(), /no database/, 'nothing to fall back on');
	broken = false;
	assert.deepEqual(await Promise.all([copy(), copy(), copy()]), [2, 2, 2], 'requests at the same time share one read');
	mock.timers.tick(59_000);
	assert.equal(await copy(), 2);
	mock.timers.tick(1_000);
	assert.equal(await copy(), 3);

	broken = true;
	mock.timers.tick(60_000);
	assert.deepEqual([await copy(), await copy(), reads], [3, 3, 4], 'the last copy is used, and the database is left alone for a minute');
	broken = false;
	mock.timers.tick(60_000);
	assert.equal(await copy(), 5);
});
