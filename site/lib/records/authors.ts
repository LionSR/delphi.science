// Author-level citation impact from indexed AI research sources, backed by open_index.authors and record_authors.
import { cache } from 'react';
import type { Db } from '#lib/db.ts';
import { AI_RESEARCH_SOURCE_LIST } from './citations.ts';

const AI_SOURCES = [...AI_RESEARCH_SOURCE_LIST];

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

export type AuthorProfile = {
	key: string;
	name: string;
	works: AuthorWork[];
	workCount: number;
	citations: number;
	hIndex: number;
	i10Index: number;
	citingSources: Record<string, number>;
	yearly: Record<number, number>;
	monthly: Record<string, number>;
	coauthors: Coauthor[];
};

type CitationRow = {
	id: string;
	title: string;
	url: string;
	source: string;
	subject: string;
	published: string | null;
	same_as: string[] | null;
	author_key: string;
	author_name: string;
	work_authors: WorkAuthor[];
	citing_source: string;
	month: string | null;
	n: number;
};

type MutableWork = AuthorWork & { authorKeys: string[] };
type MutableProfile = {
	key: string;
	names: Map<string, number>;
	works: Map<string, MutableWork>;
};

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

export function authorPath(key: string, source = '', includeSelf = false): string {
	const params = new URLSearchParams();
	if (source) params.set('source', source);
	if (includeSelf) params.set('self', '1');
	const qs = params.toString();
	return `/authors/${encodeURIComponent(key)}${qs ? `?${qs}` : ''}`;
}

export function hIndex(citationCounts: number[]): number {
	const sorted = citationCounts.filter((n) => n > 0).sort((a, b) => b - a);
	let h = 0;
	for (let i = 0; i < sorted.length && sorted[i] >= i + 1; i++) h = i + 1;
	return h;
}

const AI_CITATIONS = `WITH ai_citations AS (
   SELECT DISTINCT ON (c.cited_id, c.citing_key)
          c.cited_id, c.citing_key, c.citing_source, c.same_group,
          coalesce(c.cited_at, citing.published) AS cited_at
   FROM open_index.citations c
   LEFT JOIN open_index.records citing ON citing.id = c.citing_id
   WHERE c.eligible AND c.citing_source = ANY($1)
   ORDER BY c.cited_id, c.citing_key, c.same_group ASC, (c.relation = 'cites') DESC, c.cited_at DESC NULLS LAST
 )`;

/** One row per cited person, work, AI source, and month; duplicate relations from one citing work count once. */
const citationRows = cache(async (d: Db, key = '', includeSelf = false): Promise<CitationRow[]> => (await d.query<CitationRow>(
	`${AI_CITATIONS}
	 SELECT r.id, r.title, r.url, r.source, r.subject, to_char(r.published, 'YYYY-MM-DD') AS published,
	        r.record->'same_as' AS same_as,
	        a.key AS author_key, ra.byline AS author_name,
	        (SELECT jsonb_agg(jsonb_build_object('key', wa.key, 'name', wra.byline, 'kind', wa.kind) ORDER BY wra.position)
	         FROM open_index.record_authors wra
	         JOIN open_index.authors wa ON wa.id = wra.author_id
	         WHERE wra.record_id = r.id) AS work_authors,
	        ai.citing_source, to_char(ai.cited_at, 'YYYY-MM') AS month, count(*)::int AS n
	 FROM ai_citations ai
	 JOIN open_index.records r ON r.id = ai.cited_id
	 JOIN open_index.record_authors ra ON ra.record_id = r.id
	 JOIN open_index.authors a ON a.id = ra.author_id AND a.kind = 'person'
	 WHERE NOT r.gone AND ($3::boolean OR NOT ai.same_group) AND ($2 = '' OR ra.record_id IN (
	   SELECT target_ra.record_id FROM open_index.record_authors target_ra
	   JOIN open_index.authors target_a ON target_a.id = target_ra.author_id
	   WHERE target_a.key = $2 AND target_a.kind = 'person'
	 ))
	 GROUP BY r.id, r.title, r.url, r.source, r.subject, r.published, a.id, a.key, ra.byline,
	          ai.citing_source, to_char(ai.cited_at, 'YYYY-MM')
	 ORDER BY r.id, a.key, ai.citing_source, month`,
	[AI_SOURCES, key, includeSelf],
)).rows);

