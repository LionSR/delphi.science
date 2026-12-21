// Author-level citation impact from indexed AI research sources, backed by open_index.authors and record_authors.
// Single source of truth for /authors, /authors/[name], and /sitemap/authors.xml using Google Scholar semantics:
// every distinct eligible (cited_id, citing_key) edge from AI_RESEARCH_SOURCE_LIST counts once, including self-citations.
import type { Db } from '#lib/db.ts';
import { AI_RESEARCH_SOURCE_LIST, isAiResearchSource } from './citations.ts';
import { versionIds, versionUsage } from './model-usage.ts';

export const AI_CITATIONS_SOURCES = [...AI_RESEARCH_SOURCE_LIST];

/** True for works published in an AI, formal-proof, or research-software source, or explicitly marked ai-generated. */
export function isAiResearchWork(source: string, origin = ''): boolean {
	return isAiResearchSource(source) || origin === 'ai-generated';
}

export type AuthorKind = 'person' | 'organization' | 'software-agent';
export type WorkAuthor = { key: string; name: string; kind: AuthorKind };
export type RecordAuthorLink = WorkAuthor & { record_id: string; position: number; has_profile?: boolean };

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
 * every distinct eligible (cited_work_id, citing_work_id) edge from AI_RESEARCH_SOURCE_LIST counts once,
 * lifting both ends through open_index.work_records (via open_index.work_citations), excluding intra-work
 * self-citations between representations of the same work, and collapsing multiple relations from one citing work to one.
 */
export function aiCitationsCte(aiSourcesParam = '$1', citedFilter = ''): string {
	return `ai_citations AS (
   SELECT DISTINCT ON (wc.cited_work_id, wc.citing_work_id)
          wc.cited_work_id AS work_id, wc.citing_work_id AS citing_key, wc.citing_source,
          coalesce(wc.cited_at, citing.published) AS cited_at
   FROM open_index.work_citations wc
   LEFT JOIN open_index.records citing ON citing.id = wc.citing_id
   WHERE wc.eligible AND wc.citing_source = ANY(${aiSourcesParam})${citedFilter ? ` AND ${citedFilter}` : ''}
   ORDER BY wc.cited_work_id, wc.citing_work_id,
            (wc.citing_id = wc.citing_work_id) DESC NULLS LAST,
            (wc.relation = 'cites') DESC,
            coalesce(wc.cited_at, citing.published) DESC NULLS LAST
 )`;
}

/** Shared SQL FROM/WHERE matching person profile eligibility in authorProfile() so /sitemap/authors.xml emits zero 404s. */
export const CITED_PERSON_FROM = `
	FROM open_index.work_citations wc
	LEFT JOIN open_index.work_records wr ON wr.work_id = wc.cited_work_id
	JOIN open_index.records r ON r.id = coalesce(wr.record_id, wc.cited_work_id) AND NOT r.gone
	JOIN open_index.record_authors ra ON ra.record_id = r.id
	JOIN open_index.authors raw_a ON raw_a.id = ra.author_id
	JOIN open_index.authors a ON a.id = coalesce(raw_a.canonical_id, raw_a.id) AND a.kind = 'person'
	WHERE wc.eligible AND wc.citing_source = ANY($1)
`;

export type AuthorWork = {
	id: string;
	title: string;
	authors: string[];
	url: string;
	source: string;
	subject: string;
	published: string;
	family: string;
	familyTitle: string;
	referenceCount: number;
	resolvedReferenceCount: number;
	sameAs?: string[];
	aiProviders?: string[];
	aiModelIds?: string[];
	aiDisclosure?: string;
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

export type AuthorScopeOption = { value: string; label: string };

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
	bibliographyReferences: number;
	resolvedBibliographyReferences: number;
	releaseOptions: AuthorScopeOption[];
	familyOptions: AuthorScopeOption[];
	fieldOptions: AuthorScopeOption[];
	citedAuthorCount: number;
	citedAuthors: CitedAuthorSummary[];
};

export type AuthorSummary = Pick<
	AuthorProfile,
	'key' | 'name' | 'kind' | 'aiAuthor' | 'workCount' | 'aiWorks' | 'citations' | 'hIndex' | 'i10Index' | 'citingSources' | 'monthly'
>;
export type AuthorDirectoryKind = '' | 'ai' | 'person' | 'organization';
/** Which authored works count: all, non-arXiv (AI, formal-proof, or research-software sources), or AI-generated only. */
export type AuthorWorkScope = '' | 'non-arxiv' | 'ai-generated';
export type AuthorDirectoryOptions = {
	q?: string;
	source?: string;
	kind?: AuthorDirectoryKind;
	works?: AuthorWorkScope;
	sort?: string;
	page?: number;
	limit?: number;
};
export type AuthorDirectory = { profiles: AuthorSummary[]; total: number; page: number; pages: number };
export type AuthorScopeCounts = { all: number; nonArxiv: number; aiGenerated: number };

