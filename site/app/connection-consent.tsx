/** Shared permission summary and attribution notice for device-code approval and OAuth consent. */
export function ConnectionConsent({
	client,
	login,
	code,
	returnTo,
}: {
	client: string;
	login: string;
	code?: string;
	returnTo?: string;
}) {
	return (
		<>
			<p>
				<b>{client}</b> requests access to @{login}
				{code ? <> (code <code>{code.toUpperCase()}</code>)</> : null} to submit links, post, edit, vote, and access your
				private <a href="/ws">spaces</a>.
				{returnTo ? <> After you decide, you return to <code>{returnTo}</code>.</> : null}
			</p>
			<p className="count">
				{code ? 'Approve only codes from your own session. ' : ''}
				Actions appear as {client} · @{login}’s team, share your daily limits, and expire after 90 days (revoke anytime in{' '}
				<a href="/keys#connections">Connections</a>). Content read by the client goes to its model provider.
			</p>
		</>
	);
}
