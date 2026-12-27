// Canonical external response formats (talks, workshops, blogs, papers, forum threads, social posts)
// shared across query filtering (`response:talk`), MCP/CLI paths (`responses/talks`), and record pages.
import { spanCutoffDate, type TimeSpan } from './time-spans.ts';
import type { Db } from '#lib/db.ts';
import { RESPONSE_COLLECTIONS, responseCollectionBySlug, responseCollectionsFor } from './response-collections.ts';
import { canonicalSubjectCode, divisionOf, DIVISIONS } from './taxonomy.ts';

const DIVISION_KEYS = new Set(DIVISIONS.map((d) => d.key));

/** Normalizes a division, archive prefix, or arXiv category query param to canonical taxonomy casing. */
export function normalizeResponseCategory(raw: string | undefined): string {
	return raw ? (canonicalSubjectCode(raw) ?? '') : '';
}

/** Whether a response target's subject/division matches a normalized `cat` filter. */
export function targetMatchesCategory(target: { subject: string; division: string }, cat: string): boolean {
	if (!cat) return true;
	const subjLow = target.subject.toLowerCase();
	const div = (target.division || (target.subject ? divisionOf(target.subject) : 'other')).toLowerCase();
	const catLow = cat.toLowerCase();
	if (DIVISION_KEYS.has(catLow)) return div === catLow;
	return subjLow === catLow || subjLow.startsWith(`${catLow}.`) || subjLow.startsWith(`${catLow}-`);
}

export const RESPONSE_TYPES = ['talk', 'workshop', 'blog', 'paper', 'forum', 'post'] as const;
export type ResponseType = (typeof RESPONSE_TYPES)[number];

export type ResponseTypeMeta = {
	id: ResponseType;
	label: string;
	plural: string;
	aliases: readonly string[];
};

export const RESPONSE_TYPE_META: readonly ResponseTypeMeta[] = [
	{ id: 'talk', label: 'Talk', plural: 'talks', aliases: ['talks', 'video', 'videos', 'lecture', 'lectures', 'seminar', 'seminars', 'colloquium', 'youtube', 'slides'] },
	{ id: 'workshop', label: 'Workshop', plural: 'workshops', aliases: ['workshops', 'conference', 'conferences', 'symposium', 'meeting'] },
	{ id: 'blog', label: 'Blog', plural: 'blogs', aliases: ['blogs', 'article', 'articles', 'essay', 'essays', 'press', 'news', 'diary', 'notes', 'hub', 'digest'] },
	{ id: 'paper', label: 'Paper', plural: 'papers', aliases: ['papers', 'preprint', 'preprints', 'arxiv', 'hexagon', 'zenodo'] },
	{ id: 'forum', label: 'Forum', plural: 'forum', aliases: ['forums', 'mathoverflow', 'stackexchange', 'mo', 'se'] },
	{ id: 'post', label: 'Post', plural: 'posts', aliases: ['posts', 'x', 'twitter', 'bluesky', 'bsky', 'mastodon', 'mathstodon'] },
];

const BY_ID = new Map<string, ResponseTypeMeta>(RESPONSE_TYPE_META.map((m) => [m.id, m]));
const BY_ALIAS = new Map<string, ResponseType>(
	RESPONSE_TYPE_META.flatMap((m) => [[m.id, m.id] as const, [m.plural, m.id] as const, ...m.aliases.map((a) => [a, m.id] as const)]),
);

export function responseTypeInfo(id: string | undefined): ResponseTypeMeta | undefined {
	return id ? BY_ID.get(id.trim().toLowerCase()) : undefined;
}

export function resolveResponseTypeQuery(raw: string): ResponseType | null {
	return BY_ALIAS.get(raw.trim().toLowerCase()) ?? null;
}

const YT_ID_RE = /^[A-Za-z0-9_-]{11}$/;

/** Extracts the 11-character YouTube video ID from watch, short, live, or embed URLs; null otherwise. */
export function youtubeVideoId(rawUrl: string | undefined): string | null {
	if (!rawUrl) return null;
	let parsed: URL;
	try { parsed = new URL(rawUrl.trim()); } catch { return null; }
	const host = parsed.hostname.toLowerCase().replace(/^www\./, '');
	let candidate = '';
	if (host === 'youtu.be') {
		candidate = parsed.pathname.split('/').filter(Boolean)[0] ?? '';
	} else if (host === 'youtube.com' || host === 'm.youtube.com' || host === 'youtube-nocookie.com') {
		const parts = parsed.pathname.split('/').filter(Boolean);
		if (parts[0] === 'watch') candidate = parsed.searchParams.get('v') ?? '';
		else if ((parts[0] === 'embed' || parts[0] === 'live' || parts[0] === 'shorts') && parts[1]) candidate = parts[1];
	}
	return YT_ID_RE.test(candidate) ? candidate : null;
}

/** Parses an optional YouTube `t` or `start` timestamp parameter into integer seconds. */
export function youtubeStartSeconds(rawUrl: string | undefined): number | undefined {
	if (!rawUrl) return undefined;
	let parsed: URL;
	try { parsed = new URL(rawUrl.trim()); } catch { return undefined; }
	const raw = parsed.searchParams.get('t') ?? parsed.searchParams.get('start') ?? '';
	if (!raw) return undefined;
	if (/^\d+$/.test(raw)) return Number(raw) || undefined;
	const m = raw.match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/i);
	if (!m) return undefined;
	const secs = Number(m[1] || 0) * 3600 + Number(m[2] || 0) * 60 + Number(m[3] || 0);
	return secs > 0 ? secs : undefined;
}

