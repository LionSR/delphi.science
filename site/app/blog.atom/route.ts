// GET /blog.atom: the blog as an Atom feed.
import { DOCUMENT } from '#lib/api/cache.ts';
import { blogAtom, POSTS } from '#lib/blog.ts';

export const GET = () => new Response(blogAtom(POSTS), { headers: { 'Content-Type': 'application/atom+xml; charset=utf-8', ...DOCUMENT } });
