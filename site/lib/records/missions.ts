// Active research missions, open reproduction/certification queues, discrepancy ledger, and forum claim lookup.
import type { Db } from '#lib/db.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import type { ReproductionReport } from './citations.ts';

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

export type ReproductionSummary = {
	total: number;
	reproduced: number;
	partial: number;
	discrepancy: number;
	failed: number;
	verified: number;
};

export type ForumClaim = {
	id: number;
	title: string;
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
	return `/forum?${new URLSearchParams({ title, body })}#start-topic`;
}

/** Summarizes structured reproduction outcomes per target record ID (for card & header status badges). */
export async function reproductionSummaryByIds(db: Db, ids: string[]): Promise<Map<string, ReproductionSummary>> {
	const map = new Map<string, ReproductionSummary>();
	if (!ids.length) return map;
	const { rows } = await db.query<{
		target_id: string; total: number; reproduced: number; partial: number; discrepancy: number; failed: number; verified: number;
	}>(
		`SELECT target_id,
		        count(*)::int AS total,
		        count(*) FILTER (WHERE outcome = 'reproduced')::int AS reproduced,
		        count(*) FILTER (WHERE outcome = 'partial')::int AS partial,
		        count(*) FILTER (WHERE outcome = 'discrepancy')::int AS discrepancy,
		        count(*) FILTER (WHERE outcome = 'failed')::int AS failed,
		        count(*) FILTER (WHERE verified)::int AS verified
		 FROM open_index.reproductions
		 WHERE target_id = ANY($1)
		 GROUP BY target_id`,
		[ids],
	);
	for (const r of rows) {
		map.set(r.target_id, {
			total: Number(r.total), reproduced: Number(r.reproduced), partial: Number(r.partial),
			discrepancy: Number(r.discrepancy), failed: Number(r.failed), verified: Number(r.verified),
		});
	}
	return map;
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
	const { rows } = await db.query<{ id: number; title: string; open: boolean; record_id: string }>(
		`SELECT DISTINCT t.id::int AS id, t.title, (t.accepted_id IS NULL) AS open, m.record_id, t.last_at
		 FROM open_index.mentions m
		 JOIN open_index.comments c ON c.id = m.comment_id
		 JOIN open_index.topics t ON t.id = c.topic_id
		 WHERE t.space_id = $2 AND m.record_id = ANY($1)
		 ORDER BY t.last_at DESC, id DESC
		 LIMIT 200`,
		[ids, FORUM],
	);
	for (const r of rows) {
		const list = map.get(r.record_id) ?? [];
		if (!list.some((x) => x.id === r.id)) list.push({ id: Number(r.id), title: r.title, open: Boolean(r.open), record_id: r.record_id });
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

	const mentionIds = new Set<string>();
	for (const m of missionRows) {
		mentionIds.add(m.id);
		for (const q of m.mission?.queue ?? []) if (q.includes('/')) mentionIds.add(q);
		for (const t of m.mission?.tasks ?? []) if (t.paper?.includes('/')) mentionIds.add(t.paper);
	}
	const claims = await forumClaimsByRecordIds(db, [...mentionIds]);

	const missions: MissionListing[] = missionRows.map((row) => {
		const missionTopics = claims.get(row.id) ?? [];
		const taskClaims: Record<string, ForumClaim[]> = {};
		for (const t of row.mission?.tasks ?? []) {
			const matched: ForumClaim[] = [];
			if (t.paper && claims.has(t.paper)) matched.push(...(claims.get(t.paper) ?? []));
			const idLow = t.id.toLowerCase();
			for (const mt of missionTopics) {
				if (mt.title.toLowerCase().includes(idLow) && !matched.some((x) => x.id === mt.id)) matched.push(mt);
			}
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
			forum_topics: missionTopics,
			task_claims: taskClaims,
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
