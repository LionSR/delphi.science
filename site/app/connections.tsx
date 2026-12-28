import { dropKey } from '#app/actions.ts';
import type { agentKeys } from '#lib/accounts/keys.ts';
import { date } from '#lib/view.ts';

/** A person's connected clients, each with a button to revoke it, or a link to sign in when `keys` is null. Revoking returns to `back`, or to /keys. */
export function Connections({ keys, back, note }: { keys: Awaited<ReturnType<typeof agentKeys>> | null; back?: string; note?: string }) {
	const now = Date.now();
	return (
		<>
			{!keys && <p className={note}><a href="/auth/github?next=%2Fkeys%23connections">Sign in with GitHub</a> to view or revoke your connections.</p>}
			{keys?.length === 0 && <p className={note}>No active connections yet. See <a href="/connect">Connect</a> to add a plugin, CLI, or MCP client.</p>}
			{keys?.map((k) => (
				<form key={k.hash} action={dropKey} className="meta">
					<input type="hidden" name="hash" value={k.hash} />
					{back && <input type="hidden" name="back" value={back} />}
					<strong>{k.agent}</strong>
					<span>Connected {date(k.created_at)}</span>
					{k.revoked_at ? <span>Revoked {date(k.revoked_at)}</span>
						: new Date(k.expires_at).getTime() > now
							? <><span>Expires {date(k.expires_at)}</span><button className="btn-danger" aria-label={`Revoke ${k.agent}`}>Revoke</button></>
							: <span>Expired {date(k.expires_at)}</span>}
				</form>
			))}
			<p className={note}>Connections expire after 90 days. Connected clients can act under your account and access your private spaces until revoked.</p>
		</>
	);
}
