// Search for the open index: arXiv-style queries compiled to parameterized Postgres.
// Text terms rank by ts_rank_cd, by a match in the title or author names, and by how much the work is cited and
// discussed (keywordScores() below); with an embedding, keyword and vector ranks merge by reciprocal-rank fusion.
import stances from './stances.json' with { type: 'json' };
import type { Db } from '#lib/db.ts';
import { QueryError } from '#lib/errors.ts';
import { pageInfo, pageSize, pageStart, type PageRequest } from '#lib/paging.ts';
import { idPath, truncate } from '#lib/view.ts';
import { CARD_AUTHOR_LIMIT } from './authors.ts';
import { recordCitationFields } from './citations.ts';
import { recordWorkOf, toApiWork, type ApiRecordWork } from './work-group.ts';
import { FILTER_COUNTS, groupedCount } from './filter-counts.ts';
import {
	compile,
	Compiler,
	FIELDS,
	FILTER_FLAGS,
	IS_FLAGS,
	OPERATORS,
	parse,
	parseTimeSpan,
	PROBLEM_FILTER,
	ProblemCompiler,
	PROBLEMS,
	QUERY_FIELDS,
	QUERY_GUIDE,
	QUERY_HELP,
	SOLVED_IN_FORUM,
	SORT_HELP,
	SORTS,
	spanCutoffDate,
	TIME_SPAN_BY_KEY,
	TIME_SPANS,
	timeSpanLabel,
	type Leaf,
	type TimeSpan,
} from './query-compiler.ts';

export {
	compile,
	Compiler,
	FIELDS,
	OPERATORS,
	parse,
	parseTimeSpan,
	PROBLEM_FILTER,
	ProblemCompiler,
	PROBLEMS,
	QUERY_FIELDS,
	QUERY_GUIDE,
	QUERY_HELP,
	SORT_HELP,
	SORTS,
	spanCutoffDate,
	TIME_SPAN_BY_KEY,
	TIME_SPANS,
	timeSpanLabel,
	type Leaf,
	type TimeSpan,
};

/** Search's page size (lib/paging.ts). */
export const SEARCH_PAGE = pageSize('Results', 100, 20);
const COMPACT = ['id', 'source', 'title', 'authors', 'url', 'pdf', 'repo', 'published', 'subject', 'division', 'category', 'origin',
	'agent_ready', 'formalized', 'verified', 'withdrawn', 'disputed', 'priority_disputed', 'problem', 'family', 'ai_models', 'ai_providers', 'ai_model_ids', 'ai_disclosure', 'languages', 'code_tools', 'stars', 'score', 'reactions', 'comments', 'reviews', 'citations', 'mentions', 'discussed'];

const LIVE_FIELDS = `jsonb_build_object('score', r.score, 'reactions', r.reactions, 'comments', r.comments_count, 'reviews', r.reviews_count, 'citations', r.citations_count, 'mentions', r.mentions_count, 'discussed', r.discussed, 'disputed', r.disputed)
	|| CASE WHEN r.discussed > 0 AND EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d WHERE d->>'stance' = 'priority') THEN '{"priority_disputed":true}'::jsonb ELSE '{}'::jsonb END
	|| CASE WHEN r.stars > 0 THEN jsonb_build_object('stars', r.stars) ELSE '{}'::jsonb END
	|| CASE WHEN cardinality(r.ai_providers) > 0 THEN jsonb_build_object('ai_providers', to_jsonb(r.ai_providers)) ELSE '{}'::jsonb END
	|| CASE WHEN cardinality(r.languages) > 0 THEN jsonb_build_object('languages', to_jsonb(r.languages)) ELSE '{}'::jsonb END
	|| CASE WHEN cardinality(r.code_tools) > 0 THEN jsonb_build_object('code_tools', to_jsonb(r.code_tools)) ELSE '{}'::jsonb END
	|| CASE WHEN r.ai_disclosure <> '' THEN jsonb_build_object('ai_disclosure', to_jsonb(r.ai_disclosure))
	        WHEN cardinality(r.ai_providers) > 0 THEN jsonb_build_object('ai_disclosure', to_jsonb('declared'::text))
	        ELSE '{}'::jsonb END`;

