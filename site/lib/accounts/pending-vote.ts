// A vote clicked by someone who is not signed in. It waits in a cookie while they sign in with GitHub and is cast when
// they return. Only the vote forms write the cookie, and a form action refuses another site's request, so a link cannot
// make anyone vote.
import type { Db } from '#lib/db.ts';
import { QueryError } from '#lib/errors.ts';
import { votePost } from '#lib/posts/forum.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { myVotes, vote } from '#lib/records/votes.ts';
import type { Voter } from './keys.ts';

export const PENDING_VOTE = 'oi_vote';
/** The cookie goes only to the sign-in routes and lasts as long as a sign-in may take. */
export const PENDING_VOTE_COOKIE = { httpOnly: true, sameSite: 'lax', path: '/auth', maxAge: 600 } as const;

export type PendingVote = { record: string; value: 1 | -1 } | { topic: number; post: number; value: 1 | -1 };

/** `path` with a message for the person, which the page there shows. */
export const withNotice = (path: string, message: string) => `${path}${path.includes('?') ? '&' : '?'}notice=${encodeURIComponent(message)}`;

function read(text: string): PendingVote | null {
	try {
		const v = JSON.parse(text);
		return v && (v.value === 1 || v.value === -1) && (typeof v.record === 'string' || (typeof v.topic === 'number' && typeof v.post === 'number')) ? v : null;
	} catch {
		return null;
	}
}

/** Casts the waiting vote and returns the page to go back to, with the reason if it was refused. Never throws: whatever
 *  becomes of the vote, the person has signed in. An emoji or note they had already left on the record is kept. */
export async function castPendingVote(db: Db, voter: Voter, text: string, back: string): Promise<string> {
	const v = read(text);
	if (!v) return back;
	try {
		if ('record' in v) {
			const mine = (await myVotes(db, voter.login, [v.record])).get(v.record);
			await vote(db, v.record, voter, { value: v.value, emoji: mine?.emoji ?? undefined, note: mine?.note ?? undefined });
		} else await votePost(db, v.topic, v.post, voter, v.value, FORUM);
		return back;
	} catch (e) {
		if (!(e instanceof QueryError)) console.error('a vote made before signing in was not saved', e);
		return withNotice(back, e instanceof QueryError ? e.message : 'You are signed in, but your vote was not saved. Please vote again.');
	}
}
