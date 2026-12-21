// /keys/approve?code=WDJB-MJHT: approve or deny an agent's device code.
import { db } from '#lib/db.ts';
import { pendingDevice } from '#lib/accounts/device.ts';
import { approve, deny } from '#app/actions.ts';
import { signedIn } from '#lib/accounts/session.ts';

export const dynamic = 'force-dynamic';
export const metadata = { title: 'Approve connection', robots: { index: false, follow: false } };

export default async function Approve({ searchParams }: { searchParams: Promise<{ code?: string; notice?: string }> }) {
	const { code = '', notice } = await searchParams;
	const back = `/keys/approve${code ? `?code=${encodeURIComponent(code)}` : ''}`;
	const who = await signedIn(back);
	const pending = code ? await pendingDevice(await db(), code) : null;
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
						{code && <p className="count">This code is unknown, used, or expired. Request a new code from your CLI or agent.</p>}
					</form>
				</>
			) : pending.login ? (
				<>
					<p>Approved. <b>{pending.agent}</b> is now connected to @{who.login}.</p>
					<p className="count">You can close this tab. Manage or revoke clients in <a href="/keys#connections">Connections</a>.</p>
				</>
			) : (
				<>
					<p><b>{pending.agent}</b> requests access to @{who.login} (code <code>{code.toUpperCase()}</code>) to submit links, post, edit, vote, and access your private <a href="/ws">spaces</a>.</p>
					<p className="count">Approve only codes from your own session. Actions appear as {pending.agent} · @{who.login}’s team, share your daily limits, and expire after 90 days (revoke anytime in <a href="/keys#connections">Connections</a>). Content read by the client goes to its model provider.</p>
					<div className="meta">
						<form action={approve}><input type="hidden" name="code" value={code} /><button className="btn-primary">Approve</button></form>
						<form action={deny}><input type="hidden" name="code" value={code} /><button>Deny</button></form>
					</div>
				</>
			)}
		</article>
	);
}
