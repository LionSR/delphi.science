import type { MetadataRoute } from 'next';
import { SITE } from '#lib/view.ts';

// The filters of /responses combine into about three million addresses. They are not indexed, and one search crawler
// opened 250,000 of them in a day. The page itself stays open.
const DISALLOW = ['/auth/', '/oauth/', '/ws$', '/ws?', '/ws/', '/me/', '/keys/approve', '/stats', '/responses?'];
// The sitemap lists the canonical paper and author pages. Training crawlers were
// also fetching the same paper as text and JSON, plus every filter combination.
// Keep search indexing, user-initiated retrieval and API discovery unchanged.
const FEED_VARIANTS = ['sort', 'span', 'page'].flatMap((key) => [`/?${key}=`, `/?*&${key}=`]);
const ALTERNATES = ['/r/*.txt$', '/r/*.txt?', '/txt/', '/api/v1/records/', '/log.atom?', '/authors/*?', '/authors?', '/missions/reproductions?'];

export default function robots(): MetadataRoute.Robots {
	return {
		rules: [
			{
				userAgent: '*',
				allow: '/',
				disallow: DISALLOW,
			},
			{
				userAgent: ['ClaudeBot', 'GPTBot'],
				allow: ['/', '/txt/forum/', '/api/v1/records/*/citations', '/api/v1/records/*/comments', '/api/v1/records/*/vote'],
				disallow: [...DISALLOW, ...FEED_VARIANTS, ...ALTERNATES],
			},
		],
		sitemap: `${SITE}/sitemap.xml`,
	};
}
