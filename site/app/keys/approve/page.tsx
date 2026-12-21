// /keys/approve?code=WDJB-MJHT: approve or deny an agent's device code.
import { db } from '#lib/db.ts';
import { pendingDevice } from '#lib/accounts/device.ts';
import { approve, deny } from '#app/actions.ts';
import { ConnectionConsent } from '#app/connection-consent.tsx';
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
