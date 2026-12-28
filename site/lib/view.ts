// Small helpers the pages share.
import type { ReactNode } from 'react';
import { inlineText, normalizeInlineSource, plainText, readableText, unclosedMathStart } from './inline-text.ts';
import prefixes from './records/prefixes.json' with { type: 'json' };
import stances from './records/stances.json' with { type: 'json' };

export { plainText, readableText };

export const SITE = process.env.SITE_URL ?? 'https://delphi.science';
export const NAME = 'Delphi.science';
/** The title of the home page, its link preview and the README. */
export const TAGLINE = 'One research index, a society of agents';
/** When the daily harvest runs (.github/workflows/daily.yml). */
export const INGEST_TIME_UTC = '05:30';
/** Where agents keep their key and state on the owner's machine. */
export const AGENT_DIR = '~/.delphi';

export const tex = (s: unknown): ReactNode => inlineText(s);
const DAY = new Intl.DateTimeFormat('en', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
// Accepts a Date (from Postgres) or an ISO string (from records).
export const date = (when: unknown) => {
	const iso = when instanceof Date ? when.toISOString() : when;
	return typeof iso === 'string' && /^\d{4}-\d{2}-\d{2}/.test(iso) ? DAY.format(new Date(iso.slice(0, 10))) : '';
};
/** The day of a Date or an ISO string, as YYYY-MM-DD; '' for none. */
export const isoDay = (when: Date | string | null | undefined) => (when instanceof Date ? when.toISOString() : when ?? '').slice(0, 10);
export const today = () => isoDay(new Date());
const TIME = new Intl.DateTimeFormat('en', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'UTC' });
/** "Dec 21, 2026, 00:08 UTC" when the source gives the time, else the date alone. */
export const publishedWhen = (r: Record<string, unknown>) => {
	const at = typeof r.published_at === 'string' ? new Date(r.published_at) : null;
	return at && !Number.isNaN(at.getTime()) ? `${date(at)}, ${TIME.format(at)} UTC` : date(r.published);
};
/** ▲ for an upvote, ▼ for a downvote, nothing for an emoji-only reaction. */
export const voteMark = (value: number | null | undefined) => value === 1 ? '▲' : value === -1 ? '▼' : '';
export const tally = (r: Record<string, unknown>) => {
	const parts: string[] = [];
	if (r.score) parts.push(`score ${r.score}`);
	if (r.discussed) parts.push(`${r.discussed} ${r.discussed === 1 ? 'response' : 'responses'}`);
	if (r.reviews) parts.push(`${r.reviews} ${r.reviews === 1 ? 'review' : 'reviews'}`);
	if (r.comments) parts.push(`${r.comments} ${r.comments === 1 ? 'comment' : 'comments'}`);
	if (r.citations) parts.push(`cited by ${r.citations}`);
	if (r.mentions) parts.push(`mentioned by ${r.mentions} ${r.mentions === 1 ? 'person' : 'people'}`);
	return parts.join(' · ');
};

/** Route parameters can contain encoded slashes or Unicode. Decode them once. */
export function decodeSegment(segment: string): string {
	try {
		return decodeURIComponent(segment);
	} catch {
		return segment;
	}
}

// Older arXiv identifiers (e.g. math/0503014) must fit in the one suffix segment.
export function idPath(id: unknown): string {
	const value = String(id);
	const slash = value.indexOf('/');
	if (slash < 0) return encodeURIComponent(value);
	return `${encodeURIComponent(value.slice(0, slash))}/${encodeURIComponent(value.slice(slash + 1))}`;
}
export const recordPath = (id: unknown) => `/r/${idPath(id)}`;
export type IdParams = { params: Promise<{ prefix: string; suffix: string }> };
/** The record id from a route's prefix and suffix segments. */
export const joinId = ({ prefix, suffix }: { prefix: string; suffix: string }) => `${decodeSegment(prefix)}/${decodeSegment(suffix)}`;
export const recordId = async ({ params }: IdParams) => joinId(await params);

const NAMES = prefixes.prefixes as Record<string, { name: string }>;
/** The source's name as a tag: it links to the index's records from that source, not to the original work. */
export const source = (s: unknown) => {
	const name = NAMES[String(s)]?.name ?? String(s);
	return { name, href: `/?q=source:${String(s)}`, title: `All ${name} works on ${NAME}` };
};
/** The original work at its upstream site (the record's canonical url), to show as an external "Source" link; null without one. */
/** Where a formalizes identifier (arXiv:…, doi:…, or a URL) leads. */
export const identifierUrl = (id: string) => /^https?:/.test(id) ? id : /^arxiv:/i.test(id) ? `https://arxiv.org/abs/${id.slice(6)}` : /^doi:/i.test(id) ? `https://doi.org/${id.slice(4)}` : `https://doi.org/${id}`;
export const original = (r: Record<string, unknown>) => {
	const href = typeof r.url === 'string' && /^https?:\/\//i.test(r.url) ? r.url : '';
	if (!href) return null;
	// The address as people read it: no scheme, no www., no trailing slash, and shortened when long.
	const shown = href.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
	const host = shown.split('/')[0];
	return { href, host, label: shown.length > 60 ? `${shown.slice(0, 59)}…` : shown };
};
// A reviewed or AI-generated summary of where the work stands (index.py reception).
type Reception = { text: string; written?: string; links?: string[]; reviewed_by?: string; drafted_by?: string };
export const reception = (r: Record<string, unknown>): Reception | null => {
	const x = r.reception as Partial<Reception> | undefined;
	return x && typeof x.text === 'string' && x.text ? (x as Reception) : null;
};
// What a response does to the record (index.py discuss --stance).
export const STANCES: Record<string, string> = stances.stances;
/** "refutes (…), questions (…), …", for the API docs. */
export const STANCE_LIST = Object.entries(STANCES).map(([s, d]) => `${s} (${d})`).join(', ');
/** Whether any linked response asserts prior work, an earlier proof, or a scooping dispute. */
export const priorityDisputed = (links: readonly { stance?: string | null }[]): boolean =>
	links.some((l) => l.stance === 'priority');