export function parseAuthorWorkScope(value: string | undefined): AuthorWorkScope {
	return value === 'non-arxiv' || value === 'ai-generated' ? value : '';
}

/** Splits the legacy semicolon-delimited byline and puts "Family, Given" names into reading order. */
export function parseAuthorNames(byline: string | null | undefined): string[] {
	return (byline ?? '').split(';').map((part) => {
		let name = part.trim().replace(/\s+/g, ' ');
		name = name.replace(/\$\^\{?[0-9*†‡,]+\}?\$/g, '').replace(/\{([^{}\\]+)\}/g, '$1');
		name = name.replace(/^with\s+ai\s+assistance\s+/i, '').replace(/^with\s+(?:an?\s+)?(?:appendix|appendices|contributions?)\s+by\s+/i, '');
		if (!/^(?:codex|claude|gemini|aristotle|gpt|grok|opus|sonnet)\b/i.test(name)) {
			name = name.replace(/\s*\([^()]{2,}\)\s*/g, ' ');
		}
		name = name
			.replace(/\s+with\s+(?:claude|codex|gpt(?:-[0-9a-z.]+)?|gemini|aristotle|ai(?:\s+assistance)?)\s*$/i, '')
			.replace(/(?:,\s*|\s+)(?:ph\.?\s*d\.?|m\.?\s*d\.?|sc\.?\s*d\.?|d\.?\s*phil\.?)\s*$/i, '')
			.replace(/^(?:(?:prof|dr)\.?\s+)+(?=\S+\s+\S)/i, '')
			.replace(/[,;:]+\s*$/, '')
			.replace(/\s+/g, ' ')
			.trim();
		const halves = name.split(',').map((s) => s.trim());
		if (halves.length === 2 && halves.every(Boolean)) {
			return /^(?:jr\.?|sr\.?|ii|iii|iv|v)$/i.test(halves[1]) ? `${halves[0]} ${halves[1]}` : `${halves[1]} ${halves[0]}`;
		}
		return name;
	}).filter(Boolean);
}

const folded = (name: string) => name.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

/** Matches the database key for normalized names and route parameters. */
export function authorKey(name: string): string {
	return folded(name).replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '');
}

