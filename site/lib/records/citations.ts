// Incoming/outgoing citations, bucket breakdowns, OpenAlex external counts, pending proposals, and structured reproductions.
import type { Db } from '#lib/db.ts';
import { discrepancyEntries, isFormalDisproof, reportedDetails, verificationOf } from './missions.ts';

type CitationBucket = 'scholarly' | 'software' | 'reproduction';
export type CitationSort = 'important' | 'newest';

export type IncomingCitation = {
	citing_key: string;
	citing_id: string | null;
	citing_source: string;
	title: string | null;
	authors: string;
	citing_url: string;
	relation: string;
	same_group: boolean;
	eligible: boolean;
	evidence_url: string;
	bucket: CitationBucket;
	cited_at: string | null;
	context: string;
	citing_citations: number;
	citing_ext_citations: number;
	citing_stars: number;
};

export type OutgoingCitation = {
	cited_id: string;
	source: string;
	title: string;
	authors: string;
	relation: string;
	same_group: boolean;
	evidence_url: string;
	published: string | null;
	citations: number;
	stars: number;
	/** The cited work is an AI work. */
	ai: boolean;
};

export type ExternalCitations = {
	source: string;
	id: string;
	count: number;
	url: string;
	synced_at?: string;
};

type CitationProposalSummary = {
	id: number;
	citing_id: string;
	citing_title: string | null;
	cited_id: string;
	relation: string;
	evidence_url: string;
	note: string;
	proposed_by: string;
	agent: string;
	status: 'pending' | 'verified' | 'rejected';
	verification: Record<string, unknown>;
	created_at: string;
};

export type ReproductionReport = {
	id: number;
	target_id: string;
	target_title?: string | null;
	source_record_id: string | null;
	source_title: string | null;
	library_id: string | null;
	library_title: string | null;
	artifact_url: string;
	coverage: string;
	outcome: 'reproduced' | 'partial' | 'discrepancy' | 'failed';
	discrepancy: string;
	compute: string;
	runtime: string;
	metrics: Record<string, unknown>;
	source_kind: 'manifest' | 'community';
	submitted_by: string;
	agent: string;
	verified: boolean;
	updated_at: string;
};

export type RecordCitations = {
	citedBy: IncomingCitation[];
	cites: OutgoingCitation[];
	totalCitedBy: number;
	independentCitedBy: number;
	arxivCitedBy: number;
	scholarlyCitedBy: number;
	softwareCitedBy: number;
	reproductionCitedBy: number;
	totalCites: number;
	totalExtractedRefs: number;
	externalCitations: ExternalCitations | null;
	proposals: CitationProposalSummary[];
	reproductions: ReproductionReport[];
};

const MAX_SHOWN = 50;

export type RecordCitationHistory = RecordCitations & { independentByDay: Record<string, number> };

export const AI_RESEARCH_SOURCE_LIST = [
	'openai-math', 'hexagon', 'aixiv-online', 'palomar', 'app', 'cogentic',
	'yang-mills-group', 'anthropic-science', 'anthropic-crypto-notes', 'lean', 'github',
] as const;

const AI_RESEARCH_SOURCES = new Set<string>(AI_RESEARCH_SOURCE_LIST);

/** SQL: the record declares AI use or names a model provider. */
export const declaresAi = (r: string) => `(${r}.ai_disclosure = 'declared' OR cardinality(${r}.ai_providers) > 0)`;

/** SQL: the record is an AI work, by its source, its origin or its own declaration. refresh_author_directory uses the same rule. */
export const isAiWorkSql = (r: string, sources: string) =>
	`(${r}.source = ANY(${sources}) OR ${r}.origin = 'ai-generated' OR ${declaresAi(r)})`;

/** SQL: the citation comes from an AI work. A citing work outside the index is judged by its source alone. */
export const citedByAiSql = (c: string, sources: string) =>
	`(${c}.citing_source = ANY(${sources}) OR EXISTS (
		SELECT 1 FROM open_index.records ai WHERE ai.id = ${c}.citing_id AND (ai.origin = 'ai-generated' OR ${declaresAi('ai')})))`;

