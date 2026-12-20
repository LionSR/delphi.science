// Incoming and outgoing citations for one record, from open_index.citations.
import type { Db } from '#lib/db.ts';

export type IncomingCitation = {
	citing_key: string;
	citing_id: string | null;
	citing_source: string;
	title: string | null;
	authors: string;
	citing_url: string;
	relation: string;
	same_group: boolean;
	cited_at: string | null;
	context: string;
};

export type OutgoingCitation = {
	cited_id: string;
	source: string;
	title: string;
	authors: string;
	relation: string;
	same_group: boolean;
	published: string | null;
};

export type RecordCitations = {
	citedBy: IncomingCitation[];
	cites: OutgoingCitation[];
	totalCitedBy: number;
	independentCitedBy: number;
	arxivCitedBy: number;
	totalCites: number;
};

const MAX_SHOWN = 50;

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
	if (key.startsWith('doi/')) return `https://doi.org/${key.slice(4).replaceAll('__', '/')}`;
	if (key.startsWith('hexagon/')) return `https://hexagonmath.org/abs/${key.slice(8)}`;
	if (key.startsWith('zenodo/')) return `https://zenodo.org/records/${key.slice(7)}`;
	if (key.startsWith('github/')) return `https://github.com/${key.slice(7).replace('__', '/')}`;
	if (key.startsWith('lean/')) {
		const parts = key.slice(5).split('__');
		return parts.length >= 2 ? `https://github.com/${parts[0]}/${parts[1]}` : `https://github.com/${key.slice(5)}`;
	}
	if (key.startsWith('palomar/')) return `https://palomar-registry.org/entry.html?id=${key.slice(8)}`;
	if (key.startsWith('app/')) return `https://agenticpapers.app/papers/${key.slice(4)}/`;
	if (key.startsWith('certxiv/')) return `https://certxiv.org/abs/certxiv:${key.slice(8)}`;
	return `https://doi.org/${key}`;
}

/** Readable fallback label when an external citing work has no stored title. */
export function externalCitingLabel(key: string): string {
	if (key.startsWith('github/')) return key.slice(7).replace('__', '/');
	return key;
}

/** Incoming ("cited by") and outgoing ("references in index") citations for a record, deduplicated per citing/cited work with exact totals. */
export async function citationsOf(db: Db, id: string): Promise<RecordCitations> {
	const [incoming, outgoing, inCounts, outCount] = await Promise.all([
		db.query<IncomingCitation>(
			`SELECT citing_key, citing_id, citing_source, title, authors, citing_url, relation, same_group, cited_at, context
			 FROM (
			   SELECT DISTINCT ON (c.citing_key)
			          c.citing_key, c.citing_id, c.citing_source,
			          coalesce(nullif(r.title, ''), nullif(c.citing_title, '')) AS title,
			          coalesce(nullif(r.authors, ''), c.citing_authors, '') AS authors,
			          c.citing_url,
			          c.relation, c.same_group,
			          coalesce(c.cited_at, r.published) AS sort_date,
			          to_char(coalesce(c.cited_at, r.published), 'YYYY-MM-DD') AS cited_at, c.context
			   FROM open_index.citations c
			   LEFT JOIN open_index.records r ON r.id = c.citing_id
			   WHERE c.cited_id = $1
			   ORDER BY c.citing_key, c.same_group ASC, (c.relation = 'cites') ASC, coalesce(c.cited_at, r.published) DESC NULLS LAST
			 ) dedup
			 ORDER BY same_group ASC, (citing_source NOT IN ('arxiv', 'doi')) ASC, sort_date DESC NULLS LAST, citing_key
			 LIMIT $2`,
			[id, MAX_SHOWN],
		),
		db.query<OutgoingCitation>(
			`SELECT cited_id, source, title, authors, relation, same_group, published
			 FROM (
			   SELECT DISTINCT ON (c.cited_id)
			          c.cited_id, r.source, r.title, coalesce(r.authors, '') AS authors,
			          c.relation, c.same_group, r.published AS sort_date,
			          to_char(r.published, 'YYYY-MM-DD') AS published
			   FROM open_index.citations c
			   JOIN open_index.records r ON r.id = c.cited_id
			   WHERE c.citing_id = $1
			   ORDER BY c.cited_id, (c.relation = 'cites') ASC
			 ) dedup
			 ORDER BY (source IN ('arxiv', 'doi')) ASC, sort_date DESC NULLS LAST, cited_id
			 LIMIT $2`,
			[id, MAX_SHOWN],
		),
		db.query<{ total: number; indep: number; arxiv: number }>(
			`SELECT count(DISTINCT citing_key)::int AS total,
			        count(DISTINCT citing_key) FILTER (WHERE NOT same_group)::int AS indep,
			        count(DISTINCT citing_key) FILTER (WHERE NOT same_group AND citing_source IN ('arxiv', 'doi'))::int AS arxiv
			 FROM open_index.citations WHERE cited_id = $1`,
			[id],
		),
		db.query<{ total: number }>(
			`SELECT count(DISTINCT c.cited_id)::int AS total FROM open_index.citations c
			 JOIN open_index.records r ON r.id = c.cited_id WHERE c.citing_id = $1`,
			[id],
		),
	]);
	return {
		citedBy: incoming.rows,
		cites: outgoing.rows,
		totalCitedBy: Number(inCounts.rows[0]?.total ?? 0),
		independentCitedBy: Number(inCounts.rows[0]?.indep ?? 0),
		arxivCitedBy: Number(inCounts.rows[0]?.arxiv ?? 0),
		totalCites: Number(outCount.rows[0]?.total ?? 0),
	};
}
