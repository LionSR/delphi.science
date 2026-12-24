import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { load, type Item } from './load.ts';
import { get, getWithCitations } from './query.ts';
import { hostLabel, recordWorkOf, sortWorkMembers, workRelationLabel } from './work-group.ts';
import { migratedDb } from '#lib/testing.ts';

test('work relation labels, host labels, and member sorting', () => {
	assert.equal(workRelationLabel('primary', 'app'), 'Master entry');
	assert.equal(workRelationLabel('version', 'arxiv'), 'arXiv version');
	assert.equal(workRelationLabel('version', 'iacr'), 'IACR version');
	assert.equal(workRelationLabel('talk', 'web'), 'Talk');
	assert.equal(workRelationLabel('code', 'github'), 'Companion code');
	assert.equal(workRelationLabel('formalization', 'palomar'), 'Lean formalization');
	assert.equal(workRelationLabel('announcement', 'anthropic-science'), 'Announcement');
	assert.equal(hostLabel('https://online.kitp.ucsb.edu/online/talk'), 'KITP');
	assert.equal(hostLabel('https://www.youtube.com/watch?v=abc'), 'YouTube');
	assert.equal(hostLabel('https://example.org/slides.pdf'), 'example.org');

	const sorted = sortWorkMembers([
		{ id: 'web/ann', title: 'Ann', source: 'web', relation: 'announcement', url: null, published: '2026-01-01', category: 'research' },
		{ id: 'github/o__r', title: 'Repo', source: 'github', relation: 'code', url: null, published: '2026-01-01', category: 'library' },
		{ id: 'web/talk', title: 'Talk', source: 'web', relation: 'talk', url: null, published: '2026-01-01', category: 'talk' },
		{ id: 'palomar/P1', title: 'Pal', source: 'palomar', relation: 'formalization', url: null, published: '2026-01-01', category: 'research' },
		{ id: 'arxiv/2611.11049', title: 'Arx', source: 'arxiv', relation: 'version', url: null, published: '2026-11-08', category: 'research' },
		{ id: 'app/APP-1', title: 'Master', source: 'app', relation: 'primary', url: null, published: '2026-12-17', category: 'research' },
	]);
	assert.deepEqual(
		sorted.map((m) => m.id),
		['app/APP-1', 'arxiv/2611.11049', 'web/talk', 'github/o__r', 'palomar/P1', 'web/ann'],
	);
});

test('live co-existing work members stay at their own ID even with legacy merged_into, while singletons omit work', async () => {
	const db = await migratedDb();
	try {
		const mk = (id: string, source: string, title: string, category: Item['category'], published: string): Item => ({
			id,
			source,
			title,
			category,
			published,
			url: `https://example.org/${encodeURIComponent(id)}`,
			authors: ['Alice Example'],
		});
		const master = mk('app/APP-261217-0000', 'app', 'Bridging Gaps', 'research', '2026-12-17');
		const arx = mk('arxiv/2611.11049', 'arxiv', 'Bridging Gaps', 'research', '2026-11-08');
		const talk = mk('web/kitp__gaps-talk', 'web', 'KITP Talk on Gaps', 'talk', '2026-12-20');
		const solo = mk('arxiv/2612.00001', 'arxiv', 'Standalone', 'research', '2026-12-01');
		await load(db, [master, arx, talk, solo]);

		// Without work_records, merged_into redirects as before.
		await db.query(
			`INSERT INTO open_index.entries (id, entry) VALUES ($1, jsonb_build_object('merged_into', $2::text))`,
			[arx.id, master.id],
		);
		assert.equal((await get(db, arx.id))?.id, master.id);

		// Once arx is a live co-existing member in work_records, NAMED serves arx directly (no redirect).
		await db.query(`INSERT INTO open_index.works (id, title) VALUES ($1, $2)`, [master.id, master.title]);
		await db.query(
			`INSERT INTO open_index.work_records (work_id, record_id, relation) VALUES
			 ($1, $1, 'primary'), ($1, $2, 'version'), ($1, $3, 'talk')`,
			[master.id, arx.id, talk.id],
		);
		assert.equal((await get(db, arx.id))?.id, arx.id);

		const masterLoaded = await getWithCitations(db, master.id);
		assert.ok(masterLoaded?.extra && 'work' in masterLoaded.extra);
		const mWork = (masterLoaded!.extra as { work: { master_entry: string; is_master: boolean; relation: string; members: { id: string; relation: string }[] } }).work;
		assert.equal(mWork.master_entry, master.id);
		assert.equal(mWork.is_master, true);
		assert.equal(mWork.relation, 'primary');
		assert.deepEqual(mWork.members.map((m) => [m.id, m.relation]), [
			[master.id, 'primary'],
			[arx.id, 'version'],
			[talk.id, 'talk'],
		]);

		const arxLoaded = await getWithCitations(db, arx.id);
		assert.equal(arxLoaded?.record.id, arx.id);
		const aWork = (arxLoaded!.extra as { work: { master_entry: string; is_master: boolean; relation: string } }).work;
		assert.equal(aWork.master_entry, master.id);
		assert.equal(aWork.is_master, false);
		assert.equal(aWork.relation, 'version');

		// Singleton returns null / omits work.
		assert.equal(await recordWorkOf(db, solo.id), null);
		const soloLoaded = await getWithCitations(db, solo.id);
		assert.equal('work' in (soloLoaded?.extra ?? {}), false);

		// When a co-existing member is marked gone, merged_into redirects again.
		await db.query(`UPDATE open_index.records SET gone = true WHERE id = $1`, [arx.id]);
		assert.equal((await get(db, arx.id))?.id, master.id);
	} finally {
		await db.close();
	}
});
