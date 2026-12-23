// Search for the open index: arXiv-style queries compiled to parameterized Postgres.
// Text terms rank by ts_rank_cd, by a match in the title or author names, and by how much the work is cited and
// discussed (relevance() below); with an embedding, keyword and vector ranks merge by reciprocal-rank fusion.
import stances from './stances.json' with { type: 'json' };
import type { Db } from '#lib/db.ts';
import { QueryError } from '#lib/errors.ts';
import { pageInfo, pageSize, pageStart, type PageRequest } from '#lib/paging.ts';
import { READABLE } from '#lib/posts/visibility.ts';
import { idPath, truncate } from '#lib/view.ts';
import { CARD_AUTHOR_LIMIT } from './authors.ts';
import { AI_RESEARCH_SOURCE_LIST, citedByAiSql, declaresAi, isAiWorkSql, recordCitationFields } from './citations.ts';
import { resolveModelQuery, TEXRA_DISCLOSURE } from './ai-models.ts';
import { AI_USE_IDS, resolveAiUseQuery } from './ai-uses.ts';
import { FILTER_COUNTS, groupedCount } from './filter-counts.ts';
import { FORMAL_DISPROOF_SQL } from './missions.ts';
import { isSubjectCode, subjectNamed } from './taxonomy.ts';

export type Leaf = { field: string; value: string; phrase: boolean };
type Node = { op: 'AND' | 'OR' | 'NOT'; kids: Tree[] };
type Tree = Leaf | Node;

const TEXT: Record<string, [column: string, config: string]> = {
	'': ['all_tsv', 'english'], all: ['all_tsv', 'english'], ti: ['ti_tsv', 'english'], title: ['ti_tsv', 'english'],
	au: ['au_tsv', 'simple'], author: ['au_tsv', 'simple'], abs: ['abs_tsv', 'english'], abstract: ['abs_tsv', 'english'],
	tag: ['tag_tsv', 'english'],
};
const EXACT: Record<string, string> = { source: 'source', src: 'source', category: 'category', origin: 'origin', id: 'id', family: 'family' };

// A public question that names a problem and has an accepted answer settles its served status, not its stored source metadata.
const SOLVED_IN_FORUM = `EXISTS (SELECT 1 FROM open_index.topics t JOIN open_index.mentions m ON m.comment_id = t.question_id
	WHERE t.accepted_id IS NOT NULL AND ${READABLE('t.space_id', 'NULL')} AND m.record_id = r.id)`;
const PROBLEM_STATUS = `(CASE WHEN ${SOLVED_IN_FORUM} THEN 'solved' ELSE r.record->'problem'->>'status' END)`;
export const PROBLEMS = `(SELECT r.*, ${SOLVED_IN_FORUM} AS accepted FROM open_index.record_problems r)`;
// Keep the stored status visible to the planner so it can estimate the number of matches before a citation join.
export const PROBLEM_FILTER = {
	open: "(r.status = 'open' AND NOT r.accepted)",
	partial: "(r.status = 'partial' AND NOT r.accepted)",
	solved: "(r.status = 'solved' OR r.accepted)",
};

