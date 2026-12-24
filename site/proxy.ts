// Next.js Proxy: answers a public page's address with its text or JSON form when an agent's Accept header asks for one,
// and sends an anonymous visit to Spaces straight to sign-in.
import { NextResponse, type NextRequest } from 'next/server';
import { negotiateFormat, resolvePublicRoute } from '#lib/content-negotiation.ts';

export function proxy(request: NextRequest) {
	if (request.method !== 'GET' && request.method !== 'HEAD') return NextResponse.next();

	const { pathname, search } = request.nextUrl;
	const navigation = request.headers.has('rsc') || request.nextUrl.searchParams.has('_rsc');
	// A bare, anonymous Spaces link always goes to sign-in. Skip generating the
	// page layout for the redirect. Sessions and prefilled forms stay with /ws.
	if (pathname === '/ws') {
		if (navigation || search || request.headers.has('cookie') || request.headers.has('authorization')) return NextResponse.next();
		return NextResponse.redirect(new URL('/auth/github?next=%2Fws', request.url), {
			headers: { 'Cache-Control': 'private, no-store' },
		});
	}
	const format = navigation ? 'html' : negotiateFormat(request.headers.get('accept'));
	if (format === 'html') return NextResponse.next();
	const target = resolvePublicRoute(pathname, search)[format];
	return target ? NextResponse.rewrite(new URL(target, request.url), { headers: { Vary: 'Accept' } }) : NextResponse.next();
}

// Every run is a function invocation of its own, before the page's. Browsers and crawlers ask for HTML, so run only when
// Accept names another format we have. Next reads this object without running the module, so each entry is spelled out.
export const config = {
	matcher: [
		{
			source: '/',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/:page(ai-papers|authors|missions|problems|prompts)',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/missions/:slug/:repo?',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/authors/:name',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/forum/:id(\\d+)',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/r/:prefix/:suffix',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/r/:prefix/:suffix/references',
			has: [{ type: 'header', key: 'accept', value: '.*(?:text/markdown|text/plain|application/json).*' }],
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
		{
			source: '/ws',
			missing: [{ type: 'header', key: 'rsc' }, { type: 'query', key: '_rsc' }],
		},
	],
};
