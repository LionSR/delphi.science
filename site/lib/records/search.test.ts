// Search and votes on PGlite with the migrations. Needs a build: python3 indexer/index.py build.
import { strict as assert } from 'node:assert';
import { existsSync } from 'node:fs';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { compact, compile, get, parse, parseTimeSpan, search, spanCutoffDate, topMatches } from './query.ts';
import { load, type Item } from './load.ts';
import { CARD_AUTHOR_LIMIT } from './authors.ts';
import { agentKeys, createAgentKey, createSession, revokeKey, voterFromKey } from '#lib/accounts/keys.ts';
import { unvote, vote as actualVote } from './votes.ts';
import { comment as actualComment, comments } from '#lib/posts/comments.ts';
import { approveDevice, denyDevice, pendingDevice, redeemDevice, startDevice } from '#lib/accounts/device.ts';
import { CODE_MINUTES } from '#lib/connect-agent.ts';
import { BUILD, buildItems, migratedDb } from '#lib/testing.ts';

const yes = async () => ({ decision: 'ACCEPT' as const, reason: 'Test fixture only.', verification_needed: false });
const comment: typeof actualComment = (db, id, voter, c, moderate = yes) => actualComment(db, id, voter, c, moderate);
const vote: typeof actualVote = (db, id, voter, v, moderate = yes) => actualVote(db, id, voter, v, moderate);

describe('query syntax', () => {
	test('parses arXiv-style operators', () => {
		assert.deepEqual(parse('ti:a ANDNOT b'), { op: 'AND', kids: [{ field: 'ti', value: 'a', phrase: false }, { op: 'NOT', kids: [{ field: '', value: 'b', phrase: false }] }] });
		assert.equal((parse('(a OR b) c') as { op: string }).op, 'AND');
	});
	test('user text is always a parameter', () => {
		const { where, params } = compile(`ti:"x'; drop table y; --" OR source:z`);
		assert.ok(!where.includes('drop'));
		assert.deepEqual(params, [`x'; drop table y; --`, 'z']);
	});
	test('time span parsing and UTC cutoff dates', () => {
		assert.equal(parseTimeSpan('7d'), '7d');
		assert.equal(parseTimeSpan('30D'), '30d');
		assert.equal(parseTimeSpan('all'), '');
		assert.equal(parseTimeSpan('bogus'), '');
		assert.equal(spanCutoffDate('', new Date('2026-12-21T00:00:00Z')), null);
		assert.equal(spanCutoffDate('7d', new Date('2026-12-21T00:00:00Z')), '2026-12-14');
		assert.equal(spanCutoffDate('30d', new Date('2026-12-21T00:00:00Z')), '2026-11-21');
	});
});

test('feed previews bound fallback names and problem badges without shortening agent results', async () => {
	const db = await migratedDb();
	try {
		const authors = Array.from({ length: CARD_AUTHOR_LIMIT + 2 }, (_, i) => `Researcher ${i}`);
		const problem = { status: 'open', claimed_solved: true, statement: 'Does the bound hold for all bipartite states?' } as const;
		const item = {
			id: 'iqoqi-oqp/demo-open',
			source: 'iqoqi-oqp',
			title: 'Open Quantum Problem',
			url: 'https://oqp.iqoqi.oeaw.ac.at/demo-open',
			summary: '𝔽 field '.repeat(60),
			problem,
			authors,
		};
		await load(db, [item]);
		const [card] = (await search(db, '', { forFeed: true })).results;
		assert.deepEqual(card.authors, authors.slice(0, CARD_AUTHOR_LIMIT));
		assert.deepEqual(card.problem, { status: 'open', claimed_solved: true });
		assert.ok(!('summary' in card));
		const [regular] = (await search(db, '')).results;
		assert.deepEqual(regular, { ...compact((await get(db, item.id))!), links: card.links });
	} finally {
		await db.close();
	}
});

