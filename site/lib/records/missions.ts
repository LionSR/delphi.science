// Active research missions, open reproduction/certification tasks, verification reports, and forum claim lookup.
import type { Db } from '#lib/db.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { identifierUrl, recordPath } from '#lib/view.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import type { ReproductionReport } from './citations.ts';
import { isDone, missionPrompt, repoOf, reportsByMission, taskStates, type HandedIn, type ReportData, type TaskAnswer } from './reports.ts';
import {
	mergeScorePair,
	reproductionSummary,
	shortLibraryLabel,
	validLevel,
	VERIFICATION_MODES,
	type OutcomeScorePairs,
	type ReproductionLibrary,
	type ReproductionSummary,
	type ScorePair,
	type VerificationMode,
} from './mission-verification.ts';

export {
	CONFIDENCE_MEANING,
	SEVERITY_MEANING,
	VERIFICATION_MODES,
	discrepancyEntries,
	experimentalRealizationInfo,
	formalOutcome,
	formalVerificationInfo,
	formatFormalizationLink,
	isFormalDisproof,
	reportedDetails,
	reproBadges,
	reproductionPaperStatus,
	reproductionScores,
	scoreCode,
	scoreMeaning,
	shortLibraryLabel,
	summarizeReproductions,
	verificationOf,
	type ReproductionLibrary,
	type ReproductionSummary,
	type VerificationMode,
} from './mission-verification.ts';

const KNOWN_PREFIXES = new Set(Object.keys(prefixes.prefixes));
const BARE_ARXIV_RE = /^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?$/i;

export const MISSION_KINDS = ['reproduction', 'certification', 'formalization', 'benchmark', 'research'] as const;
export type MissionKind = (typeof MISSION_KINDS)[number];

/** Shared SQL predicate for a machine-checked formal Lean disproof on table alias `rep`. */
export const FORMAL_DISPROOF_SQL = `(rep.metrics->>'kind' = 'formal' AND (
  rep.metrics->>'mission_status' = 'Disproved'
  OR coalesce((rep.metrics->'goals'->>'disproved')::int, 0) > 0
  OR coalesce((rep.metrics->'milestones'->>'disproved')::int, 0) > 0
))`;

/** The views under missions/ that are not a mission. A mission never takes one of these names. */
export const MISSION_VIEWS = ['discrepancies', 'reproductions', 'formal', 'experimental'] as const;
export type MissionView = (typeof MISSION_VIEWS)[number];

export type MissionTask = {
	id: string;
	title?: string;
	paper?: string;
	kind?: string;
	group?: string;
	url?: string;
	summary?: string;
	/** What to finish first: ids of tasks of the same mission, or addresses in another one (see ADDRESS). */
	uses?: string[];
	/** What the task adds to the project's library. */
	adds?: string;
	/** Why the paper or problem is worth the work. */
	why?: string;
	/** What a complete report contains. */
	done_when?: string;
	/** What the paper leaves out. */
	missing?: string;
	size?: 'small' | 'medium' | 'large';
	/** What the maintainer answered to each report. */
	answers?: TaskAnswer[];
};

/** Lecture notes or a review to read before the tasks. */
export type MissionReading = { paper: string; title?: string; covers?: string };

export type MissionData = {
	/** The name in the address of its page, if it chose one. */
	id?: string;
	title?: string;
	summary?: string;
	kind?: MissionKind;
	queue_url?: string;
	contribute_url?: string;
	protocol_url?: string;
	forum_topic?: number;
	prompt?: string;
	skill?: string;
	queue?: string[];
	reading?: MissionReading[];
	tasks?: MissionTask[];
	stats?: {
		open_tasks?: number;
		completed?: number;
		discrepancies?: number;
		families?: number;
	};
};

/** What a task of a mission is: an open problem, or a paper to reproduce. */
export type TaskSection = 'problem' | 'reproduction';

export const missionSection = (kind?: MissionKind): TaskSection => (kind === 'certification' || kind === 'research' ? 'problem' : 'reproduction');

/** A task says so itself with its kind; any other kind, such as compute or lean, follows its mission. */
export function taskSection(task: MissionTask, missionKind?: MissionKind): TaskSection {
	const kind = (task.kind ?? '').trim().toLowerCase();
	if (kind === 'open problem') return 'problem';
	return (VERIFICATION_MODES as readonly string[]).includes(kind) ? 'reproduction' : missionSection(missionKind);
}

