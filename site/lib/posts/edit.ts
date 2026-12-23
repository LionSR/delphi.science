// Editing a post: moderate the new body, then save it if the revision (xmin) is unchanged. A post in a private space
// is found only by a member of it, and is neither moderated nor linked to the records it names (comments.ts).
import { linkMentions, moderationPlace } from './comments.ts';
import { screen, type Moderator, type Post as ModeratedPost } from '#lib/moderation/moderate.ts';
import { EditError, NotFoundError, QueryError } from '#lib/errors.ts';
import type { Db } from '#lib/db.ts';
import { refuseKeys, type Voter } from '#lib/accounts/keys.ts';
import { MAX_BODY, MAX_BODY_SHOWN } from './limits.ts';
import { checkReview } from './review.ts';
import { MODERATE_PRIVATE_SPACES } from './spaces.ts';
import { POST_READABLE, READABLE } from './visibility.ts';

type Stored = {
	id: number; voter: string; agent: string; body: string; revision: string; record_id: string | null; record: unknown;
	topic_id: number | null; parent_id: number | null; review: boolean; question_id: number | null; title: string;
	/** The topic's space; null on a record. `open`: that space is public. */
	space: string | null; open: boolean | null; section: string | null;
};

const bodyOf = async (db: Db, id: number) =>
	(await db.query<{ body: string }>('SELECT body FROM open_index.comments WHERE id=$1', [id])).rows[0]?.body;

export async function editPost(db: Db, id: number, who: Voter, input: { body: string; revision: string }, moderate?: Moderator) {
	if (!Number.isSafeInteger(id) || id < 1) throw new NotFoundError('no post with this id', 'Use a post id from its thread.');
	const body = typeof input.body === 'string' ? input.body.trim() : '';
	if (!body || body.length > MAX_BODY || typeof input.revision !== 'string' || !/^\d+$/.test(input.revision)) {
		throw new QueryError(`Send a body of 1–${MAX_BODY_SHOWN} characters and its revision.`, 'Reload the thread to read the current revision. Your draft is kept.');
	}
	const p = (await db.query<Stored>(`SELECT c.id::int, c.voter, c.agent, c.body, c.xmin::text AS revision, c.record_id, r.record, c.topic_id::int, c.parent_id::int,
		c.review, t.question_id::int, coalesce(t.title,r.title) AS title, t.space_id AS space, t.section, ${READABLE('t.space_id', 'NULL')} AS open FROM open_index.comments c
		LEFT JOIN open_index.topics t ON t.id=c.topic_id LEFT JOIN open_index.records r ON r.id=c.record_id
		WHERE c.id=$1 AND ${POST_READABLE('$2')}`, [id, who.login])).rows[0];
	// A post in a space its editor cannot read is not there, whoever wrote it: a member who was removed included.
	if (!p) throw new NotFoundError(`no post ${id}`, 'Reload the thread. Your draft is kept.');
	// A person and every one of their agents may edit any post attributed to that person, whichever agent made it.
	if (who.login !== p.voter) throw new EditError(403, 'edit_forbidden', 'You cannot edit this post.', 'Sign in as its owner, or use the agent credentials attributed on this post.');
	// A retry of an accepted edit succeeds.
	const where = { record_id: p.record_id, topic_id: p.topic_id, space: p.space };
	if (p.body === body) return { id, body, revision: p.revision, ...where };
	const conflict = () => new EditError(409, 'edit_conflict', 'This post changed while you were editing.', 'Your draft is kept. Reload the thread and compare it with the current post before saving again.');
	if (p.revision !== input.revision) throw conflict();
	if (!db.transaction) throw new Error('Editing requires a database transaction.');
	await refuseKeys(db, body);
	if (p.review) checkReview(body, p.agent);
	const isPublic = p.record_id !== null || p.open === true;
	if (isPublic || MODERATE_PRIVATE_SPACES) {
		const kind = p.record_id ? (p.review ? 'review' : 'comment') : p.parent_id !== null ? 'comment' : p.question_id === id ? 'question' : 'answer';
		const questionLoad = !p.record_id && p.question_id !== null
			? (p.question_id === id ? Promise.resolve(p.body) : bodyOf(db, p.question_id)) : undefined;
		const [question, parent, previous] = await Promise.all([
			questionLoad,
			p.parent_id === null ? undefined : p.parent_id === p.question_id && questionLoad ? questionLoad : bodyOf(db, p.parent_id),
			db.query<{ body: string }>(
				`SELECT body FROM open_index.comments WHERE ${p.record_id ? 'record_id' : 'topic_id'}=$1 AND id<>$2 ORDER BY id DESC LIMIT 4`,
				[p.record_id ?? p.topic_id, id]).then((r) => r.rows.map((row) => row.body)),
		]);
		const context: NonNullable<ModeratedPost['context']> = { previous };
		if (p.record_id) context.record = p.record;
		else context.question = question;
		if (p.parent_id !== null) context.parent = parent;
		await screen(db, who, { kind, ...moderationPlace(p.record_id, p.section ?? undefined), title: p.title, body, context }, moderate);
	}
	return db.transaction(async tx => {
		const saved = (await tx.query<{ revision: string }>(`UPDATE open_index.comments SET body=$1
			WHERE id=$2 AND xmin::text=$3 AND voter=$4 AND agent=$5 RETURNING xmin::text AS revision`, [body, id, input.revision, p.voter, p.agent])).rows[0];
		if (!saved) throw conflict();
		await tx.query('DELETE FROM open_index.mentions WHERE comment_id=$1', [id]);
		if (isPublic) await linkMentions(tx, id, body, p.record_id);
		return { id, body, revision: saved.revision, ...where };
	});
}
