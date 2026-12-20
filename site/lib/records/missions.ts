// Active research missions, open reproduction/certification queues, discrepancy ledger, and forum claim lookup.
import type { Db } from '#lib/db.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { identifierUrl, recordPath } from '#lib/view.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import type { ReproductionReport } from './citations.ts';

const KNOWN_PREFIXES = new Set(Object.keys(prefixes.prefixes));
const BARE_ARXIV_RE = /^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?$/i;

export const MISSION_KINDS = ['reproduction', 'certification', 'formalization', 'benchmark', 'research'] as const;
export type MissionKind = (typeof MISSION_KINDS)[number];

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

export type ReproductionLibrary = {
	id: string;
	label: string;
	outcomes: ReproductionReport['outcome'][];
	kind?: 'formal' | 'numerical';
};

export type ReproductionSummary = {
	total: number;
	reproduced: number;
	partial: number;
	discrepancy: number;
	failed: number;
	verified: number;
	formalDisproved?: number;
	libraries?: ReproductionLibrary[];
};

export type FormalVerificationInfo = {
	platform: string;
	platformLabel: string;
	missionId?: string;
	missionName?: string;
	missionUrl?: string;
	missionStatus?: string;
	goals?: { proved: number; disproved: number; open: number; total: number };
	milestones?: { completed: number; disproved: number; total: number };
	toolchain?: string;
	mathlibRev?: string;
};