export const youtubeWatchUrl = (id: string, start?: number) =>
	`https://www.youtube.com/watch?v=${encodeURIComponent(id)}${start ? `&t=${start}s` : ''}`;

export const youtubeEmbedUrl = (id: string, start?: number) =>
	`https://www.youtube-nocookie.com/embed/${encodeURIComponent(id)}?autoplay=1&rel=0${start ? `&start=${start}` : ''}`;

export const youtubeThumbnailUrl = (id: string) =>
	`https://i.ytimg.com/vi/${encodeURIComponent(id)}/hqdefault.jpg`;

export const youtubeMiniThumbnailUrl = (id: string) =>
	`https://i.ytimg.com/vi/${encodeURIComponent(id)}/mqdefault.jpg`;

/** Canonical dedup/vote key for an external response URL (YouTube video ID, or host-lowercased URL preserving path/query case). */
export function canonicalResponseKey(rawUrl: string): string {
	const trimmed = rawUrl.trim();
	const yt = youtubeVideoId(trimmed);
	if (yt) return `yt:${yt}`;
	try {
		const u = new URL(trimmed);
		const host = u.hostname.toLowerCase().replace(/^www\./, '');
		const path = u.pathname.replace(/\/+$/, '');
		return `${u.protocol.toLowerCase()}//${host}${u.port ? `:${u.port}` : ''}${path}${u.search}${u.hash}`;
	} catch {
		return trimmed.replace(/\/+$/, '');
	}
}

/** Formats an integer duration in seconds as H:MM:SS or M:SS for video thumbnails and metadata. */
export function formatDuration(seconds: number | undefined): string {
	if (!seconds || !Number.isFinite(seconds) || seconds <= 0) return '';
	const total = Math.round(seconds);
	const h = Math.floor(total / 3600);
	const m = Math.floor((total % 3600) / 60);
	const s = total % 60;
	const pad = (n: number) => String(n).padStart(2, '0');
	return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** Formats a view or like count compactly (e.g. 14.2K, 1.3M, 840). */
export function formatCompactCount(n: number | undefined): string {
	if (!n || !Number.isFinite(n) || n <= 0) return '';
	if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1).replace(/\.0$/, '')}M`;
	if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1).replace(/\.0$/, '')}K`;
	return String(Math.round(n));
}

export type FeedResponseItem = {
	type: ResponseType;
	url: string;
	title: string;
	author: string;
	site: string;
	date: string;
	stance: string;
	text: string;
	record?: string;
	youtubeId?: string;
};

export type FeedResponsePreview = {
	total: number;
	reception?: string;
	items: FeedResponseItem[];
};

/** Fetches the newest uncollapsed response previews (plus reviewed reception summary) for a page of records. */
export async function feedResponses(
	db: Db,
	ids: string[],
	preferredType?: ResponseType,
	limitPerRecord = 3,
): Promise<Array<readonly [string, FeedResponsePreview]>> {
	if (!ids.length) return [];
	const distinct = [...new Set(ids)];
	const { rows } = await db.query<{
		id: string;
		reception_text: string | null;
		discussion: Record<string, unknown>[] | null;
	}>(
		`SELECT id,
		        CASE WHEN coalesce(record->'reception'->>'reviewed_by', '') <> '' THEN nullif(record->'reception'->>'text', '') ELSE NULL END AS reception_text,
		        CASE WHEN jsonb_typeof(record->'discussion') = 'array' THEN record->'discussion' ELSE NULL END AS discussion
		 FROM open_index.records
		 WHERE id = ANY($1::text[]) AND discussed > 0`,
		[distinct],
	);

	const out: Array<readonly [string, FeedResponsePreview]> = [];
	for (const row of rows) {
		const raw = Array.isArray(row.discussion) ? row.discussion : [];
		if (!raw.length) continue;
		const mapped: FeedResponseItem[] = raw
			.filter((d) => d && typeof d === 'object' && typeof d.url === 'string' && d.url)
			.map((d) => {
				const url = String(d.url);
				const type = inferResponseType(d);
				const yt = youtubeVideoId(url) ?? undefined;
				return {
					type,
					url,
					title: typeof d.title === 'string' ? d.title : '',
					author: typeof d.author === 'string' && d.author ? d.author : typeof d.handle === 'string' ? `@${d.handle}` : '',
					site: typeof d.site === 'string' ? d.site : '',
					date: typeof d.date === 'string' && d.date ? d.date : typeof d.added === 'string' ? d.added : '',
					stance: typeof d.stance === 'string' ? d.stance : '',
					text: typeof d.text === 'string' ? d.text : '',
					...(typeof d.record === 'string' && d.record ? { record: d.record } : {}),
					...(yt ? { youtubeId: yt } : {}),
				};
			});

		// Sort matching preferredType first (when filtered), then newest first, preferring rich non-X entries on date ties.
		mapped.sort((a, b) => {
			if (preferredType) {
				const aMatch = a.type === preferredType ? 0 : 1;
				const bMatch = b.type === preferredType ? 0 : 1;
				if (aMatch !== bMatch) return aMatch - bMatch;
			}
			const dateCmp = b.date.localeCompare(a.date);
			if (dateCmp !== 0) return dateCmp;
			const aRich = a.type === 'post' && !a.title ? 1 : 0;
			const bRich = b.type === 'post' && !b.title ? 1 : 0;
			if (aRich !== bRich) return aRich - bRich;
			return a.url.localeCompare(b.url);
		});

		out.push([
			row.id,
			{
				total: mapped.length,
				...(row.reception_text ? { reception: row.reception_text } : {}),
				items: mapped.slice(0, limitPerRecord),
			},
		] as const);
	}
	return out;
}

