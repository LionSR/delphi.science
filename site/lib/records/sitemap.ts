// The sitemap index at /sitemap.xml and its files at /sitemap/<n>.xml, /sitemap/forum.xml, and /sitemap/authors.xml.
// Plain route handlers, because Next.js's generateSitemaps cannot serve a sitemap index at /sitemap.xml.
import { postPath, POSTS } from '#lib/blog.ts';
import type { Db } from '#lib/db.ts';
import { DOCUMENT } from '#lib/api/cache.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { recordPath } from '#lib/view.ts';
import { AI_CITATIONS_SOURCES, authorPath, CITED_PERSON_FROM } from './authors.ts';
import { AI_USE_IDS } from './ai-uses.ts';
import { missionPath, missionSlugs } from './missions.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import { divisionCounts, sourceCounts } from './query.ts';
import { indexedResponseViews } from './response-views.ts';
import { responseEntries } from './responses.ts';

const RETIRED_PREFIXES = new Set(
	Object.entries(prefixes.prefixes as Record<string, { retired?: string }>).filter(([, info]) => Boolean(info.retired)).map(([k]) => k),
);
export const CURATED_IS_FILTERS = ['paper', 'ai-generated', 'ai-acknowledged', 'ai-declared', 'no-ai-declared', 'no-ai-disclosure', 'multi-model', 'agent-ready', 'discussed', 'disputed', 'priority-disputed', 'formalized', 'verified', 'prove2me', 'problem', 'partial', 'mission', 'reproduced', 'discrepancy', 'disproved'];

export const MAX_URLS = 50_000;
export const PAGES = [
	'',
	'/ai-papers',
	'/activity',
	'/stats/leaderboard',
	'/blog',
	...POSTS.map(postPath),
	'/models',
	'/models/uses',
	'/models/providers',
	'/models/h-index',
	'/models/harnesses',
	'/models/declarations',
	'/responses',
	'/responses/priority',
	'/problems',
	'/authors',
	'/missions',
	'/missions/reproductions',
	'/forum',
	'/about',
	'/connect',
	'/prompts',
	'/p2p',
	'/definitions',
	'/moderation',
	'/submit',
	'/privacy',
	'/terms',
	'/support',
]; // the site's own public pages, in the first file
export const RECORDS_PER_FILE = MAX_URLS - 1_000; // leaves room for PAGES

export type Url = { loc: string; lastmod?: string };

const iso = (d: string | Date | null | undefined) => (d ? new Date(d).toISOString() : undefined);

/** How many files the records need: at least one, for the site's own pages. */
export const fileCount = (records: number) => Math.max(1, Math.ceil(records / RECORDS_PER_FILE));

const RECORD_COUNT = '(SELECT coalesce(sum(n), 0)::bigint FROM open_index.record_filter_counts)';

// The insert and content-change triggers stamp records and changes with the same
// transaction time. Walk changes_at newest first, skipping deleted or superseded rows.
const lastChanged = (liveOnly: boolean) => `(SELECT r.updated_at
	FROM open_index.changes c
	JOIN open_index.records r ON r.id = c.record_id AND r.updated_at = c.at
	WHERE c.kind <> 'removed' ${liveOnly ? 'AND NOT r.gone' : ''}
	ORDER BY c.at DESC LIMIT 1)`;

/** File n: its slice of the records by id, each with its last change. */
export async function sitemapFile(db: Db, site: string, n: number): Promise<Url[]> {
	const offset = n * RECORDS_PER_FILE;
	if (!Number.isSafeInteger(offset) || offset < 0) return [];
	// Find the first key in the primary index before reading timestamps. A nonexistent
	// file skips even the offset scan. Both steps see the same snapshot.
	const { rows } = await db.query<{ id: string; updated_at: string | Date }>(
		`SELECT id, updated_at FROM open_index.records
		 WHERE id >= (SELECT id FROM open_index.records WHERE $2::bigint < ${RECORD_COUNT} ORDER BY id LIMIT 1 OFFSET $2)
		 ORDER BY id LIMIT $1`,
		[RECORDS_PER_FILE, offset],
	);
	const records = rows.map((r) => ({ loc: `${site}${recordPath(r.id)}`, lastmod: iso(r.updated_at) }));
	if (n > 0) return records;
	const missions = [...(await missionSlugs(db)).values()].map(missionPath);
	return [...[...PAGES, ...missions].map((p) => ({ loc: `${site}${p}` })), ...records];
}

/** Public forum topics only (never private spaces), ordered by id. */
export async function sitemapForum(db: Db, site: string): Promise<Url[]> {
	const { rows } = await db.query<{ id: number; last_at: string | Date }>(
		'SELECT id::int, last_at FROM open_index.topics WHERE space_id = $1 ORDER BY id LIMIT $2',
		[FORUM, MAX_URLS],
	);
	return rows.map((t) => ({ loc: `${site}/forum/${t.id}`, lastmod: iso(t.last_at) }));
}