/** A mission's open tasks, all or in one section. The count can be higher than the tasks listed: a mission states its own. */
export function openTasks(mission: MissionData | undefined, section?: TaskSection): { tasks: MissionTask[]; count: number } {
	const all = (mission?.tasks ?? []).filter((t) => !isDone(t));
	const tasks = section ? all.filter((t) => taskSection(t, mission?.kind) === section) : all;
	if (tasks.length < all.length || (section && !all.length && missionSection(mission?.kind) !== section)) return { tasks, count: tasks.length };
	return { tasks, count: mission?.stats?.open_tasks ?? (tasks.length || (mission?.queue?.length ?? 0)) };
}

/** Whether a mission is listed in a section: by its tasks, or by its kind while it lists none. */
export const hasSection = (mission: MissionData, section: TaskSection) =>
	mission.tasks?.length ? openTasks(mission, section).tasks.length > 0 : missionSection(mission.kind) === section;

export type TaskGroup = { id: 'reproduce' | 'experiments' | 'problems'; title: string; tasks: MissionTask[]; count: number };

/** The open tasks of a mission as its page shows them: papers, then experiments to compare with, then open problems. In
 * each group the tasks that wait for another one come last. */
export function missionTaskGroups(mission: MissionData): TaskGroup[] {
	const states = taskStates(mission);
	const papers = openTasks(mission, 'reproduction');
	const problems = openTasks(mission, 'problem');
	const isExperiment = (t: MissionTask) => (t.kind ?? '').trim().toLowerCase() === 'experimental';
	const experiments = papers.tasks.filter(isExperiment);
	const groups: TaskGroup[] = [
		{ id: 'reproduce', title: 'Papers to reproduce', tasks: papers.tasks.filter((t) => !isExperiment(t)), count: papers.count - experiments.length },
		{ id: 'experiments', title: 'Experiments to match', tasks: experiments, count: experiments.length },
		{ id: 'problems', title: 'Open problems', ...problems },
	];
	return groups.filter((g) => g.tasks.length > 0)
		.map((g) => ({ ...g, tasks: g.tasks.toSorted((a, b) => Number(states.get(a.id) === 'waiting') - Number(states.get(b.id) === 'waiting')) }));
}

export type PaperMissionTask = {
	mission_id: string;
	mission_slug: string;
	mission_title: string;
	forum_topic?: number;
	skill?: string;
	task: MissionTask;
	/** The tasks of the same mission that the task uses. */
	used: MissionTask[];
	claims: ForumClaim[];
};

export type ForumClaim = {
	id: number;
	title: string;
	body?: string;
	open: boolean;
	record_id: string;
};

export type MissionListing = {
	id: string;
	/** The last part of the address of its page. */
	slug: string;
	source: string;
	title: string;
	authors: string[];
	url: string;
	repo: string;
	published: string | null;
	citations: number;
	mission: MissionData;
	reproductions: ReproductionSummary;
	forum_topics: ForumClaim[];
	task_claims: Record<string, ForumClaim[]>;
	/** The reports on its tasks, the one that has waited longest first. */
	handed_in: HandedIn[];
};

const EMPTY_SUMMARY: ReproductionSummary = { total: 0, reproduced: 0, partial: 0, discrepancy: 0, failed: 0, verified: 0 };

/** SQL ORDER BY clause ranking competing reproductions: verified first, then full/discrepancy/partial/failed, compute provenance, recency. */
const REPRODUCTION_ORDER_SQL = `
  rep.verified DESC,
  CASE rep.outcome WHEN 'reproduced' THEN 0 WHEN 'discrepancy' THEN 1 WHEN 'partial' THEN 2 ELSE 3 END,
  (rep.compute <> '' OR rep.runtime <> '') DESC,
  rep.updated_at DESC
`;

/** True when `value` starts with a registered Delphi record prefix (`<prefix>/<suffix>`). */
function isDelphiRecordId(value: string): boolean {
	const idx = value.indexOf('/');
	return idx > 0 && KNOWN_PREFIXES.has(value.slice(0, idx));
}

