import type { MetadataRoute } from 'next';
import { SITE } from '#lib/view.ts';

const DISALLOW = ['/auth/', '/oauth/', '/ws/', '/me/', '/keys/approve', '/stats'];
// Training crawlers can discover the works in the sitemap without following every
// permutation of sort, time span and page. Keep the homepage and curated filters open.
const FEED_VARIANTS = ['sort', 'span', 'page'].flatMap((key) => [`/?${key}=`, `/?*&${key}=`]);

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
				allow: '/',
				disallow: [...DISALLOW, ...FEED_VARIANTS],
			},
		],
		sitemap: `${SITE}/sitemap.xml`,
	};
}
