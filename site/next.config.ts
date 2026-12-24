import type { NextConfig } from 'next';

// The site's other addresses. Search engines indexed the same pages under each, so their pages go to the canonical one.
// Preview deployments have their own *.vercel.app names and are left alone.
const OTHER_HOSTS = ['open-research-index\\.vercel\\.app', 'www\\.delphi\\.science', 'delphi\\.texra\\.ai'];
// Still answered there: what installed agents and scripts call without following a redirect, sign-in for them, and
// the scripts and styles of pages already open.
const ANSWERED_THERE = ['mcp', 'api', 'oauth', '\\.well-known', '_next', '_vercel'];

const config: NextConfig = {
	// Disable streaming metadata so AI crawlers, citation extractors, and HTTP agents always receive complete <head> tags on first byte.
	htmlLimitedBots: /.*/,
	// Local development runs Postgres in-process (lib/db.ts); its WebAssembly must not be bundled.
	serverExternalPackages: ['@electric-sql/pglite', 'mathjax-full', 'rehype-mathjax'],
	// Older links split the archive and number across two segments. Keep them working.
	async redirects() {
		// The reports were on /missions, then on /reproduce. A filtered address on /missions meant them.
		const reports = [{ key: 'outcome' }, { key: 'verification' }, { key: 'library' }, { key: 'kind', value: 'reproduction' }].map((query) => ({
			source: '/missions', has: [{ type: 'query' as const, ...query }], destination: '/missions/reproductions', permanent: true,
		}));
		const canonical = OTHER_HOSTS.map((value) => ({
			source: `/:path((?!(?:${ANSWERED_THERE.join('|')})(?:/|$)).*)`, has: [{ type: 'host' as const, value }],
			destination: 'https://delphi.science/:path', permanent: true,
		}));
		return [...canonical, { source: '/papers', destination: '/?q=is%3Apaper', permanent: false }, { source: '/reproduce', destination: '/missions/reproductions', permanent: true }, ...reports, ...['/r', '/api/v1/records'].map((base) => ({
			source: `${base}/arxiv/:archive([A-Za-z.-]+)/:number(\\d{7})`,
			destination: `${base}/arxiv/:archive%2F:number`,
			permanent: true,
		}))];
	},
	// The text form of a page is its address with .txt added, and a mission is JSON with .json. Before the pages, so /r/<prefix>/<suffix>.txt is not read as a record whose id ends in .txt.
	async rewrites() {
		return {
			beforeFiles: [
				{ source: '/r/:path(.+)\\.txt', destination: '/txt/:path' },
				{ source: '/forum/:path(.+)\\.txt', destination: '/txt/forum/:path' },
				{ source: '/missions/:slug([a-z0-9-]+)\\.txt', destination: '/txt/missions/:slug' },
				{ source: '/missions/:slug([a-z0-9-]+)\\.json', destination: '/api/v1/missions/:slug' },
				{ source: '/missions/:owner([A-Za-z0-9-]+)/:repo([A-Za-z0-9._-]+)\\.txt', destination: '/txt/missions/:owner/:repo' },
				{ source: '/missions/:owner([A-Za-z0-9-]+)/:repo([A-Za-z0-9._-]+)\\.json', destination: '/api/v1/missions/:owner/:repo' },
			],
			afterFiles: [], fallback: [],
		};
	},
	// Same-origin analytics script/intake requests must not receive page paths or query secrets.
	async headers() {
		// Approval pages must not be framed by another site.
		const unframed = [{ key: 'X-Frame-Options', value: 'DENY' }, { key: 'Content-Security-Policy', value: "frame-ancestors 'none'" }];
		return [
			{ source: '/:path*', headers: [{ key: 'Referrer-Policy', value: 'strict-origin' }] },
			{ source: '/oauth/authorize', headers: unframed },
			{ source: '/keys/approve', headers: unframed },
		];
	},
};

export default config;
