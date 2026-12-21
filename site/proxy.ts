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
	const route = resolvePublicRoute(pathname, search);
	const format = request.headers.get('rsc') === '1' ? 'html' : negotiateFormat(request.headers.get('accept'));
	const target = format === 'text' ? route.text : format === 'json' ? route.json : undefined;

	const res = target ? NextResponse.rewrite(new URL(target, request.url)) : NextResponse.next();
	res.headers.set('Link', route.links.join(', '));
	if (route.text || route.json) appendVaryAccept(res.headers);
	return res;
}

export const config = {
	matcher: [
		'/',
		'/ai-papers',
		'/about',
		'/authors/:path*',
		'/connect',
		'/forum',
		'/forum/:id(\\d+)',
		'/missions',
		'/moderation',
		'/p2p',
		'/privacy',
		'/problems',
		'/prompts',
		'/r/:prefix/:suffix',
		'/submit',
		'/support',
		'/terms',
		'/u/:login',
	],
};