export function authorPath(key: string, source = '', works: AuthorWorkScope = ''): string {
	const params = new URLSearchParams();
	if (source) params.set('source', source);
	if (works) params.set('works', works);
	const qs = params.toString();
	return `/authors/${encodeURIComponent(key)}${qs ? `?${qs}` : ''}`;
}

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
	const works = parseAuthorWorkScope(options.works);
	const order = DIRECTORY_SORT[options.sort ?? ''] ?? DIRECTORY_SORT.citations;
	const limit = Math.min(100, Math.max(1, Math.floor(options.limit ?? 50)));
	async function read(page: number) {
		const result = (
			await d.query<{ total: number; profiles: AuthorSummaryRow[] }>(
				`WITH ${aiCitationsCte('$1')},
			 cited_work_ids AS (
			   SELECT DISTINCT work_id FROM ai_citations
			 ),
			 cited_work_members AS (
			   SELECT cw.work_id, cw.work_id AS record_id FROM cited_work_ids cw
			   UNION
			   SELECT cw.work_id, wr.record_id
			   FROM cited_work_ids cw
			   JOIN open_index.work_records wr ON wr.work_id = cw.work_id
			 ),
			 cited_work_scope AS (
			   SELECT cwm.work_id,
			          bool_or(r.source = ANY($1) OR r.origin = 'ai-generated') AS is_ai_work,
			          bool_or(r.origin = 'ai-generated') AS is_ai_generated
			   FROM cited_work_members cwm
			   JOIN open_index.records r ON r.id = cwm.record_id AND NOT r.gone
			   GROUP BY cwm.work_id
			 ),
			 cited_work_authors AS (
			   SELECT DISTINCT ON (a.id, cwm.work_id)
			          cwm.work_id, a.id AS author_id, a.key, a.kind,
			          CASE WHEN raw_a.canonical_id IS NULL THEN ra.byline ELSE a.name END AS author_name
			   FROM cited_work_members cwm
			   JOIN open_index.records r ON r.id = cwm.record_id AND NOT r.gone
			   JOIN open_index.record_authors ra ON ra.record_id = r.id
			   JOIN open_index.authors raw_a ON raw_a.id = ra.author_id
			   JOIN open_index.authors a ON a.id = coalesce(raw_a.canonical_id, raw_a.id)
			   WHERE a.kind <> 'unknown'
			   ORDER BY a.id, cwm.work_id, (raw_a.canonical_id IS NULL) DESC, (r.id = cwm.work_id) DESC, ra.position
			 ),
			 filtered AS (
			   SELECT cwa.work_id AS id, cwa.author_id, cwa.key, cwa.kind, cwa.author_name, ai.citing_source,
			          to_char(ai.cited_at, 'YYYY-MM') AS month, count(*)::int AS n
			   FROM ai_citations ai
			   JOIN cited_work_authors cwa ON cwa.work_id = ai.work_id
			   JOIN cited_work_scope cws ON cws.work_id = ai.work_id
			   WHERE ($2 = '' OR ai.citing_source = $2)
			     AND ($8 = '' OR ($8 = 'non-arxiv' AND cws.is_ai_work) OR ($8 = 'ai-generated' AND cws.is_ai_generated))
			     AND (
			       $6 = ''
			       OR ($6 = 'ai' AND (cwa.kind = 'software-agent' OR cwa.key = ANY($7)))
			       OR ($6 = 'person' AND cwa.kind = 'person' AND NOT (cwa.key = ANY($7)))
			       OR ($6 = 'organization' AND cwa.kind = 'organization' AND NOT (cwa.key = ANY($7)))
			     )
			   GROUP BY cwa.work_id, cwa.author_id, cwa.key, cwa.kind, cwa.author_name, ai.citing_source, to_char(ai.cited_at, 'YYYY-MM')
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
			   SELECT * FROM stats
			   WHERE ($3 = '' OR strpos(key, $3) > 0
			          OR EXISTS (
			            SELECT 1 FROM open_index.authors alias
			            WHERE alias.canonical_id = stats.author_id AND strpos(alias.key, $3) > 0
			          ))
			 ),
			 filtered_author_members AS (
			   SELECT fs.author_id AS canon_id, fs.author_id AS member_id FROM filtered_stats fs
			   UNION ALL
			   SELECT fs.author_id AS canon_id, a.id AS member_id
			   FROM filtered_stats fs
			   JOIN open_index.authors a ON a.canonical_id = fs.author_id
			 ),
			 authored_counts AS (
			   SELECT fam.canon_id AS author_id, count(DISTINCT coalesce(wr.work_id, r.id))::int AS ai_works
			   FROM filtered_author_members fam
			   JOIN open_index.record_authors ra ON ra.author_id = fam.member_id
			   JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
			   LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
			   WHERE ($8 = 'ai-generated' AND (
			          r.origin = 'ai-generated'
			          OR EXISTS (
			            SELECT 1
			            FROM open_index.work_records mwr
			            JOIN open_index.records mr ON mr.id = mwr.record_id AND NOT mr.gone
			            WHERE mwr.work_id = coalesce(wr.work_id, r.id) AND mr.origin = 'ai-generated'
			          )))
			      OR ($8 <> 'ai-generated' AND (
			          (r.source = ANY($1) OR r.origin = 'ai-generated')
			          OR EXISTS (
			            SELECT 1
			            FROM open_index.work_records mwr
			            JOIN open_index.records mr ON mr.id = mwr.record_id AND NOT mr.gone
			            WHERE mwr.work_id = coalesce(wr.work_id, r.id)
			              AND (mr.source = ANY($1) OR mr.origin = 'ai-generated')
			          )))
			   GROUP BY fam.canon_id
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
				[AI_CITATIONS_SOURCES, source, q, limit, (page - 1) * limit, kind, AI_AUTHOR_KEY_LIST, works],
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
	work_id: string;
	id: string;
	title: string;
	url: string;
	source: string;
	origin: string;
	subject: string;
	published: string | null;
	family: string;
	family_title: string;
	reference_count: number;
	resolved_reference_count: number;
	same_as: string[] | null;
	companion_ids: string[] | null;
	is_ai_work: boolean;
	is_ai_generated: boolean;
	member_sources: string[] | null;
	ai_providers: string[] | null;
	ai_model_ids: string[] | null;
	ai_disclosure: string | null;
	author_name: string;
	primary_authors: WorkAuthor[] | null;
	work_authors: WorkAuthor[] | null;
};
type WorkCitationRow = {
	id: string;
	citing_source: string;
	versions: string[];
	month: string | null;
	n: number;
};
type OutgoingSummaryRow = {
	references: number;
	cited_author_count: number;
	cited_authors: Omit<CitedAuthorSummary, 'aiAuthor'>[];
};

/** Loads a unified Google-Scholar-style profile for any person, organization, or software agent, plus its citing sources and per-scope citation counts. */
export async function authorProfileWithSources(
	d: Db,
	key: string,
	source = '',
	works: AuthorWorkScope = '',
	release = '',
	family = '',
	field = '',
): Promise<{
	profile: AuthorProfile;
	allCitingSources: Record<string, number>;
	monthlyBySource: Record<string, Record<string, number>>;
	citingModels: ReturnType<typeof versionUsage>;
	scopeCounts: AuthorScopeCounts;
} | null> {
	const scope = parseAuthorWorkScope(works);
	const entity = (await d.query<EntityRow>(
		`SELECT coalesce(ca.id, a.id) AS id,
		        coalesce(ca.key, a.key) AS key,
		        coalesce(ca.name, a.name) AS name,
		        coalesce(ca.kind, a.kind) AS kind
		 FROM open_index.authors a
		 LEFT JOIN open_index.authors ca ON ca.id = a.canonical_id
		 WHERE a.key = $1 AND coalesce(ca.kind, a.kind) <> 'unknown'`,
		[key],
	)).rows[0];
	if (!entity) return null;

	const isOrg = entity.kind !== 'person';
	const [workRows, citationRows, outgoing] = await Promise.all([
		d.query<AuthoredWorkRow>(
			`WITH entity_authors AS (
			   SELECT id, canonical_id FROM open_index.authors WHERE id = $1
			   UNION ALL
			   SELECT id, canonical_id FROM open_index.authors WHERE canonical_id = $1
			 ),
			 authored_raw AS (
			   SELECT DISTINCT ON (coalesce(wr.work_id, r.id))
			          coalesce(wr.work_id, r.id) AS work_id,
			          CASE WHEN ea.canonical_id IS NULL THEN ra.byline ELSE $3 END AS author_name
			   FROM entity_authors ea
			   JOIN open_index.record_authors ra ON ra.author_id = ea.id
			   JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
			   LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
			   ORDER BY coalesce(wr.work_id, r.id), (ea.canonical_id IS NULL) DESC, (r.id = coalesce(wr.work_id, r.id)) DESC, ra.position
			 ),
			 work_members AS (
			   SELECT aw.work_id, aw.work_id AS record_id FROM authored_raw aw
			   UNION
			   SELECT aw.work_id, wr.record_id
			   FROM authored_raw aw
			   JOIN open_index.work_records wr ON wr.work_id = aw.work_id
			 ),
			 work_meta AS (
			   SELECT wm.work_id,
			          bool_or(mr.source = ANY($2) OR mr.origin = 'ai-generated') AS is_ai_work,
			          bool_or(mr.origin = 'ai-generated') AS is_ai_generated,
			          array_agg(DISTINCT mr.source) AS member_sources,
			          coalesce(array_agg(DISTINCT mr.id ORDER BY mr.id) FILTER (WHERE mr.id <> wm.work_id), ARRAY[]::text[]) AS companion_ids
			   FROM work_members wm
			   JOIN open_index.records mr ON mr.id = wm.record_id AND NOT mr.gone
			   GROUP BY wm.work_id
			 ),
			 primary_rec AS (
			   SELECT DISTINCT ON (wm.work_id)
			          wm.work_id, mr.id, mr.title, mr.url, mr.source, mr.origin, mr.subject,
			          mr.published, mr.family, coalesce(mr.record->>'family_title', '') AS family_title,
			          mr.record->'same_as' AS same_as,
			          mr.ai_providers, mr.record->'ai_model_ids' AS ai_model_ids, mr.ai_disclosure
			   FROM work_members wm
			   JOIN open_index.records mr ON mr.id = wm.record_id AND NOT mr.gone
			   ORDER BY wm.work_id, (mr.id = wm.work_id) DESC, mr.id
			 )
			 SELECT aw.work_id, p.id, p.title, p.url, p.source, p.origin, p.subject,
			        to_char(p.published, 'YYYY-MM-DD') AS published,
			        p.family,
			        p.family_title,
			        (SELECT count(*)::int FROM open_index.record_references rr
			         WHERE rr.citing_id IN (SELECT m_ref.record_id FROM work_members m_ref WHERE m_ref.work_id = aw.work_id)) AS reference_count,
			        (SELECT count(*)::int FROM open_index.record_references rr
			         WHERE rr.citing_id IN (SELECT m_ref.record_id FROM work_members m_ref WHERE m_ref.work_id = aw.work_id)
			           AND rr.resolved_id IS NOT NULL) AS resolved_reference_count,
			        p.same_as,
			        p.ai_providers,
			        p.ai_model_ids,
			        p.ai_disclosure,
			        wm.companion_ids,
			        wm.is_ai_work,
			        wm.is_ai_generated,
			        wm.member_sources,
			        aw.author_name,
			        (SELECT jsonb_agg(jsonb_build_object('key', coalesce(wca.key, wa.key), 'name', wra.byline, 'kind', coalesce(wca.kind, wa.kind)) ORDER BY wra.position)
			         FROM open_index.record_authors wra
			         JOIN open_index.authors wa ON wa.id = wra.author_id
			         LEFT JOIN open_index.authors wca ON wca.id = wa.canonical_id
			         WHERE wra.record_id = p.id) AS primary_authors,
			        (SELECT jsonb_agg(jsonb_build_object('key', key, 'name', name, 'kind', kind) ORDER BY is_primary DESC, min_pos)
			         FROM (
			           SELECT coalesce(wca.key, wa.key) AS key,
			                  (array_agg(CASE WHEN wa.canonical_id IS NULL THEN wra.byline ELSE wca.name END
			                             ORDER BY (wa.canonical_id IS NULL) DESC, (wra.record_id = p.id) DESC, wra.position))[1] AS name,
			                  coalesce(wca.kind, wa.kind) AS kind,
			                  bool_or(wra.record_id = p.id) AS is_primary,
			                  min(wra.position) AS min_pos
			           FROM work_members m2
			           JOIN open_index.records mr2 ON mr2.id = m2.record_id AND NOT mr2.gone
			           JOIN open_index.record_authors wra ON wra.record_id = mr2.id
			           JOIN open_index.authors wa ON wa.id = wra.author_id
			           LEFT JOIN open_index.authors wca ON wca.id = wa.canonical_id
			           WHERE m2.work_id = aw.work_id
			           GROUP BY coalesce(wca.id, wa.id), coalesce(wca.key, wa.key), coalesce(wca.kind, wa.kind)
			         ) dedup_authors) AS work_authors
			 FROM authored_raw aw
			 JOIN primary_rec p ON p.work_id = aw.work_id
			 JOIN work_meta wm ON wm.work_id = aw.work_id
			 WHERE wm.is_ai_work
			    OR EXISTS (
			      SELECT 1
			      FROM work_members m3
			      JOIN open_index.citations c ON c.cited_id = m3.record_id
			      LEFT JOIN open_index.work_records cwr ON cwr.record_id = coalesce(c.citing_id, c.citing_key)
			      WHERE m3.work_id = aw.work_id
			        AND c.eligible
			        AND c.citing_source = ANY($2)
			        AND coalesce(cwr.work_id, c.citing_id, c.citing_key) <> aw.work_id
			    )
			 ORDER BY p.published DESC NULLS LAST, p.id`,
			[entity.id, AI_CITATIONS_SOURCES, entity.name],
		).then((r) => r.rows),
		d.query<WorkCitationRow>(
			`WITH entity_authors AS (
			   SELECT id FROM open_index.authors WHERE id = $2
			   UNION ALL
			   SELECT id FROM open_index.authors WHERE canonical_id = $2
			 ),
			 author_work_ids AS (
			   SELECT DISTINCT coalesce(wr.work_id, r.id) AS work_id
			   FROM entity_authors ea
			   JOIN open_index.record_authors ra ON ra.author_id = ea.id
			   JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
			   LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
			 ),
			 author_work_members AS (
			   SELECT w.work_id, w.work_id AS record_id FROM author_work_ids w
			   UNION
			   SELECT w.work_id, wr.record_id
			   FROM author_work_ids w
			   JOIN open_index.work_records wr ON wr.work_id = w.work_id
			 ),
			 ai_citations AS (
			   SELECT DISTINCT ON (m.work_id, coalesce(cwr.work_id, c.citing_id, c.citing_key))
			          m.work_id,
			          coalesce(cwr.work_id, c.citing_id, c.citing_key) AS citing_key,
			          c.citing_source, c.citing_id,
			          coalesce(c.cited_at, citing.published) AS cited_at
			   FROM author_work_members m
			   JOIN open_index.citations c ON c.cited_id = m.record_id
			   LEFT JOIN open_index.work_records cwr ON cwr.record_id = coalesce(c.citing_id, c.citing_key)
			   LEFT JOIN open_index.records citing ON citing.id = c.citing_id
			   WHERE c.eligible
			     AND c.citing_source = ANY($1)
			     AND coalesce(cwr.work_id, c.citing_id, c.citing_key) <> m.work_id
			   ORDER BY m.work_id, coalesce(cwr.work_id, c.citing_id, c.citing_key),
			            (c.citing_id = coalesce(cwr.work_id, c.citing_id, c.citing_key)) DESC NULLS LAST,
			            (c.relation = 'cites') DESC,
			            coalesce(c.cited_at, citing.published) DESC NULLS LAST
			 )
			 SELECT ai.work_id AS id, ai.citing_source, to_char(ai.cited_at, 'YYYY-MM') AS month,
			        ${versionIds('ai.citing_id')} AS versions, count(*)::int AS n
			 FROM ai_citations ai
			 GROUP BY 1, 2, 3, 4`,
			[AI_CITATIONS_SOURCES, entity.id],
		).then((r) => r.rows),
		isOrg
			? d.query<OutgoingSummaryRow>(
				`WITH entity_authors AS (
				   SELECT id FROM open_index.authors WHERE id = $1
				   UNION ALL
				   SELECT id FROM open_index.authors WHERE canonical_id = $1
				 ),
				 author_work_ids AS (
				   SELECT DISTINCT coalesce(wr.work_id, r.id) AS work_id
				   FROM entity_authors ea
				   JOIN open_index.record_authors ra ON ra.author_id = ea.id
				   JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
				   LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
				   WHERE ($3 = '' OR to_char(r.published, 'YYYY-MM') = $3)
				     AND ($4 = '' OR r.family = $4)
				     AND ($5 = '' OR r.subject = $5)
				 ),
				 author_work_members AS (
				   SELECT w.work_id, w.work_id AS record_id FROM author_work_ids w
				   UNION
				   SELECT w.work_id, wr.record_id
				   FROM author_work_ids w
				   JOIN open_index.work_records wr ON wr.work_id = w.work_id
				 ),
				 outgoing AS (
				   SELECT DISTINCT m.work_id AS citing_work_id, coalesce(twr.work_id, c.cited_id) AS cited_work_id
				   FROM author_work_members m
				   JOIN open_index.citations c ON c.citing_id = m.record_id
				   JOIN open_index.records cited ON cited.id = c.cited_id AND NOT cited.gone
				   LEFT JOIN open_index.work_records twr ON twr.record_id = c.cited_id
				   WHERE c.eligible
				     AND coalesce(twr.work_id, c.cited_id) <> m.work_id
				 ),
				 cited_work_ids AS (
				   SELECT DISTINCT cited_work_id AS work_id FROM outgoing
				 ),
				 cited_work_members AS (
				   SELECT cw.work_id, cw.work_id AS record_id FROM cited_work_ids cw
				   UNION
				   SELECT cw.work_id, wr.record_id
				   FROM cited_work_ids cw
				   JOIN open_index.work_records wr ON wr.work_id = cw.work_id
				 ),
				 cited_work_authors AS (
				   SELECT DISTINCT ON (a.id, cwm.work_id)
				          cwm.work_id, a.id AS author_id, a.key, a.kind, a.name
				   FROM cited_work_members cwm
				   JOIN open_index.records r ON r.id = cwm.record_id AND NOT r.gone
				   JOIN open_index.record_authors ra ON ra.record_id = r.id
				   JOIN open_index.authors raw_a ON raw_a.id = ra.author_id
				   JOIN open_index.authors a ON a.id = coalesce(raw_a.canonical_id, raw_a.id)
				   WHERE a.kind <> 'unknown'
				   ORDER BY a.id, cwm.work_id, (raw_a.canonical_id IS NULL) DESC, (r.id = cwm.work_id) DESC, ra.position
				 ),
				 per_author AS (
				   SELECT cwa.key, cwa.kind, cwa.name,
				          count(*)::int AS citations,
				          count(DISTINCT o.cited_work_id)::int AS works
				   FROM outgoing o
				   JOIN cited_work_authors cwa ON cwa.work_id = o.cited_work_id
				   GROUP BY cwa.author_id, cwa.key, cwa.kind, cwa.name
				 )
				 SELECT (SELECT count(*)::int FROM outgoing) AS references,
				        (SELECT count(*)::int FROM per_author) AS cited_author_count,
				        coalesce((
				          SELECT jsonb_agg(jsonb_build_object(
				            'key', key, 'kind', kind, 'name', name, 'citations', citations, 'works', works
				          )) FROM (SELECT * FROM per_author ORDER BY citations DESC, works DESC, name LIMIT $2) top
				        ), '[]'::jsonb) AS cited_authors`,
				[entity.id, 24, release, family, field],
			).then((r) => r.rows[0])
			: Promise.resolve(undefined),
	]);

	// Per-scope citation totals (respecting the citing-source filter) so the profile can offer non-empty scope pills.
	const citesByWork = new Map<string, number>();
	for (const row of citationRows) {
		if (source && row.citing_source !== source) continue;
		citesByWork.set(row.id, (citesByWork.get(row.id) ?? 0) + Number(row.n));
	}
	const scopeCounts: AuthorScopeCounts = { all: 0, nonArxiv: 0, aiGenerated: 0 };
	const inScope = new Set<string>();
	for (const row of workRows) {
		const c = citesByWork.get(row.work_id) ?? 0;
		scopeCounts.all += c;
		if (row.is_ai_work) scopeCounts.nonArxiv += c;
		if (row.is_ai_generated) scopeCounts.aiGenerated += c;
		if (!scope || (scope === 'non-arxiv' && row.is_ai_work) || (scope === 'ai-generated' && row.is_ai_generated)) inScope.add(row.work_id);
	}

	const allCitingSources: Record<string, number> = {};
	for (const row of citationRows) if (inScope.has(row.id)) addCount(allCitingSources, row.citing_source, Number(row.n));

	const releaseOptions = [...new Set(workRows.map((row) => row.published?.slice(0, 7) ?? '').filter(Boolean))]
		.sort((a, b) => b.localeCompare(a))
		.map((value) => ({ value, label: value }));
	const familyByKey = new Map<string, string>();
	for (const row of workRows) {
		if (row.family && !familyByKey.has(row.family)) familyByKey.set(row.family, row.family_title || `Family ${row.family}`);
	}
	const familyOptions = [...familyByKey].map(([value, label]) => ({ value, label }));
	const fieldOptions = [...new Set(workRows.map((row) => row.subject).filter(Boolean))]
		.sort()
		.map((value) => ({ value, label: value }));

	type WorkBucket = AuthorWork & { authorName: string; personAuthors: WorkAuthor[]; isAiWork: boolean; isAiGenerated: boolean; memberSources: string[] };
	const worksById = new Map<string, WorkBucket>();
	for (const row of workRows) {
		if (!inScope.has(row.work_id)) continue;
		if (release && (row.published ?? '').slice(0, 7) !== release) continue;
		if (family && row.family !== family) continue;
		if (field && row.subject !== field) continue;
		const primaryAuthors = Array.isArray(row.primary_authors) ? row.primary_authors : [];
		const workAuthors = Array.isArray(row.work_authors) ? row.work_authors : [];
		const displayAuthors = primaryAuthors.length ? primaryAuthors : workAuthors;
		const sameAsRaw = [
			...(Array.isArray(row.same_as) ? row.same_as : []),
			...(Array.isArray(row.companion_ids) ? row.companion_ids : []),
		].filter((x): x is string => typeof x === 'string' && Boolean(x) && x !== row.id);
		const sameAs = [...new Set(sameAsRaw)];
		const aiProviders = Array.isArray(row.ai_providers) ? row.ai_providers.filter((x): x is string => typeof x === 'string' && Boolean(x)) : [];
		const aiModelIds = Array.isArray(row.ai_model_ids) ? row.ai_model_ids.filter((x): x is string => typeof x === 'string' && Boolean(x)) : [];
		const aiDisclosure = typeof row.ai_disclosure === 'string' && row.ai_disclosure ? row.ai_disclosure : (aiProviders.length ? 'declared' : '');
		worksById.set(row.work_id, {
			id: row.id,
			title: row.title,
			authors: displayAuthors.map((a) => a.name),
			url: row.url,
			source: row.source,
			subject: row.subject,
			published: row.published ?? '',
			family: row.family ?? '',
			familyTitle: row.family_title ?? '',
			referenceCount: Number(row.reference_count ?? 0),
			resolvedReferenceCount: Number(row.resolved_reference_count ?? 0),
			...(sameAs.length ? { sameAs } : {}),
			...(aiProviders.length ? { aiProviders } : {}),
			...(aiModelIds.length ? { aiModelIds } : {}),
			...(aiDisclosure ? { aiDisclosure } : {}),
			citations: 0,
			citingSources: {},
			yearly: {},
			monthly: {},
			authorName: row.author_name,
			personAuthors: workAuthors.filter((a) => a.kind === 'person'),
			isAiWork: Boolean(row.is_ai_work),
			isAiGenerated: Boolean(row.is_ai_generated),
			memberSources: Array.isArray(row.member_sources) ? row.member_sources : [row.source],
		});
	}

	// Retain the source/month intersection while the filtered, deduplicated work pairs are still available.
	const monthlyBySource: Record<string, Record<string, number>> = {};
	const included = citationRows.filter((row) => (!source || row.citing_source === source) && worksById.has(row.id));
	const citingModels = versionUsage(included.map((row) => ({ ...row, source: row.citing_source })));
	for (const row of included) {
		const work = worksById.get(row.id)!;
		const count = Number(row.n);
		work.citations += count;
		addCount(work.citingSources, row.citing_source, count);
		if (row.month) {
			addCount((monthlyBySource[row.citing_source] ??= {}), row.month, count);
			addCount(work.monthly, row.month, count);
			addCount(work.yearly, Number(row.month.slice(0, 4)), count);
		}
	}

	const allWorks = [...worksById.values()];
	const citedWorks = allWorks.filter((work) => work.citations > 0);
	const aiWorkCount = allWorks.filter((work) => (scope === 'ai-generated' ? work.isAiGenerated : work.isAiWork)).length;
	const hasWorkFilter = Boolean(release || family || field);
	if (!isOrg && !hasWorkFilter && citedWorks.length === 0) return null;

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
		.map(({ authorName: _, personAuthors: __, isAiWork: ___, isAiGenerated: _____, memberSources: ____, ...work }) => work)
		.sort((a, b) => b.citations - a.citations || b.published.localeCompare(a.published) || a.title.localeCompare(b.title));
	const citations = citedWorks.reduce((sum, work) => sum + work.citations, 0);
	const bibliographyReferences = allWorks.reduce((sum, work) => sum + work.referenceCount, 0);
	const resolvedBibliographyReferences = allWorks.reduce((sum, work) => sum + work.resolvedReferenceCount, 0);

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
		sources: isOrg ? [...new Set(allWorks.flatMap((work) => work.memberSources))].sort() : [],
		references: Number(outgoing?.references ?? 0),
		bibliographyReferences,
		resolvedBibliographyReferences,
		releaseOptions,
		familyOptions,
		fieldOptions,
		citedAuthorCount: Number(outgoing?.cited_author_count ?? 0),
		citedAuthors: (outgoing?.cited_authors ?? []).map((author) => ({
			...author,
			aiAuthor: isAiAuthor(author.key, author.kind),
			citations: Number(author.citations),
			works: Number(author.works),
		})),
	};
	return { profile, allCitingSources, monthlyBySource, citingModels, scopeCounts };
}

export async function authorProfile(
	d: Db,
	key: string,
	source = '',
	works: AuthorWorkScope = '',
	release = '',
	family = '',
	field = '',
): Promise<AuthorProfile | null> {
	return (await authorProfileWithSources(d, key, source, works, release, family, field))?.profile ?? null;
}

export async function authorCitationSources(d: Db): Promise<string[]> {
	return (await d.query<{ source: string }>(
		`SELECT DISTINCT citing_source AS source FROM open_index.citations
		 WHERE eligible AND citing_source = ANY($1) ORDER BY source`,
		[AI_CITATIONS_SOURCES],
	)).rows.map((row) => row.source);
}

/** Structured bylines for a batch of record ids, ordered as they appear on each work, with live-profile availability. */
export async function recordAuthorLinks(d: Db, recordIds: string[]): Promise<Map<string, RecordAuthorLink[]>> {
	const out = new Map<string, RecordAuthorLink[]>();
	if (!recordIds.length) return out;
	const rows = (await d.query<RecordAuthorLink>(
		`WITH bylines AS (
		   SELECT ra.record_id,
		          coalesce(ca.id, a.id) AS entity_id,
		          coalesce(ca.key, a.key) AS key,
		          ra.byline AS name,
		          coalesce(ca.kind, a.kind) AS kind,
		          ra.position
		   FROM open_index.record_authors ra
		   JOIN open_index.authors a ON a.id = ra.author_id
		   LEFT JOIN open_index.authors ca ON ca.id = a.canonical_id
		   WHERE ra.record_id = ANY($1)
		 ),
		 person_entities AS (
		   SELECT DISTINCT entity_id FROM bylines WHERE kind = 'person'
		 ),
		 cited_persons AS (
		   SELECT pe.entity_id
		   FROM person_entities pe
		   WHERE EXISTS (
		     SELECT 1
		     FROM open_index.authors ea
		     JOIN open_index.record_authors ra2 ON ra2.author_id = ea.id
		     JOIN open_index.records r2 ON r2.id = ra2.record_id AND NOT r2.gone
		     LEFT JOIN open_index.work_records wr ON wr.record_id = r2.id
		     -- Look up citations by indexed record ID, including any companion of this work.
		     LEFT JOIN open_index.work_records member ON member.work_id = wr.work_id
		     JOIN open_index.work_citations wc ON wc.cited_id = coalesce(member.record_id, r2.id)
		     WHERE (ea.id = pe.entity_id OR ea.canonical_id = pe.entity_id)
		       AND wc.eligible
		       AND wc.citing_source = ANY($2)
		   )
		 )
		 SELECT b.record_id, b.key, b.name, b.kind, b.position,
		        (b.kind IN ('organization', 'software-agent') OR cp.entity_id IS NOT NULL) AS has_profile
		 FROM bylines b
		 LEFT JOIN cited_persons cp ON cp.entity_id = b.entity_id
		 ORDER BY b.record_id, b.position`,
		[recordIds, AI_CITATIONS_SOURCES],
	)).rows;
	for (const row of rows) {
		const links = out.get(row.record_id) ?? [];
		links.push(row);
		out.set(row.record_id, links);
	}
	return out;
}