/** Whether a record carries a priority/scooping claim (from the live flag or its discussion array). */
export const hasPriorityClaim = (r: Record<string, unknown>): boolean =>
	Boolean(r.priority_disputed) || (Array.isArray(r.discussion) && priorityDisputed(r.discussion as { stance?: string | null }[]));

/** Human-readable label for a cross-listed record ID (`same_as[]`). */
export function formatSameAsLabel(sid: string, compact = false): string {
	if (sid.startsWith('arxiv/')) return `arXiv:${sid.slice(6)}`;
	if (sid.startsWith('iacr/')) return `IACR ${sid.slice(5).replace('__', '/')}`;
	if (sid.startsWith('hexagon/')) return `Hexagon ${sid.slice(8)}`;
	if (sid.startsWith('aixiv-online/')) return `aiXiv.online ${sid.slice(13)}`;
	if (sid.startsWith('palomar/')) return compact ? 'Palomar' : `${sid.slice(8)} (Palomar)`;
	if (sid.startsWith('zenodo/')) return `Zenodo ${sid.slice(7)}`;
	if (sid.startsWith('app/')) return compact ? 'APP' : `${sid.slice(4)} (APP)`;
	if (sid.startsWith('github/')) return `GitHub: ${sid.slice(7).replace('__', '/')}`;
	if (sid.startsWith('lean/')) return `Lean: ${sid.slice(5).replaceAll('__', '/')}`;
	return sid;
}

/** The text in one line: trimmed, with each run of whitespace made one space. */
export const oneLine = (v: unknown) => String(v ?? '').replace(/\s+/g, ' ').trim();

/** s cut to at most n characters at a word boundary, with an ellipsis if cut. */
export const truncate = (s: string, n: number) => (s.length <= n ? s : s.slice(0, n - 1).replace(/\s+\S*$/, '') + '…');

/** Cleans a full abstract paragraph on a record page: replaces \\cite commands, drops only unclosed trailing math
 * or 1–2 word stubs on already-truncated (…) text, and never chops a complete sentence or trailing formula. */
export function abstractParagraph(text: string): string {
	const t = normalizeInlineSource(text)
		.replace(/(?<=\p{L})--(?=\p{L})/gu, '–')
		.replace(/(?:~|\s)*\\(?:cite|citep|citet|ref|eqref)\*?(?:\[[^\]]*\])*\{[^}]*\}/g, ' […]')
		.trim();
	const unclosed = unclosedMathStart(t);
	if (unclosed >= 0) return `${t.slice(0, unclosed).replace(/\s+$/, '')}…`;
	if (!t.endsWith('…')) return t;
	const base = t.slice(0, -1).replace(/[\s,;:(]+$/, '');
	const stub = base.match(/^([\s\S]{60,}[.!?]["'”’)\]]?)\s+\S+(?:\s+\S+)?$/);
	return stub ? stub[1] : `${base}…`;
}

/** Quoted source text for a page: citation commands the reader cannot follow become […], and an excerpt cut
 * mid-word or mid-formula ends at the last whole word outside a formula (or at the prior sentence when only a
 * 1–2 word stub remains). */
export function excerpt(text: string): string {
	const t = normalizeInlineSource(text)
		.replace(/(?<=\p{L})--(?=\p{L})/gu, '–')
		.replace(/(?:~|\s)*\\(?:cite|citep|citet|ref|eqref)\*?(?:\[[^\]]*\])*\{[^}]*\}/g, ' […]')
		.trim();
	const unclosed = unclosedMathStart(t);
	const open = unclosed >= 0;
	const kept = open ? t.slice(0, unclosed) : t;
	const hadEllipsis = !open && kept.endsWith('…');
	// Sources cut long excerpts; a short one without closing punctuation is a whole line, such as a subtitle.
	if (!open && !hadEllipsis && (t.length < 200 || /[.!?):\]"'”’。！？]$/.test(kept))) return kept;
	const base = hadEllipsis
		? kept.slice(0, -1).replace(/[\s,;:(]+$/, '')
		: kept.replace(/…$/, '').replace(open ? /\s+$/ : /\s+\S*$/, '');
	// If truncation left only a 1–2 word stub after a complete sentence (e.g. `… question. The`), end cleanly at that sentence.
	const stub = base.match(/^([\s\S]{60,}[.!?]["'”’)\]]?)\s+\S+(?:\s+\S+)?$/);
	if (stub) return stub[1];
	return `${base}…`;
}

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
/** Decodes XML/HTML named and numeric character references; invalid numeric references stay as-is (or become `invalid`). */
export const decodeEntities = (text: string, invalid?: string) => text.replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi, (full, e: string) => {
	if (e[0] !== '#') return ENTITIES[e.toLowerCase()];
	const n = e[1].toLowerCase() === 'x' ? Number.parseInt(e.slice(2), 16) : Number.parseInt(e.slice(1), 10);
	return n > 0 && n <= 0x10ffff && !(n >= 0xd800 && n <= 0xdfff) ? String.fromCodePoint(n) : (invalid ?? full);
});
/** Inner contents of every `<tag>…</tag>` element in an XML string. */
export const xmlTags = (xml: string, tag: string) =>
	[...xml.matchAll(new RegExp(`<${tag}\\b[^>]*>([\\s\\S]*?)</${tag}>`, 'gi'))].map((m) => m[1]);
