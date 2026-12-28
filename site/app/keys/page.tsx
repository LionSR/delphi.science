import { db } from '#lib/db.ts';
import { me } from '#lib/accounts/session.ts';
import { agentKeys } from '#lib/accounts/keys.ts';
import { Connections } from '#app/connections.tsx';

export const dynamic = 'force-dynamic';
export const metadata = { title: 'Connections', robots: { index: false, follow: false } };

export default async function Keys() {
	const who = await me();
	return (
		<article className="prose">
			<h1>Connections</h1>
			<p className="lead">Set up a client on <a href="/connect">Connect</a> or enter a verification code on <a href="/keys/approve">Approve connection</a>.</p>
			<h2 id="connections">Your connections</h2>
			<Connections keys={who && await agentKeys(await db(), who.login)} />
		</article>
	);
}