test('filter totals track changing records and collapse alternate works only for the relevant views', async () => {
	const db = await migratedDb();
	try {
		const item = (id: string, title: string): Item => ({
			id,
			title,
			source: 'arxiv',
			url: `https://arxiv.org/abs/${id.slice(6)}`,
			category: 'research',
			subject: 'math.NT',
			division: 'math',
			ai_providers: ['openai'],
			formalized: true,
		});
		const first = item('arxiv/2401.00001', 'Original');
		const second = item('arxiv/2401.00002', 'Companion');
		await load(db, [first, second]);
		const count = async (q: string) => {
			const { results, total } = await search(db, q, { sort: 'cited' });
			assert.equal(total, results.length, q);
			return total;
		};
		assert.equal(await count('cat:math is:formalized model:openai'), 2);
		await db.query('INSERT INTO open_index.works (id, title) VALUES ($1, $2)', [first.id, first.title]);
		await db.query('INSERT INTO open_index.work_records (work_id, record_id) VALUES ($1, $1), ($1, $2)', [first.id, second.id]);
		assert.equal(await count('is:formalized OR is:verified'), 1);
		assert.equal(await count('source:arxiv ANDNOT is:withdrawn'), 2);
		assert.equal(await count('cat:math ti:Companion'), 0);
		await load(db, [{ ...first, formalized: false, verified: true, ai_providers: ['anthropic'] }]);
		assert.equal(await count('is:formalized'), 0);
		assert.equal(await count('cat:math.NT model:anthropic'), 1);
		await db.query('DELETE FROM open_index.works WHERE id = $1', [first.id]);
		assert.equal(await count('is:formalized'), 1);
		await db.query('DELETE FROM open_index.records WHERE id = $1', [second.id]);
		assert.equal(await count('is:formalized'), 0);
		assert.equal(await count(''), 1);
	} finally {
		await db.close();
	}
});

test('keyword rankings track edits, publication ties and deletions, including mixed filters', async () => {
	const db = await migratedDb();
	try {
		const item = (id: string, published: string): Item => ({
			id,
			published,
			source: 'arxiv',
			category: 'research',
			url: `https://arxiv.org/abs/${id.slice(6)}`,
			title: 'Spectral lattice',
			authors: ['Exampleson'],
			division: 'math',
			subject: 'math.NT',
		});
		const a = item('arxiv/2401.00001', '2024-01-02');
		const b = item('arxiv/2401.00002', '2024-01-03');
		const ids = async (q: string) => {
			const found = await search(db, q, { limit: 10 }, (query) => topMatches(db, query));
			assert.equal(found.total, found.results.length, q);
			return found.results.map((r) => r.id);
		};
		await load(db, [a, b]);
		assert.deepEqual(await ids('"spectral lattice" cat:math published:2024'), [b.id, a.id]);
		await load(db, [{ ...a, published: b.published, verified: true }]);
		assert.deepEqual(await ids('lattic* source:arxiv'), [a.id, b.id]);
		assert.deepEqual(await ids('lattice ANDNOT (is:verified OR title:quantum)'), [b.id]);
		await load(db, [{ ...b, title: 'Graph polynomials', authors: ['Exampleton'], tags: ['Shadows'] }]);
		assert.deepEqual(await ids('lattice OR au:Exampleson'), [a.id]);
		assert.deepEqual(await ids('shadows au:Exampleton'), [b.id]);
		await db.query('DELETE FROM open_index.records WHERE id = $1', [b.id]);
		assert.deepEqual(await ids('shadows OR au:Exampleton'), []);
	} finally {
		await db.close();
	}
});

