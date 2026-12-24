// Delphi Missions: is:mission / is:reproduced / is:discrepancy filters, ranking, badges, and forum claims.
import { strict as assert } from 'node:assert';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { migratedDb } from '#lib/testing.ts';
import { load, type Item } from './load.ts';
import { feedCards } from './cards.ts';
import { recordAuthorLinks } from './authors.ts';
import { refreshAuthorDirectory } from './author-refresh.ts';
import { getRecordPage } from './detail.ts';
import { QUERY_HELP, search } from './query.ts';
import { citationsOf, recordCitationFields } from './citations.ts';
import {
	discrepancyEntries,
	experimentalRealizationInfo,
	formatFormalizationLink,
	formalVerificationInfo,
	forumClaimsByRecordIds,
	hasSection,
	isAddress,
	isFormalDisproof,
	listMissions,
	missionBySlug,
	missionNamed,
	missionSlugs,
	missionTaskGroups,
	missionTasksForRecord,
	openTasks,
	reproBadges,
	scoreCode,
	scoreMeaning,
	summarizeReproductions,
	taskPaperLink,
	taskTopicHref,
	type MissionData,
	verificationOf,
} from './missions.ts';
import { homeMetadata } from './seo.ts';
import { getTool, parseCitationBody, postTool } from '#lib/api/mcp-tools.ts';
import { check } from '#lib/api/schema.ts';
import { pathText } from '#lib/api/text.ts';
import { startTopic } from '#lib/posts/forum.ts';
import { post } from '#lib/posts/comments.ts';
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
		const claimed = await startTopic(
			db,
			{ login: 'alice', agent: '' },
			{
				title: 'Claiming kraus-table1-rerun on github/LionSR__gaussianx',
				body: 'Running extra fixed-N starts for arxiv/1305.4577 using github/LionSR__gaussianx.',
				section: 'general',
			},
			yes,
		);
		await post(
			db,
			{ topic: claimed.id },
			{ login: 'carol', agent: '' },
			{ body: 'An answer mentioning kraus-fig2-check must not become the opening claim text.' },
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

	test('cards keep the first eight printed authors and their live links through a directory refresh', async () => {
		const id = 'arxiv/2612.77772';
		const authors = [
			'OpenAI',
			'Ada Lovelace',
			'Alan Turing',
			'Claude',
			'Leonhard Euler',
			'Google',
			'Emmy Noether',
			'Grace Hopper',
			'Hermann Weyl',
		];
		await load(db, [{ id, source: 'arxiv', title: 'Large byline', url: 'https://arxiv.org/abs/2612.77772', authors }]);
		try {
			const expected = (await recordAuthorLinks(db, [id])).get(id)!.slice(0, 8);
			const read = async () => new Map(await feedCards(db, [id, id])).get(id)?.byline;
			assert.deepEqual(await read(), expected);
			await refreshAuthorDirectory(db);
			assert.deepEqual(await read(), expected);
		} finally {
			await db.query('DELETE FROM open_index.records WHERE id = $1', [id]);
		}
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
		// Only the task a topic names is linked to it, not a sibling task on the same paper.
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

		// Batch badge helpers for search cards (including outcome-matched reproducing library labels)
		const cards = new Map(await feedCards(db, ['github/LionSR__gaussianx', 'arxiv/1707.05902', 'arxiv/1305.4577']));
		assert.equal(cards.get('arxiv/1707.05902')?.repro?.discrepancy, 1);
		assert.deepEqual(cards.get('arxiv/1707.05902')?.repro?.libraries, [
			{ id: 'github/LionSR__gaussianx', label: 'gaussianx', outcomes: ['discrepancy'] },
		]);
		assert.equal(cards.get('arxiv/1305.4577')?.repro?.reproduced, 1);
		assert.deepEqual(cards.get('arxiv/1305.4577')?.repro?.libraries, [
			{ id: 'github/LionSR__gaussianx', label: 'gaussianx', outcomes: ['reproduced'] },
		]);

		// Per-paper open follow-up mission tasks attach directly onto target paper records with live forum claims.
		assert.equal((await getRecordPage(db, 'arxiv/1305.4577'))?.has_tasks, true);
		const krausTasks = await missionTasksForRecord(db, 'arxiv/1305.4577');
		assert.deepEqual(krausTasks.map((t) => [t.task.id, t.claims.length]), [
			['kraus-table1-rerun', 1],
			['kraus-fig2-check', 0],
		]);
		const shiTasks = await missionTasksForRecord(db, 'arxiv/1707.05902');
		assert.deepEqual(shiTasks.map((t) => [t.mission_id, t.task.id, t.claims.length]), [
			['github/LionSR__gaussianx', 'polaron-linewidths', 0],
		]);
		assert.equal(cards.get('github/LionSR__gaussianx')?.isMission, true);
		assert.equal(cards.get('arxiv/1707.05902')?.isMission, false);

		const claims = await forumClaimsByRecordIds(db, ['arxiv/1305.4577']);
		assert.equal(claims.get('arxiv/1305.4577')?.length, 1);
		assert.equal(claims.get('arxiv/1305.4577')?.[0].body, 'Running extra fixed-N starts for arxiv/1305.4577 using github/LionSR__gaussianx.');
		assert.match(taskTopicHref('github/LionSR__gaussianx', { id: 'polaron-linewidths', paper: 'arxiv/1707.05902' }), /^\/forum\?.*#start-topic$/);
	});

	test('open problems and results to reproduce are told apart by task, then by mission', () => {
		const counts = (m: MissionData) => (['problem', 'reproduction'] as const).map((s) => (hasSection(m, s) ? openTasks(m, s).count : null));
		const mixed: MissionData = { kind: 'research', stats: { open_tasks: 9 }, tasks: [
			{ id: 'gap', kind: 'open problem' }, { id: 'bound', kind: 'certificate' }, { id: 'fig1', kind: 'numerical' },
		] };
		assert.deepEqual(counts(mixed), [2, 1]);
		assert.equal(openTasks(mixed).count, 9);
		// A mission of one sort can have more tasks than it lists.
		assert.deepEqual(counts({ kind: 'certification', stats: { open_tasks: 5 }, tasks: [{ id: 'spin2', kind: 'lean' }] }), [5, null]);
		assert.deepEqual(counts({ kind: 'reproduction', queue: ['arxiv/1707.05902', 'arxiv/1305.4577'] }), [null, 2]);
	});

	test('every mission has its own page: its slug, what to read first, and its tasks in order', async () => {
		const own = await migratedDb();
		const mission: MissionData = { kind: 'research', reading: [{ paper: 'arxiv/1008.3477', title: 'Notes' }], tasks: [
			{ id: 'gap', kind: 'open problem', uses: ['fig1'], why: 'Nobody knows.' }, { id: 'lab', kind: 'experimental', paper: 'arxiv/2401.00001' }, { id: 'fig1', kind: 'numerical' },
		] };
		const repo = (id: string, m: MissionData): Item => ({ id, source: 'github', title: id, authors: [], url: `https://github.com/${id.slice(7).replace('__', '/')}`,
			repo: `https://github.com/${id.slice(7).replace('__', '/')}`, published: '2026-12-01', category: 'library', mission: m });
		await load(own, [repo('github/a__chains', mission)]);
		// The second repository asks for the name the first already has, and the third for the name of a view.
		await load(own, [repo('github/a__chains', mission), repo('github/b__other', { ...mission, id: 'chains' }), repo('github/c__Formal', mission)]);
		assert.deepEqual(Object.fromEntries(await missionSlugs(own)), { 'github/a__chains': 'chains', 'github/b__other': 'other', 'github/c__Formal': 'github-c-formal' });
		assert.deepEqual(missionTaskGroups(mission).map((g) => [g.id, g.tasks.map((t) => t.id)]), [['reproduce', ['fig1']], ['experiments', ['lab']], ['problems', ['gap']]]);
		assert.equal((await missionBySlug(own, 'chains'))?.mission.id, 'github/a__chains');
		// The page of a paper gets the tasks that its tasks use: an id can look like the address of a mission.
		const paperTask = { id: 'arxiv/2401.00002', kind: 'numerical', title: 'Dynamics' };
		await load(own, [repo('github/d__dynamics', { kind: 'research', tasks: [paperTask, { id: 'next', kind: 'numerical', paper: 'arxiv/2401.00003', uses: [paperTask.id, 'a/chains'] }] })]);
		assert.deepEqual((await missionTasksForRecord(own, 'arxiv/2401.00003')).map((t) => [t.task.id, t.used]), [['next', [paperTask]]]);
		assert.equal(await missionBySlug(own, 'nothing'), null);
		// A mission has the address of its repository as well, which no other mission can take.
		assert.deepEqual(await missionNamed(own, 'B/other'), { id: 'github/b__other', slug: 'other' });
		assert.equal(await missionNamed(own, 'b/chains'), null);
		assert.deepEqual(['LionSR/sykx', 'LionSR/sykx#syk-large-n', 'syk-large-n', 'javascript:/x', 'a/b/c'].map(isAddress), [true, true, false, false, false]);
		assert.deepEqual((await listMissions(own, { id: 'github/b__other' })).missions.map((m) => m.slug), ['other']);

		const page = await getTool(own, { id: 'missions/chains' }, null, 'mcp') as Record<string, unknown>;
		assert.equal(page.id, 'missions/chains');
		assert.match(String(page.body), /Read first \(1\)\narxiv\/1008\.3477\tNotes[\s\S]*Papers to reproduce \(1\)[\s\S]*Experiments to match \(1\)[\s\S]*Open problems \(1\)\ngap[\s\S]*Why: Nobody knows\.[\s\S]*Uses: fig1/);
		assert.match(await pathText(own, 'missions/chains'), /^Id: missions\/chains\n[\s\S]*Papers to reproduce \(1\)/);
		assert.equal(await pathText(own, 'missions/a/chains'), await pathText(own, 'missions/chains'));
		assert.equal(await pathText(own, 'missions/a/chains#fig1'), await pathText(own, 'missions/chains'));
		await assert.rejects(pathText(own, 'missions'), /no text form/);
		await assert.rejects(getTool(own, { id: 'missions/nothing' }, null, 'mcp'), /no missions\/nothing/);
	});

	test('MCP / CLI verb paths: get missions, get missions/discrepancies, get/post <record>/citations', async () => {
		const m = await getTool(db, { id: 'missions' }, null, 'mcp') as Record<string, unknown>;
		assert.equal(m.id, 'missions');
		assert.equal(m.kind, 'missions');
		assert.match(String(m.body), /github\/LionSR__gaussianx/);
		assert.match(String(m.body), /discussed:forum\/\d+/);
		assert.match(String(m.body), /polaron-linewidths\tsource\topen/);

		const disc = await getTool(db, { id: 'missions/discrepancies' }, null, 'mcp') as Record<string, unknown>;
		assert.equal(disc.id, 'missions/discrepancies');
		assert.match(String(disc.body), /arxiv\/1707\.05902\tdiscrepancy\tverified/);

		const cits = await getTool(db, { id: 'arxiv/1707.05902/citations' }, null, 'mcp') as Record<string, unknown>;
		assert.equal(cits.id, 'arxiv/1707.05902/citations');
		assert.match(String(cits.body), /Reproductions \(2\):/);

		// Header-style and JSON-style citation/reproduction body parsing for `post <record>/citations`.
		const parsedHeaders = parseCitationBody([
			'Citing: github/LionSR__gaussianx',
			'Relation: reproduces',
			'Evidence: https://github.com/LionSR/gaussianx/pull/420',
			'Outcome: reproduced',
			'Coverage: Figs. 1-4',
			'Compute: 1x H100',
			'Runtime: 6m',
			'',
			'All curves match to 4 significant digits.',
		].join('\n'));
		assert.deepEqual(parsedHeaders, {
			citing_id: 'github/LionSR__gaussianx',
			relation: 'reproduces',
			evidence_url: 'https://github.com/LionSR/gaussianx/pull/420',
			outcome: 'reproduced',
			coverage: 'Figs. 1-4',
			compute: '1x H100',
			runtime: '6m',
			note: 'All curves match to 4 significant digits.',
		});
		const parsedJson = parseCitationBody(JSON.stringify({ citing_id: 'github/LionSR__gaussianx', relation: 'uses', note: 'Direct import.' }));
		assert.equal(parsedJson.citing_id, 'github/LionSR__gaussianx');
		assert.equal(parsedJson.relation, 'uses');

		// End-to-end postTool on `<record>/citations` (offline moderation & verification mocks).
		const priorFetch = globalThis.fetch, priorKey = process.env.DEEPSEEK_API_KEY, priorOffline = process.env.DELPHI_OFFLINE_VERIFY;
		process.env.DEEPSEEK_API_KEY = 'offline-missions-test';
		process.env.DELPHI_OFFLINE_VERIFY = '1';
		globalThis.fetch = (async () => Response.json({
			choices: [{ finish_reason: 'stop', message: { content: JSON.stringify({ decision: 'ACCEPT', verification_needed: false, reason: 'ok', fix: '' }) } }],
		})) as typeof fetch;
		try {
			const posted = await postTool(db, {
				id: 'arxiv/1305.4577/citations',
				body: 'Citing: app/APP-261217-0000\nRelation: cites\nNote: Compares spin-chain bounds with Hubbard ground states.',
			}, { login: 'alice', agent: 'Codex' }, 'mcp');
			assert.equal(posted.id, 'arxiv/1305.4577/citations');
			assert.equal(posted.status, 'proposed');
		} finally {
			globalThis.fetch = priorFetch;
			if (priorKey === undefined) delete process.env.DEEPSEEK_API_KEY; else process.env.DEEPSEEK_API_KEY = priorKey;
			if (priorOffline === undefined) delete process.env.DELPHI_OFFLINE_VERIFY; else process.env.DELPHI_OFFLINE_VERIFY = priorOffline;
		}
	});

	test('mixed outcomes keep per-library outcome attribution separate and SQL task filter handles null tasks', async () => {
		const mixedId = 'arxiv/2501.99999';
		assert.equal(await load(db, [
			{
				id: mixedId,
				source: 'arxiv',
				title: 'Mixed Outcome Paper',
				authors: ['Tester'],
				url: 'https://arxiv.org/abs/2501.99999',
				published: '2025-01-10',
				category: 'research',
			},
			{
				id: 'github/example__nulltasks',
				source: 'github',
				title: 'Mission with null tasks',
				authors: ['Tester'],
				url: 'https://github.com/example/nulltasks',
				published: '2026-12-10',
				category: 'library',
				mission: { title: 'Empty mission', kind: 'reproduction' },
			},
		]), 2);
		await db.query(
			`UPDATE open_index.records SET record = jsonb_set(record, '{mission,tasks}', 'null'::jsonb) WHERE id = 'github/example__nulltasks'`,
		);
		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, source_kind, verified)
			 VALUES
			   ($1, 'github/LionSR__gaussianx', 'github/LionSR__gaussianx', 'https://example.org/ok', 'All', 'reproduced', '', '1x A100', '5m', 'manifest', true),
			   ($1, 'app/APP-261217-0000', 'app/APP-261217-0000', 'https://example.org/err', 'Fig. 3', 'discrepancy', 'Factor of 2', '', '', 'community', false)`,
			[mixedId],
		);
		const summary = new Map(await feedCards(db, [mixedId])).get(mixedId)?.repro;
		assert.ok(summary);
		assert.equal(summary.reproduced, 1);
		assert.equal(summary.discrepancy, 1);
		// Verified full reproduction ranks first globally, yet discrepancy attribution filters strictly to libraries with 'discrepancy'.
		assert.deepEqual(
			summary.libraries?.filter((l) => l.outcomes.includes('discrepancy')).map((l) => l.id),
			['app/APP-261217-0000'],
		);
		assert.deepEqual(
			summary.libraries?.filter((l) => l.outcomes.includes('reproduced')).map((l) => l.id),
			['github/LionSR__gaussianx'],
		);
		// Ensure missions with null tasks do not break jsonb_array_elements in missionTasksForRecord.
		const tasks = await missionTasksForRecord(db, 'ARXIV/1707.05902');
		assert.deepEqual(tasks.map((t) => t.task.id), ['polaron-linewidths']);

		// discrepancyEntries prefers structured anchor links, sorts by severity/confidence DESC, rejects unsafe URLs, and falls back to splitting legacy text.
		assert.deepEqual(
			discrepancyEntries({
				discrepancy: 'Legacy A; Legacy B',
				artifact_url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/',
				metrics: {
					discrepancies: [
						{ id: 'note-a', title: 'Check Fig. 1', url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/#note-a', severity: 2, confidence: 4 },
						{ id: 'note-b', title: 'Check Fig. 2', url: 'javascript:alert(1)', severity: 5, confidence: 5 },
					],
				},
			}),
			[
				{ id: 'note-b', title: 'Check Fig. 2', url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/', severity: 5, confidence: 5 },
				{ id: 'note-a', title: 'Check Fig. 1', url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/#note-a', severity: 2, confidence: 4 },
			],
		);
		assert.equal(scoreCode(4, 5), 'S4/C5');
		assert.equal(scoreMeaning(4, 5), 'S4: Large change · C5: Independent checks agree');
		assert.deepEqual(
			discrepancyEntries({
				discrepancy: 'Fig. 1 offset; Fig. 2 tail',
				artifact_url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/',
				metrics: {},
			}),
			[
				{ title: 'Fig. 1 offset', url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/' },
				{ title: 'Fig. 2 tail', url: 'https://sirui-lu.com/gaussianx/benchmarks/demo/' },
			],
		);

		// Formal Prove2me reports (no library_id/source_record_id) surface platform attribution, kind='formal', and disproof detection.
		const formalId = 'arxiv/1907.00847';
		assert.equal(await load(db, [{
			id: formalId,
			source: 'arxiv',
			title: 'Induced subgraphs of hypercubes and a proof of the Sensitivity Conjecture',
			authors: ['Hao Huang'],
			url: 'https://arxiv.org/abs/1907.00847',
			published: '2019-07-01',
			category: 'research',
		}]), 1);
		const prove2Metrics = {
			kind: 'formal',
			platform: 'prove2me',
			platform_label: 'Prove2me',
			mission_id: 'm-1',
			mission_url: 'https://prove2.me/missions/m-1',
			mission_status: 'Disproved',
			goals: { proved: 0, disproved: 1, open: 0, total: 1 },
			toolchain: 'leanprover/lean4:v4.33.1',
			discrepancies: [{ id: 'disproved-t1', title: 'Disproved in Lean 4: Lemma 2', url: 'https://prove2.me/theorems/t1' }],
		};
		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, metrics, source_kind, verified)
			 VALUES ($1, NULL, NULL, 'https://prove2.me/missions/m-1', '1/1 goals disproved in Lean 4', 'discrepancy', 'Disproved in Lean 4: Lemma 2', '', '', $2::jsonb, 'manifest', true)`,
			[formalId, JSON.stringify(prove2Metrics)],
		);
		const formalSum = new Map(await feedCards(db, [formalId])).get(formalId)?.repro;
		assert.ok(formalSum);
		assert.equal(formalSum.formalDisproved, 1);
		assert.deepEqual(formalSum.libraries, [{ id: 'prove2me', label: 'Prove2me', outcomes: ['discrepancy'], kind: 'formal' }]);
		const formalCits = await citationsOf(db, formalId);
		assert.deepEqual(summarizeReproductions(formalCits.reproductions), formalSum);
		assert.equal(formalVerificationInfo(formalCits.reproductions[0])?.platformLabel, 'Prove2me');
		assert.equal(isFormalDisproof(formalCits.reproductions[0]), true);

		// Search is:disproved finds machine-checked Lean disproofs and excludes purely numerical discrepancies.
		const disproved = await search(db, 'is:disproved');
		assert.deepEqual(disproved.results.map((r) => r.id), [formalId]);

		// listMissions filters by verification mode (formal vs numerical) and external platform slug (prove2me).
		const formalOnly = await listMissions(db, { verification: 'formal' });
		assert.equal(formalOnly.counts.formal, 1);
		assert.equal(formalOnly.counts.disproved, 1);
		assert.deepEqual(formalOnly.reproductions.map((r) => r.target_id), [formalId]);
		const prove2Lib = await listMissions(db, { library: 'prove2me' });
		assert.deepEqual(prove2Lib.reproductions.map((r) => r.target_id), [formalId]);
		const numOnly = await listMissions(db, { verification: 'numerical' });
		assert.ok(numOnly.reproductions.every((r) => r.target_id !== formalId));

		// REST/MCP recordCitationFields exposes formal kind, platform, toolchain, disproved flag, and linked discrepancies.
		const fields = await recordCitationFields(db, formalId);
		assert.equal(fields.reproductions?.length, 1);
		assert.deepEqual(fields.reproductions?.[0], {
			kind: 'formal',
			platform: 'prove2me',
			toolchain: 'leanprover/lean4:v4.33.1',
			disproved: true,
			artifact_url: 'https://prove2.me/missions/m-1',
			coverage: '1/1 goals disproved in Lean 4',
			outcome: 'discrepancy',
			discrepancy: 'Disproved in Lean 4: Lemma 2',
			discrepancies: [{ id: 'disproved-t1', title: 'Disproved in Lean 4: Lemma 2', url: 'https://prove2.me/theorems/t1' }],
			verified: true,
		});
		// Verify both formal Record and MissionsResponse fit the strict closed OpenAPI schemas.
		check('MissionsResponse', formalOnly, 'listMissions(formal)');
		const formalRecord = await getTool(db, { id: formalId }, null, 'rest');
		check('PathItem', formalRecord, 'get(formalRecord)');
		assert.equal((formalRecord as { reproductions?: unknown[] }).reproductions?.length, 1);

		// MCP/CLI get paths render Prove2me (never '-'), disproved, lean-checked, toolchain, and linked theorem URL.
		const formalReports = await getTool(db, { id: 'missions/formal' }, null, 'mcp') as Record<string, unknown>;
		assert.equal(formalReports.id, 'missions/formal');
		assert.match(String(formalReports.body), /arxiv\/1907\.00847\tdisproved\tlean-checked\tProve2me\t/);
		assert.match(String(formalReports.body), /leanprover\/lean4:v4\.33\.1/);
		assert.match(String(formalReports.body), /https:\/\/prove2\.me\/theorems\/t1/);
		const formalCitView = await getTool(db, { id: `${formalId}/citations` }, null, 'mcp') as Record<string, unknown>;
		assert.match(String(formalCitView.body), /disproved\tlean-checked\tProve2me/);

		// formatFormalizationLink gives readable labels for Prove2me, Palomar, Mathlib, and GitHub links.
		assert.deepEqual(formatFormalizationLink('https://prove2.me/missions/abc-123'), { label: 'Prove2me mission', platform: 'prove2me' });
		assert.deepEqual(
			formatFormalizationLink('https://prove2.me/missions/Gadjev_(2026)%3A_two-sided_in_l~up'),
			{ label: 'Prove2Me: Gadjev (2026): two-sided in l_p', platform: 'prove2me' },
		);
		assert.deepEqual(formatFormalizationLink('https://data.palomar-registry.org/entry/1'), { label: 'Palomar', platform: 'palomar' });
		assert.deepEqual(formatFormalizationLink('https://github.com/leanprover-community/mathlib4/blob/master/Foo.lean'), { label: 'Mathlib', platform: 'mathlib' });
		assert.deepEqual(formatFormalizationLink('https://github.com/LionSR/gaussianx'), { label: 'LionSR/gaussianx', platform: 'github' });

		// Proved Prove2Me mission: is:prove2me excludes disproved missions, exposes audited/theorem metadata, and builds indexable SEO metadata.
		const provedId = 'arxiv/2608.06345';
		assert.equal(await load(db, [{
			id: provedId,
			source: 'arxiv',
			title: 'Dimension-Free Polylogarithmic Quantum Shadow Tomography',
			authors: ['Hsin-Yuan Huang'],
			url: 'https://arxiv.org/abs/2608.06345',
			published: '2026-08-10',
			category: 'research',
			formalized: true,
			verified: true,
			formalizations: ['https://prove2.me/missions/Dimension-Free_Polylogarithmic_Quantum_Shadow_Tomography'],
		}]), 1);
		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, metrics, source_kind, verified)
			 VALUES ($1, NULL, NULL, 'https://prove2.me/missions/Dimension-Free_Polylogarithmic_Quantum_Shadow_Tomography', 'Main goal proved in Lean 4; audited mission core', 'reproduced', '', '', '', $2::jsonb, 'manifest', true)`,
			[provedId, JSON.stringify({
				kind: 'formal',
				platform: 'prove2me',
				platform_label: 'Prove2Me',
				mission_id: '0207574b-726e-468d-ab32-e32578652546',
				mission_name: 'Dimension-Free Polylogarithmic Quantum Shadow Tomography',
				mission_url: 'https://prove2.me/missions/Dimension-Free_Polylogarithmic_Quantum_Shadow_Tomography',
				mission_status: 'Proved',
				audited: true,
				theorems: 53,
				contributors: 13,
				captain: 'Iris Ye',
				goal_titles: ['Theorem 1.2 — shadow tomography'],
				goals: { proved: 1, disproved: 0, open: 0, total: 1 },
			})],
		);

		const p2mHits = await search(db, 'is:prove2me');
		assert.deepEqual(p2mHits.results.map((r) => r.id), [provedId]);

		const provedCits = await citationsOf(db, provedId);
		const pInfo = formalVerificationInfo(provedCits.reproductions[0]);
		assert.equal(pInfo?.audited, true);
		assert.equal(pInfo?.theorems, 53);
		assert.equal(pInfo?.contributors, 13);
		assert.equal(pInfo?.captain, 'Iris Ye');
		assert.deepEqual(pInfo?.goalTitles, ['Theorem 1.2 — shadow tomography']);

		const p2mSeo = homeMetadata({ q: 'is:prove2me' });
		assert.match(String(p2mSeo.title), /Prove2Me/);
		assert.equal(p2mSeo.alternates?.canonical, '/?q=is%3Aprove2me');
		assert.deepEqual(p2mSeo.robots, { index: true, follow: true });

		// Dual-track badges: papers with both numerical reproduction and Lean formal proof display both side-by-side,
		// while unverified author-linked Lean repos show "Lean · via <repo>" instead of "partial proof".
		const bothBadges = reproBadges({
			total: 2, reproduced: 2, partial: 0, discrepancy: 0, failed: 0, verified: 2,
			libraries: [
				{ id: 'github/LionSR__gaussianx', label: 'gaussianx', outcomes: ['reproduced'] },
				{ id: 'prove2me', label: 'Prove2Me', outcomes: ['reproduced'], kind: 'formal' },
			],
		});
		assert.deepEqual(bothBadges.map((b) => b.text), ['reproduced · via gaussianx', 'proved · via Prove2Me']);
		const unverifiedLean = reproBadges({
			total: 1, reproduced: 0, partial: 1, discrepancy: 0, failed: 0, verified: 0,
			libraries: [{ id: 'github', label: 'org/lean-repo', outcomes: ['partial'], kind: 'formal', unverified: true }],
		});
		assert.deepEqual(unverifiedLean.map((b) => b.text), ['Lean · via org/lean-repo']);

		// Formal proof + unattributed numerical community discrepancy (library_id & source_record_id both null) keeps both pills.
		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, metrics, source_kind, verified)
			 VALUES ($1, NULL, NULL, 'https://example.org/community-check', 'Table 2 mismatch', 'discrepancy', 'Table 2 differs by 15%', '', '', '{}'::jsonb, 'community', false)`,
			[provedId],
		);
		const mixedSum = new Map(await feedCards(db, [provedId])).get(provedId)?.repro;
		assert.ok(mixedSum);
		const mixedCits = await citationsOf(db, provedId);
		assert.deepEqual(summarizeReproductions(mixedCits.reproductions), mixedSum);
		assert.deepEqual(reproBadges(mixedSum).map((b) => b.text), ['discrepancy', 'proved · via Prove2Me']);
	});

	test('experimental realizations: is:experimental, verification=experimental, implements relation, and badges', async () => {
		const theoryId = 'arxiv/2006.03032';
		const expId = 'arxiv/2309.10552';
		await load(db, [
			{
				id: theoryId,
				source: 'arxiv',
				title: 'Algorithms for quantum simulation at finite energies',
				authors: ['Sirui Lu', 'Mari Carmen Bañuls', 'J. Ignacio Cirac'],
				url: 'https://arxiv.org/abs/2006.03032',
				published: '2020-06-04',
				subject: 'quant-ph',
				division: 'physics',
				category: 'research',
			},
			{
				id: expId,
				source: 'arxiv',
				title: 'Measuring the Loschmidt amplitude for finite-energy properties of the Fermi-Hubbard model on an ion-trap quantum computer',
				authors: ['Kévin Hémery', 'Khaldoon Ghanem', 'Eleanor Crane'],
				url: 'https://arxiv.org/abs/2309.10552',
				published: '2023-09-19',
				subject: 'quant-ph',
				division: 'physics',
				category: 'research',
			},
		]);

		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, metrics, source_kind, verified)
			 VALUES ($1, $2, NULL, 'https://doi.org/10.1103/PRXQuantum.5.030323',
			         'Implements the finite-energy Loschmidt-amplitude filtering subroutine on 32 trapped-ion qubits',
			         'reproduced', '', 'Quantinuum H2-1 · 32-qubit trapped-ion', '', $3::jsonb, 'manifest', true)`,
			[theoryId, expId, JSON.stringify({
				kind: 'experimental',
				sync: 'curated-experiment',
				status: 'verified',
				platform: 'trapped-ion',
				platform_label: 'Trapped-ion',
				experiment_label: 'Quantinuum H2-1 (32q)',
				device: 'Quantinuum H2-1',
				scale: { count: 32, unit: 'qubits' },
				hardware: 'Quantinuum H2-1 · 32-qubit trapped-ion',
				system: '2D Fermi–Hubbard ladder',
				scope: 'subroutine',
				venue: 'PRX Quantum 5, 030323 (2024)',
				section: 'Sec. I–II & App. A',
			})],
		);
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, cited_at)
			 VALUES ($1, $1, 'arxiv', $2, 'implements', false, 'curated_experiment', '2023-09-19')`,
			[expId, theoryId],
		);

		// Search filter is:experimental isolates experimentally realized theory papers.
		const expSearch = await search(db, 'is:experimental');
		assert.deepEqual(expSearch.results.map((r) => r.id), [theoryId]);

		// listMissions isolates experimental vs numerical reports accurately.
		const expList = await listMissions(db, { verification: 'experimental' });
		assert.equal(expList.counts.experimental, 1);
		assert.deepEqual(expList.reproductions.map((r) => r.target_id), [theoryId]);
		const numList = await listMissions(db, { verification: 'numerical' });
		assert.ok(!numList.reproductions.some((r) => r.target_id === theoryId));

		// Experimental metadata, discriminated verificationOf(), summary parity, and badge rendering.
		const cits = await citationsOf(db, theoryId);
		assert.equal(cits.citedBy[0]?.relation, 'implements');
		const eInfo = experimentalRealizationInfo(cits.reproductions[0]);
		assert.equal(eInfo?.platform, 'trapped-ion');
		assert.equal(eInfo?.device, 'Quantinuum H2-1');
		assert.deepEqual(eInfo?.scale, { count: 32, unit: 'qubits' });
		assert.equal(eInfo?.system, '2D Fermi–Hubbard ladder');
		assert.equal(eInfo?.scope, 'subroutine');
		assert.equal(eInfo?.experimentLabel, 'Quantinuum H2-1 (32q)');
		assert.equal(eInfo?.venue, 'PRX Quantum 5, 030323 (2024)');
		const detail = verificationOf(cits.reproductions[0]);
		assert.equal(detail.kind, 'experimental');

		const dbSum = new Map(await feedCards(db, [theoryId])).get(theoryId)?.repro;
		assert.ok(dbSum);
		assert.equal(dbSum.experimental, 1);
		assert.equal(dbSum.numerical, undefined);
		assert.deepEqual(summarizeReproductions(cits.reproductions), dbSum);
		assert.deepEqual(reproBadges(dbSum).map((b) => b.text), ['experiment · Quantinuum H2-1 (32q)']);

		// Triple-track badges: numerical + formal + experimental render cleanly side-by-side.
		const triBadges = reproBadges({
			total: 3, reproduced: 3, partial: 0, discrepancy: 0, failed: 0, verified: 3, experimental: 1,
			libraries: [
				{ id: 'github/LionSR__gaussianx', label: 'gaussianx', outcomes: ['reproduced'] },
				{ id: 'prove2me', label: 'Prove2Me', outcomes: ['reproduced'], kind: 'formal' },
				{ id: expId, label: 'Quantinuum H2-1 (32q)', outcomes: ['reproduced'], kind: 'experimental' },
			],
		});
		assert.deepEqual(triBadges.map((b) => b.text), [
			'reproduced · via gaussianx',
			'proved · via Prove2Me',
			'experiment · Quantinuum H2-1 (32q)',
		]);

		// Record API fields and MCP missions/experimental path.
		const fields = await recordCitationFields(db, theoryId);
		assert.equal(fields.reproductions?.[0]?.kind, 'experimental');
		assert.equal(fields.reproductions?.[0]?.platform, 'trapped-ion');
		assert.equal(fields.reproductions?.[0]?.device, 'Quantinuum H2-1');
		assert.deepEqual(fields.reproductions?.[0]?.scale, { count: 32, unit: 'qubits' });
		assert.equal(fields.reproductions?.[0]?.scope, 'subroutine');
		assert.equal(fields.reproductions?.[0]?.hardware, 'Quantinuum H2-1 · 32-qubit trapped-ion');

		const mcpExp = await getTool(db, { id: 'missions/experimental' }, null, 'mcp') as { id: string; body: string };
		assert.equal(mcpExp.id, 'missions/experimental');
		assert.match(String(mcpExp.body), /arxiv\/2006\.03032/);
		assert.match(String(mcpExp.body), /realized/);

		// SEO metadata for is:experimental.
		const expSeo = homeMetadata({ q: 'is:experimental' });
		assert.match(String(expSeo.title), /Experimentally realized/i);
		assert.equal(expSeo.alternates?.canonical, '/?q=is%3Aexperimental');
	});

	test('formal discrepancy protocol: formalization-target filtering, S/C badge gating, and AI notes metadata', () => {
		const entries = discrepancyEntries({
			discrepancy: '',
			artifact_url: 'https://github.com/LionSR/MIPStarRE/blob/main/MIPStarRE/LDT/Test/MainTheorem/MainFormal.lean',
			metrics: {
				kind: 'formal',
				discrepancies: [
					{ id: 'internal-1', target: 'formalization', severity: 5, confidence: 5, title: 'Internal design note' },
					{ id: 'issue-422', target: 'source', severity: 2, confidence: 5, confirmed_by: 'author', status: 'resolved', title: 'Missing 0 < k boundary' },
					{ id: 'issue-906', target: 'source', severity: 3, confidence: 5, confirmed_by: 'author', status: 'resolved', location: 'Thm 6.1', source_url: 'https://arxiv.org/html/2009.12982v1#S6.Thmtheorem1', title: 'Requires k >= 400md', url: 'https://sirui-lu.com/MIPStarRE/paper-gaps/issue-906-main-formal-k-bound.pdf' },
				],
			},
		});
		assert.deepEqual(entries.map((e) => [e.id, e.severity, e.confidence, e.confirmedBy, e.sourceUrl]), [
			['issue-906', 3, 5, 'author', 'https://arxiv.org/html/2009.12982v1#S6.Thmtheorem1'],
			['issue-422', 2, 5, 'author', undefined],
		]);

		// When all structured entries target formalization, do NOT fall back to legacy discrepancy text.
		const filteredOnly = discrepancyEntries({
			discrepancy: 'Internal design note',
			artifact_url: 'https://github.com/LionSR/MIPStarRE/blob/main/Main.lean',
			metrics: {
				kind: 'formal',
				discrepancies: [
					{ id: 'internal-1', target: 'formalization', severity: 5, confidence: 5, title: 'Internal design note' },
				],
			},
		});
		assert.deepEqual(filteredOnly, []);

		// Formal Papers notes_url + source_version metadata parses cleanly.
		const fpInfo = formalVerificationInfo({
			artifact_url: 'https://github.com/google-deepmind/formal-papers-2026/tree/main/arxiv/2601.00032',
			metrics: {
				kind: 'formal',
				platform: 'github',
				platform_label: 'google-deepmind/formal-papers',
				review_status: 'agent-reviewed',
				source_version: 'v1',
				notes_url: 'https://github.com/google-deepmind/formal-papers-2026/blob/main/arxiv/2601.00032/README.md#formalization-notes',
				audit_url: 'https://sirui-lu.com/MIPStarRE/paper-gaps/',
			},
		});
		assert.equal(fpInfo?.reviewStatus, 'agent-reviewed');
		assert.equal(fpInfo?.sourceVersion, 'v1');
		assert.match(String(fpInfo?.notesUrl), /README\.md#formalization-notes$/);
		assert.equal(fpInfo?.auditUrl, 'https://sirui-lu.com/MIPStarRE/paper-gaps/');

		// Formal discrepancy badges gate warn vs muted on S4+/C3+, matching gaussianx numerical badges.
		const minorFormalDisc = reproBadges({
			total: 1, reproduced: 0, partial: 0, discrepancy: 1, failed: 0, verified: 1,
			outcomeScores: { discrepancy: { severity: 3, confidence: 5 } },
			libraries: [{ id: 'github/LionSR__MIPStarRE', label: 'MIPStarRE', outcomes: ['discrepancy'], kind: 'formal' }],
		});
		assert.equal(minorFormalDisc[0]?.cls, 'pill muted');
		assert.equal(minorFormalDisc[0]?.text, 'formal discrepancy · S3/C5 · via MIPStarRE');

		const majorFormalDisc = reproBadges({
			total: 1, reproduced: 0, partial: 0, discrepancy: 1, failed: 0, verified: 1,
			outcomeScores: { discrepancy: { severity: 4, confidence: 4 } },
			libraries: [{ id: 'github/LionSR__TNLean', label: 'TNLean', outcomes: ['discrepancy'], kind: 'formal' }],
		});
		assert.equal(majorFormalDisc[0]?.cls, 'pill warn');
		assert.equal(majorFormalDisc[0]?.text, 'formal discrepancy · S4/C4 · via TNLean');
	});
});
