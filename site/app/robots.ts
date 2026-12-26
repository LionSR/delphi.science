import type { MetadataRoute } from 'next';
import { SITE } from '#lib/view.ts';

const PRIVATE = ['/auth/', '/oauth/', '/ws$', '/ws?', '/ws/', '/me/', '/keys/approve', '/stats'];
// The leaderboard is public and in the sitemap. The rest of /stats is for administrators, or a copy of another page.
const ALLOW = ['/', '/stats/leaderboard$'];
// Lists whose filters combine into millions of addresses, none of them indexed. On 25 December 2026 one search crawler
// opened 250,000 combinations of /responses. A single filter stays open, and the sitemap lists the ones that are indexed.
const COMBINATIONS = ['/responses?*&', ...['sort', 'span', 'page'].flatMap((key) => [`/?${key}=`, `/?*&${key}=`])];
// These open an address because a person asked for it, and Claude-User obeys this file.
const FOR_A_PERSON = ['ChatGPT-User', 'Claude-User', 'Perplexity-User'];
// The same paper again, as text, JSON, a feed, a preview picture and its reference list, and other orders of an author's
// page. The sitemap lists the paper and author pages themselves.
const COPIES = [
	'/r/*.txt$', '/r/*.txt?', '/txt/', '/api/v1/records/', '/api/v1/get/', '/log.atom?', '/r/*/*/references', '/r/*/*/opengraph-image', '/authors/*/opengraph-image',
	'/authors/*?', '/authors?', '/missions/reproductions?',
];
// Crawlers that read the site in bulk, whose makers say that they obey this file. ClaudeBot and GPTBot got the rule on 21
// December 2026 and had stopped opening copies a day later. In the 23 hours to 13:30 UTC on 26 December, all of these
// together opened about 120,000. Every other client may open them, because agents read the text and the JSON.
// Claude-SearchBot is not here: in a month it opened many copies and no paper's page, so the text may be all that Claude's
// search has read of a paper. CCBot had not come by then. It collects pages for Common Crawl, which many training sets are
// made from, so it should collect each paper once.
const BULK = [
	'ClaudeBot', 'GPTBot', 'PerplexityBot', 'meta-externalagent', 'meta-webindexer', 'ExaSearchBot', 'Amazonbot', 'Reflectionbot', 'ElevenlabsCrawler',
	'SERankingBacklinksBot', 'KakaoBot', 'CCBot',
];

export default function robots(): MetadataRoute.Robots {
	return {
		rules: [
			{
				userAgent: '*',
				allow: ALLOW,
				disallow: [...PRIVATE, ...COMBINATIONS],
			},
			{
				userAgent: FOR_A_PERSON,
				allow: ALLOW,
				disallow: PRIVATE,
			},
			{
				userAgent: BULK,
				allow: [...ALLOW, '/txt/forum/', '/api/v1/records/*/citations', '/api/v1/records/*/comments', '/api/v1/records/*/vote'],
				disallow: [...PRIVATE, ...COMBINATIONS, ...COPIES],
			},
		],
		sitemap: `${SITE}/sitemap.xml`,
	};
}
