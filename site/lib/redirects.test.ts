// The redirects of next.config.ts between the site's addresses, matched as Next.js matches them.
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { getPathMatch } from 'next/dist/shared/lib/router/utils/path-match.js';
import { matchHas, prepareDestination } from 'next/dist/shared/lib/router/utils/prepare-destination.js';
import config from '../next.config.ts';

const rules = await config.redirects!();

/** Where a request for `path` at `host` is sent, or null if it is answered there. */
function redirected(host: string, path: string): { to: string; permanent: boolean } | null {
	const { pathname } = new URL(path, `https://${host}`);
	for (const rule of rules) {
		const params = getPathMatch(rule.source, { strict: true, removeUnnamedParams: true })(pathname);
		const has = params && matchHas({ headers: { host } } as never, {}, rule.has, rule.missing);
		if (!params || !has) continue;
		const { parsedDestination } = prepareDestination({ appendParamsToQuery: false, destination: rule.destination, params: { ...params, ...has }, query: {} });
		return { to: `${parsedDestination.hostname ? `https://${parsedDestination.hostname}` : ''}${parsedDestination.pathname}`, permanent: 'permanent' in rule && rule.permanent === true };
	}
	return null;
}

const OTHERS = ['open-research-index.vercel.app', 'www.delphi.science', 'delphi.texra.ai'];

describe('the site\'s other addresses', () => {
	test('send every page, its text form and the sitemap to delphi.science, permanently', () => {
		for (const host of OTHERS) {
			for (const path of ['/', '/r/arxiv/2610.31580', '/r/arxiv/2610.31580.txt', '/forum/12', '/papers', '/sitemap.xml', '/robots.txt', '/llms.txt', '/auth/github', '/apiary']) {
				assert.deepEqual(redirected(host, path), { to: `https://delphi.science${path}`, permanent: true }, `${host}${path}`);
			}
		}
	});

	test('still answer the MCP server, the API, sign-in for clients, and the files of open pages', () => {
		for (const host of OTHERS) {
			for (const path of ['/mcp', '/api/v1', '/api/v1/records/arxiv/2610.31580', '/oauth/token', '/.well-known/oauth-protected-resource/mcp', '/_next/static/chunks/a.js', '/_vercel/insights/script.js']) {
				assert.equal(redirected(host, path), null, `${host}${path}`);
			}
		}
	});

	test('delphi.science, preview deployments and local servers are not redirected', () => {
		for (const host of ['delphi.science', 'open-research-index-git-main-example.vercel.app', 'localhost:3000']) {
			assert.equal(redirected(host, '/r/arxiv/2610.31580'), null, host);
		}
	});
});