// These predicates depend only on the columns in open_index.record_filter.
const FILTER_FLAGS: Record<string, [sql: string, meaning: string]> = {
	formalized: ['r.formalized', 'has a Lean formalization'],
	verified: ['r.verified', 'checked in Lean (Palomar or Prove2Me) or verified by APP'],
	withdrawn: ['r.withdrawn', 'withdrawn at its source'],
	'agent-ready': ['r.agent_ready', 'includes instructions for AI agents (on agenticpapers.app)'],
	'ai-generated': ["r.origin = 'ai-generated'", 'source declares AI authorship'],
	'ai-acknowledged': [declaresAi('r'), 'declares AI assistance or models (alias of is:ai-declared)'],
	'ai-declared': [declaresAi('r'), 'declares AI assistance or models'],
	'no-ai-declared': ["r.ai_disclosure = 'explicit_none'", 'author states no AI was used'],
	'no-ai-disclosure': ["r.ai_disclosure = 'none_found'", 'full text checked, no AI declaration found'],
	'ai-checked': ["(r.ai_disclosure <> '' OR cardinality(r.ai_providers) > 0)", 'full text checked for AI declaration'],
	'multi-model': ['cardinality(r.ai_providers) >= 2', 'declares two or more AI labs'],
	app: ["r.source = 'app'", 'from agenticpapers.app'],
	gone: ['r.gone', 'no longer available at its source'],
};
const IS_FLAGS: Record<string, [sql: string, meaning: string]> = {
	...FILTER_FLAGS,
	paper: ["(r.category = 'research' AND NOT EXISTS (SELECT 1 FROM open_index.record_problems p WHERE p.id = r.id))", 'a paper: not a repository, dataset or problem'],
	library: ["r.category = 'library'", 'a software library or repository'],
	problem: ["r.record ? 'problem'", 'research problem or conjecture'],
	// Keep the problem test first so other records can be excluded before checking their forum links.
	open: [`(r.record ? 'problem' AND ${PROBLEM_STATUS} = 'open')`, 'open problem with no linked solution or accepted forum answer'],
	partial: [`(r.record ? 'problem' AND ${PROBLEM_STATUS} = 'partial')`, 'partially solved research problem'],
	solved: [`(r.record ? 'problem' AND ${PROBLEM_STATUS} = 'solved')`, 'solved problem or one with an accepted forum answer'],
	'claimed-solved': ["(r.record ? 'problem' AND (r.record->'problem'->>'claimed_solved')::boolean IS TRUE)", 'problem with a claimed solution pending review'],
	checker: ["(r.record->'problem'->>'verification' = 'checker')", 'problem with an automated checker'],
	prize: ["(coalesce(r.record->'problem'->>'prize', '') <> '')", 'problem with a listed prize'],
	discussed: ['r.discussed > 0', 'has linked technical responses'],
	disputed: ["(r.disputed OR (r.record->'problem'->>'disputed')::boolean IS TRUE)", 'debated (a response refutes or questions it, or problem status is disputed; alias is:debated)'],
	cited: ['r.citations_count > 0', 'cited by another work'],
	mission: ["r.record ? 'mission'", 'has an open reproduction or certification mission'],
	reproduced: ["EXISTS (SELECT 1 FROM open_index.reproductions rep WHERE rep.target_id = r.id AND rep.outcome IN ('reproduced', 'partial'))", 'has a numerical reproduction or formal proof report'],
	discrepancy: ["EXISTS (SELECT 1 FROM open_index.reproductions rep WHERE rep.target_id = r.id AND rep.outcome = 'discrepancy')", 'has a reported numerical or formal discrepancy'],
	disproved: [`EXISTS (SELECT 1 FROM open_index.reproductions rep WHERE rep.target_id = r.id AND ${FORMAL_DISPROOF_SQL})`, 'has a Lean disproof'],
	prove2me: ["EXISTS (SELECT 1 FROM open_index.reproductions rep WHERE rep.target_id = r.id AND rep.metrics->>'platform' = 'prove2me' AND rep.outcome = 'reproduced')", 'formally proved in Lean 4 on Prove2Me'],
	experimental: ["EXISTS (SELECT 1 FROM open_index.reproductions rep WHERE rep.target_id = r.id AND rep.kind = 'experimental')", 'has an experimental realization'],
};
export const SORTS = ['relevance', 'newest', 'oldest', 'title', 'score', 'day', 'week', 'month', 'cited', 'stars', 'mentions', 'responded'] as const;
export const TIME_SPANS = [
	{ key: '', days: 0, label: 'All time', short: 'All time' },
	{ key: '1d', days: 1, label: 'Past 24h', short: '24h' },
	{ key: '7d', days: 7, label: 'Past 7 days', short: '7 days' },
	{ key: '30d', days: 30, label: 'Past 30 days', short: '30 days' },
	{ key: '90d', days: 90, label: 'Past 90 days', short: '90 days' },
	{ key: '1y', days: 365, label: 'Past year', short: '1 year' },
] as const;
export type TimeSpan = (typeof TIME_SPANS)[number]['key'];
const TIME_SPAN_BY_KEY = new Map<string, (typeof TIME_SPANS)[number]>(TIME_SPANS.map((s) => [s.key, s]));

/** Normalizes a ?span= parameter into a known publication time span, defaulting to all time (''). */
export function parseTimeSpan(value: string | string[] | undefined): TimeSpan {
	const raw = (Array.isArray(value) ? value[0] : value ?? '').trim().toLowerCase();
	if (!raw || raw === 'all') return '';
	return TIME_SPAN_BY_KEY.has(raw) ? raw as TimeSpan : '';
}

export function timeSpanLabel(span: TimeSpan): string {
	return TIME_SPAN_BY_KEY.get(span)?.label ?? 'All time';
}

