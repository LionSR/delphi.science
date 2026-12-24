// A report on a mission task from the hand-in to the answer: its state, whose turn it is, and what the mission shows.
import { strict as assert } from 'node:assert';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { migratedDb } from '#lib/testing.ts';
import { getTool } from '#lib/api/mcp-tools.ts';
import { load, type Item } from './load.ts';
import { missionTaskGroups, openTasks, reportedTasks, type MissionData } from './missions.ts';
import { checkPrompt, firstTasks, nextStep, reportsByMission, reportState, taskPrompt, taskStates, type ReportData, type TaskAnswer } from './reports.ts';

const REPO = 'https://github.com/LionSR/sykx';
const mission = (answers: TaskAnswer[] = []): MissionData => ({ kind: 'research', title: 'SYK', tasks: [
	{ id: 'basics', title: 'Basics', kind: 'numerical', paper: 'arxiv/1711.08482', summary: 'Solve the equations.', done_when: 'Every formula has a test.', missing: 'The grid.', size: 'medium', answers },
	{ id: 'chaos', title: 'Chaos', kind: 'numerical', uses: ['basics'] },
	{ id: 'levels', title: 'Levels', kind: 'formal', size: 'small' },
	{ id: 'limit', title: 'Limit', kind: 'open problem', size: 'small' },
] });
const repo = (id: string, extra: Partial<Item>): Item => {
	const url = `https://github.com/${id.slice(id.indexOf('/') + 1).replace('__', '/')}`;
	return { id, source: 'github', title: id, authors: [], url, repo: url, published: '2026-12-01', category: 'library', ...extra };
};
const report = (version: string, since: string, ...tasks: string[]): ReportData => ({ version, since, items: tasks.map((task) => ({ task, outcome: 'partial', coverage: 'Fig. 1' })) });
const review = (verdict: string, version = '1.0.0') => `Model: none\nVerdict: ${verdict}\nVersion: ${version}\n\nRan it again.`;

