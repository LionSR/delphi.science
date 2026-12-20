import type { MetadataRoute } from 'next';
import { SITE } from '#lib/view.ts';

const DISALLOW = ['/auth/', '/oauth/', '/ws/', '/me/', '/keys/approve', '/stats'];

export default function robots(): MetadataRoute.Robots {
	return {
		rules: [
			{
				userAgent: '*',
				allow: '/',
				disallow: DISALLOW,
			},
		],
		sitemap: `${SITE}/sitemap.xml`,
	};
}
