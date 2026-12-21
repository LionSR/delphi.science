// Unit tests for SSRF and network-safety primitives in net-guard.ts (no network).
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
	abortable,
	allowedHop,
	checkedHeaders,
	header,
	isBoundedRedirectLocation,
	isPublicIPv4,
	isPublicIPv6,
	pinnedLookup,
	plainUrl,
	readBody,
	readBodyPrefix,
	resolvePublicIPv4,
	RetrievalError,
	withDeadline,
	type WireResponse,
} from './net-guard.ts';

const bytes = (value: string) => new TextEncoder().encode(value);
const wire = (headers: Record<string, string>, chunks: unknown[]): WireResponse => ({
	status: 200,
	headers,
	body: (async function* () {
		for (const chunk of chunks) yield chunk as Uint8Array;
	})(),
});

describe('net-guard IP and URL safety primitives', () => {
	test('isPublicIPv4 accepts public addresses and rejects all private/special-purpose ranges and malformed inputs', () => {
		for (const ip of ['8.8.8.8', '1.1.1.1', '93.184.216.34', '100.63.255.255', '100.128.0.1', '172.15.255.255', '172.32.0.1', '192.0.1.1', '198.17.255.255', '198.20.0.1', '223.255.255.255']) {
			assert.equal(isPublicIPv4(ip), true, ip);
		}
		for (const ip of [
			'0.0.0.0', '10.0.0.1', '100.64.0.1', '100.127.255.255', '127.0.0.1', '169.254.169.254',
			'172.16.0.1', '172.31.255.255', '192.0.0.1', '192.0.2.1', '192.88.99.1', '192.168.1.1',
			'198.18.0.1', '198.19.255.255', '198.51.100.1', '203.0.113.1', '224.0.0.1', '240.0.0.1', '255.255.255.255',
			'010.0.0.1', '8.8.8', '256.1.1.1', 'not-an-ip', '::1',
		]) {
			assert.equal(isPublicIPv4(ip), false, ip);
		}
	});

	test('isPublicIPv6 allows global unicast and rejects loopback, ULA, link-local, multicast, mapped, and special ranges', () => {
		for (const ip of ['2001:4860:4860::8888', '2606:4700:4700::1111', '2a00:1450:4001:81f::200e', '2400:cb00:2048:1::c629:d7a2']) {
			assert.equal(isPublicIPv6(ip), true, ip);
		}
		for (const ip of [
			'::', '::1', 'fc00::1', 'fd12:3456::1', 'fe80::1', 'fe80::1%en0', 'ff02::1',
			'::ffff:127.0.0.1', '::ffff:8.8.8.8', '64:ff9b::8.8.8.8', '100::1',
			'2001::1', '2001:2::1', '2001:db8::1', '2002:c000:0201::1', '3fff::1',
			'8.8.8.8', 'not-ipv6', '',
		]) {
			assert.equal(isPublicIPv6(ip), false, ip);
		}
	});

	test('plainUrl, header, isBoundedRedirectLocation, and allowedHop enforce strict HTTPS invariants', () => {
		const base = new URL('https://example.org/posts/a');
		assert.equal(plainUrl(base), true);
		assert.equal(plainUrl(new URL('http://example.org/posts/a')), false);
		assert.equal(plainUrl(new URL('https://user@example.org/posts/a')), false);
		assert.equal(plainUrl(new URL('https://example.org:8443/posts/a')), false);
		assert.equal(plainUrl(new URL('https://example.org/posts/a#frag')), false);

		assert.equal(header({ 'Content-Type': 'text/html' }, 'content-type'), 'text/html');
		assert.equal(header({}, 'location'), '');

		assert.equal(isBoundedRedirectLocation('/moved'), true);
		assert.equal(isBoundedRedirectLocation(''), false);
		assert.equal(isBoundedRedirectLocation('a'.repeat(4097)), false);
		assert.equal(isBoundedRedirectLocation('/bad path'), false);
		assert.equal(isBoundedRedirectLocation('/bad\\path'), false);

		assert.equal(allowedHop(new URL('https://example.org/posts/b'), base), true);
		assert.equal(allowedHop(new URL('https://other.org/posts/b'), base), false);
		assert.equal(allowedHop(new URL('https://example.org/posts/b?x=1'), base, () => { throw new Error('blocked'); }), false);
	});

	test('checkedHeaders rejects compressed encoding and invalid or oversized content-length', () => {
		assert.doesNotThrow(() => checkedHeaders({ 'content-encoding': 'identity', 'content-length': '128' }, 1024));
		assert.throws(
			() => checkedHeaders({ 'content-encoding': 'gzip' }),
			(e) => e instanceof RetrievalError && e.status === 'unsupported_format',
		);
		assert.throws(
			() => checkedHeaders({ 'content-length': 'abc' }),
			(e) => e instanceof RetrievalError && e.status === 'unsupported_format',
		);
		assert.throws(
			() => checkedHeaders({ 'content-length': '2048' }, 1024),
			(e) => e instanceof RetrievalError && e.status === 'unsupported_format',
		);
	});
});

