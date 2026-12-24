import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { authorDirectory, authorProfile, type AuthorWorkScope } from './authors.ts';
import { refreshAuthorDirectory } from './author-refresh.ts';
import { recordCitationFields } from './citations.ts';
import { load, type Item } from './load.ts';
import { search } from './query.ts';
import { migratedDb } from '#lib/testing.ts';

const paper = (id: string, author: string, extra: Partial<Item> = {}): Item => ({
	id: `arxiv/${id}`, source: 'arxiv', title: `Paper ${id}`, authors: [author], url: `https://arxiv.org/abs/${id}`,
	published: '2026-12-01', category: 'research', ...extra,
});

test('a paper that declares AI use is an AI work in every count, but stays an arXiv paper', async () => {
	const db = await migratedDb();
	try {
		await load(db, [
			paper('1', 'Ada Lovelace'),
			paper('2', 'Grace Hopper', { ai_providers: ['openai'], ai_disclosure: 'declared' } as Partial<Item>),
			paper('3', 'Alan Turing'),
			paper('4', 'Emmy Noether', { ai_disclosure: 'explicit_none' } as Partial<Item>),
		]);
		await db.exec(`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, extractor)
			SELECT 'arxiv/' || a, 'arxiv/' || a, 'arxiv', 'arxiv/' || b, 'bibtex' FROM (VALUES ('2', '1'), ('3', '1'), ('4', '1'), ('3', '2')) e(a, b)`);
		const ids = async (q: string) => (await search(db, q)).results.map((r) => r.id);
		assert.deepEqual(await ids('cited_by:ai'), ['arxiv/1']);
		assert.deepEqual(await ids('cites:ai'), ['arxiv/3']);
		assert.deepEqual((await recordCitationFields(db, 'arxiv/3')).cites_ai?.map((c) => c.id), ['arxiv/2']);

		await refreshAuthorDirectory(db);
		const directory = async (works?: AuthorWorkScope) => (await authorDirectory(db, { works })).profiles.map((p) => [p.name, p.citations, p.aiWorks]);
		assert.deepEqual(await directory(), [['Ada Lovelace', 1, 0]], 'only the declared citing paper counts');
		assert.deepEqual(await directory('non-arxiv'), []);
		assert.equal((await authorProfile(db, 'ada-lovelace'))?.citations, 1);

		await db.exec("UPDATE open_index.records SET ai_disclosure = 'declared' WHERE id = 'arxiv/3'");
		assert.equal(await refreshAuthorDirectory(db), true, 'a new declaration refreshes the directory');
		assert.deepEqual(await directory(), [['Ada Lovelace', 2, 0], ['Grace Hopper', 1, 1]]);
	} finally {
		await db.close();
	}
});
