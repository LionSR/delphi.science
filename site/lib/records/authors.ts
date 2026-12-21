// Author-level citation impact from indexed AI research sources, backed by open_index.authors and record_authors.
// Single source of truth for /authors, /authors/[name], and /sitemap/authors.xml using Google Scholar semantics:
// every distinct eligible (cited_id, citing_key) edge from AI_RESEARCH_SOURCE_LIST counts once, including self-citations.
import type { Db } from '#lib/db.ts';
import { AI_RESEARCH_SOURCE_LIST, isAiResearchSource } from './citations.ts';

export const AI_CITATIONS_SOURCES = [...AI_RESEARCH_SOURCE_LIST];

/** True for works published in an AI, formal-proof, or research-software source, or explicitly marked ai-generated. */
export function isAiResearchWork(source: string, origin = ''): boolean {
	return isAiResearchSource(source) || origin === 'ai-generated';
}

export type AuthorKind = 'person' | 'organization' | 'software-agent';
export type WorkAuthor = { key: string; name: string; kind: AuthorKind };
export type RecordAuthorLink = WorkAuthor & { record_id: string; position: number };

/** Canonical keys of AI labs, systems, and autonomous math/science collectives treated as AI authors. */
export const AI_AUTHOR_KEYS = [
	'openai', 'open-ai', 'anthropic', 'google', 'google-deepmind', 'deepmind',
	'xai', 'mistral', 'mistral-ai', 'meta-ai', 'axiommath', 'harmonic',
	'aristotle', 'claude', 'gemini', 'cogentic', 'yang-mills-group',
] as const;

const AI_AUTHOR_KEY_LIST = [...AI_AUTHOR_KEYS];
const AI_AUTHOR_KEY_SET = new Set<string>(AI_AUTHOR_KEYS);

export function isAiAuthor(key: string, kind: AuthorKind): boolean {
	return kind === 'software-agent' || AI_AUTHOR_KEY_SET.has(key);
}

/**
 * Single source of truth for AI-research citation edges (Google Scholar semantics):
 * every distinct eligible (cited_id, citing_key) edge from AI_RESEARCH_SOURCE_LIST counts once,
 * including self-citations, collapsing multiple relations from one citing work to one.
 */
export function aiCitationsCte(aiSourcesParam = '$1', citedFilter = ''): string {
	return `ai_citations AS (
   SELECT DISTINCT ON (c.cited_id, c.citing_key)
          c.cited_id, c.citing_key, c.citing_source,
          coalesce(c.cited_at, citing.published) AS cited_at
   FROM open_index.citations c
   LEFT JOIN open_index.records citing ON citing.id = c.citing_id
   WHERE c.eligible AND c.citing_source = ANY(${aiSourcesParam})${citedFilter ? ` AND ${citedFilter}` : ''}
   ORDER BY c.cited_id, c.citing_key, (c.relation = 'cites') DESC, c.cited_at DESC NULLS LAST
 )`;
}

/** Shared SQL FROM/WHERE matching person profile eligibility in authorProfile() so /sitemap/authors.xml emits zero 404s. */
export const CITED_PERSON_FROM = `
	FROM open_index.citations c
	JOIN open_index.records r ON r.id = c.cited_id AND NOT r.gone
	JOIN open_index.record_authors ra ON ra.record_id = r.id
	JOIN open_index.authors a ON a.id = ra.author_id AND a.kind = 'person'
	WHERE c.eligible AND c.citing_source = ANY($1)
`;

export type AuthorWork = {
	id: string;
	title: string;
	authors: string[];
	url: string;
	source: string;
	subject: string;
	published: string;
	sameAs?: string[];
	citations: number;
	citingSources: Record<string, number>;
	yearly: Record<number, number>;
	monthly: Record<string, number>;
};

export type Coauthor = { key: string; name: string; works: number };

export type CitedAuthorSummary = {
	key: string;
	name: string;
	kind: AuthorKind;
	aiAuthor: boolean;
	citations: number;
	works: number;
};

