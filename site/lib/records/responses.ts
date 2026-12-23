// Canonical external response formats (talks, workshops, blogs, papers, forum threads, social posts)
// shared across query filtering (`response:talk`), MCP/CLI paths (`responses/talks`), and record pages.
import type { Db } from '#lib/db.ts';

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
	type: ResponseType;
	url: string;
	title: string;
	author: string;
	site: string;
	date: string;
	stance: string;
	quote: string;
};

export type ResponsesPayload = {
	counts: Record<ResponseType, number> & { total: number };
	items: ListedResponse[];
};

export async function listResponses(
	db: Db,
	opts: { type?: ResponseType; limit?: number } = {},
): Promise<ResponsesPayload> {
	const limit = Math.max(1, Math.min(200, opts.limit ?? 100));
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

	const whereType = opts.type ? `AND (${RESPONSE_TYPE_SQL}) = $1` : '';
	const params = opts.type ? [opts.type, limit] : [limit];
	const limitParam = opts.type ? '$2' : '$1';

	const rows = (await db.query<ListedResponse>(
		`SELECT r.id AS record_id,
		        r.title AS record_title,
		        coalesce(r.origin, '') AS origin,
		        (${RESPONSE_TYPE_SQL}) AS type,
		        coalesce(d->>'url', '') AS url,
		        coalesce(d->>'title', '') AS title,
		        coalesce(nullif(d->>'author', ''), nullif(d->>'handle', ''), '') AS author,
		        coalesce(d->>'site', '') AS site,
		        coalesce(nullif(d->>'date', ''), nullif(d->>'added', ''), '') AS date,
		        coalesce(d->>'stance', '') AS stance,
		        coalesce(d->>'text', '') AS quote
		 FROM open_index.records r,
		      jsonb_array_elements(coalesce(r.record->'discussion', '[]'::jsonb)) d
		 WHERE NOT r.gone AND r.discussed > 0 ${whereType}
		 ORDER BY coalesce(nullif(d->>'date', ''), nullif(d->>'added', ''), '') DESC, r.id ASC, d->>'url' ASC
		 LIMIT ${limitParam}`,
		params,
	)).rows;

	return { counts, items: rows };
}
