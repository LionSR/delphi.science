// Canonical master entry and co-existing work members for a record (open_index.works / open_index.work_records).
import type { Db } from '#lib/db.ts';

export type WorkMember = {
	id: string;
	title: string;
	source: string;
	relation: string;
	url: string | null;
	published: string | null;
	category: string | null;
};

export type RecordWork = {
	id: string;
	title: string;
	is_master: boolean;
	relation: string;
	members: WorkMember[];
};

export type ApiRecordWork = {
	master_entry: string;
	title: string;
	is_master: boolean;
	relation: string;
	members: WorkMember[];
};

export const WORK_RELATION_ORDER: Record<string, number> = {
	primary: 0,
	version: 1,
	talk: 2,
	code: 3,
	formalization: 4,
	announcement: 5,
};

const VERSION_SOURCE_LABELS: Record<string, string> = {
	arxiv: 'arXiv version',
	hexagon: 'Hexagon version',
	'aixiv-online': 'aiXiv.online version',
	iacr: 'IACR version',
	zenodo: 'Zenodo version',
	app: 'APP version',
	'openai-math': 'OpenAI Math version',
};

const KNOWN_HOSTS: Record<string, string> = {
	'youtube.com': 'YouTube',
	'youtu.be': 'YouTube',
	'arxiv.org': 'arXiv',
	'github.com': 'GitHub',
	'palomar-registry.org': 'Palomar',
	'hexagonmath.org': 'Hexagon',
	'aixiv.online': 'aiXiv.online',
	'eprint.iacr.org': 'IACR',
	'zenodo.org': 'Zenodo',
	'agenticpapers.app': 'APP',
	'online.kitp.ucsb.edu': 'KITP',
	'kitp.ucsb.edu': 'KITP',
	'vimeo.com': 'Vimeo',
};

/** Human-readable label for a member's relation within a work. */
export function workRelationLabel(relation: string, source?: string): string {
	const rel = relation.trim().toLowerCase();
	if (rel === 'primary') return 'Master entry';
	if (rel === 'version') return (source && VERSION_SOURCE_LABELS[source]) || 'Version';
	if (rel === 'talk') return 'Talk';
	if (rel === 'code') return 'Companion code';
	if (rel === 'formalization') return 'Lean formalization';
	if (rel === 'announcement') return 'Announcement';
	return rel ? rel[0].toUpperCase() + rel.slice(1) : 'Version';
}

/** Short venue/host name derived from an external URL. */
export function hostLabel(url: string | null | undefined): string {
	if (!url) return '';
	try {
		const host = new URL(url).hostname.toLowerCase().replace(/^www\./, '');
		return KNOWN_HOSTS[host] ?? host;
	} catch {
		return '';
	}
}

export function sortWorkMembers(members: WorkMember[]): WorkMember[] {
	return [...members].sort((a, b) => {
		const ra = WORK_RELATION_ORDER[a.relation] ?? 9;
		const rb = WORK_RELATION_ORDER[b.relation] ?? 9;
		if (ra !== rb) return ra - rb;
		const pa = a.published ?? '9999-99-99';
		const pb = b.published ?? '9999-99-99';
		if (pa !== pb) return pa.localeCompare(pb);
		return a.id.localeCompare(b.id);
	});
}

export function toApiWork(work: RecordWork): ApiRecordWork {
	return {
		master_entry: work.id,
		title: work.title,
		is_master: work.is_master,
		relation: work.relation,
		members: work.members,
	};
}

type WorkRow = {
	work_id: string;
	work_title: string;
	my_relation: string;
	member_id: string;
	member_title: string;
	member_source: string;
	member_relation: string;
	member_url: string | null;
	member_published: string | null;
	member_category: string | null;
};

/** Loads a record's canonical work group when it has at least two live (`NOT gone`) members; null otherwise. */
export async function recordWorkOf(db: Db, id: string): Promise<RecordWork | null> {
	const { rows } = await db.query<WorkRow>(
		`WITH mine AS (
		   SELECT wr.work_id, wr.relation
		   FROM open_index.work_records wr
		   WHERE wr.record_id = $1
		 )
		 SELECT w.id AS work_id, w.title AS work_title, mine.relation AS my_relation,
		        m.id AS member_id, m.title AS member_title, m.source AS member_source,
		        mwr.relation AS member_relation, nullif(m.url, '') AS member_url,
		        to_char(m.published, 'YYYY-MM-DD') AS member_published,
		        nullif(m.category, '') AS member_category
		 FROM mine
		 JOIN open_index.works w ON w.id = mine.work_id
		 JOIN open_index.work_records mwr ON mwr.work_id = w.id
		 JOIN open_index.records m ON m.id = mwr.record_id AND NOT m.gone`,
		[id],
	);
	if (rows.length < 2) return null;
	const first = rows[0];
	const members = sortWorkMembers(rows.map((r) => ({
		id: r.member_id,
		title: r.member_title,
		source: r.member_source,
		relation: r.member_relation,
		url: r.member_url,
		published: r.member_published,
		category: r.member_category,
	})));
	return {
		id: first.work_id,
		title: first.work_title,
		is_master: first.work_id === id,
		relation: first.my_relation,
		members,
	};
}