export type AuthorProfile = {
	key: string;
	name: string;
	kind: AuthorKind;
	aiAuthor: boolean;
	works: AuthorWork[];
	/** Authored works with at least one AI citation in the active scope. */
	workCount: number;
	/** Authored works in AI, formal-proof, or research-software sources (or marked ai-generated). */
	aiWorks: number;
	citations: number;
	hIndex: number;
	i10Index: number;
	citingSources: Record<string, number>;
	yearly: Record<number, number>;
	monthly: Record<string, number>;
	coauthors: Coauthor[];
	/** Distinct indexed sources where an organization or agent publishes. */
	sources: string[];
	/** Outgoing reference count and cited authors/organizations (populated for organizations and agents). */
	references: number;
	citedAuthorCount: number;
	citedAuthors: CitedAuthorSummary[];
};

export type AuthorSummary = Pick<
	AuthorProfile,
	'key' | 'name' | 'kind' | 'aiAuthor' | 'workCount' | 'aiWorks' | 'citations' | 'hIndex' | 'i10Index' | 'citingSources' | 'monthly'
>;
export type AuthorDirectoryKind = '' | 'ai' | 'person' | 'organization';
export type AuthorDirectoryOptions = {
	q?: string;
	source?: string;
	kind?: AuthorDirectoryKind;
	sort?: string;
	page?: number;
	limit?: number;
};
export type AuthorDirectory = { profiles: AuthorSummary[]; total: number; page: number; pages: number };

/** Splits the legacy semicolon-delimited byline and puts "Family, Given" names into reading order. */
export function parseAuthorNames(byline: string | null | undefined): string[] {
	return (byline ?? '').split(';').map((part) => {
		const name = part.trim().replace(/\s+/g, ' ');
		const halves = name.split(',').map((s) => s.trim());
		return halves.length === 2 && halves.every(Boolean) ? `${halves[1]} ${halves[0]}` : name;
	}).filter(Boolean);
}

const folded = (name: string) => name.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

/** Matches the database key for normalized names and route parameters. */
export function authorKey(name: string): string {
	return folded(name).replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '');
}

export const authorPath = (key: string, source = '') => `/authors/${encodeURIComponent(key)}${source ? `?source=${encodeURIComponent(source)}` : ''}`;

export function hIndex(citationCounts: number[]): number {
	const sorted = citationCounts.filter((n) => n > 0).sort((a, b) => b - a);
	let h = 0;
	for (let i = 0; i < sorted.length && sorted[i] >= i + 1; i++) h = i + 1;
	return h;
}

function addCount(target: Record<string, number>, key: string | number, n: number) {
	target[key] = (target[key] ?? 0) + n;
}

function pickPreferredName(counts: Map<string, number>, fallback: string): string {
	if (!counts.size) return fallback;
	return [...counts.entries()].sort((a, b) => b[1] - a[1] || b[0].length - a[0].length || a[0].localeCompare(b[0]))[0][0];
}

type AuthorSummaryRow = {
	key: string;
	kind: AuthorKind;
	name: string;
	work_count: number;
	ai_works: number;
	citations: number;
	h_index: number;
	i10_index: number;
	citing_sources: Record<string, number>;
	monthly: Record<string, number>;
};

const DIRECTORY_SORT: Record<string, string> = {
	citations: 'citations DESC, h_index DESC, work_count DESC, ai_works DESC, name',
	hindex: 'h_index DESC, citations DESC, work_count DESC, name',
	works: 'ai_works DESC, work_count DESC, citations DESC, name',
	'cited-works': 'work_count DESC, citations DESC, ai_works DESC, name',
	name: 'name',
};