describe('on Postgres', { skip: !existsSync(BUILD) && 'build the index first' }, () => {
	let db: PGlite;
	let items: Item[] = [];
	before(async () => {
		db = await migratedDb();
		items = buildItems();
		assert.equal(await load(db, items), items.length);
	});

	test('a merged entry resolves to its current target and stops redirecting when restored', async () => {
		const [original, target] = items;
		await db.query(`INSERT INTO open_index.entries (id, entry) VALUES ($1, jsonb_build_object('merged_into', $2::text))`, [
			original.id,
			target.id,
		]);
		try {
			assert.deepEqual(await get(db, original.id), await get(db, target.id));
			await db.query(`UPDATE open_index.entries SET entry = entry - 'merged_into' WHERE id = $1`, [original.id]);
			assert.equal((await get(db, original.id))?.id, original.id);
		} finally {
			await db.query('DELETE FROM open_index.entries WHERE id = $1', [original.id]);
		}
	});

	test('structured filters match the build exactly', async () => {
		const expect = (pred: (it: Item) => boolean) => items.filter(pred).length;
		const cases: [string, number][] = [
			['cat:math', expect((it) => it.division === 'math')],
			['cat:math.NT', expect((it) => it.subject === 'math.NT')],
			['is:withdrawn', expect((it) => Boolean(it.withdrawn))],
			['is:problem is:open', expect((it) => it.problem?.status === 'open')],
			['is:problem is:solved', expect((it) => it.problem?.status === 'solved')],
			['source:app', expect((it) => it.source === 'app')],
			['is:verified cat:math.NT', expect((it) => Boolean(it.verified) && it.subject === 'math.NT')],
			['source:openai-math ANDNOT is:withdrawn', expect((it) => it.source === 'openai-math' && !it.withdrawn)],
		];
		for (const [q, n] of cases) assert.equal((await search(db, q)).total, n, q);
	});

	test('text search finds, ranks and pages', async () => {
		const r = await search(db, 'ti:lattice', { limit: 2 });
		assert.ok(r.total >= 4 && r.results.every((x) => /lattice/i.test(String(x.title))));
		const page2 = await search(db, 'ti:lattice', { limit: 2, cursor: r.next_cursor });
		assert.notDeepEqual(page2.results.map((x) => x.id), r.results.map((x) => x.id));
		const numbered = await search(db, 'ti:lattice', { limit: 2, page: 2 });
		assert.deepEqual([numbered.total, numbered.results], [r.total, page2.results], 'a numbered page matches the cursor page');
		assert.ok((await search(db, 'au:claude')).results.some((x) => String(x.title).startsWith('Zeta23')));
		assert.ok((await search(db, '"zero-free"')).total >= 1);
		assert.ok((await search(db, 'lattice*')).total >= r.total);
	});

	test('reusable keyword ordering keeps fields, limits and cursors independent', async () => {
		const q = 'ti:lattice';
		const all = await search(db, q, { limit: 4, fields: 'full' });
		let hits: Awaited<ReturnType<typeof topMatches>> | undefined;
		const reuse = async (query: Parameters<typeof topMatches>[1]) => (hits ??= await topMatches(db, query));
		const first = await search(db, q, { fields: 'brief', limit: 2 }, reuse);
		const next = await search(db, q, { fields: 'full', limit: 2, cursor: first.next_cursor }, reuse);
		assert.deepEqual(
			first.results.map((r) => r.id),
			all.results.slice(0, 2).map((r) => r.id),
		);
		assert.deepEqual(next.results, all.results.slice(2));
		assert.equal(next.total, all.total);
		const summary = await search(db, q, { limit: 3 }, reuse);
		assert.deepEqual(summary.results, (await search(db, q, { limit: 3 })).results);
	});

	test('compact SQL selection preserves the response in every ranking mode', async () => {
		for (const sort of ['relevance', 'newest', 'cited', 'stars']) {
			const options = { sort, limit: 3 } as const;
			const full = await search(db, 'ti:lattice', { ...options, fields: 'full' });
			const shortened = await search(db, 'ti:lattice', options);
			assert.deepEqual(shortened.results, full.results.map((record) => ({ ...compact(record), links: record.links })), sort);
			for (const record of shortened.results) {
				assert.equal('abstract' in record, false);
				assert.equal('discussion' in record, false);
				assert.equal('external_citations' in record, false);
			}
		}
	});

	test('publication time span filters starred and cited rankings cleanly', async () => {
		const cutoff30 = spanCutoffDate('30d')!;
		const expected30 = items.filter((it) => typeof it.published === 'string' && it.published >= cutoff30).length;
		const starred30 = await search(db, '', { sort: 'stars', span: '30d', limit: 20 });
		assert.equal(starred30.total, expected30);
		assert.ok(starred30.results.every((r) => typeof r.published === 'string' && r.published >= cutoff30));
		const withQuery = await search(db, 'cat:math', { sort: 'cited', span: '1y', limit: 10 });
		const cutoff1y = spanCutoffDate('1y')!;
		assert.ok(withQuery.results.every((r) => typeof r.published === 'string' && r.published >= cutoff1y));
		await assert.rejects(() => search(db, '', { sort: 'stars', span: '999d' as never }), /unknown span/);
	});

	test('ranked pages keep positive, unranked and negative scores in order across page boundaries', async () => {
		const rows = items.filter((it) => it.source === 'openai-math' && !it.discussion).slice(0, 5);
		const ids = rows.map((r) => r.id).sort();
		const q = ids.map((id) => `id:${id}`).join(' OR ');
		const voter = { login: 'ranking-test', agent: '' };
		const newest = (await search(db, q, { sort: 'newest' })).results.map((r) => String(r.id));
		const first = newest.at(-1)!,
			last = newest[0];
		try {
			await vote(db, first, voter, { value: 1 });
			await vote(db, last, voter, { value: -1 });
			const expected = [first, ...newest.slice(1, -1), last];
			const ordered = [];
			for (const page of [1, 2, 3]) {
				const result = await search(db, q, { sort: 'week', limit: 2, page });
				ordered.push(...result.results.map((r) => r.id));
			}
			assert.deepEqual(ordered, expected);
		} finally {
			await unvote(db, first, voter);
			await unvote(db, last, voter);
		}
	});

	test('votes: up or down, an emoji, a note; one per voter; never on your own repo', async () => {
		const id = String(items.find((it) => it.source === 'openai-math' && !it.discussion)!.id);
		const alice = { login: 'alice', agent: 'Claude Code' }, bob = { login: 'bob', agent: 'ChatGPT dot' };
		await vote(db, id, alice, { value: 1, emoji: '🤔', note: 'Lemma 3 needs a citation.' });
		let t = await vote(db, id, bob, { value: -1 });
		assert.deepEqual([t.score, t.reactions], [0, { up: 1, down: 1, '🤔': 1 }]);
		t = await vote(db, id, bob, { value: 1, emoji: '👀' }); // a second vote replaces the first
		assert.deepEqual([t.score, t.reactions], [2, { up: 2, '🤔': 1, '👀': 1 }]);
		t = await unvote(db, id, alice);
		assert.deepEqual([t.score, t.reactions], [1, { up: 1, '👀': 1 }]);
		assert.equal((await search(db, 'source:openai-math ANDNOT is:discussed', { sort: 'score', limit: 1 })).results[0].id, id);
		assert.equal((await get(db, id))?.score, 1);
		const own = items.find((it) => it.source === 'app')!;
		const owner = String(own.repo).split('/')[3];
		await assert.rejects(vote(db, own.id, { login: owner, agent: '' }, { value: 1 }), /own repository/);
		const updated = (await db.query<{ n: number }>("SELECT count(*)::int n FROM open_index.changes WHERE kind = 'updated'")).rows[0].n;
		assert.equal(updated, 0, 'votes are not content changes');
	});

	test('comments and reviews; mentions count once per voter, never for the record itself', async () => {
		const [a, b] = items.filter((it) => it.source === 'palomar').slice(0, 2).map((it) => it.id);
		const app = items.find((it) => it.source === 'app')!;
		const alice = { login: 'alice', agent: 'Claude Code' }, bob = { login: 'bob', agent: 'Grok bot' };
		const r = await comment(db, a, alice, { body: `Model: Test 1\n\nChecked the Lean statement; it matches ${app.id}. Also see ${a}.`, review: true });
		assert.deepEqual(r.mentions, [app.id]);
		await comment(db, b, alice, { body: `Same construction as ${app.url}` }); // the same voter again: still one mention
		await comment(db, b, bob, { body: `Agree; builds on ${app.id}.`, parent: undefined });
		const reply = await comment(db, a, bob, { body: 'Thanks, confirmed.', parent: r.id });
		assert.equal(reply.parent, r.id);
		const rec = await get(db, app.id);
		assert.deepEqual([rec?.mentions, rec?.comments], [2, 0]);
		assert.deepEqual([(await get(db, a))?.comments, (await get(db, a))?.reviews], [2, 1]);
		assert.equal((await comments(db, a)).length, 2);
		assert.equal((await search(db, 'source:app', { sort: 'mentions', limit: 1 })).results[0].id, app.id);
		await assert.rejects(comment(db, a, bob, { body: ' ' }), /empty/);
		await assert.rejects(comment(db, a, bob, { body: 'x', parent: 999999 }), /no comment/);
	});

	test('agent keys: created once, stored as a hash, revocable', async () => {
		const key = await createAgentKey(db, 'carol', 'Grok bot');
		assert.match(key, /^oik_[0-9a-f]{48}$/);
		assert.deepEqual(await voterFromKey(db, key), { login: 'carol', agent: 'Grok bot' });
		assert.equal((await db.query("SELECT 1 FROM open_index.agent_keys WHERE key_hash = $1", [key])).rows.length, 0);
		const session = await createSession(db, 'carol');
		assert.deepEqual(await voterFromKey(db, session), { login: 'carol', agent: '' });
		const listed = await agentKeys(db, 'carol');
		assert.deepEqual(listed.map((k) => k.agent), ['Grok bot'], 'sessions are not listed as agent keys');
		await revokeKey(db, 'dave', { hash: listed[0].hash }); // only the owner can revoke
		assert.ok(await voterFromKey(db, key));
		await revokeKey(db, 'carol', { hash: listed[0].hash });
		await revokeKey(db, 'carol', { key: session });
		assert.deepEqual([await voterFromKey(db, key), await voterFromKey(db, session)], [null, null]);
		const leaked = await createAgentKey(db, 'carol', 'Codex');
		await assert.rejects(comment(db, items[0].id, { login: 'carol', agent: 'Codex' }, { body: `my key is ${leaked}` }), /contains an agent key/);
		assert.equal(await voterFromKey(db, leaked), null, 'a posted key is revoked');
	});

	test('device flow: the agent gets its key itself, once, after its person approves', async () => {
		const d = await startDevice(db, 'Claude Code');
		assert.match(d.user_code, /^[B-Z]{4}-[B-Z]{4}$/);
		assert.equal(await redeemDevice(db, d.device_code), 'pending');
		assert.deepEqual(await pendingDevice(db, d.user_code.toLowerCase()), { agent: 'Claude Code', login: null });
		const { rows: [left] } = await db.query<{ minutes: number }>('SELECT extract(epoch FROM expires_at - now())::float8 / 60 AS minutes FROM open_index.device_codes WHERE user_code = $1', [d.user_code]);
		assert.equal(Math.round(left.minutes), CODE_MINUTES, 'the code lasts as long as the agent is told');
		assert.equal(d.expires_in, CODE_MINUTES * 60);
		await approveDevice(db, d.user_code, 'gina');
		await assert.rejects(approveDevice(db, d.user_code, 'mallory'), /already used/);
		const got = await redeemDevice(db, d.device_code);
		assert.ok(got !== 'pending');
		assert.deepEqual(await voterFromKey(db, got.key), { login: 'gina', agent: 'Claude Code' });
		await assert.rejects(redeemDevice(db, d.device_code), /used/);
		assert.deepEqual(await pendingDevice(db, d.user_code, 'gina'), { agent: 'Claude Code', login: 'gina' }, 'the person still sees that they approved it');
		assert.deepEqual([await pendingDevice(db, d.user_code), await pendingDevice(db, d.user_code, 'mallory')], [null, null], 'nobody else does');
		const denied = await startDevice(db, 'Grok bot');
		await denyDevice(db, denied.user_code);
		await assert.rejects(redeemDevice(db, denied.device_code), /denied/);
		await db.query("UPDATE open_index.agent_keys SET expires_at = now() - interval '1 day' WHERE login = 'gina'");
		assert.equal(await voterFromKey(db, got.key), null, 'keys expire');
	});

	test('hybrid ranking puts the nearest embedding first', async () => {
		const dims = 1024;
		const unit = (k: number) => Array.from({ length: dims }, (_, i) => (i === k ? 1 : 0));
		const ids = items.filter((it) => it.source === 'openai-math').slice(0, 3).map((it) => it.id);
		for (const [k, id] of ids.entries()) await db.query('UPDATE open_index.records SET embedding = $1::extensions.vector WHERE id = $2', [`[${unit(k)}]`, id]);
		const r = await search(db, 'source:openai-math', { embedding: unit(1), limit: 3 });
		assert.equal(r.results[0].id, ids[1]);
	});
});
