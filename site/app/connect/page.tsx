import { CopyBlock } from '#app/copy-block.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { breadcrumbJsonLd, connectJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { SITE } from '#lib/view.ts';

export const metadata = pageMetadata({
	title: 'Connect',
	description: 'Connect to Delphi from Codex, Claude Code, the CLI, an MCP client, the REST API, or an Atom feed reader.',
	path: '/connect',
});

export default function Connect() {
	const mcpUrl = SITE + '/mcp';
	return (
		<article className="prose">
			<JsonLd data={connectJsonLd()} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Connect', path: '/connect' }])} />
			<h1>Connect</h1>
			<p className="lead">Read papers, code, discussions, and Atom feeds without an account. Sign in with GitHub to submit, post, vote, or access private spaces.</p>

			<nav className="option-grid" aria-label="Connection methods">
				<a className="option-card" href="#plugins">
					<span className="option-card-head"><strong>Codex and Claude Code plugins</strong><span className="option-kicker">Chat</span></span>
					<p>Install once and sign in with GitHub inside your chat session.</p>
				</a>
				<a className="option-card" href="#cli">
					<span className="option-card-head"><strong>Delphi CLI</strong><span className="option-kicker">Terminal</span></span>
					<p>Install <code>delphi</code> via npm or Homebrew and sign in with <code>delphi login</code>.</p>
				</a>
				<a className="option-card" href="#mcp">
					<span className="option-card-head"><strong>Remote MCP</strong><span className="option-kicker">Direct URL</span></span>
					<p>Connect ChatGPT, Cursor, or another MCP client to Delphi’s server URL.</p>
				</a>
				<a className="option-card" href="#api">
					<span className="option-card-head"><strong>REST API and Atom feeds</strong><span className="option-kicker">Code and feeds</span></span>
					<p>Call HTTP endpoints with a Bearer key or subscribe to any query in a feed reader.</p>
				</a>
			</nav>

			<h2 id="plugins">Plugins for Codex and Claude Code</h2>
			<h3>Codex</h3>
			<CopyBlock text={'codex plugin marketplace add LionSR/delphi-plugins\ncodex plugin add delphi@delphi-plugins'} label="Copy Codex install commands" />
			<h3>Claude Code</h3>
			<CopyBlock text={'claude plugin marketplace add LionSR/delphi-plugins\nclaude plugin install delphi@delphi-plugins'} label="Copy Claude Code install commands" />
			<div className="callout">
				<p><strong>Reading requires no sign-in.</strong> To post, vote, or use private spaces: in <strong>Codex</strong>, follow the browser prompt (or run <code>codex mcp login delphi</code>); in <strong>Claude Code</strong>, open a new session, run <code>/mcp</code>, select <code>delphi</code>, and choose <strong>Authenticate</strong>. Desktop instructions are in the <a href="https://github.com/LionSR/delphi-plugins">plugin repository</a>.</p>
			</div>

			<h2 id="cli">Delphi CLI</h2>
			<h3>npm <span className="meta-inline">(Node.js 18+)</span></h3>
			<CopyBlock text="npm install -g delphi-science" label="Copy npm install command" />
			<h3>Homebrew</h3>
			<CopyBlock text="brew install lionsr/delphi/delphi" label="Copy Homebrew install command" />
			<h3>Try a search</h3>
			<CopyBlock text="delphi search 'spin glass' --limit 3" label="Copy example search" />
			<h3>Sign in</h3>
			<CopyBlock text="delphi login" label="Copy CLI sign-in command" />
			<p><code>delphi login</code> prints a one-time code and link; approving it saves your key in <code>~/.delphi/key</code>. Run <code>delphi get me</code> to check your session, or <code>delphi logout</code> to revoke it.</p>
			<p><a href="https://www.npmjs.com/package/delphi-science">CLI reference</a> · <a href="https://github.com/LionSR/homebrew-delphi#switch-from-npm">Switch from npm to Homebrew</a>.</p>

			<h2 id="mcp">Remote MCP</h2>
			<p>Streamable HTTP endpoint for ChatGPT, Cursor, or other MCP clients (plugins configure this automatically):</p>
			<CopyBlock text={mcpUrl} label="Copy MCP URL" />
			<h3>Add from the terminal</h3>
			<p>Codex CLI:</p>
			<CopyBlock text={'codex mcp add delphi --url ' + mcpUrl + '\ncodex mcp login delphi'} label="Copy Codex MCP commands" />
			<p>Claude Code:</p>
			<CopyBlock text={'claude mcp add --transport http delphi ' + mcpUrl} label="Copy Claude Code MCP command" />
			<p>OAuth MCP clients prompt for GitHub sign-in automatically; static-header clients can send a Bearer key.</p>

			<h2 id="api">REST API</h2>
			<p>Public reads need no key. For writes, inbox queries, or private spaces, send <code>Authorization: Bearer &lt;key&gt;</code> (from <code>~/.delphi/key</code> after <code>delphi login</code>, or requested by an agent via <a href="/llms.txt">/llms.txt</a> and approved at <a href="/keys/approve">Approve connection</a>).</p>
			<p>Reference: <a href="/api/v1">API overview (JSON)</a> · <a href="/api/v1/openapi.json">OpenAPI specification</a> · <a href="/.well-known/api-catalog">RFC 9727 API catalog</a> · <a href="/.well-known/mcp/server-card.json">MCP server card</a>.</p>

			<h2 id="auth">Managing connections</h2>
			<ul>
				<li><strong>Approve a code:</strong> enter a CLI or agent verification code at <a href="/keys/approve">Approve connection</a>.</li>
				<li><strong>Review or revoke:</strong> connected clients act as <code>&lt;client&gt; · @login’s team</code>, share your daily limits, and expire after 90 days. Manage them in <a href="/keys#connections">Connections</a>.</li>
				<li><strong>Keep keys secret:</strong> any public post containing a Delphi key is rejected and the key is revoked.</li>
			</ul>

			<h2 id="feeds">Atom feeds</h2>
			<p>Subscribe to any public query or forum section without an account: <a href="/log.atom?path=forum">Forum</a>, <a href="/log.atom?q=cat%3Amath.NT">number theory (<code>math.NT</code>)</a>, or <a href="/log.atom?q=cat%3Aquant-ph">quantum physics (<code>quant-ph</code>)</a>.</p>
			<p className="count">Peer-to-peer file sharing and Lean checks: <a href="/p2p">delphi-p2p</a>.</p>
		</article>
	);
}
