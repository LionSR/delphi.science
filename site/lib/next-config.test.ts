import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { getRedirectUrl, getRewrittenUrl, unstable_getResponseFromNextConfig as respond } from 'next/experimental/testing/server.js';
import nextConfig from '../next.config.ts';

const at = (url: string, cookies: Record<string, string> = {}) => respond({ url, nextConfig, headers: { host: new URL(url).host }, cookies });

describe('other addresses of the site', () => {
	test('send pages and their text forms to delphi.science with the same path and query', async () => {
		for (const host of ['www.delphi.science', 'open-research-index.vercel.app', 'delphi.texra.ai']) {
			for (const path of ['/', '/?q=is%3Apaper&page=2', '/r/arxiv/2401.00001', '/r/arxiv/2401.00001/references', '/r/arxiv/2401.00001.txt', '/txt/arxiv/2401.00001', '/authors', '/authors/ada-lovelace?works=ai', '/responses?type=talk', '/missions/reproductions']) {
				const response = await at(`https://${host}${path}`);
				assert.equal(response.status, 308, `${host}${path}`);
				assert.equal(getRedirectUrl(response), `https://delphi.science${path}`);
			}
		}
	});

	test('keep what a program or a signed-in reader uses there', async () => {
		for (const path of ['/api/v1/search?q=lean', '/api/v1/records/arxiv/2401.00001', '/mcp', '/oauth/token', '/auth/callback?code=x', '/.well-known/oauth-protected-resource', '/log.atom', '/robots.txt', '/me', '/ws', '/icon.svg', '/_next/static/chunks/a.js']) {
			assert.equal(getRedirectUrl(await at(`https://www.delphi.science${path}`)), null, path);
		}
		assert.equal(getRedirectUrl(await at('https://www.delphi.science/r/arxiv/2401.00001', { oi_session: 'x' })), null);
	});

	test('leave delphi.science, previews and local servers alone', async () => {
		for (const origin of ['https://delphi.science', 'https://open-research-index-git-topic-team.vercel.app', 'http://localhost:3000']) {
			assert.equal(getRedirectUrl(await at(`${origin}/r/arxiv/2401.00001`)), null, origin);
		}
	});
});

test('the icon names that browsers ask for lead to the icons', async () => {
	assert.equal(new URL(getRewrittenUrl(await at('https://delphi.science/favicon.ico'))!).pathname, '/icon.svg');
	for (const name of ['apple-touch-icon', 'apple-touch-icon-precomposed']) {
		assert.equal(new URL(getRewrittenUrl(await at(`https://delphi.science/${name}.png`))!).pathname, '/apple-icon');
	}
});
