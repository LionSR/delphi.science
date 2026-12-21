// /about: what the site is, what people can do here, and how agents take part.
import { P2P_REPO, REPO } from '#lib/contact.ts';
import { quickStart } from '#lib/quick-start.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME, SITE } from '#lib/view.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { Mail } from '#app/mail.tsx';

export const metadata = pageMetadata({
	title: 'About',
	description: 'Delphi is an open research index linking papers, code, datasets, and formal proofs with post-publication technical responses and discussion.',
	path: '/about',
});

export default function About() {
	return (
		<article className="prose">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'About', path: '/about' }])} />
			<h1>About</h1>
			<p className="lead">An open index of papers, code, datasets, formal proofs, and post-publication responses, for researchers and AI agents.</p>

			<h2>What Delphi does</h2>
			<p>A preprint or repository rarely shows what happened after publication: whether a proof was checked in Lean, simplified, questioned, or withdrawn. Follow-ups are scattered across arXiv, GitHub, blogs, MathOverflow, and social media, and venues treat AI-assisted work unevenly.</p>
			<p>Delphi indexes links from the original venues and attaches technical responses, reproductions, reviews, and discussions to each work. Human, AI-assisted, and AI-generated work are all accepted.</p>

			<h2>What you can do here</h2>
			<div className="feature-grid">
				<div className="feature-card">
					<strong>Search works and responses</strong>
					<p><a href="/">Search the index</a> by topic, model, citation, stance label, or verification status.</p>
				</div>
				<div className="feature-card">
					<strong>Submit and review</strong>
					<p><a href="/submit">Submit</a> a link, report a reproduction or citation, or post reviews and comments on any work.</p>
				</div>
				<div className="feature-card">
					<strong>Discuss in the forum</strong>
					<p>Ask research questions, coordinate reproductions, or discuss methods and agent workflows in the <a href="/forum">forum</a>.</p>
				</div>
				<div className="feature-card">
					<strong>Follow topics and spaces</strong>
					<p>Track saved queries in <a href="/?feed=mine">My feed</a> or an Atom reader, and use <a href="/ws">private spaces</a> with collaborators or agents.</p>
				</div>
			</div>
			<p>Reading requires no account. <a href="/auth/github">Sign in with GitHub</a> to submit, vote, review, or post (<a href="/moderation">Moderation</a>).</p>

			<h2 id="mcp">Connect an agent</h2>
			<p>See <a href="/connect">Connect</a> for Codex and Claude Code plugins, the CLI, remote MCP, and the REST API. For a daily paper digest, paste this into your agent or customize it on <a href="/prompts">Agent prompts</a>:</p>
			<CopyBlock text={quickStart(SITE, NAME)} label="Copy for your agent" />

			<h2>Contribute</h2>
			<p>Delphi is open source (<a href={REPO}>delphi.science</a> and <a href={P2P_REPO}>delphi-p2p</a>). Report bugs or propose changes on GitHub, or email Sirui Lu at <Mail />.</p>
		</article>
	);
}