/** True when a cited target record belongs to Delphi's AI, formal-proof, or research-software sources. */
export function isAiResearchSource(source: string): boolean {
	return AI_RESEARCH_SOURCES.has(source);
}

/** Formats compact citation/reproduction fields to attach onto a Record served by REST or MCP `get`. */
export async function recordCitationFields(db: Db, id: string) {
	const { rows } = await db.query<CitationLists>(citationLists('important'), [id, 15, 15, [...AI_RESEARCH_SOURCE_LIST]]);
	const cits = lists(rows[0]);
	const cited_by = cits.citedBy.map((c) => ({
		id: c.citing_id ?? c.citing_key,
		source: c.citing_source || c.citing_key.split('/')[0],
		title: c.title || externalCitingLabel(c.citing_key),
		relation: c.relation,
		bucket: c.bucket,
		same_group: c.same_group,
		...(c.citing_citations > 0 ? { citations: c.citing_citations } : {}),
		...(c.citing_stars > 0 ? { stars: c.citing_stars } : {}),
		...(c.cited_at ? { date: c.cited_at } : {}),
	}));
	const citedWork = (c: OutgoingCitation) => ({
		id: c.cited_id,
		source: c.source,
		title: c.title,
		relation: c.relation,
		same_group: c.same_group,
		...(c.citations > 0 ? { citations: c.citations } : {}),
		...(c.stars > 0 ? { stars: c.stars } : {}),
	});
	const cites = cits.cites.map(citedWork);
	const cites_ai = cits.cites.filter((c) => c.ai).map(citedWork);
	const reproductions = cits.reproductions.map((r) => {
		const detail = verificationOf(r);
		const disproved = isFormalDisproof(r);
		const discrepancies = discrepancyEntries(r);
		return {
			...(r.source_record_id ? { source_record_id: r.source_record_id } : {}),
			...(r.library_id ? { library_id: r.library_id } : {}),
			...(detail.kind === 'formal' ? {
				kind: 'formal' as const,
				platform: detail.info.platform,
				...(detail.info.toolchain ? { toolchain: detail.info.toolchain } : {}),
			} : {}),
			...(detail.kind === 'experimental' ? {
				kind: 'experimental' as const,
				platform: detail.info.platform,
				...(detail.info.device ? { device: detail.info.device } : {}),
				...(detail.info.scale ? { scale: detail.info.scale } : {}),
				...(detail.info.hardware ? { hardware: detail.info.hardware } : {}),
				...(detail.info.system ? { system: detail.info.system } : {}),
				...(detail.info.scope ? { scope: detail.info.scope } : {}),
				...(detail.info.venue ? { venue: detail.info.venue } : {}),
				...(detail.info.section ? { section: detail.info.section } : {}),
			} : {}),
			...(disproved ? { disproved: true } : {}),
			artifact_url: r.artifact_url,
			coverage: r.coverage,
			outcome: r.outcome,
			...(r.discrepancy ? { discrepancy: r.discrepancy } : {}),
			...(discrepancies.length ? { discrepancies } : {}),
			...(r.compute ? { compute: r.compute } : {}),
			...(r.runtime ? { runtime: r.runtime } : {}),
			verified: r.verified,
			...reportedDetails(r),
		};
	});
	return {
		...(cited_by.length ? { cited_by } : {}),
		...(cites.length ? { cites } : {}),
		...(cites_ai.length ? { cites_ai } : {}),
		...(reproductions.length ? { reproductions } : {}),
	};
}

/** Classifies a citation edge into scholarly literature, software/Lean dependency, or reproduction report. */
function citationBucket(source: string, relation: string): CitationBucket {
	if (relation === 'reproduces') return 'reproduction';
	if (source === 'github' || source === 'lean' || relation === 'uses' || relation === 'adapts') return 'software';
	return 'scholarly';
}

