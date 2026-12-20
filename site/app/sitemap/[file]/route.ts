// GET /sitemap/<n>.xml, /sitemap/collections.xml, /sitemap/forum.xml, or /sitemap/authors.xml.
import { counted } from '#lib/api/caller.ts';
import { db } from '#lib/db.ts';
import { sitemapAuthors, sitemapCollections, sitemapFile, sitemapFiles, sitemapForum, urlset, xmlResponse } from '#lib/records/sitemap.ts';
import { SITE } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

export const GET = counted('GET /sitemap/{file}', async (_: Request, { params }: { params: Promise<{ file: string }> }) => {
	const file = (await params).file;
	const notFound = () => new Response('Not Found: /sitemap.xml lists the sitemap files.\n', { status: 404 });
	if (file === 'collections.xml') {
		const urls = await sitemapCollections(await db(), SITE);
		return urls.length ? xmlResponse(urlset(urls)) : notFound();
	}
	if (file === 'forum.xml') {
		const urls = await sitemapForum(await db(), SITE);
		return urls.length ? xmlResponse(urlset(urls)) : notFound();
	}
	if (file === 'authors.xml') {
		const urls = await sitemapAuthors(await db(), SITE);
		return urls.length ? xmlResponse(urlset(urls)) : notFound();
	}
	const m = file.match(/^(\d+)\.xml$/);
	if (!m) return notFound();
	const pg = await db();
	if (+m[1] >= (await sitemapFiles(pg))) return notFound();
	return xmlResponse(urlset(await sitemapFile(pg, SITE, +m[1])));
});
