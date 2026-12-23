// AI labs and models ranked by how many arXiv papers name them, for every use and research field.
import type { Db } from '#lib/db.ts';
import { modelInfo, providerInfo } from './ai-models-catalog.ts';
import { AI_USE_IDS, type AiUseId } from './ai-uses.ts';

export const RANKING_DAYS = 30;
/** Below this, a share says more about chance than about the choice of researchers. */
export const MIN_PAPERS = 30;
const ROWS_SHOWN = 15;
/** A lab or model with fewer papers, or fewer citing teams, gets no rank. */
const MIN_RANKED = 3;

/** The research fields a reader can pick, each with the search terms that find its papers. */
export const RANKING_FIELDS = [
	{ id: 'all', label: 'All fields', query: '' },
	{ id: 'quant-ph', label: 'Quantum physics', query: 'cat:quant-ph' },
	{ id: 'hep-th', label: 'High energy theory', query: 'cat:hep-th' },
	{ id: 'physics', label: 'Other physics', query: 'cat:physics ANDNOT (cat:quant-ph OR cat:hep-th)' },
	{ id: 'math', label: 'Mathematics', query: 'cat:math' },
	{ id: 'cs', label: 'Computer science', query: 'cat:cs' },
] as const;
export type RankingField = (typeof RANKING_FIELDS)[number]['id'];
export type RankingUse = 'all' | AiUseId;
export type RankingLevel = 'labs' | 'models';

/** Papers that name the same labs, exact models and uses in one field; `recent` is the last 30 days, the others are the 30 days before. */
export type RankingGroup = { recent: boolean; labs: string[]; models: string[]; uses: string[]; division: string; subject: string; n: number };
/** `before` is the number of papers in the 30 days before. */
export type RankingRow = { id: string; name: string; lab: string; n: number; before: number };
export type RankingBoard = { total: number; before: number; rows: RankingRow[] };
export type Ranking = Record<RankingLevel, Record<string, RankingBoard>>;

export const boardKey = (use: RankingUse, field: RankingField) => `${use}/${field}`;

const fieldOf = ({ subject, division }: Pick<RankingGroup, 'subject' | 'division'>) => RANKING_FIELDS.find((f) => f.id === subject || f.id === division)?.id;

/** The range that holds the true share in 95 of 100 samples of this size (Wilson). */
export function shareRange(n: number, total: number): [number, number] {
	const z2 = 1.96 ** 2, p = n / total, scale = 1 + z2 / total;
	const mid = (p + z2 / (2 * total)) / scale;
	const half = (1.96 * Math.sqrt((p * (1 - p)) / total + z2 / (4 * total ** 2))) / scale;
	return [Math.max(0, mid - half), Math.min(1, mid + half)];
}

/** A paper counts once for every lab or model it names. A paper that names no exact model is left out of the ranking of models. */
export function rank(groups: readonly RankingGroup[]): Ranking {
	const ranking: Ranking = { labs: {}, models: {} };
	for (const level of ['labs', 'models'] as const) {
		for (const use of ['all', ...AI_USE_IDS] as const) for (const field of RANKING_FIELDS) {
			const board: RankingBoard = { total: 0, before: 0, rows: [] };
			const rows = new Map<string, RankingRow>();
			for (const group of groups) {
				if (!group[level].length || (use !== 'all' && !group.uses.includes(use)) || (field.id !== 'all' && fieldOf(group) !== field.id)) continue;
				board[group.recent ? 'total' : 'before'] += group.n;
				for (const id of group[level]) {
					if (id === 'other') continue;
					const row = rows.get(id) ?? { id, name: level === 'labs' ? providerInfo(id).name : (modelInfo(id)?.label ?? id), lab: level === 'labs' ? id : (modelInfo(id)?.provider ?? 'other'), n: 0, before: 0 };
					row[group.recent ? 'n' : 'before'] += group.n;
					rows.set(id, row);
				}
			}
			board.rows = [...rows.values()].filter((r) => r.n >= MIN_RANKED).sort((a, b) => b.n - a.n || b.before - a.before || a.id.localeCompare(b.id)).slice(0, ROWS_SHOWN);
			ranking[level][boardKey(use, field.id)] = board;
		}
	}
	return ranking;
}

export async function labRanking(db: Db): Promise<Ranking> {
	const { rows } = await db.query<RankingGroup>(
		`SELECT r.published > current_date - ${RANKING_DAYS} AS recent, r.ai_providers AS labs, coalesce(m.models, '{}') AS models, coalesce(r.ai_uses, '{}') AS uses,
		        coalesce(r.division, '') AS division, coalesce(r.subject, '') AS subject, count(*)::int AS n
		 FROM open_index.record_ai_usage r
		 LEFT JOIN LATERAL (
		   SELECT array_agg(model_id ORDER BY model_id) AS models FROM open_index.record_ai_models
		   WHERE record_id = r.id AND kind = 'model' AND version <> ''
		 ) m ON true
		 WHERE r.source = 'arxiv' AND NOT r.gone AND cardinality(r.ai_providers) > 0 AND r.published > current_date - ${2 * RANKING_DAYS}
		 GROUP BY 1, 2, 3, 4, 5, 6`,
	);
	return rank(rows);
}

export type CitedLab = { id: string; teams: number; month: number; works: number };

/** Labs by the number of teams that cite a paper written by their AI, counted as in `leaderboard`. */
export async function citedLabs(db: Db): Promise<CitedLab[]> {
	return (
		await db.query<CitedLab>(
			`SELECT lab AS id, count(DISTINCT team)::int AS teams, count(DISTINCT team) FILTER (WHERE recent)::int AS month, count(DISTINCT cited_work_id)::int AS works
			 FROM (
			   SELECT unnest(r.ai_providers) AS lab, c.cited_work_id, coalesce(k.authors::text, c.citing_authors, c.citing_work_id) AS team,
			          coalesce(k.published, c.cited_at) > current_date - ${RANKING_DAYS} AS recent
			   FROM open_index.work_citations c
			   JOIN open_index.records r ON r.id = c.cited_id AND r.origin = 'ai-generated' AND NOT r.gone AND NOT r.withdrawn
			   LEFT JOIN open_index.records k ON k.id = c.citing_id
			   WHERE c.eligible AND NOT c.same_group
			 ) cites
			 WHERE lab <> 'other'
			 GROUP BY lab HAVING count(DISTINCT team) >= ${MIN_RANKED} ORDER BY teams DESC, works DESC, lab`,
		)
	).rows;
}