/** One page of author and organization metrics; citation aggregation and filtering stay in Postgres. */
export async function authorDirectory(d: Db, options: AuthorDirectoryOptions = {}): Promise<AuthorDirectory> {
	const q = authorKey(options.q?.trim() ?? '');
	const source = options.source ?? '';
	const kind: AuthorDirectoryKind = options.kind === 'ai' || options.kind === 'person' || options.kind === 'organization' ? options.kind : '';
	const order = DIRECTORY_SORT[options.sort ?? ''] ?? DIRECTORY_SORT.citations;
	const limit = Math.min(100, Math.max(1, Math.floor(options.limit ?? 50)));
	async function read(page: number) {
		const result = (
			await d.query<{ total: number; profiles: AuthorSummaryRow[] }>(
				`WITH ${aiCitationsCte('$1')},
			 filtered AS (
			   SELECT r.id, a.id AS author_id, a.key, a.kind, ra.byline AS author_name,
			          ai.citing_source, to_char(ai.cited_at, 'YYYY-MM') AS month, count(*)::int AS n
			   FROM ai_citations ai
			   JOIN open_index.records r ON r.id = ai.cited_id
			   JOIN open_index.record_authors ra ON ra.record_id = r.id
			   JOIN open_index.authors a ON a.id = ra.author_id
			   WHERE NOT r.gone
			     AND a.kind <> 'unknown'
			     AND ($2 = '' OR ai.citing_source = $2)
			     AND (
			       $6 = ''
			       OR ($6 = 'ai' AND (a.kind = 'software-agent' OR a.key = ANY($7)))
			       OR ($6 = 'person' AND a.kind = 'person' AND NOT (a.key = ANY($7)))
			       OR ($6 = 'organization' AND a.kind = 'organization' AND NOT (a.key = ANY($7)))
			     )
			   GROUP BY r.id, a.id, a.key, a.kind, ra.byline, ai.citing_source, to_char(ai.cited_at, 'YYYY-MM')
			 ),
			 works AS (SELECT author_id, key, kind, id, sum(n)::int AS citations FROM filtered GROUP BY author_id, key, kind, id),
			 ranked_works AS (
			   SELECT author_id, key, kind, citations, row_number() OVER (PARTITION BY author_id ORDER BY citations DESC) AS rank
			   FROM works
			 ),
			 stats AS (
			   SELECT author_id, key, kind, sum(citations)::int AS citations, count(*)::int AS work_count,
			          count(*) FILTER (WHERE citations >= rank)::int AS h_index,
			          count(*) FILTER (WHERE citations >= 10)::int AS i10_index
			   FROM ranked_works GROUP BY author_id, key, kind
			 ),
			 filtered_stats AS (
			   SELECT * FROM stats WHERE ($3 = '' OR strpos(key, $3) > 0)
			 ),
			 authored_counts AS (
			   SELECT fs.author_id, count(*)::int AS ai_works
			   FROM filtered_stats fs
			   JOIN open_index.record_authors ra ON ra.author_id = fs.author_id
			   JOIN open_index.records r ON r.id = ra.record_id
			   WHERE NOT r.gone
			     AND (r.source = ANY($1) OR r.origin = 'ai-generated')
			   GROUP BY fs.author_id
			 ),
			 name_counts AS (SELECT author_id, author_name, sum(n) AS n FROM filtered GROUP BY author_id, author_name),
			 names AS (
			   SELECT author_id, author_name AS name FROM (
			     SELECT author_id, author_name, row_number() OVER (
			       PARTITION BY author_id ORDER BY n DESC, length(author_name) DESC, author_name
			     ) AS rank
			     FROM name_counts
			   ) named WHERE rank = 1
			 ),
			 source_counts AS (SELECT author_id, citing_source, sum(n)::int AS n FROM filtered GROUP BY author_id, citing_source),
			 sources AS (SELECT author_id, jsonb_object_agg(citing_source, n) AS citing_sources FROM source_counts GROUP BY author_id),
			 matching AS (
			   SELECT s.author_id, s.key, s.kind, s.citations, s.work_count,
			          coalesce(ac.ai_works, 0)::int AS ai_works,
			          s.h_index, s.i10_index, n.name, sources.citing_sources
			   FROM filtered_stats s
			   LEFT JOIN authored_counts ac ON ac.author_id = s.author_id
			   JOIN names n ON n.author_id = s.author_id
			   JOIN sources ON sources.author_id = s.author_id
			 ),
			 page AS (SELECT * FROM matching ORDER BY ${order} LIMIT $4 OFFSET $5),
			 months AS (
			   SELECT author_id, jsonb_object_agg(month, n) AS monthly FROM (
			     SELECT f.author_id, f.month, sum(f.n)::int AS n
			     FROM filtered f JOIN page USING (author_id) WHERE f.month IS NOT NULL
			     GROUP BY f.author_id, f.month
			   ) monthly_counts GROUP BY author_id
			 )
			 SELECT (SELECT count(*)::int FROM matching) AS total,
			        coalesce((
			          SELECT jsonb_agg(jsonb_build_object(
			            'key', key, 'kind', kind, 'name', name, 'work_count', work_count, 'ai_works', ai_works,
			            'citations', citations, 'h_index', h_index, 'i10_index', i10_index, 'citing_sources', citing_sources,
			            'monthly', coalesce(monthly, '{}'::jsonb)
			          ) ORDER BY ${order}) FROM page LEFT JOIN months USING (author_id)
			        ), '[]'::jsonb) AS profiles`,
				[AI_CITATIONS_SOURCES, source, q, limit, (page - 1) * limit, kind, AI_AUTHOR_KEY_LIST],
			)
		).rows[0];
		const profiles: AuthorSummary[] = result.profiles.map((person) => ({
			key: person.key,
			kind: person.kind,
			aiAuthor: isAiAuthor(person.key, person.kind),
			name: person.name,
			workCount: Number(person.work_count),
			aiWorks: Number(person.ai_works),
			citations: Number(person.citations),
			hIndex: Number(person.h_index),
			i10Index: Number(person.i10_index),
			citingSources: person.citing_sources,
			monthly: person.monthly,
		}));
		const total = Number(result.total);
		return { profiles, total, pages: Math.max(1, Math.ceil(total / limit)) };
	}
	const requested = Math.max(1, Math.floor(options.page ?? 1));
	const result = await read(requested);
	const page = Math.min(requested, result.pages);
	return { ...(page === requested ? result : await read(page)), page };
}