function addCount(target: Record<string, number>, key: string | number, n: number) {
	target[key] = (target[key] ?? 0) + n;
}

function preferredName(person: MutableProfile): string {
	return [...person.names.entries()].sort((a, b) => b[1] - a[1] || b[0].length - a[0].length || a[0].localeCompare(b[0]))[0][0];
}

function aggregate(rows: CitationRow[], source = ''): AuthorProfile[] {
	const profiles = new Map<string, MutableProfile>();
	for (const row of rows) {
		if (source && row.citing_source !== source) continue;
		const key = row.author_key, name = row.author_name;
		let person = profiles.get(key);
		if (!person) {
			person = { key, names: new Map(), works: new Map() };
			profiles.set(key, person);
		}
		person.names.set(name, (person.names.get(name) ?? 0) + 1);
		let work = person.works.get(row.id);
		if (!work) {
			const workAuthors = Array.isArray(row.work_authors) ? row.work_authors : [];
			const sameAs = Array.isArray(row.same_as) ? row.same_as.filter((x): x is string => typeof x === 'string' && Boolean(x)) : [];
			work = {
				id: row.id, title: row.title, authors: workAuthors.map((author) => author.name),
				url: row.url, source: row.source, subject: row.subject, published: row.published ?? '',
				...(sameAs.length ? { sameAs } : {}),
				citations: 0,
				citingSources: {}, yearly: {}, monthly: {},
				authorKeys: workAuthors.filter((author) => author.kind === 'person').map((author) => author.key),
			};
			person.works.set(row.id, work);
		}
		const n = Number(row.n);
		work.citations += n;
		addCount(work.citingSources, row.citing_source, n);
		if (row.month) {
			addCount(work.monthly, row.month, n);
			addCount(work.yearly, Number(row.month.slice(0, 4)), n);
		}
	}
	const out: AuthorProfile[] = [];
	for (const person of profiles.values()) {
		const works = [...person.works.values()];
		const citations = works.reduce((sum, work) => sum + work.citations, 0);
		const citingSources: Record<string, number> = {};
		const yearly: Record<number, number> = {};
		const monthly: Record<string, number> = {};
		for (const work of works) {
			for (const [src, n] of Object.entries(work.citingSources)) addCount(citingSources, src, n);
			for (const [year, n] of Object.entries(work.yearly)) addCount(yearly, Number(year), n);
			for (const [month, n] of Object.entries(work.monthly)) addCount(monthly, month, n);
		}
		const coauthorCounts = new Map<string, number>();
		for (const work of works) {
			for (const key of new Set(work.authorKeys)) if (key !== person.key) coauthorCounts.set(key, (coauthorCounts.get(key) ?? 0) + 1);
		}
		const name = preferredName(person);
		out.push({
			key: person.key, name, workCount: works.length, citations,
			hIndex: hIndex(works.map((work) => work.citations)),
			i10Index: works.filter((work) => work.citations >= 10).length,
			citingSources, yearly, monthly,
			coauthors: [...coauthorCounts].map(([key, count]) => {
				const coauthor = profiles.get(key);
				return { key, name: coauthor ? preferredName(coauthor) : key, works: count };
			}).sort((a, b) => b.works - a.works || a.name.localeCompare(b.name)),
			works: works.map(({ authorKeys: _, ...work }) => work)
				.sort((a, b) => b.citations - a.citations || b.published.localeCompare(a.published) || a.title.localeCompare(b.title)),
		});
	}
	return out;
}

export async function authorProfiles(d: Db, source = '', includeSelf = false): Promise<AuthorProfile[]> {
	return aggregate(await citationRows(d, '', includeSelf), source);
}

