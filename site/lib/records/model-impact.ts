import { hIndex } from './authors.ts';
import { AI_RESEARCH_SOURCE_LIST, citedByAiSql } from './citations.ts';

export type ImpactLevel = 'families' | 'versions' | 'providers' | 'tools';
export type ImpactCounts = {
	h: number;
	citations: number;
	cited: number;
	// Enough evidence for both sides of the h threshold. Never send a whole citation graph to the browser.
	boundary: { id: string; n: number }[];
	// Citations of the most cited works, for the chart.
	top: number[];
};
export type ImpactRow = { id: string; works: number; all: ImpactCounts; independent: ImpactCounts };
export type ModelImpact = Record<ImpactLevel, ImpactRow[]>;
type Work = { id: string; all: number; independent: number };
export type Credit = { work: Work } & Record<ImpactLevel, string[]>;

// Same eligible, directed work pairs and AI works as the author directory.
// If any eligible edge between the two works is marked same-group, the pair is not independent.
export const impactSources = [...AI_RESEARCH_SOURCE_LIST];
export const impactCte = (sourceParam: string) => `pairs AS (
	SELECT cited_work_id, citing_work_id, bool_or(same_group) AS same_group
	FROM open_index.work_citations wc
	WHERE eligible AND ${citedByAiSql('wc', sourceParam)}
	GROUP BY 1, 2
), impact AS (
	SELECT cited_work_id, count(*)::int AS citations,
	       count(*) FILTER (WHERE NOT same_group)::int AS independent
	FROM pairs GROUP BY 1
)`;

function score(works: Work[], scope: 'all' | 'independent'): ImpactCounts {
	const ranked = works.map((w) => ({ id: w.id, n: w[scope] })).sort((a, b) => b.n - a.n || a.id.localeCompare(b.id));
	const h = hIndex(ranked.map((w) => w.n));
	return {
		h,
		citations: ranked.reduce((s, w) => s + w.n, 0),
		cited: ranked.filter((w) => w.n > 0).length,
		boundary: ranked.slice(0, h + 1),
		top: ranked.slice(0, 64).map((w) => w.n).filter((n) => n > 0),
	};
}

/** Give each declared model full coauthor credit for a work. A second version of the same
 * family or another registration of the work cannot give that family extra credit. */
export function modelImpact(records: Credit[]): ModelImpact {
	function rank(level: ImpactLevel): ImpactRow[] {
		const groups = new Map<string, Map<string, Work>>();
		for (const record of records) {
			for (const id of record[level]) {
				const works = groups.get(id) ?? new Map<string, Work>();
				works.set(record.work.id, record.work);
				groups.set(id, works);
			}
		}
		return [...groups].map(([id, entries]) => {
			const works = [...entries.values()];
			return { id, works: works.length, all: score(works, 'all'), independent: score(works, 'independent') };
		});
	}
	return { families: rank('families'), versions: rank('versions'), providers: rank('providers'), tools: rank('tools') };
}