/** Live author and organization profiles (every URL here resolves to 200 on /authors/<key>). */
export async function sitemapAuthors(db: Db, site: string): Promise<Url[]> {
	const { rows } = await db.query<{ key: string; updated_at: string | Date | null }>(
		`SELECT key, max(updated_at) AS updated_at FROM (
		   SELECT a.key, max(r.updated_at) AS updated_at
		   FROM open_index.authors raw_a
		   JOIN open_index.authors a ON a.id = coalesce(raw_a.canonical_id, raw_a.id)
		   LEFT JOIN open_index.record_authors ra ON ra.author_id = raw_a.id
		   LEFT JOIN open_index.records r ON r.id = ra.record_id AND NOT r.gone
		   WHERE a.canonical_id IS NULL AND a.kind IN ('organization', 'software-agent')
		   GROUP BY a.key
		   UNION ALL
		   SELECT a.key, max(r.updated_at) AS updated_at ${CITED_PERSON_FROM} GROUP BY a.key
		 ) combined
		 GROUP BY key
		 ORDER BY key
		 LIMIT $2`,
		[AI_CITATIONS_SOURCES, MAX_URLS],
	);
	return rows.map((a) => ({ loc: `${site}${authorPath(a.key)}`, ...(a.updated_at ? { lastmod: iso(a.updated_at) } : {}) }));
}

/** Curated single-filter browse collections (active sources, covered divisions, high-intent is: filters, and views of the responses). */
export async function sitemapCollections(db: Db, site: string): Promise<Url[]> {
	const [sources, divisions, responses] = await Promise.all([sourceCounts(db), divisionCounts(db), responseEntries(db)]);
	const urls: Url[] = [];
	for (const r of sources) {
		if (r.n > 0 && !RETIRED_PREFIXES.has(r.source)) urls.push({ loc: `${site}/?q=${encodeURIComponent(`source:${r.source}`)}` });
	}
	for (const d of divisions) {
		if (d.n > 0) urls.push({ loc: `${site}/?q=${encodeURIComponent(`cat:${d.division}`)}` });
	}
	for (const flag of CURATED_IS_FILTERS) {
		urls.push({ loc: `${site}/?q=${encodeURIComponent(`is:${flag}`)}` });
	}
	for (const use of AI_USE_IDS) {
		urls.push({ loc: `${site}/?q=${encodeURIComponent(`use:${use}`)}` });
	}
	for (const view of indexedResponseViews(responses)) urls.push({ loc: `${site}${view.path}` });
	return urls;
}

/** All child sitemaps to list in /sitemap.xml, with lastmod when available. */
export async function sitemapIndexEntries(db: Db, site: string): Promise<Url[]> {
	type Timestamp = string | Date | null;
	const {
		rows: [meta],
	} = await db.query<{
		n: number | string;
		changed: Timestamp;
		forum: Timestamp;
		authors: boolean;
		live: Timestamp;
	}>(
		`SELECT ${RECORD_COUNT} AS n, ${lastChanged(false)} AS changed,
		        (SELECT max(last_at) FROM open_index.topics WHERE space_id = $2) AS forum,
		        EXISTS (
		          SELECT 1 FROM open_index.authors WHERE canonical_id IS NULL AND kind IN ('organization', 'software-agent')
		          UNION ALL
		          SELECT 1 ${CITED_PERSON_FROM}
		        ) AS authors, ${lastChanged(true)} AS live`,
		[AI_CITATIONS_SOURCES, FORUM],
	);
	const files = fileCount(Number(meta.n));
	const recLastmod = iso(meta.changed);
	const entries: Url[] = Array.from({ length: files }, (_, n) => ({
		loc: `${site}/sitemap/${n}.xml`,
		...(recLastmod ? { lastmod: recLastmod } : {}),
	}));
	if (Number(meta.n) > 0) {
		entries.push({ loc: `${site}/sitemap/collections.xml`, ...(recLastmod ? { lastmod: recLastmod } : {}) });
	}
	if (meta.forum) {
		entries.push({ loc: `${site}/sitemap/forum.xml`, lastmod: iso(meta.forum) });
	}
	if (meta.authors) {
		entries.push({ loc: `${site}/sitemap/authors.xml`, ...(meta.live ? { lastmod: iso(meta.live) } : {}) });
	}
	return entries;
}

const escape = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&apos;');
const XML = '<?xml version="1.0" encoding="UTF-8"?>\n';
const NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"';
const entry = (tag: string, u: Url) => `<${tag}><loc>${escape(u.loc)}</loc>${u.lastmod ? `<lastmod>${u.lastmod}</lastmod>` : ''}</${tag}>`;

/** One sitemap file (sitemaps.org/protocol.html). */
export const urlset = (urls: Url[]) => `${XML}<urlset ${NS}>\n${urls.map((u) => entry('url', u)).join('\n')}\n</urlset>\n`;

/** A sitemap index built from explicit child sitemap entries. */
export const sitemapIndexXml = (entries: Url[]) =>
	`${XML}<sitemapindex ${NS}>\n${entries.map((u) => entry('sitemap', u)).join('\n')}\n</sitemapindex>\n`;

/** The sitemap index (sitemaps.org/protocol.html#index): one <sitemap> per numbered record file, plus optional extra sitemaps. */
export const sitemapIndex = (site: string, files: number, extras: Url[] = []) =>
	sitemapIndexXml([...Array.from({ length: files }, (_, n) => ({ loc: `${site}/sitemap/${n}.xml` })), ...extras]);

export const xmlResponse = (body: string) =>
	new Response(body, { headers: { 'Content-Type': 'application/xml; charset=utf-8', ...DOCUMENT } });
