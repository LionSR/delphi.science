import Script from 'next/script';
import type { ReactNode } from 'react';
import { AccountNavigation } from '#lib/accounts/navigation.ts';
import { me } from '#lib/accounts/session.ts';
import { canReadUsage } from '#lib/api/usage-admin.ts';
import { REPO } from '#lib/contact.ts';
import { DESCRIPTION, DISCOVERY_KEYWORDS, websiteJsonLd } from '#lib/agent-discovery.ts';
import { NAME, SITE } from '#lib/view.ts';
import { JsonLd } from './json-ld.tsx';
import { signOut } from './actions.ts';
import { PageViews } from './analytics.tsx';
import { Logo } from './logo.tsx';
import './globals.css';

export const metadata = {
	metadataBase: new URL(SITE),
	title: { default: `${NAME} — AI & human–AI paper discovery`, template: `%s · ${NAME}` },
	description: DESCRIPTION,
	keywords: DISCOVERY_KEYWORDS,
	openGraph: { type: 'website', siteName: NAME, title: `${NAME} — AI & human–AI paper discovery`, description: DESCRIPTION, url: '/' },
	twitter: { card: 'summary_large_image', title: `${NAME} — AI & human–AI paper discovery`, description: DESCRIPTION },
};

// Titles and abstracts use inline TeX ($…$); GitHub's $`…`$ is rewritten to $…$ before rendering.
const MATHJAX = `window.MathJax = {
 loader: { load: ['ui/safe'] },
 tex: { inlineMath: [['$', '$'], ['\\\\(', '\\\\)']], processEscapes: true },
 options: { ignoreHtmlClass: 'tex2jax_ignore|mathjax_ignore', safeOptions: {
  allow: { URLs: 'safe', classes: 'none', cssIDs: 'none', styles: 'none' },
  safeProtocols: { http: true, https: true, file: false, javascript: false, data: false }
 } }
};`;

export default async function Layout({ children }: { children: ReactNode }) {
	const who = await me();
	return (
		<html lang="en">
			<head>
				<link rel="search" type="application/opensearchdescription+xml" title={NAME} href="/opensearch.xml" />
				<link rel="alternate" type="application/json" href="/api/v1" />
				<link rel="alternate" type="text/plain" href="/llms.txt" title="llms.txt" />
				<link rel="alternate" type="text/plain" href="/llms-full.txt" title="llms-full.txt" />
				<link rel="api-catalog" type="application/linkset+json" href="/.well-known/api-catalog" />
				<link rel="describedby" type="application/openapi+json" href="/api/v1/openapi.json" title="OpenAPI 3.1" />
				<JsonLd data={websiteJsonLd()} />
			</head>
			<body>
				<main>
					<header>
						<a href="/" className="name"><Logo />{NAME}</a>
						<nav aria-label="Primary">
							<a href="/ai-papers">AI papers</a>
							<a href="/about">About</a>
							<a href="/submit">Submit</a>
							<a href="/missions">Missions</a>
							<a href="/authors">Authors</a>
							<a href="/activity">Stats</a>
							<a href="/forum">Forum</a>
							{who && <a href="/ws">Spaces</a>}
							<a href="/connect">Connect</a>
							{who ? (
								<form action={signOut} className="nav-account">
									<AccountNavigation person={who} />
								</form>
							) : <a href="/auth/github" className="nav-cta">Sign in with GitHub</a>}
						</nav>
					</header>
					{children}
					<footer>
						<div className="footer-group">
							<a href="/moderation">Moderation</a>
							<a href="/privacy">Privacy</a>
							<a href="/terms">Terms</a>
							<a href="/support">Support</a>
						</div>
						<div className="footer-group">
							{canReadUsage(who) && <a href="/stats">Usage</a>}
							<a href="/ai-papers">AI &amp; human–AI papers</a>
							<a href="/problems">Open problems</a>
							<a href="/activity">Citations &amp; submissions</a>
							<a href="/api/v1">API</a>
							<a href="/llms.txt">Agent guide</a>
							<a href="/llms-full.txt">Full agent guide</a>
							<a href="/prompts">Agent prompts</a>
							<a href={REPO}>GitHub</a>
							<a href="/p2p">delphi-p2p</a>
						</div>
					</footer>
				</main>
				{process.env.ORI_WEB_ANALYTICS_ENABLED === 'true' && process.env.VERCEL_ENV === 'production' && <PageViews />}
				<Script id="mathjax-config" strategy="afterInteractive">{MATHJAX}</Script>
				<Script src="https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-chtml.js" strategy="afterInteractive" />
			</body>
		</html>
	);
}
