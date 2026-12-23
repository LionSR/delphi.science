// Author-level citation impact from indexed AI works, backed by open_index.authors and record_authors.
// Single source of truth for /authors, /authors/[name], and /sitemap/authors.xml using Google Scholar semantics:
// every distinct eligible (cited_id, citing_key) edge from an AI work (isAiWorkSql) counts once, including self-citations.
import type { Db } from '#lib/db.ts';
import { AI_RESEARCH_SOURCE_LIST, citedByAiSql, isAiWorkSql } from './citations.ts';
import { versionIds, versionUsage } from './model-usage.ts';

export const AI_CITATIONS_SOURCES = [...AI_RESEARCH_SOURCE_LIST];

export type AuthorKind = 'person' | 'organization' | 'software-agent';
type WorkAuthor = { key: string; name: string; kind: AuthorKind };
export type RecordAuthorLink = WorkAuthor & { record_id: string; position: number; has_profile?: boolean };

/** Canonical keys of AI labs, systems, and autonomous math/science collectives treated as AI authors. */
const AI_AUTHOR_KEYS = [
	'openai', 'open-ai', 'anthropic', 'google', 'google-deepmind', 'deepmind',
	'xai', 'mistral', 'mistral-ai', 'meta-ai', 'axiommath', 'harmonic',
	'aristotle', 'claude', 'gemini', 'cogentic', 'yang-mills-group',
] as const;

/** The model provider that an AI lab's author key belongs to, as named in AI declarations. */
const AUTHOR_PROVIDERS: Partial<Record<string, string>> = {
	openai: 'openai', 'open-ai': 'openai', anthropic: 'anthropic', google: 'google', 'google-deepmind': 'google',
	deepmind: 'google', xai: 'xai', mistral: 'mistral', 'mistral-ai': 'mistral', 'meta-ai': 'meta',
	axiommath: 'axiom', harmonic: 'harmonic',
};
export const authorProvider = (key: string): string => AUTHOR_PROVIDERS[key] ?? '';

const AI_AUTHOR_KEY_LIST = [...AI_AUTHOR_KEYS];
const AI_AUTHOR_KEY_SET = new Set<string>(AI_AUTHOR_KEYS);

function isAiAuthor(key: string, kind: AuthorKind): boolean {
	return kind === 'software-agent' || AI_AUTHOR_KEY_SET.has(key);
}

