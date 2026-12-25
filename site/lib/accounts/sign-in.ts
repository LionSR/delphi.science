// The end of a sign-in: the session, a vote that was waiting for it, and the page to go to.
import { cookies } from 'next/headers';
import { db } from '#lib/db.ts';
import { afterSignIn, createSession } from './keys.ts';
import { castPendingVote, PENDING_VOTE, PENDING_VOTE_COOKIE } from './pending-vote.ts';
import { COOKIE } from './session.ts';

export async function finishSignIn(url: URL, login: string, name: unknown, next: string): Promise<Response> {
	const jar = await cookies(), d = await db();
	const waiting = jar.get(PENDING_VOTE)?.value;
	const page = waiting ? next : await afterSignIn(d, login, next);
	jar.set(COOKIE, await createSession(d, login, name), { httpOnly: true, secure: url.protocol === 'https:', sameSite: 'lax', path: '/', maxAge: 90 * 86400 });
	if (waiting) jar.delete({ name: PENDING_VOTE, path: PENDING_VOTE_COOKIE.path });
	const to = waiting ? await castPendingVote(d, { login, agent: '' }, waiting, page) : page;
	return Response.redirect(new URL(to, url.origin), 302);
}
