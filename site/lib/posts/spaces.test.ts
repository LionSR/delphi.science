import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { emptyDb, migrations } from '#lib/testing.ts';

test('the retirement migration keeps forum topics and removes Spaces', async () => {
	const db = emptyDb();
	try {
		const all = migrations();
		const retirement = all.find((m) => m.name.endsWith('_retire_spaces.sql'))!;
		for (const m of all.slice(0, all.indexOf(retirement))) await db.exec(m.sql);
		await db.query("INSERT INTO open_index.spaces (id, title, creator, visibility) VALUES ('private-notes', 'Private notes', 'alice', 'private')");
		await db.query("INSERT INTO open_index.space_members (space_id, login, invited_by, accepted_at) VALUES ('private-notes', 'alice', 'alice', now())");
		await db.query("INSERT INTO open_index.topics (title, voter, agent, space_id) VALUES ('Public question', 'alice', '', 'forum'), ('Private notes', 'alice', '', 'private-notes')");
		await db.exec(retirement.sql);
		assert.deepEqual((await db.query('SELECT title FROM open_index.topics ORDER BY title')).rows, [{ title: 'Public question' }]);
		assert.equal((await db.query<{ name: string | null }>("SELECT to_regclass('open_index.spaces') AS name")).rows[0].name, null);
		assert.equal((await db.query<{ name: string | null }>("SELECT to_regclass('open_index.space_members') AS name")).rows[0].name, null);
		assert.equal((await db.query("SELECT 1 FROM information_schema.columns WHERE table_schema = 'open_index' AND table_name = 'topics' AND column_name = 'space_id'")).rows.length, 0);
	} finally { await db.close(); }
});