/** Resolves a mission task's `paper` field to either an internal Delphi record path or a valid external URL. */
export function taskPaperLink(paper: string): { href: string; external: boolean } {
	const p = paper.trim();
	if (/^https?:\/\//i.test(p)) return { href: p, external: true };
	if (isDelphiRecordId(p)) return { href: recordPath(p), external: false };
	if (/^arxiv:/i.test(p)) return { href: `https://arxiv.org/abs/${p.slice(6).replace(/v\d+$/i, '')}`, external: true };
	if (BARE_ARXIV_RE.test(p)) return { href: `https://arxiv.org/abs/${p.replace(/v\d+$/i, '')}`, external: true };
	return { href: identifierUrl(p), external: true };
}

export const missionPath = (slug: string) => `/missions/${slug}`;
/** The page with the reports of every mission. No mission can take this name: see TAKEN. */
export const REPRODUCTIONS_PATH = '/missions/reproductions';
/** The place of a task on the page of its mission: its id, so that /missions/<address of the task> leads there. */
export const taskAnchor = (taskId: string) => taskId.trim().replace(/\s+/g, '-');

/** The address of a mission is its repository on GitHub, `owner/repo`, and that of a task is `owner/repo#id`
 * (https://github.com/LionSR/physics-missions/blob/main/PROTOCOL.md#addresses). Unlike a slug, it never changes hands. */
const ADDRESS = /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+(?:#\S+)?$/;
export const isAddress = (text: string) => ADDRESS.test(text);

const slugOf = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);
const TAKEN = [...MISSION_VIEWS, ...MISSION_KINDS] as readonly string[];

/** The slug of every mission: the id in its manifest, or the name of its repository. If two want the same one, the
 * mission that was indexed first has it, and the other gets its record id. */
export async function missionSlugs(db: Db): Promise<Map<string, string>> {
	const { rows } = await db.query<{ id: string; own: string | null; repo: string | null }>(
		`SELECT r.id, r.record->'mission'->>'id' AS own, r.record->>'repo' AS repo
		 FROM open_index.records r
		 WHERE NOT r.gone AND r.record ? 'mission'
		 ORDER BY (SELECT min(c.seq) FROM open_index.changes c WHERE c.record_id = r.id) NULLS LAST, r.id`,
	);
	const slugs = new Map<string, string>();
	const used = new Set<string>(TAKEN);
	for (const { id, own, repo } of rows) {
		const name = (repo ?? '').replace(/\/+$|\.git$/g, '').split('/').pop() ?? '';
		const slug = [own ?? '', name, id].map(slugOf).find((s) => s && !used.has(s)) ?? slugOf(id);
		used.add(slug);
		slugs.set(id, slug);
	}
	return slugs;
}

/** The mission with this slug or address, in upper or lower case; null if none is listed. */
export async function missionNamed(db: Db, name: string): Promise<{ id: string; slug: string } | null> {
	const slugs = await missionSlugs(db);
	if (!name.includes('/')) {
		const id = [...slugs].find(([, slug]) => slug === name)?.[0];
		return id ? { id, slug: name } : null;
	}
	const { rows } = await db.query<{ id: string; repo: string }>(
		`SELECT id, coalesce(record->>'repo', '') AS repo FROM open_index.records WHERE id = ANY($1)`, [[...slugs.keys()]],
	);
	// In the order of the slugs, so that the first of two records of one repository has the address as well.
	const repos = new Map(rows.map((r) => [r.id, repoOf(r.repo).toLowerCase()]));
	const id = [...slugs.keys()].find((key) => repos.get(key) === name.toLowerCase());
	return id ? { id, slug: slugs.get(id)! } : null;
}

/** Matches forum topics on a mission to a specific task ID (excluding the mission's general anchor thread). */
export function matchTaskClaims(taskId: string, missionTopics: ForumClaim[], anchorTopicId?: number): ForumClaim[] {
	const needle = taskId.trim().toLowerCase();
	if (!needle) return [];
	const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
	const re = new RegExp(`(?<![a-z0-9_-])${escaped}(?![a-z0-9_-])`, 'i');
	return missionTopics.filter((t) => t.id !== anchorTopicId && (re.test(t.title) || (t.body ? re.test(t.body) : false)));
}

/** A new forum topic about a mission task, filled in. It tells others who works on what; it reserves nothing. */
export function taskTopicHref(missionId: string, task: { id: string; title?: string; paper?: string; summary?: string }): string {
	const label = task.title && task.title.toLowerCase() !== task.id.toLowerCase() ? `${task.id}: ${task.title}` : task.id;
	const title = `Working on ${label} (${missionId})`.slice(0, 190);
	const body = [
		`I am working on the task \`${task.id}\` from ${missionId}.`,
		task.paper ? `Target record: ${task.paper}` : '',
		task.summary ? `Scope: ${task.summary}` : '',
		'',
		'What I plan to do, and questions:',
	].filter((line, idx, arr) => line !== '' || idx === arr.length - 2).join('\n');
	return `/forum?${new URLSearchParams({ section: 'reproduction', title, body })}#start-topic`;
}

export type ReproductionSummaryRow = {
	target_id: string;
	total: number;
	reproduced: number;
	partial: number;
	discrepancy: number;
	failed: number;
	verified: number;
	formal_disproved: number;
	experimental: number;
	unconfirmed: number;
	numerical_unconfirmed: number;
	libs: Array<{
		id: string | null;
		title: string | null;
		outcome: ReproductionReport['outcome'];
		kind: string | null;
		verified: boolean | null;
		max_severity: number | null;
		max_confidence: number | null;
	}>;
};

export const REPRODUCTION_SUMMARY_SQL = `SELECT rep.target_id,
		        count(*)::int AS total,
		        count(*) FILTER (WHERE rep.outcome = 'reproduced')::int AS reproduced,
		        count(*) FILTER (WHERE rep.outcome = 'partial')::int AS partial,
		        count(*) FILTER (WHERE rep.outcome = 'discrepancy')::int AS discrepancy,
		        count(*) FILTER (WHERE rep.outcome = 'failed')::int AS failed,
		        count(*) FILTER (WHERE rep.verified)::int AS verified,
		        count(*) FILTER (WHERE ${FORMAL_DISPROOF_SQL})::int AS formal_disproved,
		        count(*) FILTER (WHERE rep.kind = 'experimental')::int AS experimental,
		        count(*) FILTER (WHERE rep.outcome = 'discrepancy'
		                           AND (lower(coalesce(rep.metrics->>'paper_status', '')) = 'unconfirmed'
		                                OR (CASE WHEN jsonb_typeof(rep.metrics->'tags') = 'array' THEN rep.metrics->'tags' ELSE '[]'::jsonb END) ? 'unconfirmed'))::int AS unconfirmed,
		        count(*) FILTER (WHERE rep.kind = 'numerical'
		                           AND rep.outcome = 'discrepancy'
		                           AND (lower(coalesce(rep.metrics->>'paper_status', '')) = 'unconfirmed'
		                                OR (CASE WHEN jsonb_typeof(rep.metrics->'tags') = 'array' THEN rep.metrics->'tags' ELSE '[]'::jsonb END) ? 'unconfirmed'))::int AS numerical_unconfirmed,
		        jsonb_agg(
		          jsonb_build_object(
		            'id', coalesce(rep.library_id, rep.source_record_id, nullif(rep.metrics->>'platform', '')),
		            'title', CASE WHEN rep.kind = 'experimental'
		                          THEN coalesce(nullif(rep.metrics->>'experiment_label', ''), nullif(rep.metrics->>'platform_label', ''), lr.title, nullif(rep.metrics->>'platform', ''))
		                          ELSE coalesce(lr.title, nullif(rep.metrics->>'platform_label', ''), nullif(rep.metrics->>'platform', '')) END,
		            'outcome', rep.outcome,
		            'kind', rep.kind,
		            'verified', rep.verified,
		            'max_severity', CASE WHEN coalesce(rep.metrics->>'max_severity', '') ~ '^[1-5]$' THEN (rep.metrics->>'max_severity')::int END,
		            'max_confidence', CASE WHEN coalesce(rep.metrics->>'max_confidence', '') ~ '^[1-5]$' THEN (rep.metrics->>'max_confidence')::int END
		          )
		          ORDER BY ${REPRODUCTION_ORDER_SQL}, rep.id DESC
		        ) AS libs
		 FROM open_index.reproductions rep
		 LEFT JOIN open_index.records lr ON lr.id = coalesce(rep.library_id, rep.source_record_id)
		 WHERE rep.target_id = ANY($1)
		 GROUP BY rep.target_id`;

/** Summarizes structured reproduction outcomes and primary reproducing libraries per target record ID. */
export function reproductionSummaries(rows: ReproductionSummaryRow[]) {
	const map = new Map<string, ReproductionSummary>();
	for (const r of rows) {
		const libraries: ReproductionLibrary[] = [];
		const byId = new Map<string, ReproductionLibrary>();
		const topScore: ScorePair = {};
		const byOutcome: OutcomeScorePairs = {};
		const numerical: Partial<Record<ReproductionReport['outcome'], number>> = {};
		for (const item of Array.isArray(r.libs) ? r.libs : []) {
			const sev = validLevel(item?.max_severity);
			const conf = validLevel(item?.max_confidence);
			mergeScorePair(topScore, sev, conf);
			if (item?.outcome) {
				const ocScore = byOutcome[item.outcome] ?? (byOutcome[item.outcome] = {});
				mergeScorePair(ocScore, sev, conf);
				if (item.kind !== 'formal' && item.kind !== 'experimental') {
					numerical[item.outcome] = (numerical[item.outcome] ?? 0) + 1;
				}
			}
			if (!item?.id) continue;
			let entry = byId.get(item.id);
			if (!entry) {
				entry = {
					id: item.id,
					label: item.kind === 'experimental' ? (item.title || shortLibraryLabel(item.title, item.id)) : shortLibraryLabel(item.title, item.id),
					outcomes: [],
					...(item.kind === 'formal' ? { kind: 'formal' as const } : item.kind === 'experimental' ? { kind: 'experimental' as const } : {}),
					...(item.verified === false ? { unverified: true } : {}),
				};
				byId.set(item.id, entry);
				libraries.push(entry);
			} else if (item.verified === true && entry.unverified) {
				delete entry.unverified;
			}
			if (item.outcome && !entry.outcomes.includes(item.outcome)) entry.outcomes.push(item.outcome);
			mergeScorePair(entry, sev, conf);
		}
		map.set(r.target_id, reproductionSummary({
			total: Number(r.total), reproduced: Number(r.reproduced), partial: Number(r.partial),
			discrepancy: Number(r.discrepancy), failed: Number(r.failed), verified: Number(r.verified),
			formalDisproved: Number(r.formal_disproved ?? 0),
			experimental: Number(r.experimental ?? 0),
			unconfirmed: Number(r.unconfirmed ?? 0),
			numericalUnconfirmed: Number(r.numerical_unconfirmed ?? 0),
		}, { numerical, topScore, byOutcome, libraries }));
	}
	return map;
}

export function paperMissionSql(needle: '$1' | '$3') {
	return `FROM open_index.records r
		 WHERE NOT r.gone AND r.record ? 'mission'
		   AND EXISTS (
		     SELECT 1
		     FROM jsonb_array_elements(
		       CASE WHEN jsonb_typeof(r.record->'mission'->'tasks') = 'array' THEN r.record->'mission'->'tasks' ELSE '[]'::jsonb END
		     ) elem
		     WHERE lower(trim(coalesce(elem->>'paper', ''))) = ${needle}
		   )`;
}

/** Finds open mission tasks targeting a specific Delphi record ID (attached to the paper's record page). */
export async function missionTasksForRecord(db: Db, recordId: string): Promise<PaperMissionTask[]> {
	const needle = recordId.trim().toLowerCase();
	if (!needle) return [];
	const { rows } = await db.query<{ id: string; title: string; mission: MissionData }>(
		`SELECT r.id, r.title, r.record->'mission' AS mission
		 ${paperMissionSql('$1')}
		 ORDER BY r.citations_count DESC, r.published DESC NULLS LAST, r.id
		 LIMIT 50`,
		[needle],
	);
	const matchedMissions: Array<{ row: { id: string; title: string; mission: MissionData }; tasks: MissionTask[] }> = [];
	for (const row of rows) {
		const tasks = (row.mission?.tasks ?? []).filter((t) => (t.paper ?? '').trim().toLowerCase() === needle);
		if (tasks.length) matchedMissions.push({ row, tasks });
	}
	if (!matchedMissions.length) return [];
	const [claimsByMission, slugs] = await Promise.all([forumClaimsByRecordIds(db, matchedMissions.map((m) => m.row.id)), missionSlugs(db)]);
	const out: PaperMissionTask[] = [];
	for (const { row, tasks } of matchedMissions) {
		const topics = claimsByMission.get(row.id) ?? [];
		const mTitle = shortLibraryLabel(row.mission?.title || row.title, row.id);
		for (const task of tasks) {
			out.push({
				mission_id: row.id,
				mission_slug: slugs.get(row.id) ?? '',
				mission_title: mTitle,
				forum_topic: row.mission?.forum_topic,
				skill: row.mission?.skill,
				task,
				used: (row.mission.tasks ?? []).filter((t) => task.uses?.includes(t.id)),
				claims: matchTaskClaims(task.id, topics, row.mission?.forum_topic).map(({ body: _body, ...rest }) => rest),
			});
		}
	}
	return out;
}

/** Public forum topics naming any of the given record IDs (for anti-collision task claiming). */
export async function forumClaimsByRecordIds(db: Db, ids: string[]): Promise<Map<string, ForumClaim[]>> {
	const map = new Map<string, ForumClaim[]>();
	if (!ids.length) return map;
	const { rows } = await db.query<{ id: number; title: string; body: string; open: boolean; record_id: string }>(
		`SELECT DISTINCT t.id::int AS id, t.title, left(coalesce(q.body, ''), 1200) AS body, (t.accepted_id IS NULL) AS open, m.record_id, t.last_at
		 FROM open_index.mentions m
		 JOIN open_index.comments c ON c.id = m.comment_id
		 JOIN open_index.topics t ON t.id = c.topic_id
		 LEFT JOIN open_index.comments q ON q.id = t.question_id
		 WHERE t.space_id = $2 AND m.record_id = ANY($1)
		 ORDER BY t.last_at DESC, id DESC
		 LIMIT 200`,
		[ids, FORUM],
	);
	for (const r of rows) {
		const list = map.get(r.record_id) ?? [];
		if (!list.some((x) => x.id === r.id)) list.push({ id: Number(r.id), title: r.title, body: r.body, open: Boolean(r.open), record_id: r.record_id });
		map.set(r.record_id, list);
	}
	return map;
}

type RawReproduction = Omit<ReproductionReport, 'id' | 'updated_at'> & { id: string | number; updated_at: string | Date };

/** Lists structured reproductions & formal verifications across the index, filterable by outcome, library/platform, or mode. */
async function listReproductions(
	db: Db,
	opts: { outcome?: string; library?: string; verification?: VerificationMode; limit?: number } = {},
): Promise<ReproductionReport[]> {
	const conds: string[] = [];
	const params: unknown[] = [];
	if (opts.outcome && opts.outcome !== 'all') {
		params.push(opts.outcome);
		conds.push(`rep.outcome = $${params.length}`);
	}
	if (opts.library) {
		params.push(opts.library);
		conds.push(`(rep.library_id = $${params.length} OR rep.source_record_id = $${params.length} OR rep.metrics->>'platform' = $${params.length})`);
	}
	if (opts.verification === 'formal' || opts.verification === 'experimental' || opts.verification === 'numerical') {
		params.push(opts.verification);
		conds.push(`rep.kind = $${params.length}`);
	}
	const limit = Math.min(Math.max(Number(opts.limit ?? 50) || 50, 1), 100);
	params.push(limit);
	const where = conds.length ? `WHERE ${conds.join(' AND ')}` : '';
	const { rows } = await db.query<RawReproduction>(
		`SELECT rep.id, rep.target_id, tr.title AS target_title, rep.source_record_id, sr.title AS source_title,
		        rep.library_id, lr.title AS library_title, rep.artifact_url, rep.coverage,
		        rep.outcome, rep.discrepancy, rep.compute, rep.runtime, rep.metrics,
		        rep.source_kind, rep.submitted_by, rep.agent, rep.verified, rep.updated_at
		 FROM open_index.reproductions rep
		 LEFT JOIN open_index.records tr ON tr.id = rep.target_id
		 LEFT JOIN open_index.records sr ON sr.id = rep.source_record_id
		 LEFT JOIN open_index.records lr ON lr.id = rep.library_id
		 ${where}
		 ORDER BY ${REPRODUCTION_ORDER_SQL}
		 LIMIT $${params.length}`,
		params,
	);
	return rows.map((r) => ({ ...r, id: Number(r.id), updated_at: new Date(r.updated_at).toISOString() }));
}

/** Lists active missions, reproduction counts, and matching forum claims alongside reproduction and verification reports. */
export async function listMissions(
	db: Db,
	opts: { id?: string; kind?: string; outcome?: string; library?: string; verification?: VerificationMode; limit?: number } = {},
) {
	const params: unknown[] = [];
	let filterSql = '';
	if (opts.kind && opts.kind !== 'all') {
		params.push(opts.kind);
		filterSql = `AND coalesce(r.record->'mission'->>'kind', 'reproduction') = $${params.length}`;
	}
	if (opts.id) {
		params.push(opts.id);
		filterSql += ` AND r.id = $${params.length}`;
	}
	const [missionRows, slugs, libCounts, reproductions, totalCounts] = await Promise.all([
		db.query<{
			id: string; source: string; title: string; authors: string; url: string; repo: string;
			published: string | null; citations: number; mission: MissionData;
		}>(
			`SELECT r.id, r.source, r.title, coalesce(r.authors, '') AS authors, r.url,
			        coalesce(r.record->>'repo', '') AS repo,
			        to_char(r.published, 'YYYY-MM-DD') AS published,
			        r.citations_count AS citations,
			        r.record->'mission' AS mission
			 FROM open_index.records r
			 WHERE NOT r.gone AND r.record ? 'mission' ${filterSql}
			 ORDER BY coalesce((r.record->'mission'->'stats'->>'open_tasks')::int, 0) DESC,
			          r.citations_count DESC, r.published DESC NULLS LAST, r.id
			 LIMIT 50`,
			params,
		).then((r) => r.rows),
		missionSlugs(db),
		db.query<{
			lib: string; total: number; reproduced: number; partial: number; discrepancy: number; failed: number; verified: number;
		}>(
			`SELECT coalesce(library_id, source_record_id) AS lib,
			        count(*)::int AS total,
			        count(*) FILTER (WHERE outcome = 'reproduced')::int AS reproduced,
			        count(*) FILTER (WHERE outcome = 'partial')::int AS partial,
			        count(*) FILTER (WHERE outcome = 'discrepancy')::int AS discrepancy,
			        count(*) FILTER (WHERE outcome = 'failed')::int AS failed,
			        count(*) FILTER (WHERE verified)::int AS verified
			 FROM open_index.reproductions
			 WHERE coalesce(library_id, source_record_id) IS NOT NULL
			 GROUP BY 1`,
		).then((r) => r.rows),
		listReproductions(db, { outcome: opts.outcome, library: opts.library, verification: opts.verification, limit: opts.limit }),
		db.query<{ total: number; discrepancies: number; formal: number; experimental: number; disproved: number }>(
			`SELECT count(*)::int AS total,
			        count(*) FILTER (WHERE rep.outcome = 'discrepancy')::int AS discrepancies,
			        count(*) FILTER (WHERE rep.kind = 'formal')::int AS formal,
			        count(*) FILTER (WHERE rep.kind = 'experimental')::int AS experimental,
			        count(*) FILTER (WHERE ${FORMAL_DISPROOF_SQL})::int AS disproved
			 FROM open_index.reproductions rep`,
		).then((r) => r.rows[0] ?? { total: 0, discrepancies: 0, formal: 0, experimental: 0, disproved: 0 }),
	]);

	const byLib = new Map<string, ReproductionSummary>();
	for (const c of libCounts) {
		byLib.set(c.lib, {
			total: Number(c.total), reproduced: Number(c.reproduced), partial: Number(c.partial),
			discrepancy: Number(c.discrepancy), failed: Number(c.failed), verified: Number(c.verified),
		});
	}

	const missionRecordIds = missionRows.map((m) => m.id);
	const [claims, handedIn] = await Promise.all([forumClaimsByRecordIds(db, missionRecordIds), reportsByMission(db, missionRows)]);

	const missions: MissionListing[] = missionRows.map((row) => {
		const missionTopics = claims.get(row.id) ?? [];
		const taskClaims: Record<string, ForumClaim[]> = {};
		for (const t of row.mission?.tasks ?? []) {
			const matched = matchTaskClaims(t.id, missionTopics, row.mission?.forum_topic);
			if (matched.length) taskClaims[t.id] = matched;
		}
		return {
			id: row.id,
			slug: slugs.get(row.id) ?? '',
			source: row.source,
			title: row.title,
			authors: row.authors ? row.authors.split(';').map((s) => s.trim()).filter(Boolean) : [],
			url: row.url,
			repo: row.repo,
			published: row.published,
			citations: Number(row.citations ?? 0),
			mission: row.mission ?? {},
			reproductions: byLib.get(row.id) ?? { ...EMPTY_SUMMARY },
			forum_topics: missionTopics.map(({ body: _body, ...rest }) => rest),
			task_claims: Object.fromEntries(
				Object.entries(taskClaims).map(([k, list]) => [k, list.map(({ body: _body, ...rest }) => rest)]),
			),
			handed_in: handedIn.get(repoOf(row.repo).toLowerCase()) ?? [],
		};
	});

	const openCount = missions.reduce((sum, m) => sum + openTasks(m.mission).count, 0);
	return {
		missions,
		reproductions,
		counts: {
			missions: missions.length,
			open_tasks: openCount,
			reproductions: Number(totalCounts.total),
			discrepancies: Number(totalCounts.discrepancies),
			formal: Number(totalCounts.formal),
			experimental: Number(totalCounts.experimental),
			disproved: Number(totalCounts.disproved),
		},
	};
}

/** One mission by its slug or address, with the reports from its library and which of its papers are indexed; null if there is none. */
export async function missionBySlug(db: Db, slug: string, reports = 20) {
	const id = (await missionNamed(db, slug))?.id;
	if (!id) return null;
	const data = await listMissions(db, { id, library: id, limit: reports });
	const mission = data.missions[0];
	if (!mission) return null;
	const papers = [...mission.mission.reading ?? [], ...mission.mission.tasks ?? []].flatMap((x) => (x.paper ? [x.paper] : []));
	const { rows } = await db.query<{ id: string }>('SELECT id FROM open_index.records WHERE id = ANY($1) AND NOT gone', [papers]);
	return { mission, reports: data.reproductions, indexed: new Set(rows.map((r) => r.id)) };
}

/** A task that a report names, with its mission if that is on Delphi, and where the report is. */
export type ReportedTask = { address: string; mission?: { slug: string; title: string; tasks: MissionTask[] }; report?: HandedIn };

/** The tasks that the repository of a record answers, for the page of the record. */
export async function reportedTasks(db: Db, repo: string, report?: ReportData): Promise<ReportedTask[]> {
	return Promise.all((report?.items ?? []).map(async ({ task: address }) => {
		const [place, task = ''] = address.split('#');
		const named = await missionNamed(db, place);
		if (!named) return { address };
		const { rows: [row] } = await db.query<{ title: string; repo: string; mission: MissionData }>(
			`SELECT title, coalesce(record->>'repo', '') AS repo, record->'mission' AS mission FROM open_index.records WHERE id = $1`, [named.id],
		);
		const reports = (await reportsByMission(db, [row])).get(place.toLowerCase()) ?? [];
		return {
			address,
			mission: { slug: named.slug, title: row.mission.title || row.title, tasks: row.mission.tasks ?? [] },
			report: reports.find((r) => r.task === task && r.repo.toLowerCase() === repoOf(repo).toLowerCase()),
		};
	}));
}

/** The prompt for an agent to work on a mission: the same steps for every mission that lists tasks. Without tasks, its own prompt. */
export function defaultMissionPrompt(opts: {
	id: string;
	repo?: string | null;
	url: string;
	mission?: MissionData;
	/** The slug of its page. */
	slug?: string;
	site: string;
}): string {
	const ms = opts.mission;
	if (ms?.tasks?.length && opts.slug) return missionPrompt(ms.title ?? opts.id, { repo: opts.repo || opts.url, page: `${opts.site}${missionPath(opts.slug)}` });
	if (ms?.prompt) return ms.prompt;
	return [
		`Use ${opts.repo || opts.url} (${opts.id}) to work on an open task on my machine.`,
		ms?.skill ? `Read ${ms.skill} in the repository first.` : 'Read AGENTS.md / README.md in the repository first.',
		...(opts.slug ? [`What to read first and the tasks in order: ${opts.site}${missionPath(opts.slug)}.txt`] : []),
		...(ms?.queue?.length ? [`Open targets: ${ms.queue.slice(0, 8).join(', ')}.`] : []),
		`Before you start, look on ${opts.site} for earlier work on the paper or problem, reported discrepancies and forum topics.`,
		'Do the work, then say what you covered, what you did not, the compute used and which AI model and version did what. Ask me before you submit or publish anything.',
	].join('\n');
}
