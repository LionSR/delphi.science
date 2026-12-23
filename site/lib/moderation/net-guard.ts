// SSRF and network-safety primitives for bounded credential-free HTTPS retrieval:
// public IPv4/IPv6 checks, pinned DNS lookup, redirect/header guards, bounded streaming reads, and deadline plumbing.
import { isIPv6, type LookupFunction } from 'node:net';
import { Agent, request, type RequestOptions } from 'node:https';

export type FailureStatus = 'unsupported' | 'not_found' | 'unavailable' | 'identity_mismatch' | 'unsupported_format';
export type WireResponse = { status: number; headers: Record<string, string>; body: AsyncIterable<Uint8Array>; close?: () => void };
type SocketOptions = Omit<RequestOptions, 'headers'> & { headers: Record<string, string>; lookup: LookupFunction; autoSelectFamily: false };
export type Connector = (options: SocketOptions, signal: AbortSignal) => Promise<WireResponse>;
export type TransportOptions = {
	resolve4?: (hostname: string) => Promise<string[]>;
	connect?: Connector;
	deadlineAt?: number;
};

export const MAX_METADATA_BYTES = 262_144;
export const MAX_REDIRECTS = 2;
export const REDIRECT_STATUSES: ReadonlySet<number> = new Set([301, 302, 303, 307, 308]);
export const TOO_LARGE = 'The public response exceeds the source byte limit.';
export const BAD_REDIRECT = 'A public endpoint redirected outside its permitted source family.';

export class RetrievalError extends Error {
	readonly status: FailureStatus;
	constructor(status: FailureStatus, message: string) {
		super(message);
		this.status = status;
	}
}

export const fail = (status: FailureStatus, reason: string): never => {
	throw new RetrievalError(status, reason);
};

export const plainUrl = (url: URL): boolean =>
	url.protocol === 'https:' && !url.username && !url.password && !url.port && !url.hash;

/** Public IPv4 only: every special-purpose and private range is rejected, not just RFC 1918. */
export function isPublicIPv4(ip: string): boolean {
	const words = ip.split('.');
	if (words.length !== 4 || words.some((word) => !/^(?:0|[1-9][0-9]{0,2})$/.test(word) || Number(word) > 255)) return false;
	const [a, b, c] = words.map(Number);
	return !(a === 0 || a === 10 || a === 127 || a >= 224
		|| (a === 100 && b >= 64 && b <= 127)
		|| (a === 169 && b === 254)
		|| (a === 172 && b >= 16 && b <= 31)
		|| (a === 192 && b === 168)
		|| (a === 192 && b === 0 && (c === 0 || c === 2))
		|| (a === 192 && b === 88 && c === 99)
		|| (a === 198 && (b === 18 || b === 19))
		|| (a === 198 && b === 51 && c === 100)
		|| (a === 203 && b === 0 && c === 113));
}

function parseIPv6Hextets(raw: string): number[] | null {
	if (!raw || raw.includes('%') || !isIPv6(raw)) return null;
	const lower = raw.toLowerCase();
	let normalized = lower;
	const lastColon = lower.lastIndexOf(':');
	const tail = lower.slice(lastColon + 1);
	if (tail.includes('.')) {
		const octets = tail.split('.');
		if (octets.length !== 4 || octets.some((w) => !/^(?:0|[1-9][0-9]{0,2})$/.test(w) || Number(w) > 255)) return null;
		const [a, b, c, d] = octets.map(Number);
		normalized = `${lower.slice(0, lastColon + 1)}${((a << 8) | b).toString(16)}:${((c << 8) | d).toString(16)}`;
	}
	const halves = normalized.split('::');
	if (halves.length > 2) return null;
	const left = halves[0] ? halves[0].split(':') : [];
	const right = halves.length === 2 && halves[1] ? halves[1].split(':') : [];
	const missing = 8 - (left.length + right.length);
	if (halves.length === 1 ? missing !== 0 : missing < 1) return null;
	const groups = halves.length === 1 ? left : [...left, ...Array<string>(missing).fill('0'), ...right];
	const out: number[] = [];
	for (const g of groups) {
		if (!/^[0-9a-f]{1,4}$/.test(g)) return null;
		out.push(Number.parseInt(g, 16));
	}
	return out.length === 8 ? out : null;
}