/** Shared SQL FROM/WHERE matching person profile eligibility in authorProfile() so /sitemap/authors.xml emits zero 404s. */
export const CITED_PERSON_FROM = `
	FROM open_index.work_citations wc
	LEFT JOIN open_index.work_records wr ON wr.work_id = wc.cited_work_id
	JOIN open_index.records r ON r.id = coalesce(wr.record_id, wc.cited_work_id) AND NOT r.gone
	JOIN open_index.record_authors ra ON ra.record_id = r.id
	JOIN open_index.authors raw_a ON raw_a.id = ra.author_id
	JOIN open_index.authors a ON a.id = coalesce(raw_a.canonical_id, raw_a.id) AND a.kind = 'person'
	WHERE wc.eligible AND ${citedByAiSql('wc', '$1')}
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

type Coauthor = { key: string; name: string; works: number };

type CitedAuthorSummary = {
	key: string;
	name: string;
	kind: AuthorKind;
	aiAuthor: boolean;
	citations: number;
	works: number;
};

type AuthorScopeOption = { value: string; label: string };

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

export function authorPath(key: string, scope: AuthorProfileScope): string;
export function authorPath(key: string, source?: string, works?: AuthorWorkScope): string;
export function authorPath(key: string, sourceOrScope: string | AuthorProfileScope = '', works: AuthorWorkScope = ''): string {
	const scope: AuthorProfileScope = typeof sourceOrScope === 'string'
		? { source: sourceOrScope, works }
		: sourceOrScope;
	const params = new URLSearchParams();
	if (scope.source) params.set('source', scope.source);
	const workScope = parseAuthorWorkScope(scope.works);
	if (workScope) params.set('works', workScope);
	if (scope.release) params.set('release', scope.release);
	if (scope.family) params.set('family', scope.family);
	if (scope.field) params.set('field', scope.field);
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

/** Refresh once for the whole directory. A failed refresh leaves the previous complete generation in place. */
export async function refreshAuthorDirectory(d: Db) {
	const { rows } = await d.query<{ refreshed: boolean }>('SELECT open_index.refresh_author_directory($1::text[]) AS refreshed', [
		AI_CITATIONS_SOURCES,
	]);
	return rows[0].refreshed;
}

/** The site can serve the last generation while refreshing it after the response. */
export async function authorDirectory(
	d: Db,
	options: AuthorDirectoryOptions = {},
	defer?: (work: () => Promise<void>) => void,
): Promise<AuthorDirectory> {
	const q = authorKey(options.q?.trim() ?? '');
	const source = options.source ?? '';
	const kind: AuthorDirectoryKind = options.kind === 'ai' || options.kind === 'person' || options.kind === 'organization' ? options.kind : '';
	const works = parseAuthorWorkScope(options.works);
	const order = options.sort && Object.hasOwn(DIRECTORY_SORT, options.sort) ? DIRECTORY_SORT[options.sort] : DIRECTORY_SORT.citations;
	const limit = Math.min(100, Math.max(1, Math.floor(options.limit ?? 50)));
	async function read(page: number) {
		// Share the substring filter between the total and the page. Unfiltered reads
		// can use the ranking index and stop after the requested page.
		const { rows } = await d.query<{ total: number; profiles: AuthorSummaryRow[]; stale: boolean | null }>(
			`WITH matching AS ${q ? 'MATERIALIZED' : 'NOT MATERIALIZED'} (
			   SELECT key, kind, name, citations, work_count, ai_works, h_index, i10_index, citing_sources, monthly
			   FROM open_index.author_directory_stats d
			   WHERE scope = $1 AND source = $2
			     AND ($3 = '' OR strpos(d.key, $3) > 0 OR EXISTS (
			       SELECT 1 FROM open_index.authors alias
			       WHERE alias.canonical_id IS NOT NULL AND alias.canonical_id = d.author_id AND strpos(alias.key, $3) > 0
			     ))
			     AND ($6 = '' OR ($6 = 'ai' AND (d.kind = 'software-agent' OR d.key = ANY($7)))
			          OR ($6 IN ('person','organization') AND d.kind = $6 AND NOT (d.key = ANY($7))))
			 ), page AS (SELECT * FROM matching ORDER BY ${order}, key LIMIT $4 OFFSET $5)
			 SELECT (SELECT count(*)::int FROM matching) AS total,
			        coalesce((SELECT jsonb_agg(p ORDER BY ${order}, key) FROM page p), '[]'::jsonb) AS profiles,
			        (SELECT sources <> $8 OR (
			           (NOT $9 OR refreshed_at < now() - interval '1 minute')
			           AND EXISTS (SELECT FROM open_index.author_directory_changes)
			         ) FROM open_index.author_directory_state) AS stale`,
			[works, source, q, limit, (page - 1) * limit, kind, AI_AUTHOR_KEY_LIST, AI_CITATIONS_SOURCES, Boolean(defer)],
		);
		return rows[0];
	}
	const requested = Math.max(1, Math.floor(options.page ?? 1));
	let result = await read(requested);
	if (result.stale === null || (result.stale && !defer)) {
		// With no generation yet there is nothing to serve, including on an empty local database.
		await refreshAuthorDirectory(d);
		result = await read(requested);
	} else if (result.stale && defer) {
		defer(async () => {
			await refreshAuthorDirectory(d);
		});
	}
	const pages = Math.max(1, Math.ceil(Number(result.total) / limit));
	const page = Math.min(requested, pages);
	if (page !== requested) result = await read(page);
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
	return { profiles, total: Number(result.total), pages, page };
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
	is_non_arxiv: boolean;
	is_ai_generated: boolean;
	member_sources: string[] | null;
	ai_providers: string[] | null;
	ai_model_ids: string[] | null;
	ai_disclosure: string | null;
	author_name: string;
	primary_names: string[] | null;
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

export type AuthorProfileScope = {
	source?: string;
	works?: AuthorWorkScope;
	release?: string;
	family?: string;
	field?: string;
};

export type AuthorProfileScopeArgs = [
	key: string,
	source: string,
	works: AuthorWorkScope,
	release: string,
	family: string,
	field: string,
];

/** Unpacks a scope object into primitive string arguments so reference-based caches (such as React.cache) deduplicate equal scopes. */
export function cacheAuthorProfileByScope<T>(
	load: (key: string, scope: Required<AuthorProfileScope>) => T,
	memoize: (fn: (...args: AuthorProfileScopeArgs) => T) => (...args: AuthorProfileScopeArgs) => T,
): (key: string, scope?: AuthorProfileScope) => T {
	const cached = memoize((key, source, works, release, family, field) =>
		load(key, { source, works, release, family, field }),
	);
	return (key: string, scope: AuthorProfileScope = {}) =>
		cached(
			key,
			scope.source ?? '',
			parseAuthorWorkScope(scope.works),
			scope.release ?? '',
			scope.family ?? '',
			scope.field ?? '',
		);
}

function matchesAuthorWorkScope(row: Pick<AuthoredWorkRow, 'published' | 'family' | 'subject'>, scope: AuthorProfileScope): boolean {
	return (!scope.release || (row.published ?? '').slice(0, 7) === scope.release)
		&& (!scope.family || row.family === scope.family)
		&& (!scope.field || row.subject === scope.field);
}

function matchesAuthorWorkKind(isNonArxiv: boolean, isAiGenerated: boolean, workScope: AuthorWorkScope): boolean {
	return !workScope || (workScope === 'non-arxiv' && isNonArxiv) || (workScope === 'ai-generated' && isAiGenerated);
}

function authorScopeOptions(rows: Pick<AuthoredWorkRow, 'published' | 'family' | 'family_title' | 'subject'>[]) {
	const releaseOptions = [...new Set(rows.map((row) => row.published?.slice(0, 7) ?? '').filter(Boolean))]
		.sort((a, b) => b.localeCompare(a))
		.map((value) => ({ value, label: value }));
	const familyByKey = new Map<string, string>();
	for (const row of rows) {
		if (row.family && !familyByKey.has(row.family)) familyByKey.set(row.family, row.family_title || `Family ${row.family}`);
	}
	const familyOptions = [...familyByKey].map(([value, label]) => ({ value, label }));
	const fieldOptions = [...new Set(rows.map((row) => row.subject).filter(Boolean))]
		.sort()
		.map((value) => ({ value, label: value }));
	return { releaseOptions, familyOptions, fieldOptions };
}

/** Loads a unified Google-Scholar-style profile for any person, organization, or software agent, plus its citing sources and per-scope citation counts. */
export async function authorProfileWithSources(
	d: Db,
	key: string,
	scope: AuthorProfileScope = {},
): Promise<{
	profile: AuthorProfile;
	allCitingSources: Record<string, number>;
	monthlyBySource: Record<string, Record<string, number>>;
	citingModels: ReturnType<typeof versionUsage>;
	scopeCounts: AuthorScopeCounts;
} | null> {
	const { source = '', release = '', family = '', field = '' } = scope;
	const workScope = parseAuthorWorkScope(scope.works);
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
		d
			.query<AuthoredWorkRow>(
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
			   SELECT wm.work_id, array_agg(wm.record_id) AS member_ids,
			          array_agg(mr.id) FILTER (WHERE mr.id IS NOT NULL) AS visible_ids,
			          bool_or(${isAiWorkSql('mr', '$2')}) AS is_ai_work,
			          bool_or(mr.source = ANY($2) OR mr.origin = 'ai-generated') AS is_non_arxiv,
			          bool_or(mr.origin = 'ai-generated') AS is_ai_generated,
			          array_agg(DISTINCT mr.source) FILTER (WHERE mr.id IS NOT NULL) AS member_sources,
			          coalesce(array_agg(DISTINCT mr.id ORDER BY mr.id) FILTER (WHERE mr.id <> wm.work_id), ARRAY[]::text[]) AS companion_ids
			   FROM work_members wm
			   LEFT JOIN open_index.records mr ON mr.id = wm.record_id AND NOT mr.gone
			   GROUP BY wm.work_id
			 ),
			 primary_rec AS (
			   SELECT DISTINCT ON (wm.work_id)
			          wm.work_id, mr.id, mr.title, mr.url, mr.source, mr.origin, mr.subject,
			          mr.published, mr.family, mr.record, mr.ai_providers, mr.ai_disclosure
			   FROM work_members wm
			   JOIN open_index.records mr ON mr.id = wm.record_id AND NOT mr.gone
			   ORDER BY wm.work_id, (mr.id = wm.work_id) DESC, mr.id
			 )
			 SELECT aw.work_id, p.id, p.title, p.url, p.source, p.origin, p.subject,
			        to_char(p.published, 'YYYY-MM-DD') AS published,
			        p.family,
			        coalesce(extra.family_title, '') AS family_title,
			        refs.reference_count, refs.resolved_reference_count,
			        extra.same_as,
			        p.ai_providers,
			        extra.ai_model_ids,
			        p.ai_disclosure,
			        wm.companion_ids,
			        wm.is_ai_work,
			        wm.is_non_arxiv,
			        wm.is_ai_generated,
			        wm.member_sources,
			        aw.author_name,
			        byline.names AS primary_names,
			        -- Only people have coauthor lists. An empty primary byline still
			        -- needs the names on the other representations of the work.
			        CASE WHEN ($4 AND byline.names IS NOT NULL)
			               OR (cardinality(wm.visible_ids) = 1 AND cardinality(byline.names) = 1) THEN NULL
			        ELSE (SELECT json_agg(json_build_object('key', key, 'name', name, 'kind', kind) ORDER BY is_primary DESC, min_pos)
			         FROM (
			           SELECT coalesce(wca.key, wa.key) AS key,
			                  (array_agg(CASE WHEN wa.canonical_id IS NULL THEN wra.byline ELSE wca.name END
			                             ORDER BY (wa.canonical_id IS NULL) DESC, (wra.record_id = p.id) DESC, wra.position))[1] AS name,
			                  coalesce(wca.kind, wa.kind) AS kind,
			                  bool_or(wra.record_id = p.id) AS is_primary,
			                  min(wra.position) AS min_pos
			           FROM open_index.record_authors wra
			           JOIN open_index.authors wa ON wa.id = wra.author_id
			           LEFT JOIN open_index.authors wca ON wca.id = wa.canonical_id
			           WHERE wra.record_id = ANY(wm.visible_ids)
			           GROUP BY coalesce(wca.id, wa.id), coalesce(wca.key, wa.key), coalesce(wca.kind, wa.kind)
			         ) dedup_authors) END AS work_authors
			 FROM authored_raw aw
			 JOIN primary_rec p ON p.work_id = aw.work_id
			 JOIN work_meta wm ON wm.work_id = aw.work_id
			 CROSS JOIN LATERAL jsonb_to_record(p.record) extra(family_title text, same_as jsonb, ai_model_ids jsonb)
			 CROSS JOIN LATERAL (
			   SELECT array_agg(byline ORDER BY position) AS names FROM open_index.record_authors WHERE record_id = p.id
			 ) byline
			 -- Look up just this work's records. Re-scanning the full list for each
			 -- work and each count makes large organization profiles quadratic.
			 CROSS JOIN LATERAL (
			   SELECT count(*)::int AS reference_count, count(rr.resolved_id)::int AS resolved_reference_count
			   FROM open_index.record_references rr WHERE rr.citing_id = ANY(wm.member_ids)
			 ) refs
			 WHERE wm.is_ai_work
			    OR EXISTS (
			      SELECT 1
			      FROM open_index.citations c
			      LEFT JOIN open_index.work_records cwr ON cwr.record_id = coalesce(c.citing_id, c.citing_key)
			      WHERE c.cited_id = ANY(wm.member_ids)
			        AND c.eligible
			        AND ${citedByAiSql('c', '$2')}
			        AND coalesce(cwr.work_id, c.citing_id, c.citing_key) <> aw.work_id
			    )
			 ORDER BY p.published DESC NULLS LAST, p.id`,
				[entity.id, AI_CITATIONS_SOURCES, entity.name, isOrg],
			)
			.then((r) => r.rows),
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
			     AND ${citedByAiSql('c', '$1')}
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
		if (matchesAuthorWorkKind(row.is_non_arxiv, row.is_ai_generated, workScope)) inScope.add(row.work_id);
		if (!matchesAuthorWorkScope(row, scope)) continue;
		const c = citesByWork.get(row.work_id) ?? 0;
		scopeCounts.all += c;
		if (row.is_non_arxiv) scopeCounts.nonArxiv += c;
		if (row.is_ai_generated) scopeCounts.aiGenerated += c;
	}

	const allCitingSources: Record<string, number> = {};
	for (const row of citationRows) if (inScope.has(row.id)) addCount(allCitingSources, row.citing_source, Number(row.n));

	const { releaseOptions, familyOptions, fieldOptions } = authorScopeOptions(workRows);

	type WorkBucket = AuthorWork & { authorName: string; personAuthors: WorkAuthor[]; isAiWork: boolean; isAiGenerated: boolean; memberSources: string[] };
	const worksById = new Map<string, WorkBucket>();
	for (const row of workRows) {
		if (!inScope.has(row.work_id) || !matchesAuthorWorkScope(row, scope)) continue;
		const workAuthors = Array.isArray(row.work_authors) ? row.work_authors : [];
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
			authors: row.primary_names ?? workAuthors.map((a) => a.name),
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
	const aiWorkCount = allWorks.filter((work) => (workScope === 'ai-generated' ? work.isAiGenerated : work.isAiWork)).length;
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
	scope: AuthorProfileScope = {},
): Promise<AuthorProfile | null> {
	return (await authorProfileWithSources(d, key, scope))?.profile ?? null;
}

