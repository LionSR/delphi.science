// Next.js Proxy: adds RFC 8288 agent/API discovery Link headers on public HTML pages and supports
// explicit Accept content negotiation (text/markdown, text/plain, application/json) for AI agents.
import { NextResponse, type NextRequest } from 'next/server';
import { negotiateFormat, resolvePublicRoute } from '#lib/content-negotiation.ts';

function appendVaryAccept(headers: Headers) {
	const existing = headers.get('vary');
	if (!existing) headers.set('Vary', 'Accept');
	else if (!existing.split(',').some((v) => v.trim().toLowerCase() === 'accept')) headers.set('Vary', `${existing}, Accept`);
}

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
	const route = resolvePublicRoute(pathname, search);
	const format = navigation ? 'html' : negotiateFormat(request.headers.get('accept'));
	const target = format === 'text' ? route.text : format === 'json' ? route.json : undefined;

	const res = target ? NextResponse.rewrite(new URL(target, request.url)) : NextResponse.next();
	res.headers.set('Link', route.links.join(', '));
	if (route.text || route.json) appendVaryAccept(res.headers);
	return res;
}

// Match before Next strips internal navigation headers in Proxy. Skip
// content negotiation and discovery work for React Server Component requests.
export const config = {
	matcher: [
		{
			source: '/',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/:page(ai-papers|about|connect|forum|missions|moderation|p2p|privacy|problems|prompts|reproduce|submit|support|terms|ws)',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/missions/:slug',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/authors/:path*',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/forum/:id(\\d+)',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/r/:prefix/:suffix',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/r/:prefix/:suffix/references',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
		{
			source: '/u/:login',
			missing: [
				{ type: 'header', key: 'rsc' },
				{ type: 'query', key: '_rsc' },
			],
		},
	],
};