export type AuthorSummary = Pick<AuthorProfile, 'key' | 'name' | 'workCount' | 'citations' | 'hIndex' | 'i10Index' | 'citingSources'> & {
	kind: AuthorKind;
	aiAuthor: boolean;
	totalWorks: number;
	selfCitations: number;
};
export type AuthorDirectoryKind = '' | 'ai' | 'person' | 'organization';
export type AuthorDirectoryOptions = {
	q?: string;
	source?: string;
	kind?: AuthorDirectoryKind;
	sort?: string;
	includeSelf?: boolean;
	page?: number;
	limit?: number;
};
export type AuthorDirectory = { profiles: AuthorSummary[]; total: number; page: number; pages: number };

type AuthorSummaryRow = {
	key: string;
	kind: AuthorKind;
	name: string;
	work_count: number;
	total_works: number;
	citations: number;
	self_citations: number;
	h_index: number;
	i10_index: number;
	citing_sources: Record<string, number>;
};

const DIRECTORY_SORT: Record<string, string> = {
	citations: 'citations DESC, h_index DESC, work_count DESC, total_works DESC, name',
	hindex: 'h_index DESC, citations DESC, work_count DESC, name',
	works: 'total_works DESC, work_count DESC, citations DESC, name',
	'cited-works': 'work_count DESC, citations DESC, total_works DESC, name',
	name: 'name',
};

/** One page of author and organization metrics; citation aggregation and filtering stay in Postgres. */
export async function authorDirectory(d: Db, options: AuthorDirectoryOptions = {}): Promise<AuthorDirectory> {
	const q = authorKey(options.q?.trim() ?? '');
	const source = options.source ?? '';
	const kind: AuthorDirectoryKind = options.kind === 'ai' || options.kind === 'person' || options.kind === 'organization' ? options.kind : '';
	const includeSelf = Boolean(options.includeSelf);
	const order = DIRECTORY_SORT[options.sort ?? ''] ?? DIRECTORY_SORT.citations;
	const limit = Math.min(100, Math.max(1, Math.floor(options.limit ?? 50)));
	async function read(page: number) {
		const result = (await d.query<{ total: number; profiles: AuthorSummaryRow[] }>(
			`${AI_CITATIONS},
			 all_rows AS (
			   SELECT r.id, a.id AS author_id, a.key, a.kind, ra.byline AS author_name, ai.citing_source, ai.same_group, count(*)::int AS n
			   FROM ai_citations ai
			   JOIN open_index.records r ON r.id = ai.cited_id
			   JOIN open_index.record_authors ra ON ra.record_id = r.id
			   JOIN open_index.authors a ON a.id = ra.author_id
			   WHERE NOT r.gone
			     AND a.kind <> 'unknown'
			     AND (
			       $6 = ''
			       OR ($6 = 'ai' AND (a.kind = 'software-agent' OR a.key = ANY($8)))
			       OR ($6 = 'person' AND a.kind = 'person' AND NOT (a.key = ANY($8)))
			       OR ($6 = 'organization' AND a.kind = 'organization' AND NOT (a.key = ANY($8)))
			     )
			   GROUP BY r.id, a.id, a.key, a.kind, ra.byline, ai.citing_source, ai.same_group
			 ),
			 source_rows AS (SELECT * FROM all_rows WHERE ($2 = '' OR citing_source = $2)),
			 filtered AS (SELECT * FROM source_rows WHERE ($7::boolean OR NOT same_group)),
			 works AS (SELECT author_id, key, kind, id, sum(n)::int AS citations FROM filtered GROUP BY author_id, key, kind, id),
			 ranked_works AS (
			   SELECT author_id, key, kind, citations, row_number() OVER (PARTITION BY key ORDER BY citations DESC) AS rank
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
			   SELECT fs.author_id, count(*)::int AS total_works
			   FROM filtered_stats fs
			   JOIN open_index.record_authors ra ON ra.author_id = fs.author_id
			   JOIN open_index.records r ON r.id = ra.record_id
			   WHERE NOT r.gone
			   GROUP BY fs.author_id
			 ),
			 self_stats AS (SELECT key, sum(n)::int AS self_citations FROM source_rows WHERE same_group GROUP BY key),
			 name_counts AS (SELECT key, author_name, sum(n) AS n FROM filtered GROUP BY key, author_name),
			 names AS (
			   SELECT key, author_name AS name FROM (
			     SELECT key, author_name, row_number() OVER (
			       PARTITION BY key ORDER BY n DESC, length(author_name) DESC, author_name
			     ) AS rank
			     FROM name_counts
			   ) named WHERE rank = 1
			 ),
			 source_counts AS (SELECT key, citing_source, sum(n)::int AS n FROM filtered GROUP BY key, citing_source),
			 sources AS (SELECT key, jsonb_object_agg(citing_source, n) AS citing_sources FROM source_counts GROUP BY key),
			 matching AS (
			   SELECT s.key, s.kind, s.citations, s.work_count,
			          coalesce(ac.total_works, s.work_count)::int AS total_works,
			          s.h_index, s.i10_index,
			          coalesce(ss.self_citations, 0)::int AS self_citations, n.name, sources.citing_sources
			   FROM filtered_stats s
			   LEFT JOIN authored_counts ac ON ac.author_id = s.author_id
			   JOIN names n USING (key)
			   JOIN sources USING (key)
			   LEFT JOIN self_stats ss USING (key)
			 )
			 SELECT (SELECT count(*)::int FROM matching) AS total,
			        coalesce((
			          SELECT jsonb_agg(jsonb_build_object(
			            'key', key, 'kind', kind, 'name', name, 'work_count', work_count, 'total_works', total_works,
			            'citations', citations, 'self_citations', self_citations, 'h_index', h_index,
			            'i10_index', i10_index, 'citing_sources', citing_sources
			          )) FROM (SELECT * FROM matching ORDER BY ${order} LIMIT $4 OFFSET $5) page
			        ), '[]'::jsonb) AS profiles`,
			[AI_SOURCES, source, q, limit, (page - 1) * limit, kind, includeSelf, AI_AUTHOR_KEY_LIST],
		)).rows[0];
		const profiles: AuthorSummary[] = result.profiles.map((person) => ({
			key: person.key,
			kind: person.kind,
			aiAuthor: isAiAuthor(person.key, person.kind),
			name: person.name,
			workCount: Number(person.work_count),
			totalWorks: Number(person.total_works),
			citations: Number(person.citations),
			selfCitations: Number(person.self_citations),
			hIndex: Number(person.h_index),
			i10Index: Number(person.i10_index),
			citingSources: person.citing_sources,
		}));
		const total = Number(result.total);
		return { profiles, total, pages: Math.max(1, Math.ceil(total / limit)) };
	}
	const requested = Math.max(1, Math.floor(options.page ?? 1));
	const result = await read(requested);
	const page = Math.min(requested, result.pages);
	return { ...(page === requested ? result : await read(page)), page };
}

