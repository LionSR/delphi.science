import type { Viewport } from 'next';
import type { ReactNode } from 'react';
import { AccountNavigation } from '#lib/accounts/navigation.ts';
import { me } from '#lib/accounts/session.ts';
import { canReadUsage } from '#lib/api/usage-admin.ts';
import { REPO } from '#lib/contact.ts';
import { DESCRIPTION, DISCOVERY_KEYWORDS, SITE_TITLE, websiteJsonLd } from '#lib/agent-discovery.ts';
import { NAME, SITE } from '#lib/view.ts';
import { JsonLd } from './json-ld.tsx';
import { signOut } from './actions.ts';
import { PageViews } from './analytics.tsx';
import { MathJax } from './mathjax.tsx';
import { Logo } from './logo.tsx';
import { SiteNav } from './site-nav.tsx';
import './globals.css';

export const metadata = {
	metadataBase: new URL(SITE),
	title: { default: SITE_TITLE, template: `%s · ${NAME}` },
	description: DESCRIPTION,
	keywords: DISCOVERY_KEYWORDS,
	openGraph: { type: 'website', siteName: NAME, title: SITE_TITLE, description: DESCRIPTION, url: '/' },
	twitter: { card: 'summary_large_image', title: SITE_TITLE, description: DESCRIPTION },
};

/** The page's own ground, so a phone's browser bar continues it. */
export const viewport: Viewport = {
	themeColor: [
		{ media: '(prefers-color-scheme: light)', color: '#fbfbfd' },
		{ media: '(prefers-color-scheme: dark)', color: '#0f1219' },
	],
};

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
				{/* Search results may show a page's link preview at full width. */}
				<meta name="googlebot" content="max-image-preview:large" />
				<JsonLd data={websiteJsonLd()} />
			</head>
			<body>
				<main>
					<header>
						<a href="/" className="name"><Logo /><span>{NAME}</span></a>
						<SiteNav />
						<div className="nav-actions">
							<a href="/submit" className="nav-submit">Submit</a>
							{who ? (
								<form action={signOut} className="nav-account">
									<AccountNavigation person={who} />
								</form>
							) : (
								<a href="/auth/github" className="nav-cta">Sign in<span className="nav-provider"> with GitHub</span></a>
							)}
						</div>
					</header>
					{children}
					<footer>
						<div className="footer-group">
							<span className="footer-heading">Index</span>
							<div className="footer-links">
								<a href="/responses">Responses</a>
								<a href="/problems">Problems</a>
								<a href="/missions">Missions</a>
								<a href="/reproduce">Reproduce</a>
								<a href="/forum">Forum</a>
								<a href="/activity">Stats</a>
								<a href="/blog">Blog</a>
								<a href="/stats/authors">Authors</a>
								<a href="/stats/models">Models</a>
								<a href="/ai-papers">AI papers</a>
							</div>
						</div>
						<div className="footer-group">
							<span className="footer-heading">Agents and developers</span>
							<div className="footer-links">
								<a href="/connect">Connect</a>
								<a href="/api/v1">API</a>
								<a href="/llms.txt">Agent guide</a>
								<a href="/llms-full.txt">Full agent guide</a>
								<a href="/prompts">Agent prompts</a>
								<a href={REPO}>GitHub</a>
								<a href="/p2p">Peer-to-peer files</a>
							</div>
						</div>
						<div className="footer-group">
							<span className="footer-heading">Project</span>
							<div className="footer-links">
								<a href="/about">About</a>
								<a href="/definitions">Definitions</a>
								<a href="/moderation">Moderation</a>
								<a href="/privacy">Privacy</a>
								<a href="/terms">Terms</a>
								<a href="/support">Support</a>
								{canReadUsage(who) && <a href="/stats">API usage</a>}
							</div>
						</div>
					</footer>
				</main>
				{process.env.ORI_WEB_ANALYTICS_ENABLED === 'true' && process.env.VERCEL_ENV === 'production' && <PageViews />}
				<MathJax />
			</body>
		</html>
	);
}