/** Public global-unicast IPv6 only: rejects loopback, ULA, link-local, multicast, IPv4-mapped, 6to4, Teredo, and documentation ranges. */
export function isPublicIPv6(ip: string): boolean {
	const h = parseIPv6Hextets(ip);
	if (!h) return false;
	if ((h[0] & 0xe000) !== 0x2000) return false;
	if (h[0] === 0x2001 && h[1] < 0x0200) return false;
	if (h[0] === 0x2001 && h[1] === 0x0db8) return false;
	if (h[0] === 0x2002) return false;
	if (h[0] === 0x3fff && h[1] < 0x1000) return false;
	return true;
}

export function header(headers: Record<string, string>, name: string): string {
	return Object.entries(headers).find(([key]) => key.toLowerCase() === name)?.[1] ?? '';
}

export function isBoundedRedirectLocation(location: string): boolean {
	return Boolean(location) && location.length <= 4096 && !/[\\\u0000- \u007f]/.test(location);
}

/** Ensures a redirect hop stays plain HTTPS on the same origin and satisfies the target policy if provided. */
export function allowedHop(at: URL, initial: URL, validateTarget?: (href: string) => unknown): boolean {
	if (!plainUrl(at) || at.origin !== initial.origin) return false;
	if (!validateTarget) return true;
	try {
		validateTarget(at.href);
		return true;
	} catch {
		return false;
	}
}

export function checkedHeaders(headers: Record<string, string>, maxBytes = MAX_METADATA_BYTES): void {
	const encoding = header(headers, 'content-encoding').trim().toLowerCase();
	if (encoding && encoding !== 'identity') {
		fail('unsupported_format', 'The public endpoint returned compressed content outside the bounded retrieval contract.');
	}
	const length = header(headers, 'content-length').trim();
	if (length && (!/^[0-9]+$/.test(length) || Number(length) > maxBytes)) fail('unsupported_format', TOO_LARGE);
}

export function abortable<T>(pending: Promise<T>, signal: AbortSignal): Promise<T> {
	if (signal.aborted) return Promise.reject(signal.reason);
	return new Promise<T>((resolve, reject) => {
		const aborted = () => {
			cleanup();
			reject(signal.reason);
		};
		const cleanup = () => signal.removeEventListener('abort', aborted);
		signal.addEventListener('abort', aborted, { once: true });
		pending.then(
			(value) => {
				cleanup();
				resolve(value);
			},
			(error) => {
				cleanup();
				reject(error);
			},
		);
	});
}

export const nativeConnect: Connector = async (options, signal) =>
	new Promise((resolve, reject) => {
		const req = request({ ...options, signal }, (response) => {
			const headers: Record<string, string> = {};
			for (const name of ['content-type', 'content-length', 'content-encoding', 'location']) {
				const value = response.headers[name];
				if (value !== undefined) headers[name] = Array.isArray(value) ? value.join(',') : value;
			}
			resolve({ status: response.statusCode ?? 0, headers, body: response, close: () => response.destroy() });
		});
		req.once('error', () => reject(new RetrievalError('unavailable', 'The public endpoint could not be reached with verified HTTPS.')));
		req.end();
	});

export function pinnedLookup(hostname: string, address: string): LookupFunction {
	return ((name: string, opts: { all?: boolean }, callback: (...args: unknown[]) => void) => {
		if (name !== hostname) callback(new Error('The pinned hostname changed.'));
		else if (opts?.all) callback(null, [{ address, family: 4 }]);
		else callback(null, address, 4);
	}) as LookupFunction;
}

/** The chunks of a response body, each awaited under the abort signal and the deadline. */
async function* bodyChunks(response: WireResponse, signal: AbortSignal, checkDeadline: () => void): AsyncGenerator<Uint8Array, void> {
	const iterator = response.body[Symbol.asyncIterator]();
	while (true) {
		const chunk = await abortable(iterator.next(), signal);
		checkDeadline();
		if (chunk.done) return;
		yield chunk.value;
	}
}

