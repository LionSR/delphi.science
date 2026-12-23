// Fetches public source text within size and time limits. Requests use Node's own HTTPS with the DNS lookup pinned
// to a checked public IPv4 address. They send no stored credentials and use no proxy.
import { createHash } from 'node:crypto';
import { resolve4 } from 'node:dns/promises';
import blocklist from '#lib/records/blocklist.json' with { type: 'json' };
import { decodeEntities, plainText } from '#lib/view.ts';
import {
	allowedHop,
	BAD_REDIRECT,
	checkedHeaders,
	fail,
	header,
	isBoundedRedirectLocation,
	MAX_METADATA_BYTES,
	MAX_REDIRECTS,
	nativeConnect,
	plainUrl,
	readBody,
	readBodyPrefix,
	REDIRECT_STATUSES,
	resolvePublicIPv4,
	RetrievalError,
	TOO_LARGE,
	withDeadline,
	withPinnedSocket,
	type TransportOptions,
} from './net-guard.ts';

export { RetrievalError };

export type SourceTarget = { canonical: string; requestUrl: string };
export type SourceResponse = { status: number; headers: Record<string, string>; body: Uint8Array; url: string };
export type SourceTransport = (target: SourceTarget, deadlineAt?: number) => Promise<SourceResponse>;

type HopOutcome<T> = { kind: 'redirect'; next: URL } | { kind: 'done'; value: T };

const MAX_SOURCE_BYTES = 65_536;
const SOURCE_DEADLINE_MS = 8_000;
const EVIDENCE_DEADLINE_MS = 6_000;
const CREDENTIAL = /oik_[a-f0-9]{48}/i;
const CONTROL = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/;
const NOT_WEB_HOSTS = [
	'github.com', 'api.github.com', 'raw.githubusercontent.com', 'docs.google.com', 'drive.google.com',
	'doi.org', 'arxiv.org', 'zenodo.org', 'aixiv.online', 'x.com', 'twitter.com',
	// Multi-creator video/podcast platforms belong in curated `discussion[]` (gated by media_whitelist.json),
	// never as standalone `web/` research records.
	'youtube.com', 'youtu.be', 'vimeo.com', 'tiktok.com', 'bilibili.com', 'twitch.tv', 'rumble.com', 'dailymotion.com',
	'spotify.com', 'podcasts.apple.com', 'soundcloud.com', 'podbean.com', 'buzzsprout.com', 'transistor.fm',
	'libsyn.com', 'megaphone.fm', 'simplecast.com', 'captivate.fm', 'anchor.fm', 'overcast.fm',
	'pocketcasts.com', 'pca.st', 'castbox.fm', 'spreaker.com',
];
const isNotWebHost = (host: string) => NOT_WEB_HOSTS.some((h) => host === h || host.endsWith(`.${h}`));
const BLOCKED_HOSTS: readonly string[] = blocklist.hosts;
export const isBlockedHost = (host: string) => BLOCKED_HOSTS.some((h) => host === h || host.endsWith(`.${h}`));

export class SourceInputError extends Error {
	constructor() { super('This public source URL is not supported.'); }
}
const inputError = () => new SourceInputError();

/** A readable, deterministic key for a web URL: `<host>__<path-slug>` (matching sources.py Web). Pass `disambiguate` to append a short URL hash on slug collision. */
export function webKey(canonical: string, disambiguate = false): string {
	const url = new URL(canonical);
	const host = url.hostname.toLowerCase().replace(/^www\./, '');
	const raw = url.pathname.replace(/\/+$/, '').replace(/\.(?:html?|pdf)$/i, '');
	const slug = raw.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
	const normalized = `${url.protocol}//${url.host.toLowerCase()}${url.pathname || '/'}${url.search}`;
	const hash = createHash('sha1').update(normalized).digest('hex').slice(0, 6);
	if (!slug) return `${host}__${hash}`;
	if (disambiguate || url.search || slug.length > 64) return `${host}__${slug.slice(0, 57).replace(/-+$/, '')}-${hash}`;
	return `${host}__${slug}`;
}