describe('net-guard DNS pinning, deadline, and bounded streaming', () => {
	test('pinnedLookup pins exact hostname for single and all modes and rejects hostname changes', async () => {
		const lookup = pinnedLookup('example.org', '93.184.216.34');
		const single = await new Promise<{ address: string; family: number | undefined }>((resolve, reject) =>
			lookup('example.org', {}, (err, address, family) => (err ? reject(err) : resolve({ address: String(address), family }))),
		);
		assert.deepEqual(single, { address: '93.184.216.34', family: 4 });

		const all = await new Promise<unknown>((resolve, reject) =>
			lookup('example.org', { all: true }, (err, addresses) => (err ? reject(err) : resolve(addresses))),
		);
		assert.deepEqual(all, [{ address: '93.184.216.34', family: 4 }]);

		await assert.rejects(
			new Promise((resolve, reject) => lookup('other.org', {}, (err, addr) => (err ? reject(err) : resolve(addr)))),
			/pinned hostname changed/,
		);
	});

	test('resolvePublicIPv4 rejects empty, oversized, or mixed private DNS answers', async () => {
		const controller = new AbortController();
		const noop = () => {};
		assert.equal(await resolvePublicIPv4('example.org', async () => ['93.184.216.34', '8.8.8.8'], controller.signal, noop), '93.184.216.34');
		await assert.rejects(resolvePublicIPv4('example.org', async () => [], controller.signal, noop), RetrievalError);
		await assert.rejects(resolvePublicIPv4('example.org', async () => ['8.8.8.8', '10.0.0.1'], controller.signal, noop), RetrievalError);
		await assert.rejects(
			resolvePublicIPv4('example.org', async () => Array.from({ length: 33 }, () => '8.8.8.8'), controller.signal, noop),
			RetrievalError,
		);
	});

	test('abortable and withDeadline enforce abort signals and expired deadlines', async () => {
		const controller = new AbortController();
		const reason = new Error('stopped');
		const pending = abortable(new Promise<string>(() => {}), controller.signal);
		controller.abort(reason);
		await assert.rejects(pending, (e) => e === reason);

		const deadlineError = new RetrievalError('unavailable', 'expired');
		await assert.rejects(withDeadline(Date.now() - 10, deadlineError, async () => 'ok'), (e) => e === deadlineError);
		let capturedSignal: AbortSignal | undefined;
		assert.equal(
			await withDeadline(Date.now() + 5000, deadlineError, async (signal) => {
				capturedSignal = signal;
				return 'done';
			}),
			'done',
		);
		assert.equal(capturedSignal?.aborted, true);
	});

	test('readBody enforces byte caps, chunk type, and declared content-length; readBodyPrefix truncates cleanly', async () => {
		const signal = new AbortController().signal;
		const noop = () => {};
		const exact = await readBody(wire({ 'content-length': '5' }, [bytes('he'), bytes('llo')]), 10, signal, noop);
		assert.equal(new TextDecoder().decode(exact), 'hello');

		await assert.rejects(
			readBody(wire({ 'content-length': '10' }, [bytes('short')]), 100, signal, noop),
			/incomplete/,
		);
		await assert.rejects(
			readBody(wire({}, [bytes('123456')]), 5, signal, noop),
			/byte limit/,
		);
		await assert.rejects(
			readBody(wire({}, ['not-bytes']), 10, signal, noop),
			/unsupported response stream/,
		);

		const prefix = await readBodyPrefix(wire({}, [bytes('abcd'), bytes('efgh')]), 6, signal, noop);
		assert.equal(prefix && new TextDecoder().decode(prefix), 'abcdef');
		assert.equal(await readBodyPrefix(wire({}, ['not-bytes']), 10, signal, noop), null);
	});
});