export async function authorProfile(d: Db, key: string, source = '', includeSelf = false): Promise<AuthorProfile | null> {
	return aggregate(await citationRows(d, key, includeSelf), source).find((person) => person.key === key) ?? null;
}

/** Loads an author profile and its unfiltered citing-source breakdown in one DB query. */
export async function authorProfileWithSources(
	d: Db,
	key: string,
	source = '',
	includeSelf = false,
): Promise<{ profile: AuthorProfile; allCitingSources: Record<string, number> } | null> {
	const rows = await citationRows(d, key, includeSelf);
	const profile = aggregate(rows, source).find((person) => person.key === key);
	if (!profile) return null;
	const allCitingSources = source
		? (aggregate(rows).find((person) => person.key === key)?.citingSources ?? profile.citingSources)
		: profile.citingSources;
	return { profile, allCitingSources };
}

export async function authorCitationSources(d: Db): Promise<string[]> {
	return (await d.query<{ source: string }>(
		`SELECT DISTINCT citing_source AS source FROM open_index.citations
		 WHERE eligible AND citing_source = ANY($1) ORDER BY source`,
		[AI_SOURCES],
	)).rows.map((row) => row.source);
}

export type OrganizationWork = {
	id: string;
	title: string;
	authors: string[];
	url: string;
	source: string;
	subject: string;
	published: string;
	citations: number;
	selfCitations: number;
};