/** Inclusive UTC YYYY-MM-DD lower bound for r.published, or null for all time. */
export function spanCutoffDate(span: TimeSpan, now = new Date()): string | null {
	const meta = TIME_SPAN_BY_KEY.get(span);
	if (!meta || meta.days <= 0) return null;
	const cutoff = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - meta.days));
	return cutoff.toISOString().slice(0, 10);
}
/** Search's page size (lib/paging.ts). */
export const SEARCH_PAGE = pageSize('Results', 100, 20);

// The query language as the docs describe it (OpenAPI, /api/v1, /llms.txt, MCP).
const IS: Record<string, string> = Object.fromEntries(Object.entries(IS_FLAGS).map(([k, [, meaning]]) => [k, meaning]));
export const QUERY_FIELDS: Record<string, string> = {
	'ti au abs all': 'title, author, abstract, all',
	cat: 'subject/division (cat:math)',
	'source category origin family collection id': 'exact fields (source:arxiv, collection:kourovka)',
	model: 'AI lab/version (model:openai, model:gpt-6)',
	use: 'reported AI use (use:reasoning, use:code, use:writing, use:formalization, use:literature)',
	'cites cited_by': 'citations by id, source, or ai',
	is: Object.entries(IS).map(([k, meaning]) => `${k} (${meaning})`).join(', '),
	published: 'published:[2026-10-01 TO *]',
};
export const OPERATORS = 'AND, OR, ANDNOT, NOT, (), "phrases", word*; adjacent terms AND';
const fieldNames = (group: string) => group.split(' ').map((f) => `${f}:`).join(' ');
const HELP_IS = Object.keys(IS).filter((k) => k !== 'ai-acknowledged').join(', ');
/** One paragraph, under the 700 characters tool importers allow a parameter. */
export const QUERY_HELP = `arXiv-style query. ti: au: abs: all: text; cat: subject; source: category: origin: family: collection: id: exact; model: AI lab/version; use: ${AI_USE_IDS.join(', ')}; cites: cited_by: citations; is: ${HELP_IS}; published: [2026-10-01 TO *]. ${OPERATORS}. Empty lists all.`;
export const QUERY_GUIDE = [...Object.entries(QUERY_FIELDS).map(([f, about]) => `- ${fieldNames(f)} ${about}`), `- Operators: ${OPERATORS}`].join('\n');
export const SORT_HELP = 'relevance (default with a query), newest (default without), oldest, title, score (votes plus linked responses that confirm, simplify, or extend it or have no stance yet, all time), day, week, month (votes and such responses published in that window), cited (most cited by independent works, then newest), stars (most GitHub stars, then newest), mentions (most distinct commenters naming the record ID, then newest; excludes external responses, which count in score), responded (newest external response first, regardless of stance).';
const COMPACT = ['id', 'source', 'title', 'authors', 'url', 'pdf', 'repo', 'published', 'subject', 'division', 'category', 'origin',
	'agent_ready', 'formalized', 'verified', 'withdrawn', 'disputed', 'problem', 'family', 'ai_models', 'ai_providers', 'ai_model_ids', 'ai_disclosure', 'stars', 'score', 'reactions', 'comments', 'reviews', 'citations', 'mentions', 'discussed'];

