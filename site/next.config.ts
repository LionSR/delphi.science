import type { NextConfig } from 'next';
import { DISCOVERY_LINKS } from './lib/discovery-links.ts';

const SESSION = { type: 'cookie' as const, key: 'oi_session' };

// The site is at delphi.science. These addresses serve it too, and in December 2026 half of all requests were crawlers
// reading the same pages there again. Pages, their text forms and a record's JSON go to the main address, and so does
// everyone who starts to sign in. A session belongs to the address where it began, so a reader who had signed in at
// another address signs in once more. The rest of the API, MCP, the end of a sign-in, app approval and feeds stay,
// because a client that sends a key drops it on a redirect to another host. So do requests that carry a key, and the
// form actions of a page that was already open.
const OTHER_HOSTS = ['www.delphi.science', 'open-research-index.vercel.app'];
const PAGES = ['/', ...['', '/:path+'].map((rest) => `/:page(r|txt|authors|responses|missions|forum|problems|models|activity|blog|ai-papers|u|stats|reproduce|about|connect|definitions|p2p|privacy|prompts|support|terms|submit|keys|ws|me|moderation)${rest}`), '/auth/github', '/api/v1/records/:prefix/:suffix'];
const otherHosts = OTHER_HOSTS.flatMap((host) => PAGES.map((source) => ({
	source, destination: `https://delphi.science${source.replace(/\(.*\)/, '')}`, permanent: true,
	has: [{ type: 'host' as const, value: host }], missing: ['authorization', 'next-action'].map((key) => ({ type: 'header' as const, key })),
})));

// Every reader who is not signed in gets the same page, so the CDN answers them and a page that many people open at once
// runs once a minute in each region. Only the CDN reads this header: a browser still asks each time.
// The link preview images are not listed, because their routes set a longer time.
const SHARED_PAGES = [
	'/', '/r/:prefix/:suffix', '/r/:prefix/:suffix/references', '/authors', '/authors/:name', '/responses', '/missions', '/missions/:slug', '/missions/:owner/:repo',
	'/forum', '/forum/:id', '/problems', '/models', '/models/:section', '/activity', '/ai-papers', '/u/:login', '/stats/:view(authors|models|leaderboard)',
];
const shared = SHARED_PAGES.map((source) => ({
	source, missing: [SESSION, { type: 'query' as const, key: 'signed_in' }],
	headers: [{ key: 'Vercel-CDN-Cache-Control', value: 'max-age=60, stale-while-revalidate=300' }],
}));
// The CDN stores a page by its address and refuses `Vary: Cookie`. A signed-in reader's request therefore gets an address
// of its own inside Vercel, where nothing is ever stored, also when someone without a session asks for that address. The
// pages do not read the parameter.
const signedIn = SHARED_PAGES.map((source) => ({ source, destination: `${source.replace(/\(.*\)/, '')}?signed_in=1`, has: [SESSION] }));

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
		return [...otherHosts, { source: '/papers', destination: '/?q=is%3Apaper', permanent: false }, { source: '/reproduce', destination: '/missions/reproductions', permanent: true }, { source: '/login', destination: '/connect', permanent: false }, ...reports, ...['/r', '/api/v1/records'].map((base) => ({
			source: `${base}/arxiv/:archive([A-Za-z.-]+)/:number(\\d{7})`,
			destination: `${base}/arxiv/:archive%2F:number`,
			permanent: true,
		}))];
	},
	// The text form of a page is its address with .txt added, and a mission is JSON with .json. Before the pages, so /r/<prefix>/<suffix>.txt is not read as a record whose id ends in .txt.
	async rewrites() {
		return {
			beforeFiles: [
				...signedIn,
				// Browsers and feed readers ask for these names without reading the page's links.
				// Services that show the site beside others, such as a list of connectors, ask for /favicon.ico and may put it on
				// a dark ground, so they get the logo, which has its own. A browser takes icon.svg, which follows its theme.
				...['/favicon.ico', '/logo.png'].map((source) => ({ source, destination: '/icon1.png' })),
				{ source: '/apple-touch-icon:rest(-precomposed)?.png', destination: '/apple-icon' },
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
			...DISCOVERY_LINKS,
			...shared,
		];
	},
};

export default config;