export async function authorCitationSources(d: Db): Promise<string[]> {
	return (await d.query<{ source: string }>(
		`SELECT DISTINCT citing_source AS source FROM open_index.citations c
		 WHERE eligible AND ${citedByAiSql('c', '$1')} ORDER BY source`,
		[AI_CITATIONS_SOURCES],
	)).rows.map((row) => row.source);
}

const BYLINES = `SELECT ra.record_id,
	       coalesce(ca.id, a.id) AS entity_id,
	       coalesce(ca.key, a.key) AS key,
	       ra.byline AS name,
	       coalesce(ca.kind, a.kind) AS kind,
	       ra.position
	FROM open_index.record_authors ra
	JOIN open_index.authors a ON a.id = ra.author_id
	LEFT JOIN open_index.authors ca ON ca.id = a.canonical_id`;

// A null answer asks the page to use recordAuthorLinks. Keep the full graph join out of
// the common request plan, but never trust a directory with pending graph changes.
function currentBylines(rows: string) {
	return `CASE WHEN EXISTS (SELECT FROM open_index.author_directory_state WHERE sources = $2)
	AND NOT EXISTS (SELECT FROM open_index.author_directory_changes)
	THEN (SELECT coalesce(json_agg(links ORDER BY links.record_id, links.position), '[]'::json) FROM (
		SELECT b.record_id, b.key, b.name, b.kind, b.position,
		       (b.kind IN ('organization', 'software-agent') OR (b.kind = 'person' AND EXISTS (
		         SELECT FROM open_index.author_directory_stats d
		         WHERE d.scope = '' AND d.source = '' AND d.author_id = b.entity_id
		       ))) AS has_profile
		FROM (${rows}) b
	) links) END`;
}