// Merge the small live fields before copying the full document. A positive
// star count overwrites the stored value. Only a public solution needs to
// read the problem field again.
export const SERVED = `(CASE WHEN r.stars > 0 THEN r.record ELSE r.record - 'stars' END) || (
	${LIVE_FIELDS}
	|| CASE WHEN ${SOLVED_IN_FORUM} AND r.record ? 'problem' THEN jsonb_build_object('problem', r.record->'problem' || jsonb_build_object('status', 'solved')) ELSE '{}'::jsonb END
	|| CASE WHEN r.external_citations IS NOT NULL THEN jsonb_build_object('external_citations', r.external_citations) ELSE '{}'::jsonb END
)`;

const SUMMARY_LIMIT = 240;

// Project the stored JSON once before merging live fields. Only compact() decides
// where a summary ends. One extra Unicode character preserves its truncation test.
function listRecord(feed: boolean) {
	const omit = new Set(feed ? ['stars', 'pdf', 'division', 'agent_ready', 'family'] : ['stars']);
	const keys = COMPACT.filter((key) => !omit.has(key));
	if (!feed) keys.push('summary');
	const problem = feed
		? `jsonb_strip_nulls(jsonb_build_object('status', field.value->'status', 'claimed_solved', field.value->'claimed_solved'))`
		: 'field.value';
	const preview = feed
		? `WHEN field.key = 'authors' AND jsonb_typeof(field.value) = 'array'
		     THEN jsonb_path_query_array(field.value, '$[0 to ${CARD_AUTHOR_LIMIT - 1}]')`
		: `WHEN field.key = 'summary' AND jsonb_typeof(field.value) = 'string'
		     THEN to_jsonb(left(field.value #>> '{}', ${SUMMARY_LIMIT + 1}))`;
	return `(SELECT coalesce(jsonb_object_agg(field.key, CASE
			WHEN field.key = 'problem' THEN ${problem} || CASE WHEN ${SOLVED_IN_FORUM} THEN '{"status":"solved"}'::jsonb ELSE '{}'::jsonb END
			${preview}
			ELSE field.value END), '{}'::jsonb)
		FROM jsonb_each(r.record) field
		WHERE field.key = ANY (ARRAY[${keys.map((key) => `'${key}'`).join(', ')}]::text[])
		AND field.value <> 'null'::jsonb AND field.value <> '""'::jsonb
		AND field.value <> 'false'::jsonb AND field.value <> '[]'::jsonb) || ${LIVE_FIELDS}`;
}

export const COMPACT_SERVED = listRecord(false);
const FEED_SERVED = listRecord(true);

// For scanning a list, leave abstracts, long bylines, problem statements and discussions in get.
// The indexed columns supply these fields without decompressing the stored JSON document.
const BRIEF_SERVED = `jsonb_strip_nulls(jsonb_build_object(
	'id', r.id, 'source', r.source, 'title', r.title, 'url', r.url, 'published', r.published,
	'subject', nullif(r.subject, ''), 'origin', nullif(r.origin, ''),
	'score', r.score, 'citations', r.citations_count, 'discussed', r.discussed, 'stars', nullif(r.stars, 0),
	'withdrawn', nullif(r.withdrawn, false), 'gone', nullif(r.gone, false), 'disputed', nullif(r.disputed, false),
	'verified', nullif(r.verified, false), 'formalized', nullif(r.formalized, false)))`;

// ---- Running ----

export function compact(rec: Record<string, unknown>) {
	const out: Record<string, unknown> = {};
	for (const k of COMPACT) {
		const v = rec[k];
		if (v !== undefined && v !== null && v !== '' && v !== false && !(Array.isArray(v) && v.length === 0)) out[k] = v;
	}
	if (typeof rec.summary === 'string' && rec.summary) out.summary = truncate(rec.summary, SUMMARY_LIMIT);
	return out;
}

