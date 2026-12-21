// Public figures. Return source-level aggregates only, irrespective of how many records Delphi indexes.
import type { Db } from '#lib/db.ts';

export type CitationCounts = {
	citations: number;
	sameGroup: number;
	external: number;
	citingWorks: number;
	citedWorks: number;
};
export type CitationPair = CitationCounts & { citing: string; cited: string; records: number };
export type CitationNetwork = CitationCounts & { pairs: CitationPair[] };

/** Use one observed source pair per directed work pair, preferring the primary records when available.
 *  Source-filtered searches return individual records, so count those independently for the links. */
export async function citationNetwork(db: Db): Promise<CitationNetwork> {
	const { rows } = await db.query<CitationCounts & { citing: string | null; cited: string | null; records: number | null }>(
		`WITH edges AS (
		   SELECT DISTINCT ON (cited_work_id, citing_work_id)
		          citing_work_id, cited_work_id, citing_source AS citing, split_part(cited_id, '/', 1) AS cited,
		          bool_or(same_group) OVER pair AS same_group, bool_and(citing_id IS NULL) OVER pair AS external
		   FROM open_index.work_citations
		   WHERE eligible
		   WINDOW pair AS (PARTITION BY cited_work_id, citing_work_id)
		   ORDER BY cited_work_id, citing_work_id, (citing_id = citing_work_id) DESC NULLS LAST,
		            (cited_id = cited_work_id) DESC, citing_source, cited_id
		 ), totals AS (
		   SELECT citing, cited, count(*)::int AS citations,
		          count(*) FILTER (WHERE same_group)::int AS "sameGroup",
		          count(*) FILTER (WHERE external)::int AS external,
		          count(DISTINCT citing_work_id)::int AS "citingWorks",
		          count(DISTINCT cited_work_id)::int AS "citedWorks"
		   FROM edges
		   GROUP BY GROUPING SETS ((citing, cited), ())
		 ), matches AS (
		   SELECT citing_source AS citing, split_part(cited_id, '/', 1) AS cited,
		          count(DISTINCT cited_id)::int AS records
		   FROM open_index.citations WHERE eligible GROUP BY 1, 2
		 )
		 SELECT totals.*, matches.records
		 FROM totals LEFT JOIN matches USING (citing, cited)
		 ORDER BY citations DESC, citing, cited`,
	);
	const { citing, cited, records, ...counts } = rows.find((row) => row.citing === null)!;
	return { ...counts, pairs: rows.filter((row): row is CitationPair => row.citing !== null) };
}

const DAYS = 8 * 7;

export type ActivitySeries = {
	source: string;
	weeks: number[];
	days: number[];
};
export type Submissions = {
	until: string;
	published: ActivitySeries[];
	direct: ActivitySeries[];
	undated: number;
	missingDates: string[];
};

type DailyCount = { source: string; age: number; n: number };

/** Weeks and days run oldest to newest, ending the day before the UTC cutoff. */
export function activityBySource(rows: DailyCount[], sources: string[] = []) {
	const counts = new Map(sources.map((source) => [source, Array<number>(DAYS).fill(0)]));
	for (const { source, age, n } of rows) {
		if (!counts.has(source)) counts.set(source, Array(DAYS).fill(0));
		if (age > 0) counts.get(source)![DAYS - age] = n;
	}
	const all = Array<number>(DAYS).fill(0);
	const summarize = (source: string, values: number[]) => {
		const weeks = Array<number>(DAYS / 7).fill(0);
		values.forEach((value, i) => {
			weeks[Math.floor(i / 7)] += value;
		});
		return { source, weeks, days: values.slice(-14) };
	};
	const rowsBySource = [...counts].map(([key, days]) => {
		days.forEach((value, i) => {
			all[i] += value;
		});
		return summarize(key, days);
	});
	rowsBySource.sort(
		(a, b) => b.weeks.at(-1)! - a.weeks.at(-1)! || b.weeks.at(-2)! - a.weeks.at(-2)! || a.source.localeCompare(b.source),
	);
	return [summarize('', all), ...rowsBySource];
}

export type SourceHistory = { source: string; n: number; months: Record<string, number>; undated: number };

/** The sidebar and both tables share one scan. Group on the indexed source and date before formatting
 *  months. Age zero combines all days outside the eight complete weeks within a month. */
export async function sourceHistory(db: Db, until: string) {
	const { rows } = await db.query<DailyCount & { month: string | null }>(
		`WITH dates AS (
		   SELECT source, published, count(*) AS n
		   FROM open_index.records GROUP BY source, published
		 )
		 SELECT source, to_char(published, 'YYYY-MM') AS month,
		        CASE WHEN published >= $1::date - $2::int AND published < $1::date THEN $1::date - published
		             ELSE 0 END AS age, sum(n)::int AS n
		 FROM dates
		 GROUP BY 1, 2, 3`,
		[until, DAYS],
	);
	const bySource = new Map<string, SourceHistory>();
	for (const { source, month, n } of rows) {
		const history: SourceHistory = bySource.get(source) ?? { source, n: 0, months: {}, undated: 0 };
		history.n += n;
		if (month) history.months[month] = (history.months[month] ?? 0) + n;
		else history.undated += n;
		bySource.set(source, history);
	}
	const sources = [...bySource.values()].sort((a, b) => b.n - a.n || a.source.localeCompare(b.source));
	return { until, sources, published: activityBySource(rows.filter((row) => row.month !== null)) };
}

/** Direct submissions are the public link submissions visible on profiles. */
export async function directCounts(db: Db, until: string) {
	return (
		await db.query<DailyCount>(
			`SELECT r.source, $1::date - (s.at AT TIME ZONE 'UTC')::date AS age, count(*)::int AS n
		 FROM open_index.submissions s
		 JOIN open_index.records r ON r.id = s.record_id AND NOT r.gone
		 WHERE s.at >= (($1::date - $2::int)::timestamp AT TIME ZONE 'UTC')
		   AND s.at < ($1::date::timestamp AT TIME ZONE 'UTC')
		 GROUP BY 1, 2`,
			[until, DAYS],
		)
	).rows;
}

export function submissions(
	{ until, sources, published }: Awaited<ReturnType<typeof sourceHistory>>,
	submitted: DailyCount[],
): Submissions {
	const keys = sources.map((row) => row.source);
	return {
		until,
		published,
		direct: activityBySource(submitted, keys),
		undated: sources.reduce((total, row) => total + row.undated, 0),
		missingDates: sources.filter((row) => row.undated === row.n).map((row) => row.source),
	};
}