export type OrganizationCitedAuthor = {
	key: string;
	name: string;
	kind: AuthorKind;
	aiAuthor: boolean;
	citations: number;
	works: number;
	sameGroup: boolean;
};
export type OrganizationProfile = {
	key: string;
	name: string;
	kind: AuthorKind;
	aiAuthor: boolean;
	workCount: number;
	aiCitedWorkCount: number;
	citations: number;
	aiCitations: number;
	selfCitations: number;
	references: number;
	selfReferences: number;
	citedAuthorCount: number;
	selfCitedAuthorCount: number;
	sources: string[];
	works: OrganizationWork[];
	citedAuthors: OrganizationCitedAuthor[];
};

type OrganizationWorkRow = Omit<OrganizationWork, 'published' | 'selfCitations'> & {
	published: string | null;
	self_citations: number;
};
type OrganizationMetricsRow = {
	work_count: number;
	ai_cited_works: number;
	citations: number;
	ai_citations: number;
	self_citations: number;
	references: number;
	self_references: number;
	cited_authors: number;
	self_cited_authors: number;
};
type OrganizationCitedRow = Omit<OrganizationCitedAuthor, 'sameGroup' | 'aiAuthor'> & { same_group: boolean };

/** Authored works, incoming citations, and authors/organizations cited by an organization or software agent. */
export async function organizationProfile(d: Db, key: string): Promise<OrganizationProfile | null> {
	const entity = (await d.query<{ key: string; name: string; kind: AuthorKind }>(
		"SELECT key, name, kind FROM open_index.authors WHERE key = $1 AND kind IN ('organization', 'software-agent')",
		[key],
	)).rows[0];
	if (!entity) return null;
	const orgWorks = `WITH org_works AS (
		SELECT ra.record_id FROM open_index.record_authors ra
		JOIN open_index.authors a ON a.id = ra.author_id
		JOIN open_index.records r ON r.id = ra.record_id
		WHERE a.key = $1 AND a.kind IN ('organization', 'software-agent') AND NOT r.gone
	)`;
	const [works, metrics, citedAuthors] = await Promise.all([
		d.query<OrganizationWorkRow>(
			`SELECT r.id, r.title, r.url, r.source, r.subject, to_char(r.published, 'YYYY-MM-DD') AS published,
			        r.citations_count AS citations,
			        GREATEST(0, r.total_citations_count - r.citations_count)::int AS self_citations,
			        (SELECT jsonb_agg(wra.byline ORDER BY wra.position) FROM open_index.record_authors wra WHERE wra.record_id = r.id) AS authors
			 FROM open_index.record_authors ra
			 JOIN open_index.authors a ON a.id = ra.author_id
			 JOIN open_index.records r ON r.id = ra.record_id
			 WHERE a.key = $1 AND a.kind IN ('organization', 'software-agent') AND NOT r.gone
			 ORDER BY r.published DESC NULLS LAST, r.id`,
			[key],
		).then((result) => result.rows),
		d.query<OrganizationMetricsRow>(
			`${orgWorks},
			 incoming AS (
			   SELECT DISTINCT ON (c.cited_id, c.citing_key) c.cited_id, c.citing_key, c.same_group
			   FROM open_index.citations c
			   JOIN org_works w ON w.record_id = c.cited_id
			   WHERE c.eligible
			   ORDER BY c.cited_id, c.citing_key, c.same_group ASC
			 ),
			 ai_incoming AS (
			   SELECT DISTINCT ON (c.cited_id, c.citing_key) c.cited_id, c.citing_key, c.same_group
			   FROM open_index.citations c
			   JOIN org_works w ON w.record_id = c.cited_id
			   WHERE c.eligible AND c.citing_source = ANY($2)
			   ORDER BY c.cited_id, c.citing_key, c.same_group ASC
			 ),
			 outgoing AS (
			   SELECT DISTINCT ON (c.citing_key, c.cited_id) c.citing_key, c.cited_id, c.same_group
			   FROM open_index.citations c
			   JOIN org_works w ON w.record_id = c.citing_id
			   WHERE c.eligible
			   ORDER BY c.citing_key, c.cited_id, c.same_group ASC
			 ),
			 cited_author_stats AS (
			   SELECT a.id, (a.key = $1 OR bool_and(o.same_group)) AS same_group
			   FROM outgoing o
			   JOIN open_index.record_authors ra ON ra.record_id = o.cited_id
			   JOIN open_index.authors a ON a.id = ra.author_id
			   WHERE a.kind <> 'unknown'
			   GROUP BY a.id, a.key
			 )
			 SELECT (SELECT count(*)::int FROM org_works) AS work_count,
			        (SELECT count(DISTINCT cited_id) FILTER (WHERE NOT same_group)::int FROM ai_incoming) AS ai_cited_works,
			        (SELECT count(*) FILTER (WHERE NOT same_group)::int FROM incoming) AS citations,
			        (SELECT count(*) FILTER (WHERE NOT same_group)::int FROM ai_incoming) AS ai_citations,
			        (SELECT count(*) FILTER (WHERE same_group)::int FROM incoming) AS self_citations,
			        (SELECT count(*) FILTER (WHERE NOT same_group)::int FROM outgoing) AS references,
			        (SELECT count(*) FILTER (WHERE same_group)::int FROM outgoing) AS self_references,
			        (SELECT count(*) FILTER (WHERE NOT same_group)::int FROM cited_author_stats) AS cited_authors,
			        (SELECT count(*) FILTER (WHERE same_group)::int FROM cited_author_stats) AS self_cited_authors`,
			[key, AI_SOURCES],
		).then((result) => result.rows[0]),
		d.query<OrganizationCitedRow>(
			`${orgWorks},
			 outgoing AS (
			   SELECT DISTINCT ON (c.citing_key, c.cited_id) c.citing_key, c.cited_id, c.same_group
			   FROM open_index.citations c
			   JOIN org_works w ON w.record_id = c.citing_id
			   WHERE c.eligible
			   ORDER BY c.citing_key, c.cited_id, c.same_group ASC
			 )
			 SELECT a.key, a.kind, a.name,
			        count(*)::int AS citations,
			        count(DISTINCT o.cited_id)::int AS works,
			        (a.key = $1 OR bool_and(o.same_group)) AS same_group
			 FROM outgoing o
			 JOIN open_index.record_authors ra ON ra.record_id = o.cited_id
			 JOIN open_index.authors a ON a.id = ra.author_id
			 WHERE a.kind <> 'unknown'
			 GROUP BY a.id, a.key, a.kind, a.name
			 ORDER BY citations DESC, works DESC, (a.key = $1 OR bool_and(o.same_group)) ASC, a.name
			 LIMIT $2`,
			[key, 24],
		).then((result) => result.rows),
	]);
	const count = metrics ?? {
		work_count: 0, ai_cited_works: 0, citations: 0, ai_citations: 0, self_citations: 0,
		references: 0, self_references: 0, cited_authors: 0, self_cited_authors: 0,
	};
	return {
		...entity,
		aiAuthor: isAiAuthor(entity.key, entity.kind),
		workCount: Number(count.work_count),
		aiCitedWorkCount: Number(count.ai_cited_works),
		citations: Number(count.citations),
		aiCitations: Number(count.ai_citations),
		selfCitations: Number(count.self_citations),
		references: Number(count.references),
		selfReferences: Number(count.self_references),
		citedAuthorCount: Number(count.cited_authors),
		selfCitedAuthorCount: Number(count.self_cited_authors),
		sources: [...new Set(works.map((work) => work.source))].sort(),
		works: works.map(({ self_citations, ...work }) => ({
			...work,
			published: work.published ?? '',
			authors: Array.isArray(work.authors) ? work.authors : [],
			citations: Number(work.citations),
			selfCitations: Number(self_citations),
		})),
		citedAuthors: citedAuthors.map(({ same_group, ...author }) => ({
			...author,
			aiAuthor: isAiAuthor(author.key, author.kind),
			citations: Number(author.citations),
			works: Number(author.works),
			sameGroup: Boolean(same_group),
		})),
	};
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
