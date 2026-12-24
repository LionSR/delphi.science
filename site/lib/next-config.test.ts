import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { getRedirectUrl, getRewrittenUrl, unstable_getResponseFromNextConfig as respond } from 'next/experimental/testing/server.js';
import nextConfig from '../next.config.ts';
import vercel from '../vercel.json' with { type: 'json' };

const at = (url: string, cookies: Record<string, string> = {}, headers: Record<string, string> = {}) => respond({ url, nextConfig, headers: { host: new URL(url).host, ...headers }, cookies });

describe('other addresses of the site', () => {
	test('send pages, their text forms and a record as JSON to delphi.science with the same path and query', async () => {
		for (const host of ['www.delphi.science', 'open-research-index.vercel.app']) {
			for (const path of ['/', '/?q=is%3Apaper&page=2', '/r/arxiv/2401.00001', '/r/arxiv/2401.00001/references', '/r/arxiv/2401.00001.txt', '/txt/arxiv/2401.00001', '/authors', '/about', '/authors/ada-lovelace?works=ai', '/responses?type=talk', '/missions/reproductions', '/submit', '/keys/approve?code=x', '/ws/team/3', '/me/queries', '/auth/github?next=%2Fws', '/api/v1/records/arxiv/2401.00001', '/api/v1/records/arxiv/quant-ph%2F0502031']) {
				// A reader who signed in there comes along, and signs in once more.
				for (const cookies of [{}, { oi_session: 'x' }] as Record<string, string>[]) {
					const response = await at(`https://${host}${path}`, cookies);
					assert.equal(response.status, 308, `${host}${path}`);
					assert.equal(getRedirectUrl(response), `https://delphi.science${path}`);
				}
			}
		}
	});

	test('keep what a program uses there, and the form actions of a page that is open', async () => {
		for (const path of ['/api/v1/search?q=lean', '/api/v1/records/arxiv/2401.00001/vote', '/api/v1/records/arxiv/2401.00001/comments', '/api/v1/get/arxiv/2401.00001', '/mcp', '/oauth/token', '/auth/callback?code=x', '/.well-known/oauth-protected-resource', '/oauth/authorize?client_id=x', '/log.atom', '/robots.txt', '/icon.svg', '/_next/static/chunks/a.js']) {
			assert.equal(getRedirectUrl(await at(`https://www.delphi.science${path}`)), null, path);
		}
		assert.equal(getRedirectUrl(await at('https://www.delphi.science/r/arxiv/2401.00001', { oi_session: 'x' }, { 'next-action': 'x' })), null);
		assert.equal(getRedirectUrl(await at('https://www.delphi.science/api/v1/records/arxiv/2401.00001', {}, { authorization: 'Bearer x' })), null);
	});

	test('leave delphi.science, previews and local servers alone', async () => {
		for (const origin of ['https://delphi.science', 'https://open-research-index-git-topic-team.vercel.app', 'http://localhost:3000']) {
			assert.equal(getRedirectUrl(await at(`${origin}/r/arxiv/2401.00001`)), null, origin);
		}
	});
});

test('the icon names that browsers ask for lead to the icons', async () => {
	for (const name of ['favicon.ico', 'logo.png']) {
		assert.equal(new URL(getRewrittenUrl(await at(`https://delphi.science/${name}`))!).pathname, '/icon1.png');
	}
	for (const name of ['apple-touch-icon', 'apple-touch-icon-precomposed']) {
		assert.equal(new URL(getRewrittenUrl(await at(`https://delphi.science/${name}.png`))!).pathname, '/apple-icon');
	}
});

describe('a page at the CDN', () => {
	const pages = ['/', '/?sort=new&page=2', '/r/arxiv/2401.00001', '/r/arxiv/quant-ph%2F0502031', '/r/arxiv/2401.00001/references', '/authors', '/authors/ada-lovelace?works=ai', '/responses?type=talk', '/missions', '/missions/reproductions', '/missions/owner/repo', '/forum', '/forum/12', '/problems', '/models', '/models/use', '/activity', '/ai-papers', '/u/ada', '/stats/authors'];
	const policy = (response: Response) => response.headers.get('vercel-cdn-cache-control');

	test('is shared between the readers who are not signed in', async () => {
		for (const path of pages) {
			const response = await at(`https://delphi.science${path}`);
			assert.equal(policy(response), 'max-age=60, stale-while-revalidate=300', path);
			assert.equal(getRewrittenUrl(response), null, path);
		}
	});

	test('is never stored for a signed-in reader, who gets an address of their own with the same path and query', async () => {
		for (const path of pages) {
			const response = await at(`https://delphi.science${path}`, { oi_session: 'x' });
			assert.equal(policy(response), null, path);
			const asked = new URL(path, 'https://delphi.science'), rewritten = new URL(getRewrittenUrl(response)!);
			assert.equal(rewritten.pathname, asked.pathname);
			assert.equal(rewritten.searchParams.get('signed_in'), '1');
			for (const [key, value] of asked.searchParams) assert.equal(rewritten.searchParams.get(key), value, path);
			// Someone without a session who asks for that address must not leave their page there.
			assert.equal(policy(await at(rewritten.href)), null, rewritten.href);
		}
	});

	test('is not stored when it belongs to an account or sets its own time', async () => {
		for (const path of ['/submit', '/connect', '/keys', '/keys/approve?code=x', '/ws', '/ws/team', '/ws/team/3', '/me/queries', '/stats', '/oauth/authorize?client_id=x', '/auth/github', '/auth/callback?code=x', '/mcp', '/api/v1/search?q=lean', '/log.atom', '/r/arxiv/2401.00001/opengraph-image', '/authors/ada-lovelace/opengraph-image']) {
			assert.equal(policy(await at(`https://delphi.science${path}`)), null, path);
		}
	});
});

test('a push that leaves the site as it was deployed does not build it again', () => {
	const repo = mkdtempSync(join(tmpdir(), 'ignore-'));
	const git = (...args: string[]) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'commit.gpgsign=false', ...args], { cwd: repo, encoding: 'utf8' }).trim();
	const commit = (file: string, body: string) => {
		writeFileSync(join(repo, file), body);
		git('add', '.');
		git('commit', '-qm', file);
		return git('rev-parse', 'HEAD');
	};
	const builds = (previous?: string) => spawnSync('bash', ['-c', vercel.ignoreCommand], { cwd: join(repo, 'site'), env: { ...process.env, VERCEL_GIT_PREVIOUS_SHA: previous ?? '' } }).status === 1;
	try {
		git('init', '-q');
		mkdirSync(join(repo, 'site'));
		mkdirSync(join(repo, 'indexer'));
		const deployed = commit('site/page.tsx', '1');
		commit('indexer/index.py', '1');
		assert.equal(builds(deployed), false, 'only the indexer changed');
		// The site changed in a commit that was not deployed, and the last commit does not touch it.
		commit('site/page.tsx', '2');
		commit('indexer/index.py', '2');
		assert.equal(builds(deployed), true, 'the site changed since it was deployed');
		assert.equal(builds(), true, 'a branch that was never deployed');
		assert.equal(builds('0'.repeat(40)), true, 'a commit that the clone does not have');
	} finally {
		rmSync(repo, { recursive: true, force: true });
	}
});