export interface SearchOptions extends PageRequest {
	sort?: string;
	span?: string;
	fields?: 'brief' | 'compact' | 'full';
	forFeed?: true; // Internal HTML cards only. REST and MCP keep complete compact bylines and problems.
	embedding?: number[]; // the query's embedding, for hybrid ranking
}

// When a discussion link d was posted: its own date, else the day it was attached.
const LINK_DATE = "coalesce(nullif(d->>'date', ''), d->>'added')";
// A link d that counts like an upvote. Stance names are inlined as SQL literals, so they must be plain words.
if (!stances.upvoting.every((s) => /^[a-z]+$/.test(s))) throw new Error('stances.json: every stance is a lowercase word');
const UPVOTE = `(${stances.unlabelled_upvotes ? "d->>'stance' IS NULL OR " : ''}d->>'stance' IN (${stances.upvoting.map((s) => `'${s}'`).join(', ')}))`;

// Rank only the keys needed for this page. Fetch the record JSON after pagination.
const RANK_ORDER = 'points DESC, published DESC NULLS LAST, id';
type Ranked = (where: string, limit: string, offset: string, from: string) => string;

// Votes can be negative, so merge the zero-point records between positive and negative scores.
const recent =
	(days: number): Ranked =>
	(where, limit, offset, from) => `
		WITH hot AS (
			SELECT id, sum(points)::int AS points FROM (
				SELECT v.record_id AS id, v.value AS points FROM open_index.votes v WHERE v.at > now() - interval '${days} days'
				UNION ALL
				SELECT r.id, (SELECT count(*) FROM jsonb_array_elements(r.record->'discussion') d
					WHERE ${LINK_DATE}::date > current_date - ${days}
					AND ${UPVOTE})::int
				FROM open_index.records r WHERE r.discussed > 0
			) x GROUP BY id HAVING sum(points) <> 0),
		cand AS (
			(SELECT r.id, r.published, h.points FROM ${from} r JOIN hot h ON h.id = r.id WHERE ${where}
			 ORDER BY ${RANK_ORDER} LIMIT ${limit} + ${offset})
			UNION ALL
			(SELECT r.id, r.published, 0 FROM ${from} r WHERE ${where} AND NOT EXISTS (SELECT 1 FROM hot WHERE hot.id = r.id)
			 ORDER BY r.published DESC NULLS LAST, r.id LIMIT ${limit} + ${offset}))
		SELECT * FROM cand ORDER BY ${RANK_ORDER} LIMIT ${limit} OFFSET ${offset}`;

// Read positive counts from the partial index. If they fill the page, the second LIMIT is zero.
// Otherwise we can skip all positive IDs in the publication index without fetching skipped rows.
// The outer LIMIT tells the planner how few keys will reach the join despite the computed limits.
const byColumn =
	(col: string): Ranked =>
	(where, limit, offset, from) => `
		WITH positive AS (
			SELECT r.id, r.published, r.${col} AS points FROM ${from} r WHERE r.${col} > 0 AND ${where}
			ORDER BY ${RANK_ORDER} LIMIT ${limit} + ${offset})
		(SELECT * FROM positive ORDER BY ${RANK_ORDER} LIMIT ${limit} OFFSET ${offset})
		UNION ALL
		(SELECT r.id, r.published, 0 FROM ${from} r WHERE ${where} AND r.id NOT IN (SELECT id FROM positive)
		 ORDER BY r.published DESC NULLS LAST, r.id
		 LIMIT (SELECT least(${limit}, ${limit} + ${offset} - count(*)) FROM positive)
		 OFFSET (SELECT greatest(0, ${offset} - count(*)) FROM positive))
		LIMIT ${limit}`;

// The problems with the record columns that these orders need. OFFSET 0 makes the planner join the problems first.
// Without it, it walks an index of all records in order and looks for problems, past 160,000 records for some pages.
const PROBLEM_RECORDS = `(SELECT p.*, r.title, r.score, r.upvoting, r.stars, r.mentions_count, r.responded
	FROM ${PROBLEMS} p JOIN open_index.records r ON r.id = p.id OFFSET 0)`;
const DATE_ORDERS = ['newest', 'oldest', 'relevance', 'day', 'week', 'month']; // These need no column but id and published.