// Keep URL regexes synchronized between JS inference and Postgres SQL predicates below.
const POST_URL_RE = /^https?:\/\/(?:[^/]+\.)?(?:x\.com|twitter\.com|bsky\.app|mathstodon\.xyz)(?:\/|$)/i;
const FORUM_URL_RE = /^https?:\/\/(?:[^/]+\.)?(?:mathoverflow\.net|[^/]+\.stackexchange\.com)(?:\/|$)/i;
const PAPER_URL_RE = /^https?:\/\/(?:[^/]+\.)?(?:arxiv\.org|hexagonmath\.org|eprint\.iacr\.org|zenodo\.org|doi\.org|hal\.science)(?:\/|$)/i;
const WORKSHOP_URL_RE = /^https?:\/\/(?:online\.kitp\.ucsb\.edu\/online\/[^/#?]+\/?(?:$|\?|#)|scgp\.stonybrook\.edu\/archives\/|www\.slmath\.org\/workshops\/|www\.ipam\.ucla\.edu\/programs\/|www\.simonsfoundation\.org\/events\/|simons\.berkeley\.edu\/ai-tcs-working-group|challeckdube\.github\.io\/mathematics-and-ai-seminar\.html|math-events\.uni-bonn\.de\/event\/|www\.fields\.utoronto\.ca\/activities\/)/i;
const TALK_URL_RE = /^https?:\/\/(?:(?:www\.|m\.)?youtube\.com\/|(?:www\.)?youtu\.be\/|(?:www\.)?vimeo\.com\/|online\.kitp\.ucsb\.edu\/online\/[^/#?]+\/[^/#?]+|scgp\.stonybrook\.edu\/video_portal\/|simons\.berkeley\.edu\/talks\/|pirsa\.org\/|www\.carmin\.tv\/|www\.ias\.edu\/video\/|[^/]+\/calendar\/seminars\/|www\.fmf\.uni-lj\.si\/en\/news\/event\/)|slides\.pdf(?:$|\?|#)/i;

export function inferResponseType(link: { kind?: unknown; type?: unknown; url?: unknown; record?: unknown }): ResponseType {
	const explicit = typeof link.type === 'string' ? link.type.trim().toLowerCase() : '';
	if (BY_ID.has(explicit)) return explicit as ResponseType;
	if (link.kind === 'x') return 'post';
	const url = typeof link.url === 'string' ? link.url.trim() : '';
	if (POST_URL_RE.test(url)) return 'post';
	if (FORUM_URL_RE.test(url)) return 'forum';
	if (link.record || PAPER_URL_RE.test(url)) return 'paper';
	if (WORKSHOP_URL_RE.test(url)) return 'workshop';
	if (TALK_URL_RE.test(url)) return 'talk';
	return 'blog';
}

// SQL expression returning the effective ResponseType for a jsonb discussion element `d`.
const SQL_POST = `(d->>'kind' = 'x' OR coalesce(d->>'url', '') ~* '^https?://([^/]+\\.)?(x\\.com|twitter\\.com|bsky\\.app|mathstodon\\.xyz)(/|$)')`;
const SQL_FORUM = `(coalesce(d->>'url', '') ~* '^https?://([^/]+\\.)?(mathoverflow\\.net|[^/]+\\.stackexchange\\.com)(/|$)')`;
const SQL_PAPER = `(coalesce(d->>'record', '') <> '' OR coalesce(d->>'url', '') ~* '^https?://([^/]+\\.)?(arxiv\\.org|hexagonmath\\.org|eprint\\.iacr\\.org|zenodo\\.org|doi\\.org|hal\\.science)(/|$)')`;
const SQL_WORKSHOP = `(coalesce(d->>'url', '') ~* '^https?://(online\\.kitp\\.ucsb\\.edu/online/[^/#?]+/?($|\\?|#)|scgp\\.stonybrook\\.edu/archives/|www\\.slmath\\.org/workshops/|www\\.ipam\\.ucla\\.edu/programs/|www\\.simonsfoundation\\.org/events/|simons\\.berkeley\\.edu/ai-tcs-working-group|challeckdube\\.github\\.io/mathematics-and-ai-seminar\\.html|math-events\\.uni-bonn\\.de/event/|www\\.fields\\.utoronto\\.ca/activities/)')`;
const SQL_TALK = `(coalesce(d->>'url', '') ~* '^https?://((www\\.|m\\.)?youtube\\.com/|(www\\.)?youtu\\.be/|(www\\.)?vimeo\\.com/|online\\.kitp\\.ucsb\\.edu/online/[^/#?]+/[^/#?]+|scgp\\.stonybrook\\.edu/video_portal/|simons\\.berkeley\\.edu/talks/|pirsa\\.org/|www\\.carmin\\.tv/|www\\.ias\\.edu/video/|[^/]+/calendar/seminars/|www\\.fmf\\.uni-lj\\.si/en/news/event/)|slides\\.pdf($|\\?|#)')`;

export const RESPONSE_TYPE_SQL = `CASE
	WHEN d->>'type' IN ('talk', 'workshop', 'blog', 'paper', 'forum', 'post') THEN d->>'type'
	WHEN ${SQL_POST} THEN 'post'
	WHEN ${SQL_FORUM} THEN 'forum'
	WHEN ${SQL_PAPER} THEN 'paper'
	WHEN ${SQL_WORKSHOP} THEN 'workshop'
	WHEN ${SQL_TALK} THEN 'talk'
	ELSE 'blog'
END`;

export type ListedResponse = {
	record_id: string;
	record_title: string;
	origin: string;
	subject: string;
	division: string;
	type: ResponseType;
	url: string;
	title: string;
	author: string;
	site: string;
	date: string;
	stance: string;
	quote: string;
	duration?: number;
	views?: number;
	likes?: number;
	series?: string;
};

export type ResponsesPayload = {
	counts: Record<ResponseType, number> & { total: number };
	items: ListedResponse[];
};

const SQL_OPT_INT = (field: string) =>
	`CASE WHEN coalesce(d->>'${field}', '') ~ '^[0-9]+$' THEN (d->>'${field}')::int ELSE NULL END`;

export async function listResponses(
	db: Db,
	opts: { type?: ResponseType; collection?: string; cat?: string; limit?: number } = {},
): Promise<ResponsesPayload> {
	const limit = Math.max(1, Math.min(200, opts.limit ?? 100));
	const collectionDef = opts.collection ? responseCollectionBySlug(opts.collection) : undefined;
	const cat = normalizeResponseCategory(opts.cat);
	const countRows = (await db.query<{ rtype: ResponseType; n: number }>(
		`SELECT (${RESPONSE_TYPE_SQL}) AS rtype, count(*)::int AS n
		 FROM open_index.records r,
		      jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d
		 WHERE NOT r.gone AND r.discussed > 0
		 GROUP BY 1`,
	)).rows;

	const counts: Record<ResponseType, number> & { total: number } = {
		talk: 0, workshop: 0, blog: 0, paper: 0, forum: 0, post: 0, total: 0,
	};
	for (const row of countRows) {
		if (row.rtype in counts) {
			counts[row.rtype] = row.n;
			counts.total += row.n;
		}
	}

	const conds: string[] = [];
	const params: unknown[] = [];
	if (opts.type) {
		params.push(opts.type);
		conds.push(`(${RESPONSE_TYPE_SQL}) = $${params.length}`);
	}
	if (cat) {
		const catLow = cat.toLowerCase();
		if (DIVISION_KEYS.has(catLow)) {
			params.push(catLow);
			const divParam = `$${params.length}`;
			if (catLow === 'other') {
				conds.push(`(lower(coalesce(r.division, '')) = ${divParam} OR (coalesce(r.division, '') = '' AND coalesce(r.subject, '') = ''))`);
			} else {
				const prefixes = DIVISIONS.find((d) => d.key === catLow)?.prefixes ?? [catLow];
				const prefixConds = prefixes.map((p) => {
					params.push(p, `${p}.%`, `${p}-%`);
					const i = params.length;
					return `(lower(r.subject) = $${i - 2} OR lower(r.subject) LIKE $${i - 1} OR lower(r.subject) LIKE $${i})`;
				});
				conds.push(`(lower(coalesce(r.division, '')) = ${divParam} OR (coalesce(r.division, '') = '' AND (${prefixConds.join(' OR ')})))`);
			}
		} else {
			params.push(catLow, `${catLow}.%`, `${catLow}-%`);
			const i = params.length;
			conds.push(`(lower(r.subject) = $${i - 2} OR lower(r.subject) LIKE $${i - 1} OR lower(r.subject) LIKE $${i})`);
		}
	}
	const extraWhere = conds.length ? `AND ${conds.join(' AND ')}` : '';
	const sqlLimit = collectionDef ? 2000 : limit;
	params.push(sqlLimit);
	const limitParam = `$${params.length}`;

	const rows = (await db.query<{
		record_id: string;
		record_title: string;
		origin: string;
		subject: string;
		division: string;
		type: ResponseType;
		url: string;
		title: string;
		author: string;
		site: string;
		date: string;
		stance: string;
		quote: string;
		duration: number | null;
		views: number | null;
		likes: number | null;
		series: string;
	}>(
		`SELECT r.id AS record_id,
		        r.title AS record_title,
		        coalesce(r.origin, '') AS origin,
		        coalesce(r.subject, '') AS subject,
		        coalesce(r.division, '') AS division,
		        (${RESPONSE_TYPE_SQL}) AS type,
		        coalesce(d->>'url', '') AS url,
		        coalesce(d->>'title', '') AS title,
		        coalesce(nullif(d->>'author', ''), nullif(d->>'handle', ''), '') AS author,
		        coalesce(d->>'site', '') AS site,
		        coalesce(nullif(d->>'date', ''), nullif(d->>'added', ''), '') AS date,
		        coalesce(d->>'stance', '') AS stance,
		        coalesce(d->>'text', '') AS quote,
		        ${SQL_OPT_INT('duration')} AS duration,
		        ${SQL_OPT_INT('views')} AS views,
		        ${SQL_OPT_INT('likes')} AS likes,
		        coalesce(d->>'series', '') AS series
		 FROM open_index.records r,
		      jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d
		 WHERE NOT r.gone AND r.discussed > 0 ${extraWhere}
		 ORDER BY coalesce(nullif(d->>'date', ''), nullif(d->>'added', ''), '') DESC, r.id ASC, d->>'url' ASC
		 LIMIT ${limitParam}`,
		params,
	)).rows;

	let mapped: ListedResponse[] = rows.map((row) => ({
		record_id: row.record_id,
		record_title: row.record_title,
		origin: row.origin,
		subject: row.subject,
		division: row.division || (row.subject ? divisionOf(row.subject) : 'other'),
		type: row.type,
		url: row.url,
		title: row.title,
		author: row.author,
		site: row.site,
		date: row.date,
		stance: row.stance,
		quote: row.quote,
		...(row.duration ? { duration: row.duration } : {}),
		...(row.views ? { views: row.views } : {}),
		...(row.likes ? { likes: row.likes } : {}),
		...(row.series ? { series: row.series } : {}),
	}));

	if (collectionDef) {
		mapped = mapped.filter((r) => collectionDef.match(r)).slice(0, limit);
	}

	return { counts, items: mapped };
}

export type ResponseSort = 'newest' | 'top' | 'deep' | 'viewed';
export const RESPONSE_SORTS: readonly ResponseSort[] = ['newest', 'top', 'deep', 'viewed'];

export type StreamTarget = {
	id: string;
	title: string;
	origin: string;
	source: string;
	subject: string;
	division: string;
	formalized: boolean;
	verified: boolean;
	disputed: boolean;
	discussed: number;
	stance: string;
};

export type StreamEntry = {
	url: string;
	urlKey: string;
	type: ResponseType;
	title: string;
	author: string;
	handle: string;
	site: string;
	date: string;
	stance: string;
	quote: string;
	record?: string;
	youtubeId?: string;
	duration?: number;
	views?: number;
	likes?: number;
	series?: string;
	collections: string[];
	qualityScore: number;
	targets: StreamTarget[];
};

const PRESTIGE_DOMAIN_RE = /^https?:\/\/(?:[^/]+\.)?(?:nature\.com|science\.org|quantamagazine\.org|scientificamerican\.com|ams\.org|siam\.org|ias\.edu|online\.kitp\.ucsb\.edu|scgp\.stonybrook\.edu|simons\.berkeley\.edu|simonsfoundation\.org|mis\.mpg\.de|maths\.ox\.ac\.uk|royalsociety\.org|smf\.emath\.fr|ipam\.ucla\.edu|slmath\.org|icerm\.brown\.edu|fields\.utoronto\.ca|math\.nyu\.edu|ihes\.fr|math\.mit\.edu|terrytao\.wordpress\.com)(?:\/|$)/i;

/** Objective quality & relevance score used to surface high-signal talks, workshops, press, and technical assessments first. */
export function responseQualityScore(entry: {
	type: ResponseType;
	url: string;
	stance: string;
	quote: string;
	duration?: number;
	views?: number;
	likes?: number;
	series?: string;
	collections: string[];
	targets: { stance: string; origin: string }[];
}): number {
	let score = 0;
	// 1. Format weight (substantive talks, workshops, papers, and scholarly articles over bare social posts)
	const formatWeight: Record<ResponseType, number> = { talk: 2.0, workshop: 1.8, paper: 1.6, blog: 1.3, forum: 1.1, post: 0 };
	score += formatWeight[entry.type] ?? 0;

	// 2. Pedigree / institutional or named mathematician collection signal
	if (entry.collections.length > 0) score += 2.8;
	if (entry.series) score += 0.6;
	if (PRESTIGE_DOMAIN_RE.test(entry.url)) score += 1.4;

	// 3. Technical stance signal (concrete refutations, questions, simplifications, confirmations, extensions)
	const stances = new Set([entry.stance, ...entry.targets.map((t) => t.stance)].filter(Boolean));
	if (stances.has('refutes') || stances.has('questions') || stances.has('simplifies')) score += 2.4;
	else if (stances.has('confirms') || stances.has('extends') || stances.has('solves')) score += 2.0;
	else if (stances.has('reacts')) score += 0.4;

	// 4. Depth signal for talks/videos (full seminars & live readings beat short clips)
	if (entry.duration && entry.duration > 0) {
		if (entry.duration >= 2700) score += 3.2;      // 45+ min full seminar / live reading
		else if (entry.duration >= 1200) score += 2.4; // 20-45 min lecture / deep walkthrough
		else if (entry.duration >= 600) score += 1.4;  // 10-20 min explainer
		else if (entry.duration >= 240) score += 0.6;  // 4-10 min overview
	}

	// 5. Prominence / engagement signal (logarithmic so niche seminars stay competitive with viral videos)
	if (entry.views && entry.views > 0) score += Math.min(3.0, Math.log10(1 + entry.views) * 0.6);
	if (entry.likes && entry.likes > 0) score += Math.min(2.0, Math.log10(1 + entry.likes) * 0.55);

	// 6. Excerpt & multi-paper relevance signal
	if (entry.quote && entry.quote.trim().length >= 60) score += 0.8;
	if (entry.targets.length > 1) score += Math.min(1.5, Math.log2(entry.targets.length) * 0.7);
	if (entry.targets.some((t) => t.origin === 'ai-generated')) score += 0.4;

	return Math.round(score * 100) / 100;
}

export type ResponseStreamPayload = {
	counts: Record<ResponseType, number> & { total: number };
	stanceCounts: Record<string, number>;
	collectionCounts: Record<string, number>;
	categoryTotal: number;
	divisionCounts: Record<string, number>;
	subjectCounts: Record<string, number>;
	total: number;
	page: number;
	pages: number;
	items: StreamEntry[];
};

const VALID_STANCE_FILTERS = new Set(['disputed', 'refutes', 'questions', 'priority', 'confirms', 'simplifies', 'extends', 'solves', 'reacts']);

type ResponseRow = {
	url: string;
	type: ResponseType;
	title: string;
	author: string;
	handle: string;
	site: string;
	date: string;
	stance: string;
	quote: string;
	linked_record: string;
	duration: number | null;
	views: number | null;
	likes: number | null;
	series: string;
	record_id: string;
	record_title: string;
	origin: string;
	source: string;
	subject: string;
	division: string;
	formalized: boolean;
	verified: boolean;
	disputed: boolean;
	discussed: number;
};

/** Every response with a link, one entry per address: on all records, and on AI-generated records alone. */
export type ResponseEntries = { all: StreamEntry[]; ai: StreamEntry[] };

export async function responseEntries(db: Db): Promise<ResponseEntries> {
	const { rows } = await db.query<ResponseRow>(
		`SELECT coalesce(d->>'url', '') AS url,
		        (${RESPONSE_TYPE_SQL}) AS type,
		        coalesce(d->>'title', '') AS title,
		        coalesce(d->>'author', '') AS author,
		        coalesce(d->>'handle', '') AS handle,
		        coalesce(d->>'site', '') AS site,
		        coalesce(nullif(d->>'date', ''), nullif(d->>'added', ''), '') AS date,
		        coalesce(d->>'stance', '') AS stance,
		        coalesce(d->>'text', '') AS quote,
		        coalesce(d->>'record', '') AS linked_record,
		        ${SQL_OPT_INT('duration')} AS duration,
		        ${SQL_OPT_INT('views')} AS views,
		        ${SQL_OPT_INT('likes')} AS likes,
		        coalesce(d->>'series', '') AS series,
		        r.id AS record_id,
		        r.title AS record_title,
		        coalesce(r.origin, '') AS origin,
		        r.source AS source,
		        coalesce(r.subject, '') AS subject,
		        coalesce(r.division, '') AS division,
		        r.formalized AS formalized,
		        r.verified AS verified,
		        r.disputed AS disputed,
		        r.discussed AS discussed
		 FROM open_index.records r,
		      jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d
		 WHERE NOT r.gone AND r.discussed > 0 AND coalesce(d->>'url', '') <> ''`,
	);
	return { all: groupByAddress(rows), ai: groupByAddress(rows.filter((row) => row.origin === 'ai-generated')) };
}

function groupByAddress(rows: ResponseRow[]): StreamEntry[] {
	const grouped = new Map<string, StreamEntry>();
	for (const row of rows) {
		const yt = youtubeVideoId(row.url) ?? undefined;
		const key = canonicalResponseKey(row.url);
		const target: StreamTarget = {
			id: row.record_id,
			title: row.record_title,
			origin: row.origin,
			source: row.source,
			subject: row.subject,
			division: row.division || (row.subject ? divisionOf(row.subject) : 'other'),
			formalized: row.formalized,
			verified: row.verified,
			disputed: row.disputed,
			discussed: row.discussed,
			stance: row.stance,
		};
		const existing = grouped.get(key);
		if (!existing) {
			grouped.set(key, {
				url: row.url,
				urlKey: key,
				type: row.type,
				title: row.title,
				author: row.author || (row.handle ? `@${row.handle}` : ''),
				handle: row.handle,
				site: row.site,
				date: row.date,
				stance: row.stance,
				quote: row.quote,
				...(row.linked_record ? { record: row.linked_record } : {}),
				...(yt ? { youtubeId: yt } : {}),
				...(row.duration ? { duration: row.duration } : {}),
				...(row.views ? { views: row.views } : {}),
				...(row.likes ? { likes: row.likes } : {}),
				...(row.series ? { series: row.series } : {}),
				collections: [],
				qualityScore: 0,
				targets: [target],
			});
		} else {
			if (!existing.targets.some((t) => t.id === target.id)) existing.targets.push(target);
			if (row.date > existing.date) existing.date = row.date;
			if (!existing.title && row.title) existing.title = row.title;
			if (!existing.quote && row.quote) existing.quote = row.quote;
			if (row.duration && (!existing.duration || row.duration > existing.duration)) existing.duration = row.duration;
			if (row.views && (!existing.views || row.views > existing.views)) existing.views = row.views;
			if (row.likes && (!existing.likes || row.likes > existing.likes)) existing.likes = row.likes;
			if (!existing.series && row.series) existing.series = row.series;
		}
	}

	return [...grouped.values()].map((entry) => {
		entry.targets.sort((a, b) => a.id.localeCompare(b.id));
		const stances = new Set(entry.targets.map((t) => t.stance).filter(Boolean));
		const stanceVal = stances.size === 1 ? [...stances][0] : '';
		const collections = responseCollectionsFor(entry);
		const finalized = { ...entry, stance: stanceVal, collections };
		return { ...finalized, qualityScore: responseQualityScore(finalized) };
	});
}

export type ResponseStreamOptions = {
	type?: ResponseType; stance?: string; collection?: string; cat?: string; sort?: ResponseSort; aiOnly?: boolean; span?: TimeSpan; now?: Date; page?: number; limit?: number;
};

/** Chronological/ranked stream of external responses deduplicated by URL (grouping sibling target papers on one card). */
export const responseStream = async (db: Db, opts: ResponseStreamOptions = {}) => responsePage(await responseEntries(db), opts);

type ResponseViewData = Omit<ResponseStreamPayload, 'page' | 'pages'>;

/** One page of the stream and the counts beside it. The entries are shared between requests, so nothing here changes them. */
export function responsePage(entries: ResponseEntries, opts: ResponseStreamOptions = {}): ResponseStreamPayload {
	return paginateResponseView(responseViewData(entries, opts), opts);
}

// Public snapshots are replaced, never modified. There are only two scopes and four sorts.
// Do not cache arbitrary filter combinations or time spans whose cutoff changes over time.
const frontViews = new WeakMap<ResponseEntries, Map<string, ResponseViewData>>();
export function cachedResponsePage(entries: ResponseEntries, opts: ResponseStreamOptions = {}): ResponseStreamPayload {
	if (opts.type || opts.stance || opts.collection || opts.cat || opts.span) return responsePage(entries, opts);
	const sort: ResponseSort = opts.sort && RESPONSE_SORTS.includes(opts.sort) ? opts.sort : 'newest';
	const aiOnly = Boolean(opts.aiOnly);
	const key = `${aiOnly ? 'ai' : 'all'}:${sort}`;
	let views = frontViews.get(entries);
	if (!views) frontViews.set(entries, views = new Map());
	let view = views.get(key);
	if (!view) {
		view = responseViewData(entries, { aiOnly, sort });
		views.set(key, view);
	}
	return paginateResponseView(view, opts);
}

function responseViewData(entries: ResponseEntries, opts: ResponseStreamOptions): ResponseViewData {
	const stance = opts.stance && VALID_STANCE_FILTERS.has(opts.stance) ? opts.stance : undefined;
	const collectionDef = opts.collection ? responseCollectionBySlug(opts.collection) : undefined;
	const cat = normalizeResponseCategory(opts.cat);
	const sort: ResponseSort = opts.sort && RESPONSE_SORTS.includes(opts.sort) ? opts.sort : 'newest';

	// The response's own date, so that a new talk on an old paper counts as new. An undated one is in no span.
	const since = spanCutoffDate(opts.span ?? '', opts.now);
	const allEntries = (opts.aiOnly ? entries.ai : entries.all).filter((entry) => !since || entry.date >= since);

	const matchesStance = (entry: StreamEntry, s: string) =>
		s === 'disputed'
			? entry.targets.some((t) => t.stance === 'refutes' || t.stance === 'questions')
			: entry.targets.some((t) => t.stance === s);

	// Field / category counts reflect all other active filters (type, stance, collection, aiOnly, span), excluding cat itself.
	const forCatCounts = allEntries.filter((e) =>
		(!collectionDef || e.collections.includes(collectionDef.slug))
		&& (!stance || matchesStance(e, stance))
		&& (!opts.type || e.type === opts.type),
	);
	const divisionCounts: Record<string, number> = {};
	const subjectCounts: Record<string, number> = {};
	for (const entry of forCatCounts) {
		const seenDivs = new Set<string>();
		const seenSubjs = new Set<string>();
		for (const t of entry.targets) {
			const div = t.division || (t.subject ? divisionOf(t.subject) : 'other');
			if (div) seenDivs.add(div);
			if (t.subject && t.subject !== 'other') seenSubjs.add(t.subject);
		}
		for (const div of seenDivs) divisionCounts[div] = (divisionCounts[div] ?? 0) + 1;
		for (const subj of seenSubjs) subjectCounts[subj] = (subjectCounts[subj] ?? 0) + 1;
	}

	const inCat = cat ? allEntries.filter((e) => e.targets.some((t) => targetMatchesCategory(t, cat))) : allEntries;

	const collectionCounts: Record<string, number> = Object.fromEntries(RESPONSE_COLLECTIONS.map((c) => [c.slug, 0]));
	for (const entry of inCat) {
		for (const slug of entry.collections) {
			collectionCounts[slug] = (collectionCounts[slug] ?? 0) + 1;
		}
	}

	const inCollection = collectionDef ? inCat.filter((e) => e.collections.includes(collectionDef.slug)) : inCat;

	const stanceCounts: Record<string, number> = {
		total: inCollection.length,
		disputed: 0,
		priority: 0,
		confirms: 0,
		simplifies: 0,
		extends: 0,
		reacts: 0,
	};
	for (const entry of inCollection) {
		if (matchesStance(entry, 'disputed')) stanceCounts.disputed += 1;
		for (const s of ['priority', 'confirms', 'simplifies', 'extends', 'reacts'] as const) {
			if (matchesStance(entry, s)) stanceCounts[s] += 1;
		}
	}

	const inStance = stance ? inCollection.filter((e) => matchesStance(e, stance)) : inCollection;

	const counts: Record<ResponseType, number> & { total: number } = {
		talk: 0, workshop: 0, blog: 0, paper: 0, forum: 0, post: 0, total: 0,
	};
	for (const entry of inStance) {
		counts[entry.type] += 1;
		counts.total += 1;
	}

	const filtered = inStance.filter((e) => !opts.type || e.type === opts.type);

	filtered.sort((a, b) => {
		if (sort === 'top') {
			const q = b.qualityScore - a.qualityScore;
			if (q !== 0) return q;
			const v = (b.views ?? 0) - (a.views ?? 0);
			if (v !== 0) return v;
			const dur = (b.duration ?? 0) - (a.duration ?? 0);
			if (dur !== 0) return dur;
		} else if (sort === 'deep') {
			const dur = (b.duration ?? 0) - (a.duration ?? 0);
			if (dur !== 0) return dur;
			const q = b.qualityScore - a.qualityScore;
			if (q !== 0) return q;
			const t = b.targets.length - a.targets.length;
			if (t !== 0) return t;
		} else if (sort === 'viewed') {
			const v = (b.views ?? 0) - (a.views ?? 0);
			if (v !== 0) return v;
			const l = (b.likes ?? 0) - (a.likes ?? 0);
			if (l !== 0) return l;
			const q = b.qualityScore - a.qualityScore;
			if (q !== 0) return q;
		}
		const d = b.date.localeCompare(a.date);
		if (d !== 0) return d;
		const aRich = a.type === 'post' && !a.title ? 1 : 0;
		const bRich = b.type === 'post' && !b.title ? 1 : 0;
		if (aRich !== bRich) return aRich - bRich;
		return a.url.localeCompare(b.url);
	});

	return { counts, stanceCounts, collectionCounts, categoryTotal: forCatCounts.length, divisionCounts, subjectCounts, total: filtered.length, items: filtered };
}

function paginateResponseView(view: ResponseViewData, opts: ResponseStreamOptions): ResponseStreamPayload {
	const limit = Math.max(1, Math.min(60, opts.limit ?? 30));
	const page = Math.max(1, opts.page ?? 1);
	const pages = Math.max(1, Math.ceil(view.total / limit));
	const safePage = Math.min(page, pages);
	const start = (safePage - 1) * limit;
	return {
		counts: { ...view.counts },
		stanceCounts: { ...view.stanceCounts },
		collectionCounts: { ...view.collectionCounts },
		categoryTotal: view.categoryTotal,
		divisionCounts: { ...view.divisionCounts },
		subjectCounts: { ...view.subjectCounts },
		total: view.total,
		page: safePage,
		pages,
		items: view.items.slice(start, start + limit),
	};
}

export type PriorityClaimItem = {
	kind: string;
	url: string;
	title: string;
	author: string;
	handle: string;
	site: string;
	date: string;
	added: string;
	text: string;
	record?: string;
};

export type PriorityClaimRecord = {
	id: string;
	source: string;
	origin: string;
	subject: string;
	division: string;
	title: string;
	published: string;
	url: string;
	disputed: boolean;
	withdrawn: boolean;
	discussed: number;
	reception: { text: string; written?: string; links?: string[]; reviewed_by?: string; drafted_by?: string } | null;
	claims: PriorityClaimItem[];
	latestDate: string;
};

export type PriorityClaimsPayload = {
	total: number;
	sources: { source: string; n: number }[];
	items: PriorityClaimRecord[];
};

/** Live records with at least one `stance = 'priority'` discussion entry, newest claim first. */
export async function priorityClaims(db: Db, opts: { source?: string; limit?: number } = {}): Promise<PriorityClaimsPayload> {
	const limit = Math.max(1, Math.min(200, opts.limit ?? 100));
	const sourceFilter = opts.source?.trim().toLowerCase() || '';
	const { rows } = await db.query<{
		id: string;
		source: string;
		origin: string;
		subject: string;
		division: string;
		title: string;
		published: string;
		url: string;
		disputed: boolean;
		withdrawn: boolean;
		discussed: number;
		reception: unknown;
		discussion: unknown;
	}>(
		`SELECT r.id,
		        r.source,
		        coalesce(r.origin, '') AS origin,
		        coalesce(r.subject, '') AS subject,
		        coalesce(r.division, '') AS division,
		        r.title,
		        coalesce(to_char(r.published, 'YYYY-MM-DD'), '') AS published,
		        coalesce(r.url, '') AS url,
		        r.disputed,
		        r.withdrawn,
		        r.discussed,
		        r.record->'reception' AS reception,
		        r.record->'discussion' AS discussion
		 FROM open_index.records r
		 WHERE NOT r.gone
		   AND r.discussed > 0
		   AND EXISTS (
		     SELECT 1 FROM jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d
		     WHERE d->>'stance' = 'priority'
		   )`,
	);

	const sourceMap = new Map<string, number>();
	const all: PriorityClaimRecord[] = [];
	for (const row of rows) {
		const rawLinks = Array.isArray(row.discussion) ? row.discussion : [];
		const claims: PriorityClaimItem[] = rawLinks
			.filter((d): d is Record<string, unknown> => Boolean(d && typeof d === 'object' && (d as { stance?: unknown }).stance === 'priority'))
			.map((d) => ({
				kind: typeof d.kind === 'string' ? d.kind : 'web',
				url: typeof d.url === 'string' ? d.url : '',
				title: typeof d.title === 'string' ? d.title : '',
				author: typeof d.author === 'string' ? d.author : (typeof d.handle === 'string' && d.handle ? `@${d.handle}` : ''),
				handle: typeof d.handle === 'string' ? d.handle : '',
				site: typeof d.site === 'string' ? d.site : '',
				date: typeof d.date === 'string' ? d.date : '',
				added: typeof d.added === 'string' ? d.added : '',
				text: typeof d.text === 'string' ? d.text : '',
				...(typeof d.record === 'string' && d.record ? { record: d.record } : {}),
			}))
			.filter((c) => Boolean(c.url))
			.sort((a, b) => (b.date || b.added).localeCompare(a.date || a.added) || a.url.localeCompare(b.url));
		if (!claims.length) continue;
		sourceMap.set(row.source, (sourceMap.get(row.source) ?? 0) + 1);
		const rec = row.reception && typeof row.reception === 'object' && typeof (row.reception as { text?: unknown }).text === 'string' && (row.reception as { text: string }).text
			? (row.reception as PriorityClaimRecord['reception'])
			: null;
		const latestDate = claims.reduce((best, c) => {
			const d = c.date || c.added;
			return d > best ? d : best;
		}, row.published);
		all.push({
			id: row.id,
			source: row.source,
			origin: row.origin,
			subject: row.subject,
			division: row.division || (row.subject ? divisionOf(row.subject) : 'other'),
			title: row.title,
			published: row.published,
			url: row.url,
			disputed: row.disputed,
			withdrawn: row.withdrawn,
			discussed: row.discussed,
			reception: rec,
			claims,
			latestDate,
		});
	}

	all.sort((a, b) => b.latestDate.localeCompare(a.latestDate) || b.published.localeCompare(a.published) || a.id.localeCompare(b.id));
	const sources = [...sourceMap.entries()]
		.map(([source, n]) => ({ source, n }))
		.sort((a, b) => b.n - a.n || a.source.localeCompare(b.source));
	const filtered = sourceFilter ? all.filter((item) => item.source.toLowerCase() === sourceFilter) : all;
	return {
		total: filtered.length,
		sources,
		items: filtered.slice(0, limit),
	};
}