type EntityRow = { id: string | number; key: string; name: string; kind: AuthorKind };
type AuthoredWorkRow = {
	id: string;
	title: string;
	url: string;
	source: string;
	origin: string;
	subject: string;
	published: string | null;
	same_as: string[] | null;
	author_name: string;
	work_authors: WorkAuthor[];
};
type WorkCitationRow = {
	id: string;
	citing_source: string;
	month: string | null;
	n: number;
};
type OutgoingSummaryRow = {
	references: number;
	cited_author_count: number;
	cited_authors: Omit<CitedAuthorSummary, 'aiAuthor'>[];
};

/** Loads a unified Google-Scholar-style profile for any person, organization, or software agent, plus its unfiltered citing sources. */
export async function authorProfileWithSources(
	d: Db,
	key: string,
	source = '',
): Promise<{ profile: AuthorProfile; allCitingSources: Record<string, number> } | null> {
	const entity = (await d.query<EntityRow>(
		"SELECT id, key, name, kind FROM open_index.authors WHERE key = $1 AND kind <> 'unknown'",
		[key],
	)).rows[0];
	if (!entity) return null;

	const isOrg = entity.kind !== 'person';
	const [workRows, citationRows, outgoing] = await Promise.all([
		d.query<AuthoredWorkRow>(
			`SELECT r.id, r.title, r.url, r.source, r.origin, r.subject, to_char(r.published, 'YYYY-MM-DD') AS published,
			        r.record->'same_as' AS same_as,
			        ra.byline AS author_name,
			        (SELECT jsonb_agg(jsonb_build_object('key', wa.key, 'name', wra.byline, 'kind', wa.kind) ORDER BY wra.position)
			         FROM open_index.record_authors wra
			         JOIN open_index.authors wa ON wa.id = wra.author_id
			         WHERE wra.record_id = r.id) AS work_authors
			 FROM open_index.record_authors ra
			 JOIN open_index.records r ON r.id = ra.record_id
			 WHERE ra.author_id = $1 AND NOT r.gone
			   AND (
			     r.source = ANY($2)
			     OR r.origin = 'ai-generated'
			     OR EXISTS (
			       SELECT 1 FROM open_index.citations c
			       WHERE c.cited_id = r.id AND c.eligible AND c.citing_source = ANY($2)
			     )
			   )
			 ORDER BY r.published DESC NULLS LAST, r.id`,
			[entity.id, AI_CITATIONS_SOURCES],
		).then((r) => r.rows),
		d.query<WorkCitationRow>(
			`WITH author_works AS (
			   SELECT ra.record_id
			   FROM open_index.record_authors ra
			   JOIN open_index.records r ON r.id = ra.record_id
			   WHERE ra.author_id = $2 AND NOT r.gone
			 ),
			 ${aiCitationsCte('$1', 'c.cited_id IN (SELECT record_id FROM author_works)')}
			 SELECT ai.cited_id AS id, ai.citing_source, to_char(ai.cited_at, 'YYYY-MM') AS month, count(*)::int AS n
			 FROM ai_citations ai
			 GROUP BY ai.cited_id, ai.citing_source, to_char(ai.cited_at, 'YYYY-MM')`,
			[AI_CITATIONS_SOURCES, entity.id],
		).then((r) => r.rows),
		isOrg
			? d.query<OutgoingSummaryRow>(
				`WITH author_works AS (
				   SELECT ra.record_id
				   FROM open_index.record_authors ra
				   JOIN open_index.records r ON r.id = ra.record_id
				   WHERE ra.author_id = $1 AND NOT r.gone
				 ),
				 outgoing AS (
				   SELECT DISTINCT c.citing_key, c.cited_id
				   FROM open_index.citations c
				   JOIN author_works w ON w.record_id = c.citing_id
				   JOIN open_index.records cited ON cited.id = c.cited_id
				   WHERE c.eligible AND NOT cited.gone
				 ),
				 per_author AS (
				   SELECT a.key, a.kind, a.name,
				          count(*)::int AS citations,
				          count(DISTINCT o.cited_id)::int AS works
				   FROM outgoing o
				   JOIN open_index.record_authors ra ON ra.record_id = o.cited_id
				   JOIN open_index.authors a ON a.id = ra.author_id
				   WHERE a.kind <> 'unknown'
				   GROUP BY a.id, a.key, a.kind, a.name
				 )
				 SELECT (SELECT count(*)::int FROM outgoing) AS references,
				        (SELECT count(*)::int FROM per_author) AS cited_author_count,
				        coalesce((
				          SELECT jsonb_agg(jsonb_build_object(
				            'key', key, 'kind', kind, 'name', name, 'citations', citations, 'works', works
				          )) FROM (SELECT * FROM per_author ORDER BY citations DESC, works DESC, name LIMIT $2) top
				        ), '[]'::jsonb) AS cited_authors`,
				[entity.id, 24],
			).then((r) => r.rows[0])
			: Promise.resolve(undefined),
	]);

	const allCitingSources: Record<string, number> = {};
	for (const row of citationRows) addCount(allCitingSources, row.citing_source, Number(row.n));

	type WorkBucket = AuthorWork & { authorName: string; personAuthors: WorkAuthor[]; isAiWork: boolean };
	const worksById = new Map<string, WorkBucket>();
	for (const row of workRows) {
		const workAuthors = Array.isArray(row.work_authors) ? row.work_authors : [];
		const sameAs = Array.isArray(row.same_as) ? row.same_as.filter((x): x is string => typeof x === 'string' && Boolean(x)) : [];
		worksById.set(row.id, {
			id: row.id,
			title: row.title,
			authors: workAuthors.map((a) => a.name),
			url: row.url,
			source: row.source,
			subject: row.subject,
			published: row.published ?? '',
			...(sameAs.length ? { sameAs } : {}),
			citations: 0,
			citingSources: {},
			yearly: {},
			monthly: {},
			authorName: row.author_name,
			personAuthors: workAuthors.filter((a) => a.kind === 'person'),
			isAiWork: isAiResearchWork(row.source, row.origin),
		});
	}

	for (const row of citationRows) {
		if (source && row.citing_source !== source) continue;
		const work = worksById.get(row.id);
		if (!work) continue;
		const count = Number(row.n);
		work.citations += count;
		addCount(work.citingSources, row.citing_source, count);
		if (row.month) {
			addCount(work.monthly, row.month, count);
			addCount(work.yearly, Number(row.month.slice(0, 4)), count);
		}
	}

	const allWorks = [...worksById.values()];
	const citedWorks = allWorks.filter((work) => work.citations > 0);
	const aiWorkCount = allWorks.filter((work) => work.isAiWork).length;
	if (!isOrg && citedWorks.length === 0) return null;

	const nameWeights = new Map<string, number>();
	const citingSources: Record<string, number> = {};
	const yearly: Record<number, number> = {};
	const monthly: Record<string, number> = {};
	for (const work of citedWorks) {
		nameWeights.set(work.authorName, (nameWeights.get(work.authorName) ?? 0) + work.citations);
		for (const [src, count] of Object.entries(work.citingSources)) addCount(citingSources, src, count);
		for (const [year, count] of Object.entries(work.yearly)) addCount(yearly, Number(year), count);
		for (const [month, count] of Object.entries(work.monthly)) addCount(monthly, month, count);
	}

	// Compute person co-authors over cited works only so every co-author link resolves to a live profile.
	const coauthorWorks = new Map<string, number>();
	const coauthorNames = new Map<string, Map<string, number>>();
	if (!isOrg) {
		for (const work of citedWorks) {
			const seen = new Set<string>();
			for (const author of work.personAuthors) {
				if (author.key === entity.key || seen.has(author.key)) continue;
				seen.add(author.key);
				coauthorWorks.set(author.key, (coauthorWorks.get(author.key) ?? 0) + 1);
				let names = coauthorNames.get(author.key);
				if (!names) {
					names = new Map();
					coauthorNames.set(author.key, names);
				}
				names.set(author.name, (names.get(author.name) ?? 0) + work.citations);
			}
		}
	}

	const visibleWorks = (source ? citedWorks : allWorks)
		.map(({ authorName: _, personAuthors: __, isAiWork: ___, ...work }) => work)
		.sort((a, b) => b.citations - a.citations || b.published.localeCompare(a.published) || a.title.localeCompare(b.title));
	const citations = citedWorks.reduce((sum, work) => sum + work.citations, 0);

	const profile: AuthorProfile = {
		key: entity.key,
		name: pickPreferredName(nameWeights, entity.name),
		kind: entity.kind,
		aiAuthor: isAiAuthor(entity.key, entity.kind),
		works: visibleWorks,
		workCount: citedWorks.length,
		aiWorks: aiWorkCount,
		citations,
		hIndex: hIndex(citedWorks.map((work) => work.citations)),
		i10Index: citedWorks.filter((work) => work.citations >= 10).length,
		citingSources,
		yearly,
		monthly,
		coauthors: [...coauthorWorks].map(([coKey, count]) => ({
			key: coKey,
			name: pickPreferredName(coauthorNames.get(coKey) ?? new Map(), coKey),
			works: count,
		})).sort((a, b) => b.works - a.works || a.name.localeCompare(b.name)),
		sources: isOrg ? [...new Set(allWorks.map((work) => work.source))].sort() : [],
		references: Number(outgoing?.references ?? 0),
		citedAuthorCount: Number(outgoing?.cited_author_count ?? 0),
		citedAuthors: (outgoing?.cited_authors ?? []).map((author) => ({
			...author,
			aiAuthor: isAiAuthor(author.key, author.kind),
			citations: Number(author.citations),
			works: Number(author.works),
		})),
	};
	return { profile, allCitingSources };
}