export const CURRENT_BYLINE = currentBylines(`${BYLINES} WHERE ra.record_id = $1`);

// Only the first eight names appear on a card. Limit each byline before
// checking profiles so a collaboration of thousands still costs eight lookups.
export const CARD_AUTHOR_LIMIT = 8;
const CARD_BYLINES = `
    SELECT byline.* FROM unnest($1::text[]) AS target(id)
    CROSS JOIN LATERAL (
        ${BYLINES} WHERE ra.record_id = target.id ORDER BY ra.position LIMIT ${CARD_AUTHOR_LIMIT}
    ) byline`;
export const CURRENT_CARD_BYLINES = currentBylines(CARD_BYLINES);

/** Structured bylines for a batch of record ids, ordered as they appear on each work, with live-profile availability. */
export async function recordAuthorLinks(d: Db, recordIds: string[], view: 'full' | 'card' = 'full'): Promise<Map<string, RecordAuthorLink[]>> {
	if (!recordIds.length) return new Map();
	const rows = (
		await d.query<RecordAuthorLink>(
			`WITH bylines AS (
		   ${view === 'card' ? CARD_BYLINES : `${BYLINES} WHERE ra.record_id = ANY($1)`}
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
		       AND ${citedByAiSql('wc', '$2')}
		   )
		 )
		 SELECT b.record_id, b.key, b.name, b.kind, b.position,
		        (b.kind IN ('organization', 'software-agent') OR cp.entity_id IS NOT NULL) AS has_profile
		 FROM bylines b
		 LEFT JOIN cited_persons cp ON cp.entity_id = b.entity_id
		 ORDER BY b.record_id, b.position`,
			[recordIds, AI_CITATIONS_SOURCES],
		)
	).rows;
	return groupAuthorLinks(rows);
}