/** Extracts structured formal-verification metadata (e.g. Prove2me Lean 4 missions) from a report's metrics JSON. */
export function formalVerificationInfo(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url'>): FormalVerificationInfo | null {
	const m = rep.metrics as Record<string, unknown> | null | undefined;
	if (!m || m.kind !== 'formal') return null;
	const platform = typeof m.platform === 'string' && m.platform.trim() ? m.platform.trim() : 'formal';
	const platformLabel = typeof m.platform_label === 'string' && m.platform_label.trim()
		? m.platform_label.trim()
		: (platform === 'prove2me' ? 'Prove2me' : platform);
	const rawUrl = typeof m.mission_url === 'string' && /^https?:\/\//i.test(m.mission_url.trim())
		? m.mission_url.trim()
		: (/^https?:\/\//i.test(rep.artifact_url || '') ? rep.artifact_url : undefined);
	const num = (obj: unknown, key: string) => (obj && typeof obj === 'object' ? Number((obj as Record<string, unknown>)[key] ?? 0) : 0);
	const goalsObj = m.goals && typeof m.goals === 'object' ? {
		proved: num(m.goals, 'proved'),
		disproved: num(m.goals, 'disproved'),
		open: num(m.goals, 'open'),
		total: num(m.goals, 'total'),
	} : undefined;
	const msObj = m.milestones && typeof m.milestones === 'object' ? {
		completed: num(m.milestones, 'completed'),
		disproved: num(m.milestones, 'disproved'),
		total: num(m.milestones, 'total'),
	} : undefined;
	return {
		platform,
		platformLabel,
		...(typeof m.mission_id === 'string' && m.mission_id.trim() ? { missionId: m.mission_id.trim() } : {}),
		...(typeof m.mission_name === 'string' && m.mission_name.trim() ? { missionName: m.mission_name.trim() } : {}),
		...(rawUrl ? { missionUrl: rawUrl } : {}),
		...(typeof m.mission_status === 'string' && m.mission_status.trim() ? { missionStatus: m.mission_status.trim() } : {}),
		...(goalsObj && goalsObj.total > 0 ? { goals: goalsObj } : {}),
		...(msObj && msObj.total > 0 ? { milestones: msObj } : {}),
		...(typeof m.toolchain === 'string' && m.toolchain.trim() ? { toolchain: m.toolchain.trim() } : {}),
		...(typeof m.mathlib_rev === 'string' && m.mathlib_rev.trim() ? { mathlibRev: m.mathlib_rev.trim() } : {}),
	};
}

/** True when a formal verification report includes a machine-checked Lean disproof (counterexample). */
export function isFormalDisproof(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url'>): boolean {
	const info = formalVerificationInfo(rep);
	if (!info) return false;
	return info.missionStatus === 'Disproved'
		|| (info.goals?.disproved ?? 0) > 0
		|| (info.milestones?.disproved ?? 0) > 0;
}

/** Summarizes a record's loaded reproduction/verification reports for badges (shared by /r/[prefix]/[suffix]). */
export function summarizeReproductions(reproductions: ReproductionReport[]): ReproductionSummary | undefined {
	if (!reproductions.length) return undefined;
	const libraries: ReproductionLibrary[] = [];
	const byId = new Map<string, ReproductionLibrary>();
	for (const x of reproductions) {
		const formal = formalVerificationInfo(x);
		const lid = x.library_id || x.source_record_id || formal?.platform || '';
		if (!lid) continue;
		let entry = byId.get(lid);
		if (!entry) {
			const label = x.library_id || x.source_record_id
				? shortLibraryLabel(x.library_title || x.source_title, lid)
				: (formal?.platformLabel ?? lid);
			entry = { id: lid, label, outcomes: [], ...(formal ? { kind: 'formal' } : {}) };
			byId.set(lid, entry);
			libraries.push(entry);
		}
		if (!entry.outcomes.includes(x.outcome)) entry.outcomes.push(x.outcome);
	}
	const formalDisproved = reproductions.filter((x) => isFormalDisproof(x)).length;
	return {
		total: reproductions.length,
		reproduced: reproductions.filter((x) => x.outcome === 'reproduced').length,
		partial: reproductions.filter((x) => x.outcome === 'partial').length,
		discrepancy: reproductions.filter((x) => x.outcome === 'discrepancy').length,
		failed: reproductions.filter((x) => x.outcome === 'failed').length,
		verified: reproductions.filter((x) => x.verified).length,
		...(formalDisproved > 0 ? { formalDisproved } : {}),
		...(libraries.length ? { libraries } : {}),
	};
}

export type PaperMissionTask = {
	mission_id: string;
	mission_title: string;
	forum_topic?: number;
	skill?: string;
	task: MissionTask;
	claims: ForumClaim[];
};

export type DiscrepancyEntry = { id?: string; title: string; url?: string };

/** Structured discrepancy entries with direct anchor links (falls back to splitting legacy `rep.discrepancy` text). */
export function discrepancyEntries(rep: Pick<ReproductionReport, 'discrepancy' | 'artifact_url' | 'metrics'>): DiscrepancyEntry[] {
	const raw = (rep.metrics as { discrepancies?: unknown } | null | undefined)?.discrepancies;
	const fallbackUrl = /^https?:\/\//i.test(rep.artifact_url || '') ? rep.artifact_url : undefined;
	if (Array.isArray(raw)) {
		const out: DiscrepancyEntry[] = [];
		for (const item of raw) {
			if (!item || typeof item !== 'object') continue;
			const rec = item as Record<string, unknown>;
			const title = typeof rec.title === 'string' ? rec.title.trim() : '';
			if (!title) continue;
			const id = typeof rec.id === 'string' && rec.id.trim() ? rec.id.trim() : undefined;
			const rawUrl = typeof rec.url === 'string' && /^https?:\/\//i.test(rec.url.trim()) ? rec.url.trim() : undefined;
			out.push({ ...(id ? { id } : {}), title, ...(rawUrl || fallbackUrl ? { url: rawUrl || fallbackUrl } : {}) });
		}
		if (out.length) return out;
	}
	const text = (rep.discrepancy || '').trim();
	if (!text) return [];
	return text.split(/\s*;\s*/).map((part) => part.trim()).filter(Boolean).map((title) => ({
		title,
		...(fallbackUrl ? { url: fallbackUrl } : {}),
	}));
}

/** Compact display name for a reproducing library/repository (e.g. "gaussianx: Variational ..." -> "gaussianx"). */
export function shortLibraryLabel(title: string | null | undefined, id: string | null | undefined): string {
	const raw = (title || '').trim();
	if (raw) {
		const colon = raw.indexOf(':');
		return colon > 0 && colon <= 40 ? raw.slice(0, colon).trim() : raw.slice(0, 40);
	}
	const fallback = (id || '').trim();
	if (fallback.startsWith('github/')) return fallback.slice(7).split('__').slice(1).join('__') || fallback.slice(7);
	return fallback;
}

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

/** Summarizes structured reproduction outcomes and primary reproducing libraries per target record ID (for card & header badges). */
export async function reproductionSummaryByIds(db: Db, ids: string[]): Promise<Map<string, ReproductionSummary>> {
	const map = new Map<string, ReproductionSummary>();
	if (!ids.length) return map;
	const { rows } = await db.query<{
		target_id: string; total: number; reproduced: number; partial: number; discrepancy: number; failed: number; verified: number;
		formal_disproved: number;
		libs: Array<{ id: string | null; title: string | null; outcome: ReproductionReport['outcome']; kind: string | null }>;
	}>(
		`SELECT rep.target_id,
		        count(*)::int AS total,
		        count(*) FILTER (WHERE rep.outcome = 'reproduced')::int AS reproduced,
		        count(*) FILTER (WHERE rep.outcome = 'partial')::int AS partial,
		        count(*) FILTER (WHERE rep.outcome = 'discrepancy')::int AS discrepancy,
		        count(*) FILTER (WHERE rep.outcome = 'failed')::int AS failed,
		        count(*) FILTER (WHERE rep.verified)::int AS verified,
		        count(*) FILTER (WHERE rep.metrics->>'kind' = 'formal' AND (
		          rep.metrics->>'mission_status' = 'Disproved'
		          OR coalesce((rep.metrics->'goals'->>'disproved')::int, 0) > 0
		          OR coalesce((rep.metrics->'milestones'->>'disproved')::int, 0) > 0
		        ))::int AS formal_disproved,
		        jsonb_agg(
		          jsonb_build_object(
		            'id', coalesce(rep.library_id, rep.source_record_id, nullif(rep.metrics->>'platform', '')),
		            'title', coalesce(lr.title, nullif(rep.metrics->>'platform_label', ''), nullif(rep.metrics->>'platform', '')),
		            'outcome', rep.outcome,
		            'kind', nullif(rep.metrics->>'kind', '')
		          )
		          ORDER BY ${REPRODUCTION_ORDER_SQL}, rep.id DESC
		        ) AS libs
		 FROM open_index.reproductions rep
		 LEFT JOIN open_index.records lr ON lr.id = coalesce(rep.library_id, rep.source_record_id)
		 WHERE rep.target_id = ANY($1)
		 GROUP BY rep.target_id`,
		[ids],
	);
	for (const r of rows) {
		const libraries: ReproductionLibrary[] = [];
		const byId = new Map<string, ReproductionLibrary>();
		for (const item of Array.isArray(r.libs) ? r.libs : []) {
			if (!item?.id) continue;
			let entry = byId.get(item.id);
			if (!entry) {
				entry = {
					id: item.id,
					label: shortLibraryLabel(item.title, item.id),
					outcomes: [],
					...(item.kind === 'formal' ? { kind: 'formal' } : {}),
				};
				byId.set(item.id, entry);
				libraries.push(entry);
			}
			if (item.outcome && !entry.outcomes.includes(item.outcome)) entry.outcomes.push(item.outcome);
		}
		const formalDisproved = Number(r.formal_disproved ?? 0);
		map.set(r.target_id, {
			total: Number(r.total), reproduced: Number(r.reproduced), partial: Number(r.partial),
			discrepancy: Number(r.discrepancy), failed: Number(r.failed), verified: Number(r.verified),
			...(formalDisproved > 0 ? { formalDisproved } : {}),
			...(libraries.length ? { libraries } : {}),
		});
	}
	return map;
}

/** Finds open mission tasks targeting a specific Delphi record ID (attached to the paper's record page). */
export async function missionTasksForRecord(db: Db, recordId: string): Promise<PaperMissionTask[]> {
	const needle = recordId.trim().toLowerCase();
	if (!needle) return [];
	const { rows } = await db.query<{ id: string; title: string; mission: MissionData }>(
		`SELECT r.id, r.title, r.record->'mission' AS mission
		 FROM open_index.records r
		 WHERE NOT r.gone AND r.record ? 'mission'
		   AND EXISTS (
		     SELECT 1
		     FROM jsonb_array_elements(
		       CASE WHEN jsonb_typeof(r.record->'mission'->'tasks') = 'array' THEN r.record->'mission'->'tasks' ELSE '[]'::jsonb END
		     ) elem
		     WHERE lower(trim(coalesce(elem->>'paper', ''))) = $1
		   )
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

/** Returns the subset of record IDs that declare an active mission (avoids inflating COMPACT search JSON). */
export async function missionIdsIn(db: Db, ids: string[]): Promise<Set<string>> {
	if (!ids.length) return new Set();
	const { rows } = await db.query<{ id: string }>(
		`SELECT id FROM open_index.records WHERE id = ANY($1) AND record ? 'mission'`,
		[ids],
	);
	return new Set(rows.map((r) => r.id));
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
		 LEFT JOIN open_index.comments q ON q.topic_id = t.id AND q.parent_id IS NULL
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

/** Lists structured reproductions & discrepancies across the index, filterable by outcome or library. */
export async function listReproductions(
	db: Db,
	opts: { outcome?: string; library?: string; limit?: number } = {},
): Promise<ReproductionReport[]> {
	const conds: string[] = [];
	const params: unknown[] = [];
	if (opts.outcome && opts.outcome !== 'all') {
		params.push(opts.outcome);
		conds.push(`rep.outcome = $${params.length}`);
	}
	if (opts.library) {
		params.push(opts.library);
		conds.push(`(rep.library_id = $${params.length} OR rep.source_record_id = $${params.length})`);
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

/** Lists active missions, reproduction counts, and matching forum claims alongside the discrepancy/reproduction ledger. */
export async function listMissions(
	db: Db,
	opts: { kind?: string; outcome?: string; library?: string; limit?: number } = {},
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
		listReproductions(db, { outcome: opts.outcome, library: opts.library, limit: opts.limit }),
		db.query<{ total: number; discrepancies: number }>(
			`SELECT count(*)::int AS total, count(*) FILTER (WHERE outcome = 'discrepancy')::int AS discrepancies
			 FROM open_index.reproductions`,
		).then((r) => r.rows[0] ?? { total: 0, discrepancies: 0 }),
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
		},
	};
}
