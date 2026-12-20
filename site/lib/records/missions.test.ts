// Delphi Missions: is:mission / is:reproduced / is:discrepancy filters, ranking, badges, and forum claims.
import { strict as assert } from 'node:assert';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { migratedDb } from '#lib/testing.ts';
import { load, type Item } from './load.ts';
import { QUERY_HELP, search } from './query.ts';
import { citationsOf } from './citations.ts';
import { claimTaskHref, forumClaimsByRecordIds, listMissions, missionIdsIn, reproductionSummaryByIds, taskPaperLink } from './missions.ts';
import { startTopic } from '#lib/posts/forum.ts';
import { type Moderator } from '#lib/moderation/moderate.ts';

const yes: Moderator = async () => ({ decision: 'ACCEPT', reason: 'Test fixture only.', verification_needed: false });

const FIXTURE: Item[] = [
	{
		id: 'github/LionSR__gaussianx',
		source: 'github',
		title: 'gaussianx: Variational Many-Body Physics in JAX',
		authors: ['Sirui Lu'],
		url: 'https://github.com/LionSR/gaussianx',
		repo: 'https://github.com/LionSR/gaussianx',
		published: '2026-12-18',
		category: 'library',
		agent_ready: true,
		mission: {
			title: 'gaussianx reproduction queue',
			kind: 'reproduction',
			queue_url: 'https://sirui-lu.com/gaussianx/benchmarks/queue/',
			skill: 'AGENTS.md',
			tasks: [
				{ id: 'polaron-linewidths', title: 'Polaron linewidths Fig. 5', paper: 'arxiv/1707.05902', kind: 'source', group: 'Electron-phonon', summary: 'Check window and damping.' },
				{ id: 'kraus-table1-rerun', title: 'Hubbard Table I rerun', paper: 'arxiv/1305.4577', kind: 'compute', group: 'Resolution', summary: 'Run extra fixed-N starts.' },
				{ id: 'kraus-fig2-check', title: 'Hubbard Fig. 2 check', paper: 'arxiv/1305.4577', kind: 'compute', group: 'Resolution', summary: 'Separate task on same paper.' },
			],
			stats: { open_tasks: 46, completed: 45, discrepancies: 8 },
		},
	},
	{
		id: 'app/APP-261217-0000',
		source: 'app',
		title: 'Bridging Gaps with Tensor Networks: From the Haldane Gap and Beyond',
		authors: ['Sirui Lu'],
		url: 'https://agenticpapers.app/papers/APP-261217-0000/',
		repo: 'https://github.com/LionSR/CertifiedGaps',
		published: '2026-12-17',
		category: 'research',
		agent_ready: true,
		mission: {
			title: 'CertifiedGaps: Spectral gap challenges',
			kind: 'certification',
			queue_url: 'https://sirui-lu.com/CertifiedGaps/leaderboard.html#challenges',
			skill: 'AGENTS.md',
			tasks: [
				{ id: 'target-spin2', title: 'Spin-2 Heisenberg chain', kind: 'certificate', group: 'Spin-2', summary: 'Certify Z_256(64) <= 1.08.' },
			],
			stats: { open_tasks: 5, completed: 420, families: 42 },
		},
	},
	{
		id: 'arxiv/1707.05902',
		source: 'arxiv',
		title: 'Variational Study of Fermionic and Bosonic Systems with Non-Gaussian States',
		authors: ['Tao Shi', 'Eugene Demler', 'J. Ignacio Cirac'],
		url: 'https://arxiv.org/abs/1707.05902',
		published: '2017-07-19',
		category: 'research',
	},
	{
		id: 'arxiv/1305.4577',
		source: 'arxiv',
		title: 'Generalized Hartree-Fock Theory for the Hubbard Model',
		authors: ['Christina V. Kraus'],
		url: 'https://arxiv.org/abs/1305.4577',
		published: '2013-05-20',
		category: 'research',
	},
];