const MECHANICAL_CONTEXT = /^(?:(?:Pinned|Transitive|Direct)\s+Lake dependency in |Attributed in |Referenced in |Cites (?:companion paper |arXiv:)|Mentions |Links https?:\/\/)/i;

/** Hides mechanical file-path/OpenAlex provenance from visible list paragraphs (kept in tooltips instead). */
export function visibleCitationContext(context: string | null | undefined): string {
	const text = (context ?? '').trim();
	return !text || MECHANICAL_CONTEXT.test(text) ? '' : text;
}

/** Compact author byline from the semicolon-joined `records.authors` column (up to 3 names, then et al.). */
export function shortAuthors(authors: string | null | undefined, max = 3): string {
	const names = (authors ?? '').split(';').map((s) => s.trim()).filter(Boolean);
	if (!names.length) return '';
	return names.length <= max ? names.join(', ') : `${names.slice(0, max).join(', ')} et al.`;
}

/** Canonical external URL for an unindexed citing_key (<prefix>/<suffix> or URL). */
export function externalCitingUrl(key: string): string {
	if (/^https?:\/\//i.test(key)) return key;
	if (key.startsWith('arxiv/')) return `https://arxiv.org/abs/${key.slice(6)}`;
	if (key.startsWith('iacr/')) return `https://eprint.iacr.org/${key.slice(5).replace('__', '/')}`;
	if (key.startsWith('doi/')) return `https://doi.org/${key.slice(4).replaceAll('__', '/')}`;
	if (key.startsWith('hexagon/')) return `https://hexagonmath.org/abs/${key.slice(8)}`;
	if (key.startsWith('aixiv-online/')) return `https://aixiv.online/abs/${key.slice(13)}`;
	if (key.startsWith('zenodo/')) return `https://zenodo.org/records/${key.slice(7)}`;
	if (key.startsWith('github/')) return `https://github.com/${key.slice(7).replace('__', '/')}`;
	if (key.startsWith('lean/')) {
		const parts = key.slice(5).split('__');
		return parts.length >= 2 ? `https://github.com/${parts[0]}/${parts[1]}` : `https://github.com/${key.slice(5)}`;
	}
	if (key.startsWith('palomar/')) return `https://palomar-registry.org/entry.html?id=${encodeURIComponent(key.slice(8))}`;
	if (key.startsWith('app/')) return `https://agenticpapers.app/papers/${key.slice(4)}/`;
	if (key.startsWith('certxiv/')) return `https://certxiv.org/abs/certxiv:${key.slice(8)}`;
	if (key.startsWith('openalex/')) return `https://openalex.org/${key.slice(9)}`;
	return `https://doi.org/${key}`;
}

/** Readable fallback label when an external citing work has no stored title. */
export function externalCitingLabel(key: string): string {
	if (key.startsWith('github/')) return key.slice(7).replace('__', '/');
	return key;
}

type RawIncoming = Omit<IncomingCitation, 'bucket'>;
type RawProposal = Omit<CitationProposalSummary, 'id' | 'created_at'> & { id: string | number; created_at: string | Date };
type RawReproduction = Omit<ReproductionReport, 'id' | 'updated_at'> & { id: string | number; updated_at: string | Date };

/** Incoming/outgoing citations, bucket totals, OpenAlex summary, pending proposals, and reproductions for a record. */
export async function citationsOf(
	db: Db,
	id: string,
	sort: CitationSort = 'important',
	preloadedExternal?: ExternalCitations | null,
): Promise<RecordCitations> {
	const { independentByDay, ...citations } = await citationsWithHistory(db, id, sort, preloadedExternal);
	return citations;
}

type CitationLists = {
	incoming: RawIncoming[];
	outgoing: OutgoingCitation[];
	repros: RawReproduction[];
};

function lists({ incoming, outgoing, repros }: CitationLists) {
	return {
		citedBy: incoming.map((r) => ({ ...r, bucket: citationBucket(r.citing_source || r.citing_key.split('/')[0], r.relation) })),
		cites: outgoing,
		reproductions: repros.map((r) => ({ ...r, id: Number(r.id), updated_at: new Date(r.updated_at).toISOString() })),
	};
}

// One snapshot and one expansion of the work's members. Choose an eligible representative first
// so the same deduplicated edges can supply the page's counts and the limited lists.
// $1 is the requested record, $2 limits each direction and $3 limits reproduction reports.
function citationLists(sort: CitationSort) {
	const incomingOrder =
		sort === 'newest'
			? 'eligible DESC, same_group ASC, sort_date DESC NULLS LAST, citing_citations DESC, citing_ext_citations DESC, citing_stars DESC, citing_key'
			: `eligible DESC, same_group ASC,
		   citing_citations DESC, citing_ext_citations DESC, citing_stars DESC,
		   (citing_source IN ('arxiv', 'doi')) DESC,
		   (citing_id IS NOT NULL) DESC,
		   (citing_source NOT IN ('github', 'lean')) DESC,
		   sort_date DESC NULLS LAST, citing_key`;
	return `WITH target AS (SELECT open_index.canonical_work_id($1) AS wid),
	 members AS (SELECT open_index.work_member_ids($1) AS record_id),
	 raw_edges AS (
	   SELECT coalesce(cwr.work_id, c.citing_id, c.citing_key) AS citing_work_id,
	          CASE WHEN cwr.work_id IS NOT NULL THEN cwr.work_id ELSE c.citing_id END AS canon_citing_id,
	          c.citing_id AS raw_citing_id,
	          c.citing_source, c.citing_title, c.citing_authors, c.citing_url,
	          c.relation, c.same_group, c.eligible, c.evidence_url, c.cited_at, c.context
	   FROM open_index.citations c
	   JOIN members m ON m.record_id = c.cited_id
	   LEFT JOIN open_index.work_records cwr ON cwr.record_id = coalesce(c.citing_id, c.citing_key)
	   WHERE coalesce(cwr.work_id, c.citing_id, c.citing_key) <> (SELECT wid FROM target)
	 ),
	 grouped_flags AS (
	   SELECT citing_work_id,
	          bool_or(eligible) AS any_eligible,
	          bool_or(same_group) FILTER (WHERE eligible) AS eff_same_group
	   FROM raw_edges
	   GROUP BY citing_work_id
	 ),
	 incoming AS (
	   SELECT DISTINCT ON (e.citing_work_id)
	          e.citing_work_id AS citing_key,
	          e.canon_citing_id AS citing_id,
	          coalesce(r.source, e.citing_source) AS citing_source,
	          coalesce(nullif(r.title, ''), nullif(e.citing_title, '')) AS title,
	          coalesce(nullif(r.authors, ''), e.citing_authors, '') AS authors,
	          e.citing_url, e.relation,
	          coalesce(gf.eff_same_group, e.same_group) AS same_group,
	          gf.any_eligible AS eligible,
	          e.evidence_url,
	          coalesce(e.cited_at, r.published) AS sort_date,
	          to_char(coalesce(e.cited_at, r.published), 'YYYY-MM-DD') AS cited_at, e.context,
	          coalesce(r.citations_count, 0)::int AS citing_citations,
	          coalesce((r.external_citations->>'count')::int, 0)::int AS citing_ext_citations,
	          coalesce(r.stars, 0)::int AS citing_stars
	   FROM raw_edges e
	   JOIN grouped_flags gf ON gf.citing_work_id = e.citing_work_id
	   LEFT JOIN open_index.records r ON r.id = e.canon_citing_id
	   ORDER BY e.citing_work_id, e.eligible DESC,
	            (e.raw_citing_id = e.citing_work_id) DESC NULLS LAST,
	            (e.relation = 'cites') ASC,
	            coalesce(e.cited_at, r.published) DESC NULLS LAST
	 ),
	 raw_out AS (
	   SELECT coalesce(twr.work_id, c.cited_id) AS cited_work_id,
	          c.relation, c.same_group, c.evidence_url
	   FROM open_index.citations c
	   JOIN members m ON m.record_id = c.citing_id
	   LEFT JOIN open_index.work_records twr ON twr.record_id = c.cited_id
	   WHERE coalesce(twr.work_id, c.cited_id) <> (SELECT wid FROM target)
	 ),
	 outgoing AS (
	   SELECT DISTINCT ON (o.cited_work_id)
	          r.id AS cited_id, r.source, r.title, coalesce(r.authors, '') AS authors,
	          o.relation, o.same_group, o.evidence_url, r.published AS sort_date,
	          to_char(r.published, 'YYYY-MM-DD') AS published,
	          coalesce(r.citations_count, 0)::int AS citations,
	          coalesce(r.stars, 0)::int AS stars,
	          ${isAiWorkSql('r', '$4')} AS ai
	   FROM raw_out o
	   JOIN open_index.records r ON r.id = o.cited_work_id AND NOT r.gone
	   ORDER BY o.cited_work_id, (o.relation = 'cites') ASC
	 ),
	 reports AS (
	   SELECT DISTINCT ON (coalesce(rep.source_record_id, ''), rep.artifact_url)
	          rep.id, rep.target_id, rep.source_record_id, sr.title AS source_title,
	          rep.library_id, lr.title AS library_title, rep.artifact_url, rep.coverage,
	          rep.outcome, rep.discrepancy, rep.compute, rep.runtime, rep.metrics,
	          rep.source_kind, rep.submitted_by, rep.agent, rep.verified, rep.updated_at
	   FROM open_index.reproductions rep
	   LEFT JOIN open_index.records sr ON sr.id = rep.source_record_id
	   LEFT JOIN open_index.records lr ON lr.id = rep.library_id
	   WHERE rep.target_id IN (SELECT record_id FROM members)
	   ORDER BY coalesce(rep.source_record_id, ''), rep.artifact_url,
	            (rep.target_id = $1) DESC, rep.verified DESC, rep.updated_at DESC
	 )
	 SELECT coalesce((SELECT json_agg(i) FROM (
	          SELECT citing_key, citing_id, citing_source, title, authors, citing_url, relation, same_group, eligible,
	                 evidence_url, cited_at, context, citing_citations, citing_ext_citations, citing_stars
	          FROM incoming ORDER BY ${incomingOrder} LIMIT $2
	        ) i), '[]'::json) AS incoming,
	        coalesce((SELECT json_agg(o) FROM (
	          SELECT cited_id, source, title, authors, relation, same_group, evidence_url, published, citations, stars, ai
	          FROM outgoing
	          ORDER BY (source IN ('arxiv', 'doi')) ASC, citations DESC, stars DESC, sort_date DESC NULLS LAST, cited_id
	          LIMIT $2
	        ) o), '[]'::json) AS outgoing,
	        coalesce((SELECT json_agg(r) FROM (
	          SELECT * FROM reports
	          ORDER BY verified DESC,
	                   CASE outcome WHEN 'reproduced' THEN 0 WHEN 'discrepancy' THEN 1 WHEN 'partial' THEN 2 ELSE 3 END,
	                   (compute <> '' OR runtime <> '') DESC, updated_at DESC
	          LIMIT $3
	        ) r), '[]'::json) AS repros`;
}

/** The record page also plots dated, independent citing works. Count before limiting or sorting the visible list. */
export async function citationsWithHistory(
	db: Db,
	id: string,
	sort: CitationSort = 'important',
	preloadedExternal?: ExternalCitations | null,
): Promise<RecordCitationHistory> {
	const external = preloadedExternal === undefined ? '(SELECT external_citations FROM open_index.records WHERE id = $1)' : 'NULL';
	const {
		rows: [row],
	} = await db.query<
		CitationLists & {
			total: number;
			indep: number;
			arxiv: number;
			scholarly: number;
			software: number;
			reproduction: number;
			days: Record<string, number> | null;
			out_count: number;
			extracted_count: number;
			external_citations: ExternalCitations | null;
			proposals: RawProposal[];
		}
	>(
		`${citationLists(sort)},
	        count(*)::int AS total,
	        count(*) FILTER (WHERE NOT same_group)::int AS indep,
	        count(*) FILTER (WHERE NOT same_group AND citing_source IN ('arxiv', 'doi'))::int AS arxiv,
	        count(*) FILTER (WHERE NOT same_group AND relation <> 'reproduces'
	                         AND citing_source NOT IN ('github', 'lean')
	                         AND relation NOT IN ('uses', 'adapts'))::int AS scholarly,
	        count(*) FILTER (WHERE NOT same_group AND relation <> 'reproduces'
	                         AND (citing_source IN ('github', 'lean') OR relation IN ('uses', 'adapts')))::int AS software,
	        count(*) FILTER (WHERE NOT same_group AND relation = 'reproduces')::int AS reproduction,
	        (SELECT jsonb_object_agg(cited_at, n) FROM (
	           SELECT cited_at, count(*)::int AS n FROM incoming
	           WHERE eligible AND NOT same_group AND cited_at IS NOT NULL GROUP BY cited_at
	         ) daily) AS days,
	        (SELECT count(*)::int FROM outgoing) AS out_count,
	        (SELECT count(*)::int FROM open_index.record_references WHERE citing_id IN (SELECT record_id FROM members)) AS extracted_count,
	        ${external} AS external_citations,
	        coalesce((SELECT json_agg(p) FROM (
	           SELECT p.id, p.citing_id, r.title AS citing_title, p.cited_id, p.relation, p.evidence_url, p.note,
	                  p.proposed_by, p.agent, p.status, p.verification, p.created_at
	           FROM open_index.citation_proposals p
	           LEFT JOIN open_index.records r ON r.id = p.citing_id
	           WHERE p.cited_id IN (SELECT record_id FROM members) AND p.status = 'pending'
	           ORDER BY p.created_at DESC
	           LIMIT 20
	        ) p), '[]'::json) AS proposals
	 FROM incoming WHERE eligible`,
		[id, MAX_SHOWN, 30, [...AI_RESEARCH_SOURCE_LIST]],
	);
	return {
		...lists(row),
		totalCitedBy: row.total,
		independentCitedBy: row.indep,
		independentByDay: row.days ?? {},
		arxivCitedBy: row.arxiv,
		scholarlyCitedBy: row.scholarly,
		softwareCitedBy: row.software,
		reproductionCitedBy: row.reproduction,
		totalCites: row.out_count,
		totalExtractedRefs: row.extracted_count,
		externalCitations: preloadedExternal === undefined ? row.external_citations : preloadedExternal,
		proposals: row.proposals.map((p) => ({ ...p, id: Number(p.id), created_at: new Date(p.created_at).toISOString() })),
	};
}

/** Papers reproduced using a given library/repository record (for library pages like github/LionSR__gaussianx). */
export async function libraryReproductionsOf(db: Db, libraryId: string): Promise<ReproductionReport[]> {
	const rows = (await db.query<RawReproduction>(
		`SELECT rep.id, rep.target_id, tr.title AS target_title, rep.source_record_id, sr.title AS source_title,
		        rep.library_id, lr.title AS library_title, rep.artifact_url, rep.coverage,
		        rep.outcome, rep.discrepancy, rep.compute, rep.runtime, rep.metrics,
		        rep.source_kind, rep.submitted_by, rep.agent, rep.verified, rep.updated_at
		 FROM open_index.reproductions rep
		 LEFT JOIN open_index.records tr ON tr.id = rep.target_id
		 LEFT JOIN open_index.records sr ON sr.id = rep.source_record_id
		 LEFT JOIN open_index.records lr ON lr.id = rep.library_id
		 WHERE rep.library_id = $1 OR rep.source_record_id = $1
		 ORDER BY rep.verified DESC, rep.updated_at DESC
		 LIMIT 30`,
		[libraryId],
	)).rows;
	return rows.map((r) => ({ ...r, id: Number(r.id), updated_at: new Date(r.updated_at).toISOString() }));
}