export async function authorProfile(d: Db, key: string, source = ''): Promise<AuthorProfile | null> {
	return (await authorProfileWithSources(d, key, source))?.profile ?? null;
}

export async function authorCitationSources(d: Db): Promise<string[]> {
	return (await d.query<{ source: string }>(
		`SELECT DISTINCT citing_source AS source FROM open_index.citations
		 WHERE eligible AND citing_source = ANY($1) ORDER BY source`,
		[AI_CITATIONS_SOURCES],
	)).rows.map((row) => row.source);
}

/** Structured bylines for a batch of record ids, ordered as they appear on each work. */
export async function recordAuthorLinks(d: Db, recordIds: string[]): Promise<Map<string, RecordAuthorLink[]>> {
	const out = new Map<string, RecordAuthorLink[]>();
	if (!recordIds.length) return out;
	const rows = (await d.query<RecordAuthorLink>(
		`SELECT ra.record_id, a.key, ra.byline AS name, a.kind, ra.position
		 FROM open_index.record_authors ra
		 JOIN open_index.authors a ON a.id = ra.author_id
		 WHERE ra.record_id = ANY($1)
		 ORDER BY ra.record_id, ra.position`,
		[recordIds],
	)).rows;
	for (const row of rows) {
		const links = out.get(row.record_id) ?? [];
		links.push(row);
		out.set(row.record_id, links);
	}
	return out;
}
