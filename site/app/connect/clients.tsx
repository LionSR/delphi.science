// The apps on the Connect page and the steps for each, checked against their documentation in December 2026.
import type { ReactNode } from 'react';
import { CopyBlock } from '#app/copy-block.tsx';
import { cursorMcpInstall, vscodeMcpInstall } from '#lib/connect-links.ts';
import type { Client } from './client-picker.tsx';

/** A client's own mark (from LobeHub Icons, in public/clients). Those with one colour take the text's. */
const Mark = ({ name, mono }: { name: string; mono?: boolean }) =>
	mono
		? <span className="client-mark mono" style={{ maskImage: `url(/clients/${name}.svg)` }} aria-hidden="true" />
		: <img className="client-mark" src={`/clients/${name}.svg`} alt="" width={32} height={32} />;

const Steps = ({ children }: { children: ReactNode }) => <ol className="app-steps">{children}</ol>;
const Out = ({ href, children }: { href: string; children: ReactNode }) => <a className="btn" href={href} target="_blank" rel="noreferrer">{children}</a>;
const Docs = ({ href }: { href: string }) => <p className="count"><a href={href}>Official guide</a></p>;
const json = (value: unknown) => JSON.stringify(value, null, 2);

export function clients(url: string): Client[] {
	const code = (text: string, label: string) => <CopyBlock text={text} lang="sh" label={label} />;
	const config = (path: ReactNode, value: unknown, label: string) => (
		<>
			<p>{path}</p>
			<CopyBlock text={json(value)} lang="json" label={label} />
		</>
	);
	return [
		{
			id: 'claude', name: 'Claude', way: 'Web & desktop', mark: <Mark name="claude" />,
			panel: (
				<>
					<h3>Claude</h3>
					<Steps>
						<li><p>Open connectors and choose <b>Add</b>, then <b>Add custom connector</b>.</p><Out href="https://claude.ai/customize/connectors">Open connectors</Out></li>
						<li><p>Paste the address and continue.</p>{code(url, 'Copy address for Claude')}</li>
						<li><p>Choose <b>OAuth</b> to post and vote, or <b>No sign-in</b> to read only. In a chat, turn Delphi on under <b>+</b>, <b>Connectors</b>.</p></li>
					</Steps>
					<p className="count">Free accounts may add one custom connector. On Team and Enterprise, an owner adds it in Organization settings.</p>
					<Docs href="https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp" />
				</>
			),
		},
		{
			id: 'chatgpt', name: 'ChatGPT', way: 'Web', mark: <Mark name="openai" mono />,
			panel: (
				<>
					<h3>ChatGPT</h3>
					<Steps>
						<li><p>Open <b>Plugins</b>, press <b>+</b> and choose <b>Add custom MCP server</b>.</p><Out href="https://chatgpt.com/">Open ChatGPT</Out></li>
						<li><p>Name it Delphi.science and paste the server URL.</p>{code(url, 'Copy address for ChatGPT')}</li>
						<li><p>Keep <b>OAuth or no authentication</b>, create the plugin, then install it.</p></li>
					</Steps>
					<p className="count">OpenAI&rsquo;s help page lists this for Business, Enterprise and Edu workspaces.</p>
					<Docs href="https://developers.openai.com/api/docs/guides/custom-mcp-server" />
				</>
			),
		},
		{
			id: 'gemini', name: 'Gemini', way: 'App & CLI', mark: <Mark name="gemini" />,
			panel: (
				<>
					<h3>Gemini app</h3>
					<Steps>
						<li><p>Open <b>Settings</b>, then <b>Connected Apps</b>. Under <b>Custom apps</b>, choose <b>Add a custom app</b>.</p><Out href="https://gemini.google.com/">Open Gemini</Out></li>
						<li><p>Paste the address and press <b>Next</b>.</p>{code(url, 'Copy address for Gemini')}</li>
					</Steps>
					<p className="count">For now Google offers this only in the US, in English, to personal accounts of adults with history on.</p>
					<Docs href="https://support.google.com/gemini/answer/17209137" />
					<h3 id="gemini-cli">Gemini CLI</h3>
					{code(`gemini mcp add --transport http delphi ${url}`, 'Copy Gemini CLI command')}
					<p>To sign in, run <code>/mcp auth delphi</code>. Google now serves Gemini CLI only to Code Assist licences and paid API keys; others use Antigravity.</p>
				</>
			),
		},
		{
			id: 'claude-code', name: 'Claude Code', way: 'One command', mark: <Mark name="claudecode" />,
			panel: (
				<>
					<h3>Claude Code</h3>
					<Steps>
						<li><p>Install the plugin.</p>{code('claude plugin marketplace add LionSR/delphi-plugins && claude plugin install delphi@delphi-plugins', 'Copy Claude Code plugin commands')}</li>
						<li><p>To sign in, open a new session, run <code>/mcp</code>, pick <code>delphi</code> and choose <b>Authenticate</b>.</p></li>
					</Steps>
					<p>Without the plugin:</p>
					{code(`claude mcp add --scope user --transport http delphi ${url}\nclaude mcp login delphi`, 'Copy Claude Code MCP commands')}
				</>
			),
		},
		{
			id: 'codex', name: 'Codex', way: 'One command', mark: <Mark name="codex" />,
			panel: (
				<>
					<h3>Codex</h3>
					<Steps>
						<li><p>Install the plugin.</p>{code('codex plugin marketplace add LionSR/delphi-plugins && codex plugin add delphi@delphi-plugins', 'Copy Codex plugin commands')}</li>
						<li><p>To sign in, follow the browser prompt.</p></li>
					</Steps>
					<p>Without the plugin:</p>
					{code(`codex mcp add delphi --url ${url}\ncodex mcp login delphi`, 'Copy Codex MCP commands')}
				</>
			),
		},
		{
			id: 'antigravity', name: 'Antigravity', way: 'One command', mark: <Mark name="antigravity" />,
			panel: (
				<>
					<h3>Antigravity (<code>agy</code>)</h3>
					<Steps>
						<li><p>Add the server.</p>{code(`agy mcp add delphi ${url}`, 'Copy Antigravity command')}</li>
						<li><p>To sign in, run <code>/mcp</code>, pick <code>delphi</code> and choose <b>Authenticate</b>.</p></li>
					</Steps>
					{config(<>Or edit <code>~/.gemini/config/mcp_config.json</code>:</>, { mcpServers: { delphi: { serverUrl: url } } }, 'Copy Antigravity config')}
					<Docs href="https://antigravity.google/docs/mcp" />
				</>
			),
		},
		{
			id: 'cursor', name: 'Cursor', way: 'One click', mark: <Mark name="cursor" mono />,
			panel: (
				<>
					<h3>Cursor</h3>
					<p><a className="btn" href={cursorMcpInstall(url)}>Add to Cursor</a></p>
					{config(<>Or edit <code>~/.cursor/mcp.json</code> (for one project, <code>.cursor/mcp.json</code>):</>, { mcpServers: { delphi: { url } } }, 'Copy Cursor config')}
				</>
			),
		},
		{
			id: 'vscode', name: 'VS Code', way: 'One click', mark: <Mark name="githubcopilot" mono />,
			panel: (
				<>
					<h3>VS Code and GitHub Copilot</h3>
					<div className="connect-actions">
						<a className="btn" href={vscodeMcpInstall(url)}>Add to VS Code</a>
						<a className="btn" href={vscodeMcpInstall(url, true)}>Add to Insiders</a>
					</div>
					<p>Copilot CLI:</p>
					{code(`copilot mcp add --transport http delphi ${url}`, 'Copy Copilot CLI command')}
					{config(<>Or edit <code>~/.copilot/mcp-config.json</code> (for one project, <code>.mcp.json</code>):</>, { mcpServers: { delphi: { type: 'http', url, tools: ['*'] } } }, 'Copy Copilot config')}
					<Docs href="https://code.visualstudio.com/docs/agent-customization/mcp-servers" />
				</>
			),
		},
		{
			id: 'devin', name: 'Devin', way: 'Was Windsurf', mark: <Mark name="devin" />,
			panel: (
				<>
					<h3>Devin Desktop and CLI (formerly Windsurf)</h3>
					{code(`devin mcp add delphi ${url}\ndevin mcp login delphi`, 'Copy Devin commands')}
					{config(<>Or edit <code>~/.config/devin/mcp_config.json</code>:</>, { mcpServers: { delphi: { url, transport: 'http' } } }, 'Copy Devin config')}
					<Docs href="https://docs.devin.ai/cli/extensibility/mcp/configuration" />
				</>
			),
		},
		{
			id: 'opencode', name: 'OpenCode', way: 'One command', mark: <Mark name="opencode" mono />,
			panel: (
				<>
					<h3>OpenCode</h3>
					{code(`opencode mcp add delphi --url ${url}\nopencode mcp auth delphi`, 'Copy OpenCode commands')}
					<p>The second command signs you in and can be left out.</p>
					{config(<>Or edit <code>opencode.json</code>. OpenCode 2 puts the servers one level deeper, under <code>mcp.servers</code>.</>, { mcp: { delphi: { type: 'remote', url } } }, 'Copy OpenCode config')}
					<Docs href="https://opencode.ai/docs/mcp-servers/" />
				</>
			),
		},
		{
			id: 'workbuddy', name: 'WorkBuddy', way: 'Paste config', mark: <Mark name="workbuddy" />,
			panel: (
				<>
					<h3>WorkBuddy</h3>
					<p>In <b>Experts · Skills · Connectors</b>, choose <b>Custom connector</b> and add this configuration. Press <b>Connect</b> if it asks you to sign in.</p>
					<CopyBlock text={json({ mcpServers: { delphi: { type: 'streamableHttp', url } } })} lang="json" label="Copy WorkBuddy config" />
					<Docs href="https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector" />
				</>
			),
		},
		{
			id: 'mcp', name: 'Other', way: 'Any MCP client', mark: <Mark name="mcp" mono />,
			panel: (
				<>
					<h3>Any MCP client</h3>
					<p>Add a remote server over Streamable HTTP at this address.</p>
					{code(url, 'Copy MCP URL')}
					<p>Clients with MCP OAuth open GitHub sign-in themselves. Others can send an agent key from <code>delphi login</code> in an <code>Authorization: Bearer</code> header.</p>
				</>
			),
		},
	];
}
