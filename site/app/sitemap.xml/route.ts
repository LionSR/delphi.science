// GET /sitemap.xml: the sitemap index listing record slices, public forum topics, and author/organization profiles.
import { counted } from '#lib/api/caller.ts';
import { db } from '#lib/db.ts';
import { sitemapIndexEntries, sitemapIndexXml, xmlResponse } from '#lib/records/sitemap.ts';
import { SITE } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export const GET = counted('GET /sitemap.xml', async () =>
	xmlResponse(sitemapIndexXml(await sitemapIndexEntries(await db(), SITE))));