export function groupAuthorLinks(rows: RecordAuthorLink[]) {
	const out = new Map<string, RecordAuthorLink[]>();
	for (const row of rows) {
		const links = out.get(row.record_id) ?? [];
		links.push(row);
		out.set(row.record_id, links);
	}
	return out;
}

/** Resolves candidate author names to live Delphi.science author profiles (keyed by requested authorKey). */
export async function resolveAuthorProfiles(
	d: Db,
	names: readonly string[],
): Promise<Map<string, { key: string; name: string; kind: AuthorKind }>> {
	const keys = [...new Set(names.map((n) => authorKey(n)).filter(Boolean))];
	const out = new Map<string, { key: string; name: string; kind: AuthorKind }>();
	if (!keys.length) return out;
	const { rows } = await d.query<{
		requested_key: string;
		key: string;
		name: string;
		kind: AuthorKind;
	}>(
		`SELECT a.key AS requested_key,
		        coalesce(c.key, a.key) AS key,
		        coalesce(c.name, a.name) AS name,
		        coalesce(c.kind, a.kind) AS kind
		 FROM open_index.authors a
		 LEFT JOIN open_index.authors c ON c.id = a.canonical_id
		 WHERE a.key = ANY($1::text[])
		   AND EXISTS (
		     SELECT 1 FROM open_index.author_directory_stats s
		     WHERE s.scope = '' AND s.source = '' AND s.author_id = coalesce(a.canonical_id, a.id)
		   )`,
		[keys],
	);
	for (const row of rows) {
		out.set(row.requested_key, { key: row.key, name: row.name, kind: row.kind });
	}
	return out;
}