export async function readBody(
	response: WireResponse,
	maxBytes: number,
	signal: AbortSignal,
	checkDeadline: () => void,
): Promise<Uint8Array> {
	const chunks: Uint8Array[] = [];
	let length = 0;
	for await (const chunk of bodyChunks(response, signal, checkDeadline)) {
		if (!(chunk instanceof Uint8Array)) fail('unsupported_format', 'The public endpoint returned an unsupported response stream.');
		length += chunk.byteLength;
		if (length > maxBytes) fail('unsupported_format', TOO_LARGE);
		chunks.push(chunk);
	}
	const declared = header(response.headers, 'content-length').trim();
	if (declared && Number(declared) !== length) fail('unsupported_format', 'The public response was incomplete for its declared content length.');
	return concatChunks(chunks, length);
}

/** Reads at most `maxBytes` from a streaming response, truncating cleanly once the byte ceiling is reached. */
export async function readBodyPrefix(
	response: WireResponse,
	maxBytes: number,
	signal: AbortSignal,
	checkDeadline: () => void,
): Promise<Uint8Array | null> {
	const chunks: Uint8Array[] = [];
	let length = 0;
	for await (const chunk of bodyChunks(response, signal, checkDeadline)) {
		if (!(chunk instanceof Uint8Array)) return null;
		const take = Math.min(chunk.byteLength, maxBytes - length);
		if (take > 0) {
			chunks.push(take === chunk.byteLength ? chunk : chunk.subarray(0, take));
			length += take;
		}
		if (length >= maxBytes) break;
	}
	return concatChunks(chunks, length);
}

function concatChunks(chunks: Uint8Array[], length: number): Uint8Array {
	const body = new Uint8Array(length);
	let offset = 0;
	for (const chunk of chunks) {
		body.set(chunk, offset);
		offset += chunk.byteLength;
	}
	return body;
}

export async function withDeadline<T>(
	deadlineAt: number,
	deadlineError: RetrievalError,
	run: (signal: AbortSignal, checkDeadline: () => void) => Promise<T>,
): Promise<T> {
	const remaining = deadlineAt - Date.now();
	if (!Number.isFinite(remaining) || remaining <= 0) throw deadlineError;
	const controller = new AbortController();
	const timer = setTimeout(() => controller.abort(deadlineError), remaining);
	const signal = controller.signal;
	const checkDeadline = () => {
		if (signal.aborted || Date.now() >= deadlineAt) throw signal.reason ?? deadlineError;
	};
	try {
		return await run(signal, checkDeadline);
	} finally {
		clearTimeout(timer);
		controller.abort(deadlineError);
	}
}

export async function resolvePublicIPv4(
	hostname: string,
	resolver: (hostname: string) => Promise<string[]>,
	signal: AbortSignal,
	checkDeadline: () => void,
): Promise<string> {
	const ips = await abortable(resolver(hostname), signal);
	checkDeadline();
	if (!ips.length || ips.length > 32 || !ips.every(isPublicIPv4)) {
		fail('unavailable', 'The public endpoint did not resolve exclusively to supported public IPv4 addresses.');
	}
	return ips[0];
}

export async function withPinnedSocket<T>(
	args: {
		at: URL;
		address: string;
		headers: Record<string, string>;
		connect: Connector;
		signal: AbortSignal;
		checkDeadline: () => void;
	},
	run: (response: WireResponse) => Promise<T>,
): Promise<T> {
	const { at, address, headers, connect, signal, checkDeadline } = args;
	const agent = new Agent({ keepAlive: false, maxSockets: 1, maxFreeSockets: 0, maxCachedSessions: 0, proxyEnv: {} as NodeJS.ProcessEnv });
	try {
		const response = await abortable(
			connect(
				{
					protocol: 'https:',
					hostname: at.hostname,
					servername: at.hostname,
					method: 'GET',
					port: 443,
					maxHeaderSize: 16_384,
					path: `${at.pathname}${at.search}`,
					agent,
					family: 4,
					autoSelectFamily: false,
					rejectUnauthorized: true,
					lookup: pinnedLookup(at.hostname, address),
					headers,
				},
				signal,
			),
			signal,
		);
		try {
			checkDeadline();
			return await run(response);
		} finally {
			response.close?.();
		}
	} finally {
		agent.destroy();
	}
}