const LIVE_FIELDS = `jsonb_build_object('score', r.score, 'reactions', r.reactions, 'comments', r.comments_count, 'reviews', r.reviews_count, 'citations', r.citations_count, 'mentions', r.mentions_count, 'discussed', r.discussed, 'disputed', r.disputed)
	|| CASE WHEN r.stars > 0 THEN jsonb_build_object('stars', r.stars) ELSE '{}'::jsonb END
	|| CASE WHEN cardinality(r.ai_providers) > 0 THEN jsonb_build_object('ai_providers', to_jsonb(r.ai_providers)) ELSE '{}'::jsonb END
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

// ---- Parsing ----

const TOKEN = /\s*(\(|\)|[A-Za-z_-]+:\[[^\]]*\]|[A-Za-z_-]+:"[^"]*"|"[^"]*"|[^\s()]+)/y;

function tokenize(q: string): string[] {
	const out: string[] = [];
	const text = q.trim();
	TOKEN.lastIndex = 0;
	while (TOKEN.lastIndex < text.length) {
		const at = TOKEN.lastIndex;
		const m = TOKEN.exec(text);
		if (!m) throw new QueryError(`cannot read the query near ${JSON.stringify(text.slice(at, at + 20))}`, 'Close every quote and bracket.');
		out.push(m[1]);
	}
	return out;
}

function leaf(tok: string): Leaf {
	const m = tok.match(/^([A-Za-z_-]+):(.*)$/);
	if (m && !tok.startsWith('"')) return { field: m[1].toLowerCase(), value: m[2].replace(/^"|"$/g, ''), phrase: m[2].startsWith('"') };
	return { field: '', value: tok.replace(/^"|"$/g, ''), phrase: tok.startsWith('"') };
}

export function parse(q: string): Tree {
	const toks = tokenize(q);
	if (!toks.length) throw new QueryError('the query is empty', 'Send q, for example q=ti:grokking or q="zero-free region".');
	let i = 0;
	const peek = () => toks[i];
	const expr = (): Tree => {
		const kids = [conj()];
		while (peek() === 'OR') { i++; kids.push(conj()); }
		return kids.length === 1 ? kids[0] : { op: 'OR', kids };
	};
	const conj = (): Tree => {
		const kids = [unary()];
		while (peek() !== undefined && peek() !== ')' && peek() !== 'OR') {
			if (peek() === 'AND') { i++; kids.push(unary()); }
			else if (peek() === 'ANDNOT') { i++; kids.push({ op: 'NOT', kids: [unary()] }); }
			else kids.push(unary()); // adjacent terms: implicit AND
		}
		return kids.length === 1 ? kids[0] : { op: 'AND', kids };
	};
	const unary = (): Tree => (peek() === 'NOT' ? (i++, { op: 'NOT', kids: [unary()] }) : primary());
	const primary = (): Tree => {
		const t = peek();
		if (t === undefined) throw new QueryError('the query ends early', 'Put a term after the last operator.');
		if (t === '(') {
			i++;
			const e = expr();
			if (peek() !== ')') throw new QueryError('a parenthesis is not closed', "Add the missing ')'.");
			i++;
			return e;
		}
		if ([')', 'AND', 'OR', 'ANDNOT'].includes(t)) throw new QueryError(`unexpected ${JSON.stringify(t)}`, 'Put a term before AND, OR or ANDNOT, and balance parentheses.');
		i++;
		return leaf(t);
	};
	const tree = expr();
	if (i < toks.length) throw new QueryError(`unexpected ${JSON.stringify(toks[i])}`, 'Balance parentheses.');
	return tree;
}

// ---- Compiling ----

function date(s: string, end: boolean): string | null {
	s = s.trim();
	if (s === '' || s === '*') return null;
	const m = s.match(/^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/);
	if (!m || (m[2] && (+m[2] < 1 || +m[2] > 12)) || (m[3] && (+m[3] < 1 || +m[3] > 31))) {
		throw new QueryError(`cannot read the date ${JSON.stringify(s)}`, 'Write dates as YYYY, YYYY-MM or YYYY-MM-DD.');
	}
	if (!m[2]) return `${m[1]}-${end ? '12-31' : '01-01'}`;
	if (!m[3]) return end ? new Date(Date.UTC(+m[1], +m[2], 0)).toISOString().slice(0, 10) : `${m[1]}-${m[2]}-01`;
	return s;
}


// The fields suggested when a query uses an unknown one.
export const FIELDS = [...Object.keys(TEXT).filter(Boolean), ...Object.keys(EXACT), 'cat', 'domain', 'collection', 'is', 'published', 'cites', 'cited_by', 'model', 'ai', 'use'].sort();

/** Compiles a parsed query to SQL over the records table, aliased r. A subclass adds fields of its own by
 * overriding leaf (lib/posts/log.ts does, for the log's events). */
export class Compiler {
	params: unknown[] = [];
	ranks: string[] = []; // tsquery expressions of positive text terms, for ranking
	/** The fields named when a query uses an unknown one. */
	fields = FIELDS;
	p(v: unknown) { this.params.push(v); return `$${this.params.length}`; }

	tree(t: Tree, positive = true): string {
		if ('op' in t) {
			if (t.op === 'NOT') return `NOT (${this.tree(t.kids[0], !positive)})`;
			return `(${t.kids.map((k) => this.tree(k, positive)).join(` ${t.op} `)})`;
		}
		return this.leaf(t, positive);
	}

	/** The tsquery of a text term and the column it searches; undefined for a field that is not text. */
	text(t: Leaf, positive: boolean): { column: string; tsq: string } | undefined {
		if (!(t.field in TEXT)) return undefined;
		const [column, cfg] = TEXT[t.field];
		const v = t.value;
		let tsq: string;
		if (!t.phrase && v.endsWith('*') && v.length > 1) {
			const stem = v.slice(0, -1).replace(/[^\p{L}\p{N}]/gu, '');
			if (!stem) throw new QueryError(`cannot search the prefix ${JSON.stringify(v)}`, 'Use letters or digits before *, e.g. grok*.');
			tsq = `to_tsquery('${cfg}', ${this.p(stem + ':*')})`;
		} else {
			// Postgres indexes "Navier-Stokes" as a compound and its parts, but "Navier–Stokes" only as its parts.
			// Search the parts next to each other, so a hyphen in the query finds a title set with a dash.
			const parts = v.replace(/(?<=\p{L})[-‐‑–](?=\p{L})/gu, ' ');
			tsq = `${t.phrase || parts !== v ? 'phraseto_tsquery' : 'plainto_tsquery'}('${cfg}', ${this.p(parts)})`;
		}
		if (positive) this.ranks.push(tsq.replace(`'simple'`, `'english'`));
		return { column, tsq };
	}

	/** A text term over a record. Bare words also match author names as written (the 'simple' config does not stem). */
	textMatch({ column, tsq }: { column: string; tsq: string }): string {
		if (column === 'all_tsv') return `(r.all_tsv @@ ${tsq} OR r.au_tsv @@ ${tsq.replace(`'english'`, `'simple'`)})`;
		return `r.${column} @@ ${tsq}`;
	}

	private citationFilter(field: 'cites' | 'cited_by', rawValue: string): string {
		const val = rawValue.trim();
		const low = val.toLowerCase();
		if (val.includes('/')) {
			// Resolve the requested work once, then expand only its graph neighbors. A correlated
			// work_member_ids(r.id) here would run for every candidate in the entire index.
			const target = this.p(val);
			const incoming = field === 'cites';
			const neighbor = incoming ? 'wc.citing_work_id' : 'wc.cited_work_id';
			const match = incoming
				? 'wc.cited_id = ANY(t.ids) AND wc.citing_id IS NOT NULL'
				: '(wc.citing_id = ANY(t.ids) OR (wc.citing_id IS NULL AND wc.citing_key = ANY(t.ids)))';
			return `r.id = ANY(ARRAY(
				WITH target AS (SELECT ARRAY(SELECT open_index.work_member_ids(${target})) AS ids),
				neighbors AS (
					SELECT DISTINCT ${neighbor} AS work_id
					FROM open_index.work_citations wc CROSS JOIN target t
					WHERE wc.eligible AND ${match}
				)
				SELECT work_id FROM neighbors
				UNION ALL
				SELECT wr.record_id FROM neighbors n JOIN open_index.work_records wr ON wr.work_id = n.work_id
			))`;
		}
		if (field === 'cites') {
			if (low === 'ai') {
				return `EXISTS (SELECT 1 FROM open_index.citations c JOIN open_index.records t ON t.id = c.cited_id WHERE c.citing_id = r.id AND c.eligible AND ${isAiWorkSql('t', this.p([...AI_RESEARCH_SOURCE_LIST]))})`;
			}
			return `EXISTS (SELECT 1 FROM open_index.citations c JOIN open_index.records t ON t.id = c.cited_id WHERE c.citing_id = r.id AND c.eligible AND t.source = ${this.p(low)})`;
		}
		if (low === 'ai') {
			return `EXISTS (SELECT 1 FROM open_index.citations c WHERE c.cited_id = r.id AND c.eligible AND ${citedByAiSql('c', this.p([...AI_RESEARCH_SOURCE_LIST]))})`;
		}
		return `EXISTS (SELECT 1 FROM open_index.citations c WHERE c.cited_id = r.id AND c.eligible AND c.citing_source = ${this.p(low)})`;
	}

	leaf(t: Leaf, positive: boolean): string {
		const { field: f, value: v } = t;
		const text = this.text(t, positive);
		if (text) return this.textMatch(text);
		if (f === 'cat' || f === 'domain') {
			const fromName = subjectNamed(v);
			const code = fromName ?? v;
			if (isSubjectCode(code)) {
				const a = this.p(code), b = this.p(code + '.%'), c = this.p(code + '-%');
				return `(r.subject = ${a} OR r.division = ${a} OR r.subject LIKE ${b} OR r.subject LIKE ${c})`;
			}
			return `lower(r.domain) LIKE ${this.p('%' + v.toLowerCase() + '%')}`;
		}
		if (f in EXACT) return `r.${EXACT[f]} = ${this.p(EXACT[f] === 'family' && /^\d+$/.test(v) ? v.padStart(3, '0') : v)}`;
		if (f === 'collection') return `lower(coalesce(r.record->'problem'->>'collection', '')) = ${this.p(v.toLowerCase())}`;
		if (f === 'cites' || f === 'cited_by') return this.citationFilter(f, v);
		if (f === 'model' || f === 'ai') {
			const resolved = resolveModelQuery(v);
			if (resolved.kind === 'provider') return `r.ai_providers @> ARRAY[${this.p(resolved.id)}]::text[]`;
			if (resolved.kind === 'model' && resolved.id === 'texra')
				return `(r.ai_model_ids @> ARRAY[${this.p(resolved.id)}]::text[] OR r.id = ANY(ARRAY(
					SELECT r.id FROM open_index.record_ai_usage r WHERE ${TEXRA_DISCLOSURE}
				)))`;
			if (resolved.kind === 'model' || resolved.kind === 'family') return `r.ai_model_ids @> ARRAY[${this.p(resolved.id)}]::text[]`;
			const like = this.p(`%${resolved.raw.toLowerCase()}%`);
			// Resolve a non-catalog name once, including original labels without a normalized ID.
			return `r.id = ANY(ARRAY(
				SELECT u.id FROM open_index.record_ai_usage u
				WHERE EXISTS (SELECT 1 FROM unnest(u.ai_model_ids) mid WHERE mid LIKE ${like})
				   OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(u.raw_models) m WHERE lower(m) LIKE ${like})
			))`;
		}
		if (f === 'use') {
			const useId = resolveAiUseQuery(v);
			if (!useId) throw new QueryError(`unknown AI use use:${v}`, `Use ${AI_USE_IDS.map((u) => 'use:' + u).join(', ')}.`);
			return `r.id = ANY(ARRAY(SELECT u.id FROM open_index.record_ai_usage u WHERE u.ai_uses @> ARRAY[${this.p(useId)}]::text[]))`;
		}
		if (f === 'is') {
			const low = v.toLowerCase();
			const flag = IS_FLAGS[low === 'debated' || low === 'challenged' ? 'disputed' : low];
			if (!flag) throw new QueryError(`unknown flag is:${v}`, `Use ${Object.keys(IS_FLAGS).map((k) => 'is:' + k).join(', ')}.`);
			return flag[0];
		}
		if (f === 'published' || f === 'date') {
			const m = v.match(/^\[(.*?)\s+TO\s+(.*?)\]$/);
			const [lo, hi] = m ? [date(m[1], false), date(m[2], true)] : [date(v, false), date(v, true)];
			const conds = [lo && `r.published >= ${this.p(lo)}::date`, hi && `r.published <= ${this.p(hi)}::date`].filter(Boolean);
			return `(${conds.join(' AND ') || 'true'})`;
		}
		throw new QueryError(`unknown field ${f}:`, `Use one of: ${this.fields.map((x) => x + ':').join(', ')}.`);
	}
}

// A mixed query must use the records table if even one branch needs other fields.
function supportsFilterCounts(t: Tree): boolean {
	if ('op' in t) return t.kids.every(supportsFilterCounts);
	switch (t.field) {
		case 'source':
		case 'src':
		case 'category':
		case 'origin':
			return true;
		case 'cat':
		case 'domain':
			return isSubjectCode(subjectNamed(t.value) ?? t.value);
		case 'model':
		case 'ai':
			return resolveModelQuery(t.value).kind === 'provider';
		case 'is':
			return Object.hasOwn(FILTER_FLAGS, t.value.toLowerCase());
		default:
			return false;
	}
}

// Check every branch, including exclusions. A single filter that needs a
// different column sends the entire query to the original records table.
function supportsSearchDocuments(t: Tree): boolean {
	if ('op' in t) return t.kids.every(supportsSearchDocuments);
	if (t.field === 'cat' || t.field === 'domain') return isSubjectCode(subjectNamed(t.value) ?? t.value);
	return ['', 'all', 'au', 'author', 'source', 'src', 'category', 'published', 'date', 'id'].includes(t.field);
}

// The problem table omits other papers. A positive problem constraint must
// hold on every alternative, and every filter must be available on that table.
function requiresProblem(t: Tree): boolean {
	if (!('op' in t)) return t.field === 'is' && ['problem', 'open', 'partial', 'solved'].includes(t.value.toLowerCase());
	if (t.op === 'NOT') return false;
	return t.op === 'AND' ? t.kids.some(requiresProblem) : t.kids.every(requiresProblem);
}

function supportsProblems(t: Tree): boolean {
	if ('op' in t) return t.kids.every(supportsProblems);
	if (t.field === 'is') return ['problem', 'open', 'partial', 'solved', 'formalized', 'verified', 'gone', 'app'].includes(t.value.toLowerCase());
	if (t.field === 'cat' || t.field === 'domain') return isSubjectCode(subjectNamed(t.value) ?? t.value);
	return ['source', 'src', 'category', 'published', 'date', 'id'].includes(t.field);
}

export class ProblemCompiler extends Compiler {
	override leaf(t: Leaf, positive: boolean): string {
		if (t.field === 'is') {
			const kind = t.value.toLowerCase();
			if (kind === 'problem') return 'true';
			if (kind === 'open' || kind === 'partial' || kind === 'solved') return PROBLEM_FILTER[kind];
		}
		return super.leaf(t, positive);
	}
}

export function compile(q: string, allowProblems = false) {
	const tree = parse(q);
	const problems = allowProblems && requiresProblem(tree) && supportsProblems(tree);
	const c = problems ? new ProblemCompiler() : new Compiler();
	const where = c.tree(tree);
	return {
		where,
		problems,
		params: c.params,
		ranks: c.ranks,
		grouped: supportsFilterCounts(tree),
		documents: c.ranks.length > 0 && supportsSearchDocuments(tree),
	};
}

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
type Ranked = (where: string, limit: string, offset: string) => string;

// Votes can be negative, so merge the zero-point records between positive and negative scores.
const recent =
	(days: number): Ranked =>
	(where, limit, offset) => `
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
			(SELECT r.id, r.published, h.points FROM open_index.records r JOIN hot h ON h.id = r.id WHERE ${where}
			 ORDER BY ${RANK_ORDER} LIMIT ${limit} + ${offset})
			UNION ALL
			(SELECT r.id, r.published, 0 FROM open_index.records r WHERE ${where} AND NOT EXISTS (SELECT 1 FROM hot WHERE hot.id = r.id)
			 ORDER BY r.published DESC NULLS LAST, r.id LIMIT ${limit} + ${offset}))
		SELECT * FROM cand ORDER BY ${RANK_ORDER} LIMIT ${limit} OFFSET ${offset}`;

// Read positive counts from the partial index. If they fill the page, the second LIMIT is zero.
// Otherwise we can skip all positive IDs in the publication index without fetching skipped rows.
// The outer LIMIT tells the planner how few keys will reach the join despite the computed limits.
const byColumn =
	(col: string): Ranked =>
	(where, limit, offset) => `
		WITH positive AS (
			SELECT r.id, r.published, r.${col} AS points FROM open_index.records r WHERE r.${col} > 0 AND ${where}
			ORDER BY ${RANK_ORDER} LIMIT ${limit} + ${offset})
		(SELECT * FROM positive ORDER BY ${RANK_ORDER} LIMIT ${limit} OFFSET ${offset})
		UNION ALL
		(SELECT r.id, r.published, 0 FROM open_index.records r WHERE ${where} AND r.id NOT IN (SELECT id FROM positive)
		 ORDER BY r.published DESC NULLS LAST, r.id
		 LIMIT (SELECT least(${limit}, ${limit} + ${offset} - count(*)) FROM positive)
		 OFFSET (SELECT greatest(0, ${offset} - count(*)) FROM positive))
		LIMIT ${limit}`;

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
/** The points of a matching record r whose text rank is `rank`. Word counts alone put a long abstract that repeats
 * the query above the work it names. So a title or author list with every term counts more than any text rank
 * (under 1), a title with no other words counts more again, and citations and responses order works on one topic. */
const relevance = (ranks: string[], rank: string) => {
	const every = `(${ranks.map((x) => `(${x})`).join(' && ')})`;
	const name = `(${ranks.map((x) => `(${x.replace(`'english'`, `'simple'`)})`).join(' && ')})`;
	return `(${rank} / (${rank} + 1)
		+ CASE WHEN r.ti_tsv @@ ${every} THEN 1 + 1.0 / greatest(length(r.ti_tsv), 1) WHEN r.au_tsv @@ ${name} THEN 1 ELSE 0 END
		+ 0.4 * ln(1 + r.citations_count + r.discussed))`;
};
const keywordSource = (documents: boolean) => (documents ? 'open_index.record_search_documents' : 'open_index.records');

/** Search pages of different sizes and formats share the expensive full-text ranking.
 * Only the ordering and count are reusable. Read the selected records and flags at request time. */
export async function topMatches(db: Db, { where, ranks, params, documents }: KeywordQuery): Promise<KeywordPage> {
	// Compute the text rank once, on the narrow table. The exact count shares the scan.
	const { rows } = await db.query<KeywordPage>(
		`WITH hits AS MATERIALIZED (
		   SELECT r.id, ${keywordRank(ranks)} AS rank FROM ${keywordSource(documents)} r WHERE ${where}
		 ), scored AS (
		   SELECT r.id, r.published, ${relevance(ranks, 'h.rank')} AS points FROM hits h JOIN open_index.records r ON r.id = h.id
		 )
		 SELECT ARRAY(SELECT r.id FROM scored r ORDER BY ${RELEVANCE_ORDER} LIMIT ${TOP_MATCHES}) AS ids,
		        (SELECT count(*)::int FROM hits) AS total`,
		params,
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
	const allowProblems = !opts.embedding && ['newest', 'oldest', 'relevance', 'cited'].includes(sort);
	const compiled = q.trim()
		? compile(q, allowProblems)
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
	const documents = sort === 'relevance' && !opts.embedding && compiled.documents;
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
			sql = `SELECT ${served} AS record FROM (
				SELECT * FROM (
					SELECT r.id, r.published, ${relevance(ranks, 'h.rank')} AS points
					FROM (SELECT r.id, ${rank} AS rank FROM ${keywordSource(documents)} r WHERE ${where}) h
					JOIN open_index.records r ON r.id = h.id
				) r ORDER BY ${RELEVANCE_ORDER} LIMIT $${n + 1} OFFSET $${n + 2}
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
		const page = RANKED[sort](where, `$${n + 1}::bigint`, `$${n + 2}::bigint`);
		sql = `SELECT ${served} AS record FROM (${page}) p JOIN open_index.records r ON r.id = p.id
			ORDER BY p.points DESC, p.published DESC NULLS LAST, p.id`;
	} else {
		const order = ORDER[sort] ?? ORDER.newest;
		sql = `SELECT ${served} AS record FROM (
			SELECT r.id FROM ${compiled.problems ? PROBLEMS : 'open_index.records'} r WHERE ${where}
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

/** SQL for the id of the record that $1 names: the record its entry was merged into (entry.merged_into), else $1. */
export const NAMED = `coalesce((SELECT e.entry->>'merged_into' FROM open_index.entries e
	WHERE e.id = $1 AND e.entry->>'merged_into' IS NOT NULL), $1)`;

/** One record, by its id or by the id of an entry merged into it. */
export async function get(db: Db, id: string) {
	const rows = (await db.query<{ record: Record<string, unknown> }>(
		`SELECT ${SERVED} AS record FROM open_index.records r WHERE r.id = ${NAMED}`, [id])).rows;
	return rows[0]?.record ?? null;
}

export const HAS_CITATIONS = `(EXISTS (SELECT 1 FROM open_index.citations WHERE cited_id = r.id)
		         OR EXISTS (SELECT 1 FROM open_index.citations WHERE citing_id = r.id)
		         OR EXISTS (SELECT 1 FROM open_index.reproductions WHERE target_id = r.id)
		         OR EXISTS (SELECT 1 FROM open_index.work_records WHERE record_id = r.id OR work_id = r.id))`;

/** REST, text and MCP show the same short lists. Most records have none. Check the indexed
 * endpoints while reading the record, including non-counting edges and companion works. */
export async function getWithCitations(db: Db, id: string) {
	const {
		rows: [row],
	} = await db.query<{ record: Record<string, unknown>; linked: boolean }>(
		`SELECT ${SERVED} AS record,
		        ${HAS_CITATIONS} AS linked
		 FROM open_index.records r WHERE r.id = ${NAMED}`,
		[id],
	);
	if (!row) return null;
	const extra = row.linked ? await recordCitationFields(db, String(row.record.id)) : {};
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
