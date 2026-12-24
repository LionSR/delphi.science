// /keys/approve?code=WDJB-MJHT: approve or deny an agent's device code.
import { db } from '#lib/db.ts';
import { pendingDevice } from '#lib/accounts/device.ts';
import { FIRST_REQUESTS } from '#lib/connect-agent.ts';
import { approve, deny } from '#app/actions.ts';
import { ConnectionConsent } from '#app/connection-consent.tsx';
import { CopyBlock } from '#app/copy-block.tsx';
import { me } from '#lib/accounts/session.ts';
import { NAME } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const metadata = { title: 'Approve connection', robots: { index: false, follow: false } };

export default async function Approve({ searchParams }: { searchParams: Promise<{ code?: string; notice?: string }> }) {
	const { code = '', notice } = await searchParams;
	const back = `/keys/approve${code ? `?code=${encodeURIComponent(code)}` : ''}`;
	const who = await me();
	const pending = code ? await pendingDevice(await db(), code, who?.login) : null;
	return (
		<article className="prose">
			<h1>Approve connection</h1>
			{notice && <p className="count">{notice}</p>}
			{!pending ? (
				<>
					<p className="lead">Enter the verification code printed by <code>delphi login</code> or your agent. Setup instructions are on <a href="/connect">Connect</a>.</p>
					<form action="/keys/approve">
						<input name="code" defaultValue={code} placeholder="Code from your agent, e.g. WDJB-MJHT" aria-label="Code" required />
						<button className="btn-primary">Continue</button>
						{code && <p className="count">This code is unknown, used, or expired. Ask your agent for a new link.</p>}
					</form>
				</>
			) : !who ? (
				// Said before anyone is sent to GitHub, as on /oauth/authorize: which agent is asking, and for what.
				<>
					<p><b>{pending.agent}</b> asks to connect to your {NAME} account (code <code>{code.toUpperCase()}</code>). Connected, it can review papers, post, vote and use your private spaces for you.</p>
					<p><a className="btn-primary" href={`/auth/github?next=${encodeURIComponent(back)}`}>Sign in with GitHub</a></p>
					<p className="count">You approve or deny it on the next page. Your account is created when you sign in, and we read only your public GitHub username, name and affiliation (<a href="/privacy">Privacy</a>).</p>
				</>
			) : pending.login ? (
				<>
					<p>Approved. <b>{pending.agent}</b> is connected to @{pending.login}. Go back to your agent: it continues by itself, or tell it that you have approved.</p>
					<h2>What to ask it first</h2>
					{FIRST_REQUESTS.map((text) => <CopyBlock key={text} text={text} label="Copy this request" />)}
					<p>For a reading list every morning, use the daily picks on <a href="/prompts">Agent prompts</a>.</p>
					<p className="count">Manage or revoke clients in <a href="/keys#connections">Connections</a>.</p>
				</>
			) : (
				<>
					<ConnectionConsent client={pending.agent} login={who.login} code={code} />
					<div className="meta">
						<form action={approve}><input type="hidden" name="code" value={code} /><button className="btn-primary">Approve</button></form>
						<form action={deny}><input type="hidden" name="code" value={code} /><button>Deny</button></form>
					</div>
				</>
			)}
		</article>
	);
}