const RANKED: Record<string, Ranked> = {
	day: recent(1), week: recent(7), month: recent(30),
	cited: byColumn('citations_count'), stars: byColumn('stars'), mentions: byColumn('mentions_count'),
};

const ORDER: Record<string, string> = {
	newest: 'r.published DESC NULLS LAST, r.id',
	oldest: 'r.published ASC NULLS LAST, r.id',
	title: 'lower(r.title), r.id',
	score: '(r.score + r.upvoting) DESC, r.published DESC NULLS LAST, r.id',
	responded: 'r.responded DESC NULLS LAST, r.published DESC NULLS LAST, r.id',
};

type KeywordQuery = { where: string; ranks: string[]; params: unknown[]; documents: boolean };
type KeywordPage = { ids: string[]; total: number };
const TOP_MATCHES = 200;
const RELEVANCE_ORDER = 'r.points DESC, r.published DESC NULLS LAST, r.id';
const keywordRank = (ranks: string[]) => `ts_rank_cd(r.all_tsv, ${ranks.map((x) => `(${x})`).join(' || ')})`;
const keywordSource = (documents: boolean) => (documents ? 'open_index.record_search_documents' : 'open_index.records');
// The matches of a text search, for every order but relevance. With LIMIT alone the planner walks an index in that order
// and looks for the words in each record, which for a rare word is most of the table (30 seconds). MATERIALIZED makes it
// start from the text index. That is no more work than the count, which also reads every match.
const keywordMatches = (where: string, documents: boolean, sort: string) => `WITH hits AS MATERIALIZED (
	SELECT r.id, r.published${documents ? '' : sort === 'title' ? ', r.title' : ', r.score, r.upvoting, r.responded, r.citations_count, r.stars, r.mentions_count'}
	FROM ${keywordSource(documents)} r WHERE ${where}) `;

/** The records that match a text search (`hits`), and their points (`scored`). Word counts alone put a long abstract
 * that repeats the query above the work it names. So a title or author list with every term counts more than any text
 * rank (under 1), a title with no other words counts more again, and citations and responses order works on one topic.
 *
 * Reading every match from the wide records table took most of a search for a common word. The narrow table has all but
 * the title and the counts, so records is joined only for the matches that these give points. */
const keywordScores = ({ where, ranks, documents }: Omit<KeywordQuery, 'params'>) => {
	const every = `(${ranks.map((x) => `(${x})`).join(' && ')})`;
	const name = `(${ranks.map((x) => `(${x.replace(`'english'`, `'simple'`)})`).join(' && ')})`;
	return `WITH hits AS MATERIALIZED (
		   SELECT r.id, r.published, ${keywordRank(ranks)} AS rank, r.au_tsv @@ ${name} AS named
		   FROM ${keywordSource(documents)} r WHERE ${where}
		 ), scored AS (
		   SELECT h.id, h.published, (h.rank / (h.rank + 1)
		          + CASE WHEN t.id IS NOT NULL THEN 1 + 1.0 / greatest(length(t.ti_tsv), 1) WHEN h.named THEN 1 ELSE 0 END
		          + 0.4 * ln(1 + coalesce(n.citations_count + n.discussed, 0))) AS points
		   FROM hits h
		   LEFT JOIN open_index.records t ON t.id = h.id AND t.ti_tsv @@ ${every}
		   LEFT JOIN open_index.records n ON n.id = h.id AND (n.citations_count > 0 OR n.discussed > 0)
		 )`;
};

/** Search pages of different sizes and formats share the expensive full-text ranking.
 * Only the ordering and count are reusable. Read the selected records and flags at request time. */
export async function topMatches(db: Db, query: KeywordQuery): Promise<KeywordPage> {
	// The exact count shares the scan.
	const { rows } = await db.query<KeywordPage>(
		`${keywordScores(query)}
		 SELECT ARRAY(SELECT r.id FROM scored r ORDER BY ${RELEVANCE_ORDER} LIMIT ${TOP_MATCHES}) AS ids,
		        (SELECT count(*)::int FROM hits) AS total`,
		query.params,
	);
	return rows[0];
}

