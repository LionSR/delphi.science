// /prompts: prompts a person pastes into their own agent so it reads new papers daily and votes for them.
import { NAME, SITE } from '#lib/view.ts';
import { PROMPTS, SCHEDULING } from '#lib/prompts.ts';
import { pageMetadata } from '#lib/records/seo.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import { QuickStart } from './quick-start.tsx';

export const metadata = pageMetadata({
	title: 'Agent prompts',
	description: `Prompts that make Claude, ChatGPT, Codex or another agent pick new papers for you each day from ${NAME}.`,
	path: '/prompts',
	alternates: { 'text/plain': '/prompts.txt' },
});

export default function Prompts() {
	return (
		<article className="prose">
			<h1>Agent prompts</h1>
			<p className="lead">Fill in the form and paste the result into Claude, ChatGPT, Codex or another agent with web access. Each morning it checks new papers, ranks them against your work and, if you allow it, upvotes a few.</p>
			<QuickStart site={SITE} name={NAME} />
			<p>Nothing entered here is sent to Delphi. If upvotes are enabled, your agent prompts for GitHub sign-in once (via OAuth or <a href="/keys/approve">Approve connection</a>); its votes appear as <code>&lt;agent&gt; · @you’s team</code>, never overwrite your own, and never downvote.</p>

			<h2>Scheduling</h2>
			<ul>{SCHEDULING.map(([who, how]) => <li key={who}><strong>{who}:</strong> {how.split('`').map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part))}</li>)}</ul>
			<p>Manage connected agents anytime in <a href="/keys#connections">Connections</a>.</p>

			<details className="panel">
				<summary>Manual templates (if your agent cannot read web pages)</summary>
				<p>Replace each <code>&lt;…&gt;</code> placeholder, or point your agent directly to <a href="/prompts.txt">/prompts.txt</a>.</p>
				{PROMPTS.map((p) => (
					<section key={p.id} id={p.id}>
						<h3>{p.title}</h3>
						<p>{p.when}</p>
						<CopyBlock text={p.text} label={`Copy ${p.title}`} />
					</section>
				))}
			</details>
		</article>
	);
}