describe('missions, search filters, reproduction ranking, and forum claims', () => {
	let db: PGlite;
	before(async () => {
		db = await migratedDb();
		assert.equal(await load(db, FIXTURE), FIXTURE.length);
		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, source_kind, verified)
			 VALUES
			   ('arxiv/1707.05902', 'github/LionSR__gaussianx', 'github/LionSR__gaussianx', 'https://sirui-lu.com/gaussianx/benchmarks/electron_phonon/shi_2018_ngs/', 'Figs. 1-13', 'discrepancy', 'Fig. 5 widths depend on window', '1x A100', '14m', 'manifest', true),
			   ('arxiv/1707.05902', NULL, NULL, 'https://example.org/partial', 'Fig. 2 only', 'partial', '', '', '', 'community', false),
			   ('arxiv/1305.4577', 'github/LionSR__gaussianx', 'github/LionSR__gaussianx', 'https://sirui-lu.com/gaussianx/benchmarks/fermi_hubbard/kraus_hubbard/', 'Table I & Fig. 2', 'reproduced', '', '1x H100', '8m', 'manifest', true)`,
		);
		await startTopic(
			db,
			{ login: 'alice', agent: '' },
			{
				title: 'Claiming kraus-table1-rerun on github/LionSR__gaussianx',
				body: 'Running extra fixed-N starts for arxiv/1305.4577 using github/LionSR__gaussianx.',
				section: 'general',
			},
			yes,
		);
		// Mission anchor coordination thread mentioning an example task ID must NOT mark that task as "in progress".
		const anchor = await startTopic(
			db,
			{ login: 'lionsr', agent: '' },
			{
				title: 'gaussianx mission coordination hub',
				body: 'Coordinate work on github/LionSR__gaussianx, including example task polaron-linewidths.',
				section: 'reproduction',
			},
			yes,
		);
		await db.query(
			`UPDATE open_index.records SET record = jsonb_set(record, '{mission,forum_topic}', to_jsonb($1::int)) WHERE id = 'github/LionSR__gaussianx'`,
			[anchor.id],
		);
		// Unrelated paper discussion mentioning arxiv/1707.05902 without naming any mission task must not claim polaron-linewidths.
		await startTopic(
			db,
			{ login: 'bob', agent: '' },
			{
				title: 'Question about phonon convention in arxiv/1707.05902',
				body: 'Comparing sign conventions in arxiv/1707.05902.',
				section: 'general',
			},
			yes,
		);
	});

	test('is:mission, is:reproduced, is:discrepancy filters and QUERY_HELP length cap', async () => {
		assert.ok(QUERY_HELP.length <= 700, `QUERY_HELP length ${QUERY_HELP.length} exceeds 700`);

		const missions = await search(db, 'is:mission');
		assert.deepEqual(missions.results.map((r) => r.id).sort(), ['app/APP-261217-0000', 'github/LionSR__gaussianx']);

		const reproduced = await search(db, 'is:reproduced');
		assert.deepEqual(reproduced.results.map((r) => r.id).sort(), ['arxiv/1305.4577', 'arxiv/1707.05902']);

		const discrepant = await search(db, 'is:discrepancy');
		assert.deepEqual(discrepant.results.map((r) => r.id), ['arxiv/1707.05902']);
	});

	test('listMissions aggregates counts, filters by kind/outcome, and links forum claims to tasks', async () => {
		const all = await listMissions(db);
		assert.equal(all.counts.missions, 2);
		assert.equal(all.counts.open_tasks, 51);
		assert.equal(all.counts.reproductions, 3);
		assert.equal(all.counts.discrepancies, 1);

		const gx = all.missions.find((m) => m.id === 'github/LionSR__gaussianx');
		assert.ok(gx);
		assert.equal(gx.reproductions.total, 2);
		assert.equal(gx.reproductions.discrepancy, 1);
		// Only the explicitly claimed task is marked in progress; a sibling task on the same paper and an unrelated paper thread stay unclaimed.
		assert.equal(gx.task_claims['kraus-table1-rerun']?.length, 1);
		assert.equal(gx.task_claims['kraus-fig2-check'], undefined);
		assert.equal(gx.task_claims['polaron-linewidths'], undefined);

		// taskPaperLink distinguishes Delphi record IDs from external DOIs, bare arXiv IDs, and URLs.
		assert.deepEqual(taskPaperLink('arxiv/1707.05902'), { href: '/r/arxiv/1707.05902', external: false });
		assert.deepEqual(taskPaperLink('doi:10.1000/example'), { href: 'https://doi.org/10.1000/example', external: true });
		assert.deepEqual(taskPaperLink('1707.05902v1'), { href: 'https://arxiv.org/abs/1707.05902', external: true });
		assert.deepEqual(taskPaperLink('https://example.org/paper'), { href: 'https://example.org/paper', external: true });

		const certs = await listMissions(db, { kind: 'certification' });
		assert.deepEqual(certs.missions.map((m) => m.id), ['app/APP-261217-0000']);

		const errata = await listMissions(db, { outcome: 'discrepancy' });
		assert.equal(errata.reproductions.length, 1);
		assert.equal(errata.reproductions[0].target_id, 'arxiv/1707.05902');

		// Verified discrepancy with compute ranks ahead of unverified partial reproduction on paper page.
		const paperCits = await citationsOf(db, 'arxiv/1707.05902');
		assert.equal(paperCits.reproductions.length, 2);
		assert.equal(paperCits.reproductions[0].verified, true);
		assert.equal(paperCits.reproductions[0].outcome, 'discrepancy');

		// Batch badge helpers for search cards
		const summaries = await reproductionSummaryByIds(db, ['arxiv/1707.05902', 'arxiv/1305.4577']);
		assert.equal(summaries.get('arxiv/1707.05902')?.discrepancy, 1);
		assert.equal(summaries.get('arxiv/1305.4577')?.reproduced, 1);
		const mIds = await missionIdsIn(db, ['github/LionSR__gaussianx', 'arxiv/1707.05902']);
		assert.deepEqual([...mIds], ['github/LionSR__gaussianx']);

		const claims = await forumClaimsByRecordIds(db, ['arxiv/1305.4577']);
		assert.equal(claims.get('arxiv/1305.4577')?.length, 1);
		assert.match(claimTaskHref('github/LionSR__gaussianx', { id: 'polaron-linewidths', paper: 'arxiv/1707.05902' }), /^\/forum\?.*#start-topic$/);
	});
});