export async function search(db: Db, q: string, opts: SearchOptions = {}, ranked?: (query: KeywordQuery) => Promise<KeywordPage>) {
	const t0 = performance.now();
	const sort = opts.sort ?? (q.trim() ? 'relevance' : 'newest');
	if (!(SORTS as readonly string[]).includes(sort)) throw new QueryError(`unknown sort ${JSON.stringify(sort)}`, `Use sort=${SORTS.join(', sort=')}.`);
	const rawSpan = String(opts.span ?? '').trim().toLowerCase();
	if (rawSpan && rawSpan !== 'all' && !TIME_SPAN_BY_KEY.has(rawSpan)) {
		const valid = TIME_SPANS.map((s) => s.key).filter(Boolean).join(', span=');
		throw new QueryError(`unknown span ${JSON.stringify(rawSpan)}`, `Use span=${valid}.`);
	}
	const span = parseTimeSpan(rawSpan);
	const fields = opts.fields ?? 'compact';
	if (fields !== 'brief' && fields !== 'compact' && fields !== 'full')
		throw new QueryError(`unknown fields ${JSON.stringify(fields)}`, 'Use fields=brief, fields=compact (default) or fields=full.');
	const served = fields === 'full' ? SERVED : fields === 'brief' ? BRIEF_SERVED : opts.forFeed ? FEED_SERVED : COMPACT_SERVED;
	const start = pageStart(opts, SEARCH_PAGE);
	// An empty query lists everything. When ranking by citations without an explicit source/category/id filter,
	// collapse secondary work representations so the same underlying work never appears twice in the feed.
	const compiled = q.trim()
		? compile(q, !opts.embedding)
		: { where: 'true', params: [] as unknown[], ranks: [] as string[], grouped: true, documents: false, problems: false };
	const dedupCited = sort === 'cited' && !/(?:^|[\s(])(?:source|src|category|id):/i.test(q);
	let where = dedupCited
		? `(${compiled.where}) AND r.id NOT IN (SELECT record_id FROM open_index.work_records WHERE work_id <> record_id)`
		: compiled.where;
	const { params, ranks } = compiled;
	const cutoff = spanCutoffDate(span);
	if (cutoff) {
		params.push(cutoff);
		where = where === 'true' ? `r.published >= $${params.length}::date` : `(${where}) AND r.published >= $${params.length}::date`;
	}
	const n = params.length;
	let sql: string;
	let all = [...params];
	let knownTotal = start.total;
	const documents = DATE_ORDERS.includes(sort) && !opts.embedding && compiled.documents;
	const matches = ranks.length ? keywordMatches(where, documents, sort) : '';
	const from = matches ? 'hits' : !compiled.problems ? 'open_index.records' : DATE_ORDERS.includes(sort) ? PROBLEMS : PROBLEM_RECORDS;
	const listed = matches ? 'true' : where;
	if (sort === 'relevance' && (ranks.length || opts.embedding)) {
		const rank = ranks.length ? keywordRank(ranks) : '0';
		if (opts.embedding) {
			all.push(`[${opts.embedding.join(',')}]`);
			const e = `$${n + 1}::extensions.vector`;
			// Each side reads the table with the filters, so the vector side can use the HNSW index.
			sql = `WITH kw AS (${ranks.length
					? `SELECT r.id, row_number() OVER (ORDER BY ${rank} DESC) AS k FROM open_index.records r WHERE ${where} ORDER BY ${rank} DESC LIMIT 200`
					: 'SELECT NULL::text AS id, NULL::bigint AS k WHERE false'}),
				vec AS (SELECT r.id, row_number() OVER (ORDER BY r.embedding OPERATOR(extensions.<=>) ${e}) AS k FROM open_index.records r
				        WHERE ${where} AND r.embedding IS NOT NULL ORDER BY r.embedding OPERATOR(extensions.<=>) ${e} LIMIT 200)
				SELECT ${served} AS record FROM open_index.records r
				JOIN (SELECT coalesce(kw.id, vec.id) AS id, coalesce(1.0 / (60 + kw.k), 0) + coalesce(1.0 / (60 + vec.k), 0) AS score
				      FROM kw FULL JOIN vec ON kw.id = vec.id) s ON s.id = r.id
				ORDER BY s.score DESC, r.published DESC NULLS LAST LIMIT $${n + 2} OFFSET $${n + 3}`;
		} else if (ranked && start.offset + start.limit <= TOP_MATCHES) {
			const hits = await ranked({ where, ranks, params, documents });
			knownTotal ??= hits.total;
			all = [hits.ids];
			sql = `SELECT ${served} AS record FROM (
				SELECT id, pos FROM unnest($1::text[]) WITH ORDINALITY AS hit(id, pos)
				ORDER BY pos LIMIT $2 OFFSET $3
			) p JOIN open_index.records r ON r.id = p.id ORDER BY p.pos`;
		} else {
			sql = `${keywordScores({ where, ranks, documents })}
			SELECT ${served} AS record FROM (
				SELECT * FROM scored r ORDER BY ${RELEVANCE_ORDER} LIMIT $${n + 1} OFFSET $${n + 2}
			) p JOIN open_index.records r ON r.id = p.id ORDER BY p.points DESC, p.published DESC NULLS LAST, p.id`;
		}
	} else if (compiled.problems && sort === 'cited') {
		// Only positive counts need to join before the page is selected.
		sql = `SELECT ${served} AS record FROM (
			SELECT r.id, r.published, coalesce(c.citations_count, 0) AS points FROM ${PROBLEMS} r
			LEFT JOIN open_index.records c ON c.id = r.id AND c.citations_count > 0
			WHERE ${where} ORDER BY points DESC, r.published DESC NULLS LAST, r.id LIMIT $${n + 1} OFFSET $${n + 2}
		) p JOIN open_index.records r ON r.id = p.id ORDER BY p.points DESC, p.published DESC NULLS LAST, p.id`;
	} else if (RANKED[sort]) {
		const page = RANKED[sort](listed, `$${n + 1}::bigint`, `$${n + 2}::bigint`, from);
		sql = `${matches}SELECT ${served} AS record FROM (${page}) p JOIN open_index.records r ON r.id = p.id
			ORDER BY p.points DESC, p.published DESC NULLS LAST, p.id`;
	} else {
		const order = ORDER[sort] ?? ORDER.newest;
		sql = `${matches}SELECT ${served} AS record FROM (
			SELECT r.id FROM ${from} r WHERE ${listed}
			ORDER BY ${order} LIMIT $${n + 1} OFFSET $${n + 2}
		) p JOIN open_index.records r ON r.id = p.id ORDER BY ${order}`;
	}
	all.push(start.limit, start.offset);
	// Only the total uses the grouped counts. Pagination still selects live records.
	const countSql =
		compiled.grouped && !cutoff
			? groupedCount(compiled.where, dedupCited)
			: `SELECT count(*)::int AS n FROM ${compiled.problems ? PROBLEMS : keywordSource(documents)} r WHERE ${where}`;
	const [rows, total] = await Promise.all([
		db.query<{ record: Record<string, unknown> }>(sql, all).then((r) => r.rows),
		knownTotal ?? db.query<{ n: number }>(countSql, params).then((r) => Number(r.rows[0].n)),
	]);
	return {
		query: q,
		sort,
		count: rows.length,
		results: rows.map((r): Record<string, unknown> => ({
			...(fields === 'compact' ? compact(r.record) : r.record),
			links: { self: `/api/v1/records/${idPath(r.record.id)}` },
		})),
		...pageInfo(start, total, rows.length),
		took_ms: Math.round((performance.now() - t0) * 10) / 10,
	};
}

/** SQL for the id of the record that $1 names. A live co-existing work member stays at its own id even if its
 * entry carries a legacy merged_into pointer; otherwise follow entry.merged_into, else $1. */
export const NAMED = `CASE
	WHEN EXISTS (
		SELECT 1 FROM open_index.records live
		JOIN open_index.work_records wr ON wr.record_id = live.id
		WHERE live.id = $1 AND NOT live.gone
	) THEN $1
	ELSE coalesce((SELECT e.entry->>'merged_into' FROM open_index.entries e
		WHERE e.id = $1 AND e.entry->>'merged_into' IS NOT NULL), $1)
END`;

/** One record, by its id or by the id of an entry merged into it. */
export async function get(db: Db, id: string) {
	const rows = (await db.query<{ record: Record<string, unknown> }>(
		`SELECT ${SERVED} AS record FROM open_index.records r WHERE r.id = ${NAMED}`, [id])).rows;
	return rows[0]?.record ?? null;
}

export const HAS_WORK = `EXISTS (SELECT 1 FROM open_index.work_records WHERE record_id = r.id OR work_id = r.id)`;

export const HAS_CITATIONS = `(EXISTS (SELECT 1 FROM open_index.citations WHERE cited_id = r.id)
		         OR EXISTS (SELECT 1 FROM open_index.citations WHERE citing_id = r.id)
		         OR EXISTS (SELECT 1 FROM open_index.reproductions WHERE target_id = r.id)
		         OR ${HAS_WORK})`;

/** REST, text and MCP show the same short lists. Most records have none. Check the indexed
 * endpoints while reading the record, including non-counting edges and companion works. */
export async function getWithCitations(db: Db, id: string) {
	const {
		rows: [row],
	} = await db.query<{ record: Record<string, unknown>; linked: boolean; in_work: boolean }>(
		`SELECT ${SERVED} AS record,
		        ${HAS_CITATIONS} AS linked,
		        ${HAS_WORK} AS in_work
		 FROM open_index.records r WHERE r.id = ${NAMED}`,
		[id],
	);
	if (!row) return null;
	const recId = String(row.record.id);
	type CitationExtra = Awaited<ReturnType<typeof recordCitationFields>>;
	const [citations, work] = await Promise.all([
		row.linked ? recordCitationFields(db, recId) : Promise.resolve({} as CitationExtra),
		row.in_work ? recordWorkOf(db, recId) : Promise.resolve(null),
	]);
	const extra: CitationExtra & { work?: ApiRecordWork } = work ? { ...citations, work: toApiWork(work) } : citations;
	return { record: row.record, extra };
}

export type RecordWithCitations = NonNullable<Awaited<ReturnType<typeof getWithCitations>>>;

/** How many records each subject division has, most first. Records with no subject are left out. */
export const divisionCounts = async (d: Db) =>
	(
		await d.query<{ division: string; n: number }>(
			`SELECT division, sum(n)::int AS n FROM ${FILTER_COUNTS} r WHERE division <> '' GROUP BY division ORDER BY n DESC`,
		)
	).rows;

/** How many records each subject has, with its division. */
export const subjectCounts = async (d: Db) =>
	(
		await d.query<{ division: string; subject: string; n: number }>(
			`SELECT division, subject, sum(n)::int AS n FROM ${FILTER_COUNTS} r WHERE division <> '' AND NOT gone GROUP BY 1, 2`,
		)
	).rows;

/** How many available records each of these is: filters matches. */
export async function flagCounts(d: Db, flags: string[]): Promise<Record<string, number>> {
	const counts = await Promise.all(
		flags.map((flag) =>
			d.query<{ n: number }>(
				Object.hasOwn(FILTER_FLAGS, flag)
					? `SELECT coalesce(sum(n), 0)::int AS n FROM ${FILTER_COUNTS} r WHERE NOT r.gone AND ${IS_FLAGS[flag][0]}`
					: `SELECT count(*)::int AS n FROM open_index.records r WHERE NOT r.gone AND ${IS_FLAGS[flag][0]}`,
			),
		),
	);
	return Object.fromEntries(flags.map((flag, i) => [flag, counts[i].rows[0].n]));
}

/** How many records each source has, most first. */
export const sourceCounts = async (d: Db) =>
	(await d.query<{ source: string; n: number }>(`SELECT source, sum(n)::int AS n FROM ${FILTER_COUNTS} r GROUP BY source ORDER BY n DESC`))
		.rows;