describe('reports on mission tasks', () => {
	let db: PGlite;
	const show = async (answers?: TaskAnswer[], today = '2026-12-24') =>
		(await reportsByMission(db, [{ repo: REPO, mission: mission(answers) }], today)).get('lionsr/sykx') ?? [];
	const say = (id: string, voter: string, body: string, at: string) =>
		db.query('INSERT INTO open_index.comments (record_id, voter, body, review, at) VALUES ($1, $2, $3, true, $4)', [id, voter, body, at]);
	const change = (value: ReportData) => db.query(`UPDATE open_index.records SET record = record || jsonb_build_object('task_report', $1::jsonb) WHERE id = 'github/octocat__syk'`, [value]);

	before(async () => {
		db = await migratedDb();
		await load(db, [
			repo('github/LionSR__sykx', { mission: { ...mission(), id: 'syk' } }),
			repo('github/octocat__syk', { task_report: report('1.0.0', '2026-12-20', 'lionsr/sykx#basics') }),
			repo('github/hubot__typo', { task_report: report('1.0.0', '2026-12-22', 'LionSR/sykx#basic', 'someone/else#x') }),
		]);
	});

	test('it always has one state and one person whose turn it is, until the answer', async () => {
		const state = async (answers?: TaskAnswer[], today?: string) => {
			const { state, turn, since } = (await show(answers, today)).find((r) => r.repo === 'octocat/syk')!;
			return [state, turn, since];
		};
		assert.deepEqual(await state(), ['to check', 'anyone', '2026-12-20']);
		assert.deepEqual(await state([], '2027-01-04'), ['to check', 'maintainer', '2026-12-20']);

		// Its author cannot check it, and a review of another version or without a verdict does not count.
		await say('github/octocat__syk', 'Octocat', review('holds'), '2026-12-21');
		await say('github/octocat__syk', 'alice', review('holds', 'v0.9'), '2026-12-21');
		await say('github/octocat__syk', 'alice', 'Looks good to me.', '2026-12-21');
		await say('github/octocat__syk', 'alice', review('unclear'), '2026-12-21');
		assert.deepEqual(await state(), ['to check', 'anyone', '2026-12-20']);

		await say('github/octocat__syk', 'alice', review('fails', 'v1.0.0'), '2026-12-22');
		assert.deepEqual(await state(), ['needs changes', 'author', '2026-12-22']);
		assert.deepEqual(await state([], '2027-01-22'), ['needs changes', 'maintainer', '2026-12-22']);
		const refused: TaskAnswer = { report: 'octocat/syk', version: '1.0.0', answer: 'not accepted', note: 'Fig. 1 differs.' };
		assert.deepEqual(await state([refused]), ['answered', undefined, undefined]);

		// A new version is a new report, also after an answer that did not accept the old one.
		await change(report('1.1.0', '2026-12-23', 'LionSR/sykx#basics'));
		assert.deepEqual(await state([refused]), ['to check', 'anyone', '2026-12-23']);
		await say('github/octocat__syk', 'alice', review('holds', '1.1.0'), '2026-12-24');
		assert.deepEqual(await state([refused]), ['checked', 'maintainer', '2026-12-24']);
		await say('github/octocat__syk', 'bob', review('fails', '1.1.0'), '2026-12-24');
		const [split] = (await show()).filter((r) => r.repo === 'octocat/syk');
		assert.deepEqual([split.state, split.turn, split.reviews.map((r) => [r.voter, r.verdict])], ['checked', 'maintainer', [['alice', 'holds'], ['bob', 'fails']]]);
		assert.match(nextStep(split), /do not agree/);

		// An answer that leaves something open covers this version only; a complete one covers every later version.
		const added: TaskAnswer = { report: 'https://github.com/Octocat/syk', version: 'v1.1.0', answer: 'added', library: `${REPO}/pull/1`, left: 'Fig. 2.' };
		assert.deepEqual(await state([refused, added]), ['answered', undefined, undefined]);
		await change(report('1.2.0', '2026-12-24', 'LionSR/sykx#basics'));
		assert.deepEqual(await state([refused, added]), ['to check', 'anyone', '2026-12-24']);
		assert.deepEqual(await state([refused, { ...added, left: undefined }]), ['answered', undefined, undefined]);
	});

	test('a report that names an unknown task or mission is still shown', async () => {
		assert.deepEqual((await show()).filter((r) => r.repo === 'hubot/typo').map((r) => [r.task, r.state]), [['basic', 'to check']]);
		const { rows: [{ report: data }] } = await db.query<{ report: ReportData }>(`SELECT record->'task_report' AS report FROM open_index.records WHERE id = 'github/hubot__typo'`);
		const [known, unknown] = await reportedTasks(db, 'https://github.com/hubot/typo', data);
		assert.deepEqual([known.mission?.slug, known.report?.state, unknown], ['syk', 'to check', { address: 'someone/else#x' }]);
	});

	test('two records of one repository are one report, and the reviews of both count', async () => {
		await load(db, [
			repo('github/LionSR__sykx', { mission: { ...mission(), id: 'syk' } }),
			repo('github/octocat__syk', { task_report: report('1.0.0', '2026-12-20', 'LionSR/sykx#basics') }),
			{ ...repo('github/octocat__syk', { task_report: report('1.0.0', '2026-12-23', 'LionSR/sykx#basics') }), id: 'app/APP-1', source: 'app' },
		]);
		const found = (await show()).filter((r) => r.repo === 'octocat/syk');
		assert.deepEqual(found.map((r) => [r.id, r.state]), [['app/APP-1', 'needs changes']]);
		// Without reviews it has waited since the first day, and a version that only one record has yet is the current one.
		const alone = async (first: ReportData, second: ReportData) => {
			const other = await migratedDb();
			await load(other, [repo('github/a__r', { task_report: first }), { ...repo('github/a__r', { task_report: second }), id: 'app/APP-2', source: 'app' }]);
			const [r] = (await reportsByMission(other, [{ repo: REPO, mission: mission() }], '2026-12-24')).get('lionsr/sykx') ?? [];
			return [r.version, r.since];
		};
		const at = (version: string, since: string) => report(version, since, 'LionSR/sykx#basics');
		assert.deepEqual(await alone(at('1.0.0', '2026-12-20'), at('1.0.0', '2026-12-23')), ['1.0.0', '2026-12-20']);
		assert.deepEqual(await alone(at('1.1.0', '2026-12-23'), at('1.0.0', '2026-12-20')), ['1.1.0', '2026-12-23']);
	});

	test('nobody checks a report that they submitted, also when an organization owns its repository', () => {
		const holds = [{ id: 1, voter: 'alice', body: review('holds'), at: '2026-12-21' }];
		const state = (by: string[]) => reportState({ repo: 'some-lab/syk', version: '1.0.0', since: '2026-12-20', by }, holds, [], '2026-12-24').state;
		assert.deepEqual([state([]), state(['Alice'])], ['checked', 'to check']);
	});

	test('a task is done when an accepted report leaves nothing open, and then the tasks that use it are ready', () => {
		const states = (...answers: TaskAnswer[]) => [...taskStates(mission(answers)).values()].slice(0, 2);
		assert.deepEqual(states(), ['ready', 'waiting']);
		assert.deepEqual(states({ report: 'a/b', version: '1', answer: 'not accepted', note: 'No.' }), ['ready', 'waiting']);
		assert.deepEqual(states({ report: 'a/b', version: '1', answer: 'added', left: 'Fig. 2.' }), ['ready', 'waiting']);
		const done = mission([{ report: `${REPO}/pull/2`, answer: 'this paper only', note: 'Fine.' }]);
		assert.deepEqual([...taskStates(done).values()].slice(0, 2), ['done', 'ready']);
		assert.equal(openTasks(done).count, 3);
		assert.deepEqual(missionTaskGroups(mission())[0].tasks.map((t) => t.id), ['basics', 'levels', 'chaos']);
	});

	test('the first tasks are ready, small ones first, and nobody has just reported on them', () => {
		const handedIn = [{ id: 'x', title: 'x', repo: 'a/b', author: 'a', task: 'levels', ...reportState({ repo: 'a/b' }, [], [], '2026-12-24') }];
		assert.deepEqual(firstTasks(mission(), []).map((t) => t.id), ['levels', 'basics', 'limit']);
		assert.deepEqual(firstTasks(mission(), handedIn).map((t) => t.id), ['basics', 'limit']);
	});

	test('the prompts name the task, when it is done and where to hand it in', async () => {
		const [basics] = mission().tasks!;
		const prompt = taskPrompt(basics, { repo: REPO, page: 'https://delphi.science/missions/syk' }, 'https://arxiv.org/abs/1711.08482');
		for (const part of ['LionSR/sykx#basics', 'https://arxiv.org/abs/1711.08482', 'Every formula has a test.', 'The grid.', 'https://delphi.science/submit', 'ask me before you publish']) assert.ok(prompt.includes(part), part);
		const [found] = await show();
		assert.match(checkPrompt(found, basics), /github\.com\/octocat\/syk, version 1\.0\.0[\s\S]*in a container without my files and keys[\s\S]*review\.md/);
	});

	test('the text of a mission starts with what to do, and lists the reports with whose turn it is', async () => {
		const body = String((await getTool(db, { id: 'missions/syk' }, null, 'mcp') as Record<string, unknown>).body);
		assert.match(body, /Choose a task of the mission "SYK"[\s\S]*Start with one of these tasks\nlevels\t[\s\S]*Reports to check or answer \(2\)[^\n]*\n[^\n]*review\.md\.\napp\/APP-1\tbasics\tneeds changes\tauthor\t2026-12-22\t1\.0\.0[\s\S]*Done when: Every formula has a test\./);
	});
});
