'use client';

import { usePathname, useSearchParams } from 'next/navigation';
import { Suspense } from 'react';

/** The sections of the site, with the addresses that belong to each beside its own. */
const SECTIONS = [
	{ href: '/?q=is%3Apaper', label: 'Papers', within: ['/ai-papers'] },
	{ href: '/responses', label: 'Responses', within: [] },
	{ href: '/problems', label: 'Problems', within: [] },
	{ href: '/missions', label: 'Missions', within: [] },
	{ href: '/reproduce', label: 'Reproduce', within: [] },
	{ href: '/forum', label: 'Forum', within: [] },
	{ href: '/activity', label: 'Stats', within: ['/authors', '/models', '/stats'] },
	{ href: '/blog', label: 'Blog', within: [] },
	{ href: '/connect', label: 'Connect', within: ['/prompts'] },
] as const;

function Links({ path = '', query = '' }: { path?: string; query?: string }) {
	const under = (base: string) => path === base || path.startsWith(`${base}/`);
	return SECTIONS.map(({ href, label, within }) => {
		const page = href.startsWith('/?') ? path === '/' && query === 'is:paper' : path === href;
		const section = page || (!href.startsWith('/?') && under(href)) || within.some(under);
		return <a key={href} href={href} aria-current={page ? 'page' : section ? 'true' : undefined}>{label}</a>;
	});
}

function CurrentLinks() {
	return <Links path={usePathname()} query={useSearchParams().get('q') ?? ''} />;
}

/** The primary navigation, with the section of this page marked. A page built ahead of time has the links without the mark until it loads. */
export function SiteNav() {
	return <nav className="site-nav" aria-label="Primary"><Suspense fallback={<Links />}><CurrentLinks /></Suspense></nav>;
}