const rejectCredential = (text: string) => {
	if (CREDENTIAL.test(text)) fail('unsupported_format', 'The public response contains credential-shaped text and was not retained.');
};

function parseUrl(value: string): URL | undefined {
	try { return new URL(value); } catch { return undefined; }
}

/** Reject ambiguous input before URL normalization can erase traversal or an explicit port. */
function inputURL(value: string): URL {
	if (typeof value !== 'string' || value.length > 2000 || CREDENTIAL.test(value) || value !== value.trim()
		|| /[\s\\\u0000-\u001f\u007f]/u.test(value) || !/^https:\/\//i.test(value)
		|| /\/(?:\.{1,2})(?:\/|[?#]|$)/.test(value) || /%(?:2f|5c|2e|00)/i.test(value)) throw inputError();
	const url = parseUrl(value);
	if (!url || !plainUrl(url) || /[\[\]:]/.test(url.hostname) || !/^[a-z0-9.-]+$/.test(url.hostname)
		|| url.pathname.includes('//')) throw inputError();
	return url;
}

/** A public HTML landing page for web intake; hosts with their own adapters or policies are refused. */
export function publicWebTarget(value: string): SourceTarget {
	const url = inputURL(value);
	const host = url.hostname;
	if ([...url.searchParams].length || !host.includes('.') || /^[0-9.]+$/.test(host) || host.endsWith('.')
		|| /(?:^|\.)(?:localhost|local|internal|test|invalid)$/.test(host) || isNotWebHost(host)
		|| isBlockedHost(host)) throw inputError();
	return { canonical: url.href, requestUrl: url.href };
}

/** Rebuild the request from the canonical URL so a caller cannot supply its own request URL. */
function preparedRequest(input: SourceTarget): SourceTarget {
	const base = publicWebTarget(input.canonical);
	if (input.requestUrl !== base.requestUrl) throw inputError();
	return base;
}

/** The returned URL is the fixed request, never a redirect Location. */
export async function boundedHttps(input: SourceTarget, options: TransportOptions = {}): Promise<SourceResponse> {
	const target = preparedRequest(input);
	const initial = new URL(target.requestUrl);
	const deadlineAt = Math.min(options.deadlineAt ?? Infinity, Date.now() + SOURCE_DEADLINE_MS);
	const deadlineError = new RetrievalError('unavailable', 'The absolute public source retrieval deadline expired.');
	const connect = options.connect ?? nativeConnect;
	const resolver = options.resolve4 ?? resolve4;

	return withDeadline(deadlineAt, deadlineError, async (signal, checkDeadline) => {
		let at = initial;
		for (let redirects = 0; ; redirects++) {
			checkDeadline();
			if (!allowedHop(at, initial, publicWebTarget)) fail('unsupported', BAD_REDIRECT);
			const address = await resolvePublicIPv4(at.hostname, resolver, signal, checkDeadline);
			const headers = {
				Host: at.hostname,
				Accept: 'text/html',
				'Accept-Encoding': 'identity',
				'User-Agent': 'delphi-public-source/1',
				Connection: 'close',
			};
			const outcome = await withPinnedSocket<HopOutcome<SourceResponse>>(
				{ at, address, headers, connect, signal, checkDeadline },
				async (response) => {
					if (REDIRECT_STATUSES.has(response.status)) {
						if (redirects >= MAX_REDIRECTS) fail('unavailable', 'The public endpoint exceeded the redirect limit.');
						const location = header(response.headers, 'location');
						if (!isBoundedRedirectLocation(location)) fail('unavailable', 'The public endpoint returned no bounded redirect location.');
						let next: URL;
						try { next = new URL(location, at); } catch { return fail('unavailable', 'The public endpoint returned an invalid redirect location.'); }
						if (!allowedHop(next, initial, publicWebTarget)) fail('unsupported', BAD_REDIRECT);
						return { kind: 'redirect', next };
					}
					if (response.status !== 200) {
						return { kind: 'done', value: { status: response.status, headers: {}, body: new Uint8Array(), url: initial.href } };
					}
					checkedHeaders(response.headers);
					const body = await readBody(response, MAX_METADATA_BYTES, signal, checkDeadline);
					const retained = Object.fromEntries(
						['content-type', 'content-length', 'content-encoding']
							.map((name) => [name, header(response.headers, name)])
							.filter(([, value]) => value),
					);
					return { kind: 'done', value: { status: response.status, body, url: initial.href, headers: retained } };
				},
			);
			if (outcome.kind === 'redirect') {
				at = outcome.next;
				continue;
			}
			return outcome.value;
		}
	});
}

function contentType(response: SourceResponse): string {
	const value = header(response.headers, 'content-type').toLowerCase();
	const charset = value.match(/charset\s*=\s*"?([^;"\s]+)/)?.[1];
	if (charset && !['utf-8', 'utf8', 'us-ascii'].includes(charset)) fail('unsupported_format', 'The public response uses an unsupported text encoding.');
	return value.split(';')[0].trim();
}

function decode(value: Uint8Array): string {
	let text: string;
	try { text = new TextDecoder('utf-8', { fatal: true }).decode(value); } catch { return fail('unsupported_format', 'The public source is not valid UTF-8 text.'); }
	if (CONTROL.test(text)) fail('unsupported_format', 'The public source is not a supported plain-text file.');
	rejectCredential(text);
	return text;
}

type HtmlToken = { name: string; closing: boolean; raw: string; start: number; end: number };

function tagEnd(html: string, at: number): number {
	let quote = '';
	for (let index = at + 1; index < html.length; index++) {
		const point = html[index];
		if (quote) { if (point === quote) quote = ''; }
		else if (point === '"' || point === "'") quote = point;
		else if (point === '>') return index + 1;
	}
	return fail('unsupported_format', 'The public embed contains an incomplete inert HTML token.');
}

/** Single forward scan, so unclosed script/style elements cannot cause repeated searches. */
function* htmlTokens(html: string): Generator<HtmlToken> {
	const lower = html.toLowerCase();
	let at = 0;
	while (at < html.length) {
		const start = html.indexOf('<', at);
		if (start < 0) return;
		if (html.startsWith('<!--', start)) {
			const close = html.indexOf('-->', start + 4);
			if (close < 0) fail('unsupported_format', 'The public embed contains an incomplete comment.');
			at = close + 3;
			yield { name: '', closing: false, raw: '', start, end: at };
			continue;
		}
		const end = tagEnd(html, start), raw = html.slice(start, end);
		const name = raw.match(/^<\s*(\/?)\s*([a-zA-Z][a-zA-Z0-9:-]*)/);
		at = end;
		if (!name) { yield { name: '', closing: false, raw, start, end }; continue; }
		const token: HtmlToken = { name: name[2].toLowerCase(), closing: Boolean(name[1]), raw, start, end };
		if (!token.closing && (token.name === 'script' || token.name === 'style')) {
			const closing = `</${token.name}`;
			let close = lower.indexOf(closing, end);
			while (close >= 0 && !/[\s/>]/.test(lower[close + closing.length] ?? '')) close = lower.indexOf(closing, close + closing.length);
			if (close < 0) fail('unsupported_format', 'The public embed contains an incomplete nontext element.');
			token.end = tagEnd(html, close);
			at = token.end;
		}
		yield token;
	}
}

function inertText(html: string): string {
	let at = 0, text = '';
	for (const token of htmlTokens(html)) { text += html.slice(at, token.start) + ' '; at = token.end; }
	text = decodeEntities(text + html.slice(at), ' ').replace(/\s+/g, ' ').trim();
	if (Buffer.byteLength(text) > MAX_SOURCE_BYTES) fail('unsupported_format', 'The decoded public text exceeds the source text limit.');
	rejectCredential(text);
	return text;
}

/** The value of an attribute that appears exactly once in the tag, quoted or not (deepmind.google writes name=description). */
function attr(tag: string, wanted: string): string | undefined {
	let at = 1, result: string | undefined, count = 0;
	while (at < tag.length && !/[\s>]/.test(tag[at])) at++;
	while (at < tag.length) {
		while (at < tag.length && /[\s/]/.test(tag[at])) at++;
		if (tag[at] === '>') break;
		const start = at;
		while (at < tag.length && !/[\s=/>]/.test(tag[at])) at++;
		const key = tag.slice(start, at).toLowerCase();
		while (at < tag.length && /\s/.test(tag[at])) at++;
		if (tag[at] !== '=') { if (at === start) at++; continue; }
		at++;
		while (at < tag.length && /\s/.test(tag[at])) at++;
		const quote = tag[at];
		let value: string;
		if (quote === '"' || quote === "'") {
			const end = tag.indexOf(quote, ++at);
			if (end < 0) return;
			value = tag.slice(at, end);
			at = end + 1;
		} else {
			const start = at;
			while (at < tag.length && !/[\s>]/.test(tag[at])) at++;
			value = tag.slice(start, at);
			if (!value || /["'=<`]/.test(value)) return; // not a valid unquoted value
		}
		if (key === wanted) { count++; result = value.replaceAll('&amp;', '&'); }
	}
	return count === 1 ? result : undefined;
}

/** Truncate to `length` UTF-16 units without splitting a code point. */
function short(value: string, length: number) {
	let result = '';
	for (const point of value) {
		if (result.length + point.length > length) break;
		result += point;
	}
	return result;
}

function checkedResponse(response: SourceResponse, target: SourceTarget): string {
	if (response.url !== target.requestUrl) fail('identity_mismatch', 'The response does not match the fixed public source request.');
	if (!(response.body instanceof Uint8Array) || response.body.byteLength > MAX_METADATA_BYTES) fail('unsupported_format', TOO_LARGE);
	if (response.status === 404 || response.status === 410) fail('not_found', 'The public endpoint reported that this source was not found. This is not a judgment about the cited claim.');
	if (response.status !== 200) fail('unavailable', 'The public endpoint is unavailable or requires access not available to this credential-free check.');
	checkedHeaders(response.headers);
	return decode(response.body);
}

const defaultTransport: SourceTransport = (target, deadlineAt) => boundedHttps(target, { deadlineAt });

/** Page-reported title, authors, summary and date from a public HTML landing page. */
export async function readPublicWeb(url: string, transport: SourceTransport = defaultTransport) {
	const target = publicWebTarget(url);
	const response = await transport(target, Date.now() + SOURCE_DEADLINE_MS);
	const html = checkedResponse(response, target);
	if (contentType(response) !== 'text/html') fail('unsupported_format', 'Use a public HTML research landing page; PDFs and login-required material are unsupported.');
	const meta = new Map<string, string[]>();
	let title = '', titleAt: number | undefined;
	for (const token of htmlTokens(html)) {
		if (token.name === 'title' && !token.closing) titleAt = token.end;
		if (token.name === 'title' && token.closing && titleAt !== undefined) title = inertText(html.slice(titleAt, token.start));
		if (token.name !== 'meta' || token.closing) continue;
		const key = (attr(token.raw, 'name') ?? attr(token.raw, 'property'))?.toLowerCase();
		const value = attr(token.raw, 'content');
		if (key && value) {
			const values = meta.get(key) ?? [];
			if (values.length < 20) values.push(inertText(value));
			meta.set(key, values);
		}
	}
	const first = (...keys: string[]) => keys.map((k) => meta.get(k)?.[0]).find(Boolean);
	title = plainText(first('citation_title', 'og:title') ?? title);
	const summary = plainText(first('citation_abstract', 'description', 'og:description') ?? inertText(html));
	const authors = meta.get('citation_author') ?? meta.get('author') ?? [];
	const published = first('citation_publication_date', 'citation_online_date', 'citation_date', 'article:published_time')
		?.match(/\d{4}[-/]\d{2}[-/]\d{2}/)?.[0].replaceAll('/', '-');
	if (published && (!Number.isFinite(Date.parse(published)) || new Date(published).toISOString().slice(0, 10) !== published)) fail('unsupported_format', 'The page reported an invalid publication date.');
	if (!title || !summary) fail('unsupported_format', 'The page needs a source-reported title and research description.');
	return {
		source: 'web',
		key: webKey(target.canonical),
		url: target.canonical,
		title: short(title, 200),
		...(authors.length ? { authors: authors.map((a) => short(a, 200)).slice(0, 20) } : {}),
		summary: short(summary, 600),
		...(published ? { published } : {}),
	};
}

/** Validates a public HTTPS URL for bounded evidence verification (allows GitHub/arXiv/research hosts, blocks local/private/blocked hosts). */
export function publicEvidenceUrl(value: string): URL {
	const clean = value.split('#', 1)[0];
	const url = inputURL(clean);
	const host = url.hostname;
	if (!host.includes('.') || /^[0-9.]+$/.test(host) || host.endsWith('.')
		|| /(?:^|\.)(?:localhost|local|internal|test|invalid)$/.test(host)
		|| isBlockedHost(host)) throw inputError();
	return url;
}

/** Reads up to `maxBytes` from a public HTTPS evidence URL (DNS pinned to public IPv4, no credentials or proxy). Returns null on non-200 or unreadable content. */
export async function boundedPublicText(
	rawUrl: string,
	options: TransportOptions & { accept?: string; maxBytes?: number } = {},
): Promise<{ status: number; text: string; url: string } | null> {
	let at: URL;
	try { at = publicEvidenceUrl(rawUrl); } catch { return null; }
	const maxBytes = Math.min(options.maxBytes ?? MAX_METADATA_BYTES, MAX_METADATA_BYTES);
	const deadlineAt = Math.min(options.deadlineAt ?? Infinity, Date.now() + EVIDENCE_DEADLINE_MS);
	const deadlineError = new RetrievalError('unavailable', 'The public evidence retrieval deadline expired.');
	const connect = options.connect ?? nativeConnect;
	const resolver = options.resolve4 ?? resolve4;
	const accept = options.accept ?? 'text/plain, application/json, application/vnd.github+json, text/html;q=0.8';

	try {
		return await withDeadline(deadlineAt, deadlineError, async (signal, checkDeadline) => {
			for (let redirects = 0; ; redirects++) {
				checkDeadline();
				const address = await resolvePublicIPv4(at.hostname, resolver, signal, checkDeadline);
				const headers = {
					Host: at.hostname,
					Accept: accept,
					'Accept-Encoding': 'identity',
					'User-Agent': 'delphi-evidence-verifier/1',
					Connection: 'close',
				};
				const outcome = await withPinnedSocket<HopOutcome<{ status: number; text: string; url: string } | null>>(
					{ at, address, headers, connect, signal, checkDeadline },
					async (response) => {
						if (REDIRECT_STATUSES.has(response.status)) {
							if (redirects >= MAX_REDIRECTS) return { kind: 'done', value: null };
							const location = header(response.headers, 'location');
							if (!isBoundedRedirectLocation(location)) return { kind: 'done', value: null };
							try {
								return { kind: 'redirect', next: publicEvidenceUrl(new URL(location, at).href) };
							} catch {
								return { kind: 'done', value: null };
							}
						}
						if (response.status !== 200) return { kind: 'done', value: { status: response.status, text: '', url: at.href } };
						const encoding = header(response.headers, 'content-encoding').trim().toLowerCase();
						if (encoding && encoding !== 'identity') return { kind: 'done', value: null };
						const body = await readBodyPrefix(response, maxBytes, signal, checkDeadline);
						if (!body) return { kind: 'done', value: null };
						const text = new TextDecoder('utf-8', { fatal: false }).decode(body);
						if (CREDENTIAL.test(text)) return { kind: 'done', value: null };
						return { kind: 'done', value: { status: 200, text, url: at.href } };
					},
				);
				if (outcome.kind === 'redirect') {
					at = outcome.next;
					continue;
				}
				return outcome.value;
			}
		});
	} catch {
		return null;
	}
}
