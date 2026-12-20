// Incoming and outgoing citations for one record, from open_index.citations.
import type { Db } from '#lib/db.ts';

export type IncomingCitation = {
	citing_key: string;
	citing_id: string | null;
	citing_source: string;
	title: string | null;
	authors: string;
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
};

const MAX_SHOWN = 50;

/** Compact author byline from the semicolon-joined `records.authors` column (up to 3 names, then et al.). */
export function shortAuthors(authors: string | null | undefined, max = 3): string {
	const names = (authors ?? '').split(';').map((s) => s.trim()).filter(Boolean);
	if (!names.length) return '';
	return names.length <= max ? names.join(', ') : `${names.slice(0, max).join(', ')} et al.`;
}

/** Incoming ("cited by") and outgoing ("references in index") citations for a record. */
export async function citationsOf(db: Db, id: string): Promise<RecordCitations> {
	const [incoming, outgoing] = await Promise.all([
		db.query<IncomingCitation>(
			`SELECT c.citing_key, c.citing_id, c.citing_source, r.title, coalesce(r.authors, '') AS authors,
			        c.relation, c.same_group, to_char(c.cited_at, 'YYYY-MM-DD') AS cited_at, c.context
			 FROM open_index.citations c
			 LEFT JOIN open_index.records r ON r.id = c.citing_id
			 WHERE c.cited_id = $1
			 ORDER BY c.same_group ASC, c.cited_at DESC NULLS LAST, c.citing_key
			 LIMIT $2`,
			[id, MAX_SHOWN],
		),
		db.query<OutgoingCitation>(
			`SELECT c.cited_id, r.source, r.title, coalesce(r.authors, '') AS authors,
			        c.relation, c.same_group, to_char(r.published, 'YYYY-MM-DD') AS published
			 FROM open_index.citations c
			 JOIN open_index.records r ON r.id = c.cited_id
			 WHERE c.citing_id = $1
			 ORDER BY (r.source IN ('arxiv', 'doi')) ASC, r.published DESC NULLS LAST, c.cited_id
			 LIMIT $2`,
			[id, MAX_SHOWN],
		),
	]);
	return { citedBy: incoming.rows, cites: outgoing.rows };
}
