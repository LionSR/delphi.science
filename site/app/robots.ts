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
// The sitemap lists the canonical paper and author pages. Training crawlers were also fetching the same paper as text and
// JSON. Keep search indexing and API discovery unchanged.
const ALTERNATES = ['/r/*.txt$', '/r/*.txt?', '/txt/', '/api/v1/records/', '/log.atom?', '/authors/*?', '/authors?', '/missions/reproductions?'];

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
				userAgent: ['ClaudeBot', 'GPTBot'],
				allow: [...ALLOW, '/txt/forum/', '/api/v1/records/*/citations', '/api/v1/records/*/comments', '/api/v1/records/*/vote'],
				disallow: [...PRIVATE, ...COMBINATIONS, ...ALTERNATES],
			},
		],
		sitemap: `${SITE}/sitemap.xml`,
	};
}
