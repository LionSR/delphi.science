// Active research missions, open reproduction/certification tasks, verification reports, and forum claim lookup.
import type { Db } from '#lib/db.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { identifierUrl, recordPath } from '#lib/view.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import type { ReproductionReport } from './citations.ts';
import {
	mergeScorePair,
	shortLibraryLabel,
	validLevel,
	type ReproductionLibrary,
	type ReproductionSummary,
	type VerificationMode,
} from './mission-verification.ts';

export {
	CONFIDENCE_MEANING,
	EXPERIMENTAL_PLATFORMS,
	EXPERIMENTAL_SCOPES,
	SEVERITY_MEANING,
	VERIFICATION_MODES,
	discrepancyEntries,
	experimentalRealizationInfo,
	formalVerificationInfo,
	formatFormalizationLink,
	isFormalDisproof,
	reproBadges,
	reproductionPaperStatus,
	reproductionScores,
	scoreCode,
	scoreMeaning,
	shortLibraryLabel,
	summarizeReproductions,
	verificationOf,
	type DiscrepancyEntry,
	type ExperimentalPlatform,
	type ExperimentalRealizationInfo,
	type ExperimentalScale,
	type ExperimentalScope,
	type FormalVerificationInfo,
	type ReproductionBadgePill,
	type ReproductionLibrary,
	type ReproductionSummary,
	type VerificationDetail,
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

export type MissionTask = {
	id: string;
	title?: string;
	paper?: string;
	kind?: string;
	group?: string;
	url?: string;
	summary?: string;
};

export type MissionData = {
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
	tasks?: MissionTask[];
	stats?: {
		open_tasks?: number;
		completed?: number;
		discrepancies?: number;
		families?: number;
	};
};

export type PaperMissionTask = {
	mission_id: string;
	mission_title: string;
	forum_topic?: number;
	skill?: string;
	task: MissionTask;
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
};

const EMPTY_SUMMARY: ReproductionSummary = { total: 0, reproduced: 0, partial: 0, discrepancy: 0, failed: 0, verified: 0 };

/** SQL ORDER BY clause ranking competing reproductions: verified first, then full/discrepancy/partial/failed, compute provenance, recency. */
export const REPRODUCTION_ORDER_SQL = `
  rep.verified DESC,
  CASE rep.outcome WHEN 'reproduced' THEN 0 WHEN 'discrepancy' THEN 1 WHEN 'partial' THEN 2 ELSE 3 END,
  (rep.compute <> '' OR rep.runtime <> '') DESC,
  rep.updated_at DESC
`;

/** True when `value` starts with a registered Delphi record prefix (`<prefix>/<suffix>`). */
export function isDelphiRecordId(value: string): boolean {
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

/** Matches forum topics on a mission to a specific task ID (excluding the mission's general anchor thread). */
export function matchTaskClaims(taskId: string, missionTopics: ForumClaim[], anchorTopicId?: number): ForumClaim[] {
	const needle = taskId.trim().toLowerCase();
	if (!needle) return [];
	const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
	const re = new RegExp(`(?<![a-z0-9_-])${escaped}(?![a-z0-9_-])`, 'i');
	return missionTopics.filter((t) => t.id !== anchorTopicId && (re.test(t.title) || (t.body ? re.test(t.body) : false)));
}

/** Builds a pre-filled /forum URL so a contributor can publicly claim or discuss a mission task before running compute. */
export function claimTaskHref(missionId: string, task: { id: string; title?: string; paper?: string; summary?: string }): string {
	const label = task.title && task.title.toLowerCase() !== task.id.toLowerCase() ? `${task.id}: ${task.title}` : task.id;
	const title = `Working on ${label} (${missionId})`.slice(0, 190);
	const body = [
		`Claiming / coordinating work on mission task \`${task.id}\` from ${missionId}.`,
		task.paper ? `Target record: ${task.paper}` : '',
		task.summary ? `Scope: ${task.summary}` : '',
		'',
		'Planned setup / compute / questions:',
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
		const topScore: { maxSeverity?: number; maxConfidence?: number } = {};
		const byOutcome: Partial<Record<ReproductionReport['outcome'], { maxSeverity?: number; maxConfidence?: number }>> = {};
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
		const formalDisproved = Number(r.formal_disproved ?? 0);
		const experimental = Number(r.experimental ?? 0);
		const outcomeScores: NonNullable<ReproductionSummary['outcomeScores']> = {};
		for (const [oc, pair] of Object.entries(byOutcome) as Array<[ReproductionReport['outcome'], { maxSeverity?: number; maxConfidence?: number }]>) {
			if (pair.maxSeverity !== undefined || pair.maxConfidence !== undefined) {
				outcomeScores[oc] = {
					...(pair.maxSeverity !== undefined ? { severity: pair.maxSeverity } : {}),
					...(pair.maxConfidence !== undefined ? { confidence: pair.maxConfidence } : {}),
				};
			}
		}
		const unc = Number(r.unconfirmed ?? 0);
		const numUnc = Number(r.numerical_unconfirmed ?? 0);
		map.set(r.target_id, {
			total: Number(r.total), reproduced: Number(r.reproduced), partial: Number(r.partial),
			discrepancy: Number(r.discrepancy), failed: Number(r.failed), verified: Number(r.verified),
			...(formalDisproved > 0 ? { formalDisproved } : {}),
			...(experimental > 0 ? { experimental } : {}),
			...(unc > 0 ? { unconfirmed: unc } : {}),
			...(Object.keys(numerical).length ? { numerical } : {}),
			...(numUnc > 0 ? { numericalUnconfirmed: numUnc } : {}),
			...(topScore.maxSeverity !== undefined ? { maxSeverity: topScore.maxSeverity } : {}),
			...(topScore.maxConfidence !== undefined ? { maxConfidence: topScore.maxConfidence } : {}),
			...(Object.keys(outcomeScores).length ? { outcomeScores } : {}),
			...(libraries.length ? { libraries } : {}),
		});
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
	const claimsByMission = await forumClaimsByRecordIds(db, matchedMissions.map((m) => m.row.id));
	const out: PaperMissionTask[] = [];
	for (const { row, tasks } of matchedMissions) {
		const topics = claimsByMission.get(row.id) ?? [];
		const mTitle = shortLibraryLabel(row.mission?.title || row.title, row.id);
		for (const task of tasks) {
			out.push({
				mission_id: row.id,
				mission_title: mTitle,
				forum_topic: row.mission?.forum_topic,
				skill: row.mission?.skill,
				task,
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
export async function listReproductions(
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
	opts: { kind?: string; outcome?: string; library?: string; verification?: VerificationMode; limit?: number } = {},
) {
	const params: unknown[] = [];
	let kindSql = '';
	if (opts.kind && opts.kind !== 'all') {
		params.push(opts.kind);
		kindSql = `AND coalesce(r.record->'mission'->>'kind', 'reproduction') = $${params.length}`;
	}
	const [missionRows, libCounts, reproductions, totalCounts] = await Promise.all([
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
			 WHERE NOT r.gone AND r.record ? 'mission' ${kindSql}
			 ORDER BY coalesce((r.record->'mission'->'stats'->>'open_tasks')::int, 0) DESC,
			          r.citations_count DESC, r.published DESC NULLS LAST, r.id
			 LIMIT 50`,
			params,
		).then((r) => r.rows),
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
	const claims = await forumClaimsByRecordIds(db, missionRecordIds);

	const missions: MissionListing[] = missionRows.map((row) => {
		const missionTopics = claims.get(row.id) ?? [];
		const taskClaims: Record<string, ForumClaim[]> = {};
		for (const t of row.mission?.tasks ?? []) {
			const matched = matchTaskClaims(t.id, missionTopics, row.mission?.forum_topic);
			if (matched.length) taskClaims[t.id] = matched;
		}
		return {
			id: row.id,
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
		};
	});

	const openTasks = missions.reduce((sum, m) => sum + (m.mission.stats?.open_tasks ?? m.mission.tasks?.length ?? m.mission.queue?.length ?? 0), 0);
	return {
		missions,
		reproductions,
		counts: {
			missions: missions.length,
			open_tasks: openTasks,
			reproductions: Number(totalCounts.total),
			discrepancies: Number(totalCounts.discrepancies),
			formal: Number(totalCounts.formal),
			experimental: Number(totalCounts.experimental),
			disproved: Number(totalCounts.disproved),
		},
	};
}

/** Shared default agent runner prompt for a mission repository (/missions and /r/<id>). */
export function defaultMissionPrompt(opts: {
	id: string;
	repo?: string | null;
	url: string;
	mission?: MissionData;
	site: string;
}): string {
	const ms = opts.mission;
	if (ms?.prompt) return ms.prompt;
	return [
		`Use ${opts.repo || opts.url} (${opts.id}) to work on an open task on my machine.`,
		ms?.skill ? `Read ${ms.skill} in the repository first.` : 'Read AGENTS.md / README.md in the repository first.',
		...(ms?.queue?.length ? [`Open targets: ${ms.queue.slice(0, 8).join(', ')}.`] : []),
		`Before running compute, check ${opts.site}/missions (or Delphi CLI / MCP) for existing forum claims, partial reproductions, and known discrepancies.`,
		'Run the calculation or formalization, open a PR (or APP release), and submit coverage, compute, runtime, and any discrepancies back to Delphi.',
	].join('\n');
}
